//! The Python binding of the `xyce` crate. It converts values, errors and
//! signals, and holds no rule of its own.

use std::{
    ffi::OsString,
    io,
    num::NonZeroUsize,
    panic,
    path::{Path, PathBuf},
    sync::{
        Mutex, MutexGuard,
        mpsc::{self, RecvTimeoutError},
    },
    thread,
    time::Duration,
};

use numpy::{
    PyArray2,
    ndarray::{Array2, ShapeBuilder},
};
use pyo3::{
    create_exception,
    exceptions::{
        PyFileNotFoundError, PyKeyboardInterrupt, PyOSError, PyRuntimeError, PyValueError,
    },
    prelude::*,
    types::{PyDict, PyIterator, PyString, PyTuple},
};
use xyce::{
    Distribution, Execution, Failure, FailureCause, Interrupt, Measurement, NodeVoltage, Output,
    OutputError, OutputKind, OutputSpec, Parameters, Project, RunError, RunResult, Solver,
    Waveforms,
};

create_exception!(
    xyce_py,
    XyceRunError,
    PyRuntimeError,
    "A run that timed out, failed, or did not write its declared outputs.

``returncode`` is None after a timeout. ``command``, ``stdout``, ``stderr``,
``elapsed_sec`` and ``run_dir``, which keeps the files, describe the run.
``cause`` is the underlying timeout or output error, if there is one."
);

// Values

type Record = (String, String, Option<f64>);
type NativeExecution = (Vec<OsString>, PathBuf, i64, String, String, f64);
type NativeResult<'py> = (NativeExecution, Bound<'py, PyDict>);
type NativePoint<'py> = (usize, Parameters, Option<NativeResult<'py>>, Option<PyErr>);
/// The real and, if the voltage has one, the imaginary column.
type VoltageColumns = (usize, Option<usize>);
type NativeOutput = (String, String, String, bool, bool);

fn records(measurements: Vec<Measurement>) -> Vec<Record> {
    measurements
        .into_iter()
        .map(|entry| (entry.name, entry.text, entry.value))
        .collect()
}

fn table(py: Python<'_>, waveforms: Waveforms) -> (Vec<String>, Bound<'_, PyArray2<f64>>) {
    let rows = waveforms.row_count();
    let (names, values) = waveforms.into_parts();
    let values = Array2::from_shape_vec((rows, names.len()).f(), values).expect("a full table");
    (names, PyArray2::from_owned_array(py, values))
}

/// The code as `subprocess` gives it: negative for a signal, unsigned on Windows.
fn returncode(execution: &Execution) -> i64 {
    #[cfg(unix)]
    {
        use std::os::unix::process::ExitStatusExt;
        let signal = || -execution.status.signal().expect("no code means a signal");
        i64::from(execution.status.code().unwrap_or_else(signal))
    }
    #[cfg(windows)]
    {
        i64::from(execution.status.code().expect("a code") as u32)
    }
}

fn native_execution(execution: Execution) -> NativeExecution {
    let returncode = returncode(&execution);
    (
        execution.command,
        execution.directory,
        returncode,
        execution.stdout,
        execution.stderr,
        execution.elapsed.as_secs_f64(),
    )
}

