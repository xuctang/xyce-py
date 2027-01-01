use std::{
    ffi::OsString,
    fs::{self, File},
    io,
    path::{Path, PathBuf},
};

use tempfile::TempDir;

use crate::{
    error::{FailureCause, InvalidOutput, RunError},
    output::{Output, OutputSpec, prepare},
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
        solver.interrupt.check()?;
        let directory = RunDirectory::new(directory, &solver.temporary)?;
        let deck = directory.path().join(NETLIST_NAME);
        let mut created = claim(directory.path(), |created| created.file(&deck))?;
        prepare(&self.outputs, directory.path(), &mut created)?;
        fs::write(&deck, netlist).map_err(RunError::io(&deck))?;
        created.keep();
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
    fn new(directory: Option<&Path>, temporary: &Path) -> Result<Self, RunError> {
        let Some(directory) = directory else {
            return tempfile::Builder::new()
                .prefix("xyce-")
                .tempdir_in(temporary)
                .map(Self::Temporary)
                .map_err(RunError::io(temporary));
        };
        std::path::absolute(directory)
            .map(Self::Given)
            .map_err(RunError::io(directory))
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

/// What was made for a run that has not started. It is removed again unless it is
/// kept. Folders that others have filled stay.
#[derive(Debug, Default)]
pub(crate) struct Created {
    folders: Vec<PathBuf>,
    files: Vec<PathBuf>,
}

impl Created {
    /// Create an empty file that does not exist yet.
    pub(crate) fn file(&mut self, path: &Path) -> io::Result<()> {
        File::create_new(path)?;
        self.files.push(path.into());
        Ok(())
    }

    /// Create a folder that does not exist yet.
    pub(crate) fn new_folder(&mut self, path: &Path) -> io::Result<()> {
        fs::create_dir(path)?;
        self.folders.push(path.into());
        Ok(())
    }

    /// Create a folder and its parents where they are missing.
    pub(crate) fn folder(&mut self, path: &Path) -> io::Result<()> {
        let missing: Vec<_> = path.ancestors().take_while(|path| !path.exists()).collect();
        for path in missing.into_iter().rev() {
            match self.new_folder(path) {
                // Another run has just made it.
                Err(error) if error.kind() == io::ErrorKind::AlreadyExists && path.is_dir() => {}
                created => created?,
            }
        }
        // Reports anything else that has the name.
        fs::create_dir_all(path)
    }

    pub(crate) fn keep(&mut self) {
        self.folders.clear();
        self.files.clear();
    }

    pub(crate) fn undo(&mut self) -> io::Result<()> {
        let files = self.files.drain(..).map(fs::remove_file);
        let folders = self.folders.drain(..).rev().map(fs::remove_dir);
        files.chain(folders).fold(Ok(()), io::Result::and)
    }
}

impl Drop for Created {
    fn drop(&mut self) {
        let _ = self.undo();
    }
}

/// Take a new or empty directory by creating the first entry in it. Of several
/// callers at most one succeeds, and older files are never mixed in.
pub(crate) fn claim(
    directory: &Path,
    create: impl FnOnce(&mut Created) -> io::Result<()>,
) -> Result<Created, RunError> {
    let mut created = Created::default();
    let mut entry = Created::default();
    let is_empty = |but: usize| fs::read_dir(directory).map(|entries| entries.count() <= but);
    let claim = || {
        created.folder(directory)?;
        // A sweep and a run start with different entries. Each looks again after it
        // has created its own, so that at least one of them sees the other.
        let claimed = is_empty(0)?
            && match create(&mut entry) {
                Err(error) if error.kind() == io::ErrorKind::AlreadyExists => false,
                created => created.and_then(|()| is_empty(1))?,
            };
        if !claimed {
            // The folders now belong to the other caller.
            created.keep();
            return Err(io::Error::new(
                io::ErrorKind::AlreadyExists,
                "the run directory is not empty",
            ));
        }
        created.folders.append(&mut entry.folders);
        created.files.append(&mut entry.files);
        Ok(())
    };
    claim().map_err(RunError::io(directory))?;
    Ok(created)
}
