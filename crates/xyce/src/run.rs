use std::{
    ffi::OsString,
    fs, io,
    path::{Path, PathBuf},
};

use tempfile::TempDir;

use crate::{
    error::{FailureCause, InvalidOutput, RunError},
    output::{Output, OutputSpec, check_files},
    process::{Execution, Solver},
};

/// The name of the deck in a run directory. Xyce names its reports after it.
pub const NETLIST_NAME: &str = "circuit.cir";

/// A netlist as Xyce reads it, and the files to load after it has run.
#[derive(Debug, Clone, PartialEq)]
pub struct Project {
    netlist: String,
    outputs: Vec<OutputSpec>,
}

/// A successful run.
#[derive(Debug, Clone, PartialEq)]
pub struct RunResult {
    pub execution: Execution,
    /// The written outputs by name, in the order of their declaration.
    pub outputs: Vec<(String, Output)>,
}

impl RunResult {
    pub fn output(&self, name: &str) -> Option<&Output> {
        let (_, output) = self.outputs.iter().find(|(key, _)| key == name)?;
        Some(output)
    }
}

impl Project {
    pub fn new(
        netlist: impl Into<String>,
        outputs: Vec<OutputSpec>,
    ) -> Result<Self, InvalidOutput> {
        for (index, spec) in outputs.iter().enumerate() {
            let name = spec.name();
            if outputs[..index].iter().any(|other| other.name() == name) {
                return Err(InvalidOutput(format!("Duplicate output name: {name:?}")));
            }
        }
        Ok(Self {
            netlist: netlist.into(),
            outputs,
        })
    }

    /// Run in `directory`, which must be new or empty, and keep the files.
    ///
    /// Without a directory the files are temporary. They stay only when the
    /// solver has failed, and the error names their place.
    pub fn run(&self, solver: &Solver, directory: Option<&Path>) -> Result<RunResult, RunError> {
        self.run_netlist(&self.netlist, &[], solver, directory)
    }

    pub(crate) fn netlist(&self) -> &str {
        &self.netlist
    }

    pub(crate) fn run_netlist(
        &self,
        netlist: &str,
        options: &[&str],
        solver: &Solver,
        directory: Option<&Path>,
    ) -> Result<RunResult, RunError> {
        let directory = RunDirectory::create(directory, &solver.temporary)?;
        let deck = directory.path().join(NETLIST_NAME);
        fs::write(&deck, netlist).map_err(RunError::io(&deck))?;
        if let Err(error) = check_files(&self.outputs, directory.path()) {
            // Nothing has run, so the directory stays usable.
            let _ = fs::remove_file(deck);
            return Err(error);
        }
        // Xyce does not create the folders of its output files.
        for spec in &self.outputs {
            let folder = directory.path().join(spec.folder());
            fs::create_dir_all(&folder).map_err(RunError::io(folder))?;
        }
        let arguments = options.iter().copied().chain([NETLIST_NAME]);
        let result = solver
            .execute(arguments.map(OsString::from), directory.path())
            .and_then(|execution| self.load(execution));
        match &result {
            Ok(_) => directory.finish()?,
            Err(RunError::Failed(_)) => directory.keep(),
            Err(_) => {}
        }
        result
    }

    fn load(&self, execution: Execution) -> Result<RunResult, RunError> {
        if !execution.status.success() {
            return Err(RunError::failed(FailureCause::Unsuccessful, execution));
        }
        let mut outputs: Vec<(String, Output)> = Vec::new();
        let mut files = Vec::new();
        for spec in &self.outputs {
            let file = spec.identity(&execution.directory);
            // A file with two names is read once.
            let loaded = files
                .iter()
                .position(|other| file.is_some() && *other == file);
            let output = match loaded {
                Some(index) => Ok(Some(outputs[index].1.clone())),
                None => spec.load(&execution.directory),
            };
            match output {
                Ok(Some(output)) => {
                    outputs.push((spec.name().into(), output));
                    files.push(file);
                }
                Ok(None) => {}
                Err(error) => {
                    return Err(RunError::failed(FailureCause::Output(error), execution));
                }
            }
        }
        Ok(RunResult { execution, outputs })
    }
}

/// Where a run writes. A temporary directory is removed unless it is kept.
enum RunDirectory {
    Given(PathBuf),
    Temporary(TempDir),
}

impl RunDirectory {
    fn create(directory: Option<&Path>, temporary: &Path) -> Result<Self, RunError> {
        let Some(directory) = directory else {
            return tempfile::Builder::new()
                .prefix("xyce-")
                .tempdir_in(temporary)
                .map(Self::Temporary)
                .map_err(RunError::io(temporary));
        };
        create_empty(directory).map(Self::Given)
    }

    fn path(&self) -> &Path {
        match self {
            Self::Given(path) => path,
            Self::Temporary(directory) => directory.path(),
        }
    }

    fn keep(self) {
        if let Self::Temporary(directory) = self {
            let _ = directory.keep();
        }
    }

    fn finish(self) -> Result<(), RunError> {
        let Self::Temporary(directory) = self else {
            return Ok(());
        };
        let path = directory.path().to_owned();
        directory.close().map_err(RunError::io(path))
    }
}

/// Create a directory, or accept an empty one. Older files are never mixed in.
pub(crate) fn create_empty(directory: &Path) -> Result<PathBuf, RunError> {
    let create = || {
        fs::create_dir_all(directory)?;
        if fs::read_dir(directory)?.next().is_some() {
            return Err(io::Error::new(
                io::ErrorKind::AlreadyExists,
                "the run directory is not empty",
            ));
        }
        std::path::absolute(directory)
    };
    create().map_err(RunError::io(directory))
}
