use std::{io, path::PathBuf};

use thiserror::Error;

/// Text that is not in the format Xyce writes.
#[derive(Debug, Error)]
#[error("line {line}: {reason}")]
pub struct Malformed {
    pub line: usize,
    pub reason: String,
}

/// An output that could not be loaded.
#[derive(Debug, Error)]
pub enum OutputError {
    #[error("{}: {source}", path.display())]
    Io { path: PathBuf, source: io::Error },
    #[error("{}, {source}", path.display())]
    Malformed { path: PathBuf, source: Malformed },
}
