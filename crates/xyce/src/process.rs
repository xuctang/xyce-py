//! Starting a solver, capturing its output and stopping its process tree.

use std::{
    ffi::{OsStr, OsString},
    fs,
    io::{self, Read},
    path::{Path, PathBuf},
    process::{ExitStatus, Stdio},
    sync::{Arc, Condvar, Mutex, OnceLock, Weak},
    thread,
    time::{Duration, Instant},
};

use process_wrap::std::{ChildWrapper, CommandWrap};

use crate::{
    error::{FailureCause, RunError},
    locate::{executable, find_xyce},
};

/// Stops the runs that use it, from any thread and for good.
///
/// A solver does not get the Ctrl-C of the caller's terminal. A program that
/// wants to end its runs on a signal triggers this in its own handler.
#[derive(Debug, Clone, Default)]
pub struct Interrupt(Arc<Signal>);

#[derive(Debug, Default)]
struct Signal {
    triggered: Mutex<bool>,
    /// Announces a trigger and the end of an output stream.
    changed: Condvar,
}

impl Interrupt {
    pub fn trigger(&self) {
        *self.0.triggered.lock().unwrap() = true;
        self.0.changed.notify_all();
    }

    pub fn is_triggered(&self) -> bool {
        *self.0.triggered.lock().unwrap()
    }

    /// Nothing may start any more once this is an error.
    pub(crate) fn check(&self) -> Result<(), RunError> {
        match self.is_triggered() {
            true => Err(RunError::Interrupted),
            false => Ok(()),
        }
    }
}

/// How Xyce is run.
#[derive(Debug, Clone)]
pub struct Solver {
    executable: PathBuf,
    /// Wall time for one process. `None` waits for it to end.
    pub timeout: Option<Duration>,
    /// Where runs without a directory of their own write their files.
    pub temporary: PathBuf,
    pub interrupt: Interrupt,
}

/// A process that has ended.
#[derive(Debug, Clone, PartialEq)]
pub struct Execution {
    pub command: Vec<OsString>,
    pub directory: PathBuf,
    pub status: ExitStatus,
    pub stdout: String,
    pub stderr: String,
    /// Wall time of the process, without loading its outputs.
    pub elapsed: Duration,
}

impl Solver {
    /// Use the Xyce on `PATH` or the newest known installation.
    pub fn find() -> io::Result<Self> {
        find_xyce().map(Self::from_executable)
    }

    /// Use this program. A relative path starts in the working directory.
    pub fn new(path: impl AsRef<Path>) -> io::Result<Self> {
        executable(path.as_ref()).map(Self::from_executable)
    }

    fn from_executable(executable: PathBuf) -> Self {
        Self {
            executable,
            timeout: None,
            temporary: std::env::temp_dir(),
            interrupt: Interrupt::default(),
        }
    }

    /// Run the program in `directory` without touching any file.
    ///
    /// Any exit of its own is a result, also an unsuccessful one. A timeout or
    /// an interrupt stops the whole session (Unix) with all its process groups,
    /// or the whole job (Windows). A Unix descendant that starts its own session
    /// is left alone. After an interrupt nothing is started.
    pub fn execute<A: AsRef<OsStr>>(
        &self,
        arguments: impl IntoIterator<Item = A>,
        directory: impl AsRef<Path>,
    ) -> Result<Execution, RunError> {
        self.interrupt.check()?;
        let directory = directory.as_ref();
        let directory = fs::metadata(directory)
            .and_then(|found| match found.is_dir() {
                true => std::path::absolute(directory),
                false => Err(io::ErrorKind::NotADirectory.into()),
            })
            .map_err(RunError::io(directory))?;
        let command: Vec<OsString> = [self.executable.clone().into()]
            .into_iter()
            .chain(
                arguments
                    .into_iter()
                    .map(|argument| argument.as_ref().into()),
            )
            .collect();
        let started = Instant::now();
        let deadline = self
            .timeout
            .and_then(|timeout| started.checked_add(timeout));
        let (end, process) = Process::start(&command, &directory, &self.interrupt)
            .and_then(|mut process| Ok((process.wait(deadline)?, process)))
            .map_err(RunError::io(&self.executable))?;
        if end == End::Interrupted {
            return Err(RunError::Interrupted);
        }
        let execution = Execution {
            command,
            directory,
            status: process.status.expect("the process has ended"),
            stdout: process.stdout.text(),
            stderr: process.stderr.text(),
            elapsed: started.elapsed(),
        };
        match (end, self.timeout) {
            (End::TimedOut, Some(timeout)) => {
                Err(RunError::failed(FailureCause::TimedOut(timeout), execution))
            }
            _ => Ok(execution),
        }
    }
}

#[derive(Debug, PartialEq)]
enum End {
    Exited,
    TimedOut,
    Interrupted,
}

struct Process<'a> {
    child: Box<dyn ChildWrapper>,
    stdout: Arc<Stream>,
    stderr: Arc<Stream>,
    /// Set once the process is reaped. Its group must not be signaled after that.
    status: Option<ExitStatus>,
    interrupt: &'a Interrupt,
}

