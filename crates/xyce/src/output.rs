use std::{
    collections::BTreeMap,
    ffi::OsString,
    fs, io,
    path::{Path, PathBuf},
};

use crate::{
    error::{InvalidOutput, Malformed, OutputError, RunError},
    measurement::{Measurement, parse_measurements},
    run::{Created, NETLIST_NAME},
    waveform::Waveforms,
};

/// What Xyce writes into an output file.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum OutputKind {
    Waveforms,
    Measurements,
    Text,
}

/// A file to load after a run, relative to the run directory.
#[derive(Debug, Clone, PartialEq)]
pub struct OutputSpec {
    name: String,
    path: String,
    /// What Xyce writes for the path.
    file: PathBuf,
    kind: OutputKind,
    required: bool,
    exclusive: bool,
}

impl OutputSpec {
    /// Declare a file that the run must write.
    ///
    /// A measurement path leaves out the step number, as in `circuit.cir.mt`.
    pub fn new(
        name: impl Into<String>,
        path: impl Into<String>,
        kind: OutputKind,
    ) -> Result<Self, InvalidOutput> {
        let (name, path) = (name.into(), path.into());
        if name.trim().is_empty() {
            return Err(InvalidOutput("An output needs a name".into()));
        }
        check_output_path(&path)?;
        Ok(Self {
            name,
            file: written_name(&path).into(),
            path,
            kind,
            required: true,
            exclusive: false,
        })
    }

    /// Accept a run that does not write the file.
    pub fn optional(mut self) -> Self {
        self.required = false;
        self
    }

    /// Declare that one statement of the netlist writes the file alone.
    ///
    /// A run refuses two such outputs when they are one file. Without this, any
    /// number of outputs may read the same file.
    pub fn exclusive(mut self) -> Self {
        self.exclusive = true;
        self
    }

    pub fn name(&self) -> &str {
        &self.name
    }

    pub(crate) fn folder(&self) -> &Path {
        self.file.parent().unwrap_or(Path::new(""))
    }

    /// The file and its kind, by which two names of one file are recognized. A
    /// measurement path is no file of its own.
    pub(crate) fn identity(&self, directory: &Path) -> Option<(PathBuf, OutputKind)> {
        let file = fs::canonicalize(directory.join(&self.file)).ok()?;
        Some((file, self.kind))
    }

    /// Load the file. `None` is an optional file that was not written.
    pub(crate) fn load(&self, directory: &Path) -> Result<Option<Output>, OutputError> {
        let path = directory.join(&self.file);
        let output = match self.kind {
            OutputKind::Waveforms => Waveforms::read(&path).map(Output::Waveforms),
            OutputKind::Text => read_text(&path).map(Output::Text),
            OutputKind::Measurements => {
                read_reports(&path, self.required).map(Output::Measurements)
            }
        };
        match output {
            Err(OutputError::Io { source, .. }) if source.kind() == io::ErrorKind::NotFound => {
                if self.required {
                    return Err(OutputError::Missing {
                        name: self.name.clone(),
                        path,
                    });
                }
                Ok(None)
            }
            output => output.map(Some),
        }
    }
}

/// The name under which Windows stores a file that Xyce opens by `path`.
///
/// Xyce hands the bytes of its netlist to the narrow file functions of C. These read
/// them in the code page of the system, which is rarely the UTF-8 of the netlist.
#[cfg(windows)]
#[allow(unsafe_code)]
fn written_name(path: &str) -> OsString {
    use std::os::windows::ffi::OsStringExt;
    use windows_sys::Win32::Globalization::{CP_ACP, MultiByteToWideChar};

    let Ok(length) = i32::try_from(path.len()) else {
        return path.into();
    };
    // No code page gives more UTF-16 units than it reads bytes.
    let mut name = vec![0; path.len()];
    // SAFETY: both lengths are those of the live buffers.
    let written =
        unsafe { MultiByteToWideChar(CP_ACP, 0, path.as_ptr(), length, name.as_mut_ptr(), length) };
    OsString::from_wide(&name[..written as usize])
}

/// Other systems store the bytes of the name.
#[cfg(not(windows))]
fn written_name(path: &str) -> OsString {
    path.into()
}

/// The path, without the step number, of the report that holds a measurement.
///
/// `analysis` is the word after `.MEASURE` in capitals. A continuous measurement
/// has a report of its own. FFT measurements join the transient report.
pub fn report_path(analysis: &str, measurement: &str) -> Option<String> {
    let family = analysis.strip_suffix("_CONT");
    let suffix = match family.unwrap_or(analysis) {
        "TRAN" | "TR" | "FFT" => "mt",
        "AC" | "NOISE" => "ma",
        "DC" => "ms",
        _ => return None,
    };
    let own = family.map(|_| format!("_{}", measurement.to_ascii_lowercase()));
    Some(format!(
        "{NETLIST_NAME}{}.{suffix}",
        own.unwrap_or_default()
    ))
}

