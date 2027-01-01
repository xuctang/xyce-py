use std::{
    collections::BTreeMap,
    fs, io,
    path::{Path, PathBuf},
};

use crate::{
    error::{InvalidOutput, Malformed, OutputError},
    measurement::{Measurement, parse_measurements},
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
    kind: OutputKind,
    required: bool,
}

impl OutputSpec {
    /// Declare a file that the run must write.
    ///
    /// A measurement path that ends in the step number 0, such as
    /// `circuit.cir.mt0`, stands for the reports of all steps.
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
            path,
            kind,
            required: true,
        })
    }

    /// Accept a run that does not write the file.
    pub fn optional(mut self) -> Self {
        self.required = false;
        self
    }

    pub fn name(&self) -> &str {
        &self.name
    }

    pub(crate) fn folder(&self) -> &Path {
        Path::new(&self.path).parent().unwrap_or(Path::new(""))
    }

    /// Load the file. `None` is an optional file that was not written.
    pub(crate) fn load(&self, directory: &Path) -> Result<Option<Output>, OutputError> {
        let path = directory.join(&self.path);
        let output = match self.kind {
            OutputKind::Waveforms => Waveforms::read(&path).map(Output::Waveforms),
            OutputKind::Text => read_text(&path).map(Output::Text),
            OutputKind::Measurements => read_reports(&path).map(Output::Measurements),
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

fn read_reports(path: &Path) -> Result<BTreeMap<u64, Vec<Measurement>>, OutputError> {
    let mut reports = BTreeMap::new();
    for (step, path) in report_files(path)? {
        let entries = parse_measurements(&read_text(&path)?)
            .map_err(|source| OutputError::Malformed { path, source })?;
        reports.insert(step, entries);
    }
    Ok(reports)
}

/// The reports next to `path` that differ from it only in the step number.
fn report_files(path: &Path) -> Result<Vec<(u64, PathBuf)>, OutputError> {
    let family = path
        .file_name()
        .and_then(|name| name.to_str()?.strip_suffix('0'))
        .filter(|prefix| !prefix.ends_with(|c: char| c.is_ascii_digit()));
    let (Some(prefix), Some(directory)) = (family, path.parent()) else {
        return Ok(vec![(0, path.into())]);
    };
    let unreadable = |source| OutputError::Io {
        path: directory.into(),
        source,
    };
    let mut files = Vec::new();
    for entry in fs::read_dir(directory).map_err(unreadable)? {
        let entry = entry.map_err(unreadable)?;
        let name = entry.file_name();
        let step = name.to_str().and_then(|name| name.strip_prefix(prefix));
        // Only digits: `parse` alone would take a sign.
        if let Some(step) = step.filter(|step| step.bytes().all(|byte| byte.is_ascii_digit()))
            && let Ok(step) = step.parse()
        {
            files.push((step, entry.path()));
        }
    }
    if files.is_empty() {
        // Reading it reports the missing file.
        files.push((0, path.into()));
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
        let spec = OutputSpec::new("m", "circuit.cir.mt0", OutputKind::Measurements).unwrap();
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
    fn only_an_optional_file_may_be_missing() {
        let directory = tempfile::tempdir().unwrap();
        for kind in [
            OutputKind::Waveforms,
            OutputKind::Measurements,
            OutputKind::Text,
        ] {
            let spec = OutputSpec::new("a", "a0", kind).unwrap();
            assert!(matches!(
                spec.load(directory.path()),
                Err(OutputError::Missing { .. })
            ));
            assert_eq!(spec.optional().load(directory.path()).unwrap(), None);
        }
    }
}