fn native_result(py: Python<'_>, result: RunResult) -> PyResult<NativeResult<'_>> {
    let outputs = PyDict::new(py);
    for (name, output) in result.outputs {
        match output {
            Output::Waveforms(waveforms) => outputs.set_item(name, table(py, waveforms))?,
            Output::Text(text) => outputs.set_item(name, text)?,
            Output::Measurements(reports) => {
                let steps = PyDict::new(py);
                for (step, measurements) in reports {
                    steps.set_item(step, records(measurements))?;
                }
                outputs.set_item(name, steps)?;
            }
        }
    }
    Ok((native_execution(result.execution), outputs))
}

// Errors

fn value_error(error: impl std::error::Error) -> PyErr {
    PyValueError::new_err(error.to_string())
}

/// The subclass of `OSError` for the code, with the path as its filename.
fn os_error(path: &Path, error: io::Error) -> PyErr {
    let Some(code) = error.raw_os_error() else {
        return io::Error::new(error.kind(), format!("{}: {error}", path.display())).into();
    };
    let text = error.to_string();
    let text = text
        .strip_suffix(&format!(" (os error {code})"))
        .unwrap_or(&text)
        .to_owned();
    let path = path.as_os_str().to_owned();
    if cfg!(windows) {
        PyOSError::new_err((0, text, path, code))
    } else {
        PyOSError::new_err((code, text, path))
    }
}

fn output_error(error: OutputError) -> PyErr {
    match error {
        OutputError::Missing { .. } => PyFileNotFoundError::new_err(error.to_string()),
        OutputError::Io { path, source } => os_error(&path, source),
        OutputError::Malformed { .. } => value_error(error),
    }
}

fn failure(py: Python<'_>, failure: Failure) -> PyResult<PyErr> {
    let error = XyceRunError::new_err(failure.to_string());
    let Failure { cause, execution } = failure;
    let returncode = match cause {
        FailureCause::TimedOut(_) => None,
        _ => Some(returncode(&execution)),
    };
    let (command, directory, _, stdout, stderr, elapsed) = native_execution(execution);
    let command = PyTuple::new(py, command)?;
    let cause = match cause {
        FailureCause::Unsuccessful => None,
        FailureCause::Output(error) => Some(output_error(error)),
        FailureCause::TimedOut(limit) => {
            let expired = py.import("subprocess")?.getattr("TimeoutExpired")?;
            let expired = expired.call1((&command, limit.as_secs_f64()))?;
            Some(PyErr::from_value(expired))
        }
    };
    let value = error.value(py);
    value.setattr("returncode", returncode)?;
    value.setattr("stdout", stdout)?;
    value.setattr("stderr", stderr)?;
    value.setattr("run_dir", directory)?;
    value.setattr("elapsed_sec", elapsed)?;
    value.setattr("command", command)?;
    value.setattr("cause", cause.as_ref().map(|cause| cause.value(py)))?;
    error.set_cause(py, cause);
    Ok(error)
}

fn run_error(py: Python<'_>, error: RunError) -> PyErr {
    match error {
        RunError::Invalid(error) => value_error(error),
        RunError::Failed(failed) => failure(py, *failed).unwrap_or_else(|error| error),
        RunError::Io { path, source } => os_error(&path, source),
        RunError::Interrupted => PyKeyboardInterrupt::new_err(()),
    }
}

// Arguments

/// A bare name is searched on PATH, any other path is taken as it is.
fn solver(
    py: Python<'_>,
    xyce_path: Option<&Bound<'_, PyAny>>,
    timeout: Option<f64>,
) -> PyResult<Solver> {
    let timeout = timeout
        .map(Duration::try_from_secs_f64)
        .transpose()
        .map_err(|_| PyValueError::new_err("timeout must be finite and not negative."))?;
    let mut solver = match xyce_path {
        None => Solver::find()?,
        Some(value) => {
            let mut path: PathBuf = value.extract()?;
            if value.is_instance_of::<PyString>()
                && path.components().count() == 1
                && !path.has_root()
            {
                path = xyce::find_program(&path.to_string_lossy())?;
            }
            Solver::new(&path).map_err(|error| os_error(&path, error))?
        }
    };
    solver.timeout = timeout;
    // Python has its own setting for the place of temporary files.
    let tempfile = py.import("tempfile")?;
    solver.temporary = tempfile.call_method0("gettempdir")?.extract()?;
    Ok(solver)
}

/// A distribution as `(kind, low or mean, high or deviation)`.
type NativeDistribution = (String, f64, f64);

fn distribution((kind, first, second): NativeDistribution) -> PyResult<Distribution> {
    match kind.as_str() {
        "uniform" => Distribution::uniform(first, second),
        "normal" => Distribution::normal(first, second),
        _ => return Err(PyValueError::new_err("kind must be 'uniform' or 'normal'.")),
    }
    .map_err(value_error)
}

fn project(netlist: String, outputs: Vec<NativeOutput>) -> PyResult<Project> {
    let outputs = outputs
        .into_iter()
        .map(|(name, path, kind, required, exclusive)| {
            let kind = match kind.as_str() {
                "csv" => OutputKind::Waveforms,
                "measurements" => OutputKind::Measurements,
                "text" => OutputKind::Text,
                _ => {
                    return Err(PyValueError::new_err(
                        "kind must be 'csv', 'measurements' or 'text'.",
                    ));
                }
            };
            let spec = OutputSpec::new(name, path, kind).map_err(value_error)?;
            let spec = if required { spec } else { spec.optional() };
            Ok(if exclusive { spec.exclusive() } else { spec })
        })
        .collect::<PyResult<_>>()?;
    Project::new(netlist, outputs).map_err(value_error)
}

/// Work without the interpreter lock, and stop it when a signal raises.
fn interruptible<T: Send>(
    py: Python<'_>,
    interrupt: &Interrupt,
    work: impl FnOnce() -> T + Send,
) -> PyResult<T> {
    // Only the delay of Ctrl-C. Finished work is noticed at once.
    const SIGNAL_CHECK: Duration = Duration::from_millis(50);
    py.detach(|| {
        thread::scope(|scope| {
            let (sender, finished) = mpsc::channel();
            let worker = scope.spawn(move || {
                let result = work();
                // The receiver is gone after a signal.
                let _ = sender.send(result);
            });
            loop {
                match finished.recv_timeout(SIGNAL_CHECK) {
                    Ok(result) => return Ok(result),
                    Err(RecvTimeoutError::Timeout) => {
                        if let Err(error) = Python::attach(|py| py.check_signals()) {
                            interrupt.trigger();
                            return Err(error);
                        }
                    }
                    Err(RecvTimeoutError::Disconnected) => {
                        panic::resume_unwind(worker.join().expect_err("no result was sent"))
                    }
                }
            }
        })
    })
}

#[pymodule]
mod _native {
    use super::*;

    #[pymodule_export]
    use super::XyceRunError;

    /// Find Xyce on PATH, then the newest known installation.
    #[pyfunction]
    fn find_xyce_executable() -> PyResult<OsString> {
        Ok(xyce::find_xyce()?.into())
    }

    #[pyfunction]
    #[pyo3(signature = (args, *, xyce_path=None, cwd=None, timeout=None))]
    fn run_xyce(
        py: Python<'_>,
        args: Vec<OsString>,
        xyce_path: Option<&Bound<'_, PyAny>>,
        cwd: Option<PathBuf>,
        timeout: Option<f64>,
    ) -> PyResult<NativeExecution> {
        let solver = solver(py, xyce_path, timeout)?;
        let cwd = cwd.map_or_else(std::env::current_dir, Ok)?;
        interruptible(py, &solver.interrupt, || solver.execute(args, cwd))?
            .map(native_execution)
            .map_err(|error| run_error(py, error))
    }

    #[pyfunction]
    #[pyo3(signature = (netlist, outputs, *, xyce_path=None, run_dir=None, timeout=None))]
    fn run_project<'py>(
        py: Python<'py>,
        netlist: String,
        outputs: Vec<NativeOutput>,
        xyce_path: Option<&Bound<'_, PyAny>>,
        run_dir: Option<PathBuf>,
        timeout: Option<f64>,
    ) -> PyResult<NativeResult<'py>> {
        let project = project(netlist, outputs)?;
        let solver = solver(py, xyce_path, timeout)?;
        interruptible(py, &solver.interrupt, || {
            project.run(&solver, run_dir.as_deref())
        })?
        .map_err(|error| run_error(py, error))
        .and_then(|result| native_result(py, result))
    }

    /// Finished points in order. `points` is read on the calling thread.
    #[pyclass(frozen)]
    struct Sweep {
        /// Locked by the call that reads points, waits or closes.
        sweep: Mutex<Option<xyce::Sweep>>,
        points: Py<PyIterator>,
        interrupt: Interrupt,
    }

    impl Sweep {
        /// Start points while there is room and wait for the oldest one.
        fn advance<'py>(
            &self,
            py: Python<'py>,
            sweep: &mut xyce::Sweep,
        ) -> PyResult<Option<NativePoint<'py>>> {
            while sweep.has_room() {
                let Some(point) = self.points.bind(py).clone().next() else {
                    break;
                };
                sweep.start(point?.extract()?);
            }
            let Some(point) = interruptible(py, &self.interrupt, || sweep.finish_next())? else {
                return Ok(None);
            };
            let (result, error) = match point.result {
                Ok(result) => (Some(native_result(py, result)?), None),
                Err(RunError::Failed(failed)) => (None, Some(failure(py, *failed)?)),
                Err(RunError::Interrupted) => return Ok(None),
                Err(error) => return Err(run_error(py, error)),
            };
            Ok(Some((point.index, point.parameters, result, error)))
        }

        /// Never wait here. The holder may need this thread to go on.
        fn lock(&self) -> PyResult<MutexGuard<'_, Option<xyce::Sweep>>> {
            self.sweep
                .try_lock()
                .map_err(|_| PyRuntimeError::new_err("The sweep is in use by another call."))
        }
    }

    #[pymethods]
    impl Sweep {
        #[new]
        #[expect(clippy::too_many_arguments)]
        #[pyo3(signature = (netlist, outputs, points, *, max_workers, xyce_path=None, run_dir=None, timeout=None))]
        fn new(
            py: Python<'_>,
            netlist: String,
            outputs: Vec<NativeOutput>,
            points: &Bound<'_, PyAny>,
            max_workers: NonZeroUsize,
            xyce_path: Option<&Bound<'_, PyAny>>,
            run_dir: Option<PathBuf>,
            timeout: Option<f64>,
        ) -> PyResult<Self> {
            let project = project(netlist, outputs)?;
            let solver = solver(py, xyce_path, timeout)?;
            let interrupt = solver.interrupt.clone();
            let points = points.try_iter()?.unbind();
            let sweep = xyce::Sweep::new(project, solver, run_dir.as_deref(), max_workers)
                .map_err(|error| run_error(py, error))?;
            Ok(Self {
                sweep: Mutex::new(Some(sweep)),
                points,
                interrupt,
            })
        }

        fn __iter__(slf: PyRef<'_, Self>) -> PyRef<'_, Self> {
            slf
        }

        fn __next__<'py>(&self, py: Python<'py>) -> PyResult<Option<NativePoint<'py>>> {
            let mut open = self.lock()?;
            let Some(sweep) = open.as_mut() else {
                return Ok(None);
            };
            let next = self.advance(py, sweep);
            if !matches!(next, Ok(Some(_))) {
                // After an error nobody asks for the points that still run.
                self.interrupt.trigger();
                let sweep = open.take();
                py.detach(|| drop(sweep));
            }
            next
        }

        /// Wait for the running points and end the iteration.
        fn close(&self, py: Python<'_>) -> PyResult<()> {
            let sweep = self.lock()?.take();
            interruptible(py, &self.interrupt, || drop(sweep))
        }

        /// Stop the running points and end the iteration, also one that waits
        /// in another thread.
        fn stop(&self, py: Python<'_>) -> PyResult<()> {
            self.interrupt.trigger();
            let sweep = self.lock().ok().and_then(|mut open| open.take());
            interruptible(py, &self.interrupt, || drop(sweep))
        }
    }

    /// The netlist that a sweep runs for these parameters.
    #[pyfunction]
    fn with_parameters(netlist: &str, parameters: Parameters) -> String {
        xyce::with_parameters(netlist, &parameters)
    }

    /// The values of random points in the order of the distributions.
    #[pyclass]
    struct RandomPoints(xyce::RandomPoints);

    #[pymethods]
    impl RandomPoints {
        #[new]
        fn new(
            distributions: Vec<NativeDistribution>,
            samples: NonZeroUsize,
            seed: Vec<u32>,
        ) -> PyResult<Self> {
            let parameters = distributions
                .into_iter()
                .map(|entry| Ok((String::new(), distribution(entry)?)))
                .collect::<PyResult<_>>()?;
            let points = xyce::RandomPoints::new(parameters, samples.get(), &seed);
            Ok(Self(points))
        }

        fn __iter__(slf: PyRef<'_, Self>) -> PyRef<'_, Self> {
            slf
        }

        fn __next__(&mut self) -> Option<Vec<f64>> {
            self.0.next_values()
        }
    }

    /// Raise `ValueError` unless the numbers describe a distribution.
    #[pyfunction]
    fn check_distribution(kind: String, first: f64, second: f64) -> PyResult<()> {
        distribution((kind, first, second)).map(drop)
    }

    /// The column labels as Xyce wrote them, and the values by row and column.
    #[pyfunction]
    fn read_csv_output(
        py: Python<'_>,
        csv_path: PathBuf,
    ) -> PyResult<(Vec<String>, Bound<'_, PyArray2<f64>>)> {
        py.detach(|| Waveforms::read(csv_path))
            .map(|waveforms| table(py, waveforms))
            .map_err(output_error)
    }

    #[pyfunction]
    fn parse_measurement_records(measurement_text: &str) -> PyResult<Vec<Record>> {
        xyce::parse_measurements(measurement_text)
            .map(records)
            .map_err(value_error)
    }

    /// The labels with new names for the nodes: pairs of the name in Xyce and the new one.
    #[pyfunction]
    fn translate_labels(
        labels: Vec<String>,
        names: Vec<(String, String)>,
    ) -> PyResult<Vec<String>> {
        let names: Vec<_> = names
            .iter()
            .map(|(node, name)| (node.as_str(), name.as_str()))
            .collect();
        xyce::translate_labels(labels.iter().map(String::as_str), &names).map_err(value_error)
    }

    /// Raise `ValueError` when Xyce takes two of the names for one node.
    #[pyfunction]
    fn check_node_names(names: Vec<String>) -> PyResult<()> {
        xyce::check_node_names(names.iter().map(String::as_str)).map_err(value_error)
    }

    /// The columns with the voltage of each node: `None`, `(column, None)` or
    /// `(real, imaginary)`.
    #[pyfunction]
    fn node_voltage_columns(
        labels: Vec<String>,
        nodes: Vec<String>,
    ) -> PyResult<Vec<Option<VoltageColumns>>> {
        let nodes: Vec<&str> = nodes.iter().map(String::as_str).collect();
        let columns =
            xyce::node_voltages(labels.iter().map(String::as_str), &nodes).map_err(value_error)?;
        Ok(columns
            .into_iter()
            .map(|columns| {
                columns.map(|columns| match columns {
                    NodeVoltage::Real(column) => (column, None),
                    NodeVoltage::Complex { real, imaginary } => (real, Some(imaginary)),
                })
            })
            .collect())
    }

    /// The report of a measurement without its step number, if its analysis has one.
    #[pyfunction]
    fn report_path(analysis: &str, measurement: &str) -> Option<String> {
        xyce::report_path(analysis, measurement)
    }

    /// Raise `ValueError` unless the path names a file inside a run directory.
    #[pyfunction]
    fn check_output_path(path: &str) -> PyResult<()> {
        xyce::check_output_path(path).map_err(value_error)
    }
}