/// Create the folders of the outputs, which Xyce does not do, and refuse outputs
/// that Xyce cannot write or that cannot be told apart. `directory` holds only the
/// netlist yet.
///
/// The names are tried out in their own places, because names that differ in case
/// or in their Unicode form are one file on some volumes and two on others.
pub(crate) fn prepare(
    outputs: &[OutputSpec],
    directory: &Path,
    created: &mut Created,
) -> Result<(), RunError> {
    let invalid = |spec: &OutputSpec, reason| {
        let OutputSpec { name, path, .. } = spec;
        RunError::Invalid(InvalidOutput(format!("Output {name:?}: {path:?} {reason}")))
    };
    // A measurement path is the beginning of a name, not a file of its own.
    let is_file = |spec: &OutputSpec| spec.kind != OutputKind::Measurements;
    for spec in outputs {
        let path = if is_file(spec) {
            &spec.file
        } else {
            spec.folder()
        };
        if path.ancestors().any(|path| directory.join(path).is_file()) {
            return Err(invalid(spec, "is the netlist of the run or lies below it"));
        }
    }
    for spec in outputs {
        let folder = directory.join(spec.folder());
        created.folder(&folder).map_err(RunError::io(folder))?;
    }
    let mut trial = Created::default();
    for spec in outputs.iter().filter(|spec| is_file(spec)) {
        let path = directory.join(&spec.file);
        if path.is_dir() {
            return Err(invalid(spec, "is also the folder of an output"));
        }
        if !spec.exclusive {
            continue;
        }
        trial.file(&path).map_err(|error| match error.kind() {
            io::ErrorKind::AlreadyExists => invalid(spec, "is the same file as an earlier output"),
            _ => RunError::io(path)(error),
        })?;
    }
    trial.undo().map_err(RunError::io(directory))
}

/// A loaded output file.
#[derive(Debug, Clone, PartialEq)]
pub enum Output {
    Waveforms(Waveforms),
    /// The entries of each step's report. A run without steps has step 0.
    Measurements(BTreeMap<u64, Vec<Measurement>>),
    Text(String),
}

/// Accept only a path to a file inside the run directory, on every platform.
pub fn check_output_path(path: &str) -> Result<(), InvalidOutput> {
    let invalid = |reason| Err(InvalidOutput(format!("Output path {path:?} {reason}")));
    let parts: Vec<&str> = path.split(['/', '\\']).collect();
    let drive = path.as_bytes().get(1) == Some(&b':');
    if path.trim().is_empty() || matches!(parts.last(), Some(&("" | "."))) {
        return invalid("must name a file");
    }
    if parts[0].is_empty() || drive {
        return invalid("must be relative to the run directory");
    }
    if parts.contains(&"..") {
        return invalid("must not contain '..'");
    }
    Ok(())
}

fn read_text(path: &Path) -> Result<String, OutputError> {
    let bytes = fs::read(path).map_err(|source| OutputError::Io {
        path: path.into(),
        source,
    })?;
    let text = String::from_utf8(bytes).map_err(|error| {
        let valid = &error.as_bytes()[..error.utf8_error().valid_up_to()];
        OutputError::Malformed {
            path: path.into(),
            source: Malformed {
                line: memchr::memchr_iter(b'\n', valid).count() + 1,
                reason: "invalid UTF-8".into(),
            },
        }
    })?;
    // Xyce writes the line ends of its platform.
    Ok(if text.contains('\r') {
        text.replace("\r\n", "\n")
    } else {
        text
    })
}

/// The reports of every step, each up to its last line end.
///
/// A measurement with `PRINT=NONE` leaves an empty report, which is no result for
/// a caller who requires one.
fn read_reports(
    path: &Path,
    required: bool,
) -> Result<BTreeMap<u64, Vec<Measurement>>, OutputError> {
    let mut reports = BTreeMap::new();
    for (step, path) in report_files(path)? {
        let report = read_text(&path)?;
        let incomplete = |reason: &str| Malformed {
            line: report.lines().count(),
            reason: reason.into(),
        };
        let entries = if report.is_empty() || report.ends_with('\n') {
            parse_measurements(&report)
        } else {
            Err(incomplete("the line is cut off"))
        };
        let entries = match entries {
            Ok(entries) if required && entries.is_empty() => {
                Err(incomplete("the report holds no measurement"))
            }
            entries => entries,
        };
        let entries = entries.map_err(|source| OutputError::Malformed { path, source })?;
        reports.insert(step, entries);
    }
    Ok(reports)
}

