use std::{error, fmt, io, path::PathBuf, time::Duration};

use thiserror::Error;

use crate::process::Execution;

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
    #[error("Required Xyce output '{name}' was not produced at {}", path.display())]
    Missing { name: String, path: PathBuf },
    #[error("{}: {source}", path.display())]
    Io { path: PathBuf, source: io::Error },
    #[error("{}, {source}", path.display())]
    Malformed { path: PathBuf, source: Malformed },
}

/// An output declaration that no run can satisfy.
#[derive(Debug, Error)]
#[error("{0}")]
pub struct InvalidOutput(pub(crate) String);

/// Bounds or moments that describe no distribution.
#[derive(Debug, Error)]
#[error("{0}")]
pub struct InvalidDistribution(pub(crate) &'static str);

/// Why a started solver gave no usable result.
#[derive(Debug)]
pub enum FailureCause {
    TimedOut(Duration),
    Unsuccessful,
    Output(OutputError),
}

/// A solver that started without giving a result, and what it left behind.
#[derive(Debug)]
pub struct Failure {
    pub cause: FailureCause,
    pub execution: Execution,
}

impl fmt::Display for Failure {
    fn fmt(&self, formatter: &mut fmt::Formatter) -> fmt::Result {
        let execution = &self.execution;
        match &self.cause {
            FailureCause::TimedOut(limit) => {
                write!(
                    formatter,
                    "Xyce timed out after {} seconds.",
                    limit.as_secs_f64()
                )?;
            }
            FailureCause::Unsuccessful => {
                write!(formatter, "Xyce failed ({}).", execution.status)?;
            }
            FailureCause::Output(error) => {
                return write!(formatter, "Unable to load Xyce outputs: {error}");
            }
        }
        write!(formatter, "\n{}\n{}", execution.stdout, execution.stderr)
    }
}

impl error::Error for Failure {
    fn source(&self) -> Option<&(dyn error::Error + 'static)> {
        match &self.cause {
            FailureCause::Output(error) => Some(error),
            _ => None,
        }
    }
}

#[derive(Debug, Error)]
pub enum RunError {
    /// The outputs cannot be told apart on the volume of the run.
    #[error(transparent)]
    Invalid(InvalidOutput),
    /// The solver ran. Its files are kept.
    #[error(transparent)]
    Failed(Box<Failure>),
    /// The run could not be prepared, started or cleaned up.
    #[error("{}: {source}", path.display())]
    Io { path: PathBuf, source: io::Error },
    /// The run was stopped through its [`Interrupt`](crate::Interrupt).
    #[error("Xyce was interrupted")]
    Interrupted,
}

impl RunError {
    pub(crate) fn failed(cause: FailureCause, execution: Execution) -> Self {
        Self::Failed(Box::new(Failure { cause, execution }))
    }

    pub(crate) fn io(path: impl Into<PathBuf>) -> impl FnOnce(io::Error) -> Self {
        let path = path.into();
        move |source| Self::Io { path, source }
    }
}