impl<'a> Process<'a> {
    fn start(command: &[OsString], directory: &Path, interrupt: &'a Interrupt) -> io::Result<Self> {
        let mut wrap = CommandWrap::with_new(&command[0], |process| {
            process
                .args(&command[1..])
                .current_dir(directory)
                .stdout(Stdio::piped())
                .stderr(Stdio::piped());
        });
        #[cfg(unix)]
        wrap.wrap(process_wrap::std::ProcessSession);
        #[cfg(windows)]
        {
            use process_wrap::std::{CreationFlags, JobObject, KillOnDrop};
            const CREATE_NEW_PROCESS_GROUP: u32 = 0x200;
            // The job ends with this process, even when it is killed.
            wrap.wrap(CreationFlags(CREATE_NEW_PROCESS_GROUP))
                .wrap(JobObject)
                .wrap(KillOnDrop);
        }
        let mut process = Self {
            child: wrap.spawn()?,
            stdout: Arc::default(),
            stderr: Arc::default(),
            status: None,
            interrupt,
        };
        if let Some(pipe) = process.child.stdout().take() {
            process.stdout.capture(pipe, interrupt)?;
        }
        if let Some(pipe) = process.child.stderr().take() {
            process.stderr.capture(pipe, interrupt)?;
        }
        Ok(process)
    }

    /// Wait until the process has ended and no descendant holds its output.
    fn wait(&mut self, deadline: Option<Instant>) -> io::Result<End> {
        // The output closes just before the exit, which nothing announces.
        let mut pause = Duration::from_micros(200);
        let signal = &self.interrupt.0;
        let mut triggered = signal.triggered.lock().unwrap();
        let end = loop {
            if *triggered {
                break End::Interrupted;
            }
            let closed = self.stdout.end.get().is_some() && self.stderr.end.get().is_some();
            if closed {
                self.status = self.child.try_wait()?;
                if self.status.is_some() {
                    break End::Exited;
                }
            }
            let mut limit = deadline.map(|end| end.saturating_duration_since(Instant::now()));
            if limit == Some(Duration::ZERO) {
                break End::TimedOut;
            }
            if closed {
                limit = Some(limit.map_or(pause, |limit| limit.min(pause)));
                pause = (pause * 2).min(Duration::from_millis(50));
            }
            triggered = match limit {
                Some(limit) => signal.changed.wait_timeout(triggered, limit).unwrap().0,
                None => signal.changed.wait(triggered).unwrap(),
            };
        };
        drop(triggered);
        if end == End::Exited {
            for stream in [&self.stdout, &self.stderr] {
                if let Some(Err(error)) = stream.end.get() {
                    return Err(io::Error::new(error.kind(), error.to_string()));
                }
            }
        } else {
            self.stop()?;
        }
        Ok(end)
    }

    fn stop(&mut self) -> io::Result<()> {
        let killed = self.child.start_kill();
        #[cfg(unix)]
        end_session(self.child.id())?;
        match killed {
            // macOS refuses when only the unreaped leader of the group is left.
            Err(error) if error.kind() == io::ErrorKind::PermissionDenied => {
                self.status = self.child.try_wait()?;
                if self.status.is_none() {
                    return Err(error);
                }
            }
            killed => {
                killed?;
                self.status = Some(self.child.wait()?);
            }
        }
        Ok(())
    }
}

/// Kill the members of a session that are not in the group of its leader, such
/// as the jobs of a shell. The leader must not be reaped yet, because it keeps
/// the number of the session from being used again.
#[cfg(unix)]
fn end_session(leader: u32) -> io::Result<()> {
    use std::collections::HashSet;
    use sysinfo::{Pid, ProcessRefreshKind, ProcessesToUpdate, System};

    let leader = Pid::from_u32(leader);
    let mut system = System::new().map_err(io::Error::other)?;
    let mut killed = HashSet::from([leader]);
    loop {
        let only_numbers = ProcessRefreshKind::nothing().without_tasks();
        system.refresh_processes_specifics(ProcessesToUpdate::All, true, only_numbers);
        let known = killed.len();
        for (pid, process) in system.processes() {
            if process.session_id() == Some(leader) && killed.insert(*pid) {
                process.kill();
            }
        }
        // One of them may have started another process before it was killed.
        if killed.len() == known {
            return Ok(());
        }
    }
}

impl Drop for Process<'_> {
    fn drop(&mut self) {
        if self.status.is_none() {
            // Only after another error, which is the one to report.
            let _ = self.stop();
        }
    }
}

/// One captured output stream, filled by its own thread.
#[derive(Default)]
struct Stream {
    bytes: Mutex<Vec<u8>>,
    end: OnceLock<io::Result<()>>,
}

impl Stream {
    fn capture(
        self: &Arc<Self>,
        mut pipe: impl Read + Send + 'static,
        interrupt: &Interrupt,
    ) -> io::Result<()> {
        let stream = Arc::downgrade(self);
        let interrupt = interrupt.clone();
        thread::Builder::new().spawn(move || {
            let end = Self::read(&stream, &mut pipe);
            if let Some(stream) = stream.upgrade() {
                // Under the lock, or the waiting thread could miss the change.
                let _state = interrupt.0.triggered.lock().unwrap();
                let _ = stream.end.set(end);
            }
            interrupt.0.changed.notify_all();
        })?;
        Ok(())
    }

    /// Read to the end, or until nobody waits for the output any more. A
    /// detached descendant can hold the pipe open long after a timeout.
    fn read(stream: &Weak<Self>, pipe: &mut impl Read) -> io::Result<()> {
        let mut chunk = vec![0; 1 << 16];
        loop {
            match pipe.read(&mut chunk) {
                Ok(0) => return Ok(()),
                Ok(read) => match stream.upgrade() {
                    Some(stream) => stream
                        .bytes
                        .lock()
                        .unwrap()
                        .extend_from_slice(&chunk[..read]),
                    None => return Ok(()),
                },
                Err(error) if error.kind() == io::ErrorKind::Interrupted => {}
                Err(error) => return Err(error),
            }
        }
    }

    fn text(&self) -> String {
        String::from_utf8_lossy(&self.bytes.lock().unwrap()).into_owned()
    }
}