/// The reports named `path` and a step number.
fn report_files(path: &Path) -> Result<Vec<(u64, PathBuf)>, OutputError> {
    let directory = path.parent().unwrap_or(Path::new(""));
    let report = path.file_name().and_then(|name| name.to_str());
    let unreadable = |source| OutputError::Io {
        path: path.into(),
        source,
    };
    let mut files = Vec::new();
    for entry in fs::read_dir(directory).map_err(unreadable)? {
        let entry = entry.map_err(unreadable)?;
        let name = entry.file_name();
        let step = report.and_then(|report| name.to_str()?.strip_prefix(report));
        // Only digits: `parse` alone would take a sign.
        if let Some(step) = step.filter(|step| step.bytes().all(|byte| byte.is_ascii_digit()))
            && let Ok(step) = step.parse()
        {
            files.push((step, entry.path()));
        }
    }
    if files.is_empty() {
        return Err(unreadable(io::ErrorKind::NotFound.into()));
    }
    Ok(files)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn output_paths_stay_inside_the_run_directory() {
        for path in ["out.csv", "a/out.csv", "a\\out.csv", "./out.csv", "..csv"] {
            assert!(check_output_path(path).is_ok(), "{path}");
        }
        for path in [
            "", " \t", ".", "a/", "a/.", "/a", "\\a", "C:/a", "C:a", "../a", "a/../b", "a\\..\\b",
        ] {
            assert!(check_output_path(path).is_err(), "{path}");
        }
    }

    #[test]
    fn reports_are_collected_by_step_from_their_own_family() {
        let directory = tempfile::tempdir().unwrap();
        for (name, value) in [
            ("circuit.cir.mt2", "2"),
            ("circuit.cir.mt10", "10"),
            ("circuit.cir.mt0.bak", "no report"),
            ("circuit.cir.ma0", "no report"),
            ("circuit.cir_count.mt0", "no report"),
        ] {
            fs::write(directory.path().join(name), format!("PEAK = {value}\n")).unwrap();
        }
        let spec = OutputSpec::new("m", "circuit.cir.mt", OutputKind::Measurements).unwrap();
        let Some(Output::Measurements(reports)) = spec.load(directory.path()).unwrap() else {
            panic!("no reports")
        };
        let steps: Vec<_> = reports
            .iter()
            .map(|(step, entries)| (*step, entries[0].value.unwrap()))
            .collect();
        assert_eq!(steps, [(2, 2.0), (10, 10.0)]);
    }

    #[test]
    fn written_files_are_told_apart_by_the_volume() {
        let waves = |path| OutputSpec::new(path, path, OutputKind::Waveforms).unwrap();
        let directory = tempfile::tempdir().unwrap();
        let root = directory.path();
        let check = |outputs: &[OutputSpec]| {
            let mut created = Created::default();
            created.file(&root.join(NETLIST_NAME)).unwrap();
            prepare(outputs, root, &mut created)
        };
        for (first, second) in [
            ("a", "./a"),
            ("a", "A"),
            ("b/a", "b/./a"),
            ("\u{e9}", "e\u{301}"),
        ] {
            let probe = tempfile::tempdir_in(root).unwrap();
            fs::create_dir(probe.path().join("b")).unwrap();
            fs::write(probe.path().join(first), "").unwrap();
            let same = probe.path().join(second).exists();
            drop(probe);
            let outputs = [waves(first), waves(second)];
            check(&outputs).unwrap();
            let outputs = outputs.map(OutputSpec::exclusive);
            let refused = matches!(check(&outputs), Err(RunError::Invalid(_)));
            assert_eq!(refused, same, "{first} {second}");
        }
        for path in ["./circuit.cir", "circuit.cir/a/b"] {
            let refused = check(&[waves("b/a"), waves(path).optional()]);
            assert!(matches!(refused, Err(RunError::Invalid(_))), "{path}");
        }
        let reports = OutputSpec::new("m", "circuit.cir", OutputKind::Measurements).unwrap();
        check(&[reports, waves("b/circuit.cir")]).unwrap();
        assert_eq!(fs::read_dir(root).unwrap().count(), 0);
    }

    /// Xyce opens its files with the narrow functions of C.
    #[test]
    #[allow(unsafe_code)]
    fn a_file_is_found_under_the_name_that_c_gives_it() {
        use std::ffi::{CString, c_char, c_int, c_void};
        unsafe extern "C" {
            fn fopen(path: *const c_char, mode: *const c_char) -> *mut c_void;
            fn fclose(file: *mut c_void) -> c_int;
        }
        let directory = tempfile::tempdir().unwrap();
        let root = directory.path();
        for path in ["a.txt", "\u{f6}/o\u{308}.txt"] {
            let spec = OutputSpec::new("a", path, OutputKind::Text).unwrap();
            let mut created = Created::default();
            prepare(std::slice::from_ref(&spec), root, &mut created).unwrap();
            created.keep();
            let full = CString::new(format!("{}/{path}", root.display())).unwrap();
            // SAFETY: both strings end with a zero, and only an open file is closed.
            unsafe {
                let file = fopen(full.as_ptr(), c"w".as_ptr());
                assert!(!file.is_null(), "{path}");
                fclose(file);
            }
            let found = spec.load(root).unwrap();
            assert_eq!(found, Some(Output::Text(String::new())), "{path}");
        }
    }

    #[test]
    fn only_an_optional_file_may_be_missing() {
        let directory = tempfile::tempdir().unwrap();
        for kind in [
            OutputKind::Waveforms,
            OutputKind::Measurements,
            OutputKind::Text,
        ] {
            let spec = OutputSpec::new("a", "a", kind).unwrap();
            assert!(matches!(
                spec.load(directory.path()),
                Err(OutputError::Missing { .. })
            ));
            assert_eq!(spec.optional().load(directory.path()).unwrap(), None);
        }
    }
}
