use std::{
    collections::VecDeque,
    iter,
    num::NonZeroUsize,
    panic,
    path::{Path, PathBuf},
    sync::Arc,
    thread::{self, JoinHandle},
};

use crate::{
    error::RunError,
    process::Solver,
    run::{Created, Project, RunResult, claim},
};

/// The `.PARAM` names and values of one point, written as they are.
pub type Parameters = Vec<(String, String)>;

/// The directory of the first point, with which a sweep takes its own.
const FIRST: &str = "0";

/// A finished point of a sweep.
#[derive(Debug)]
pub struct SweepPoint {
    pub index: usize,
    pub parameters: Parameters,
    pub result: Result<RunResult, RunError>,
}

/// Runs of one project that differ in parameters, several at a time.
///
/// Finished points come back in the order in which they were started. Dropping
/// the sweep waits for the points that still run, so that their files are
/// complete. To stop them instead, trigger the interrupt of the solver first.
#[derive(Debug)]
pub struct Sweep {
    work: Arc<Work>,
    workers: NonZeroUsize,
    started: usize,
    running: VecDeque<JoinHandle<SweepPoint>>,
    /// The folders of a sweep that runs no point are removed in the end.
    created: Created,
}

#[derive(Debug)]
struct Work {
    project: Project,
    solver: Solver,
    directory: Option<PathBuf>,
}

impl Sweep {
    /// Point `i` runs in `directory/i`. The directory must be new or empty.
    pub fn new(
        project: Project,
        solver: Solver,
        directory: Option<&Path>,
        workers: NonZeroUsize,
    ) -> Result<Self, RunError> {
        let directory = directory
            .map(|path| std::path::absolute(path).map_err(RunError::io(path)))
            .transpose()?;
        let created = match &directory {
            Some(directory) => claim(directory, |created| {
                created.new_folder(&directory.join(FIRST))
            })?,
            None => Created::default(),
        };
        Ok(Self {
            work: Arc::new(Work {
                project,
                solver,
                directory,
            }),
            workers,
            started: 0,
            running: VecDeque::new(),
            created,
        })
    }

    /// Run the points, taking each one only when a worker is free for it.
    ///
    /// After an interrupt no further point is taken, and only the started ones
    /// come back.
    pub fn points(
        mut self,
        points: impl IntoIterator<Item = Parameters>,
    ) -> impl Iterator<Item = SweepPoint> {
        let mut points = points.into_iter().fuse();
        iter::from_fn(move || {
            while self.has_room() {
                let Some(parameters) = points.next() else {
                    break;
                };
                self.start(parameters);
            }
            self.finish_next()
        })
    }

    /// Whether another point may start before the next one is finished. After an
    /// interrupt none may.
    pub fn has_room(&self) -> bool {
        self.running.len() < self.workers.get() && !self.work.solver.interrupt.is_triggered()
    }

    /// Start a point, or do nothing after an interrupt, which may have come while
    /// the point was made.
    pub fn start(&mut self, parameters: Parameters) {
        if self.work.solver.interrupt.is_triggered() {
            return;
        }
        let work = self.work.clone();
        let index = self.started;
        self.started += 1;
        self.running.push_back(thread::spawn(move || SweepPoint {
            index,
            result: work.run(index, &parameters),
            parameters,
        }));
    }

    /// Wait for the oldest point that has not been returned yet.
    pub fn finish_next(&mut self) -> Option<SweepPoint> {
        let point = self.running.pop_front()?.join();
        Some(point.unwrap_or_else(|panic| panic::resume_unwind(panic)))
    }
}

impl Drop for Sweep {
    fn drop(&mut self) {
        for point in self.running.drain(..) {
            let _ = point.join();
        }
        let _ = self.created.undo();
    }
}

impl Work {
    fn run(&self, index: usize, parameters: &[(String, String)]) -> Result<RunResult, RunError> {
        let directory = self
            .directory
            .as_ref()
            .map(|directory| directory.join(index.to_string()));
        self.project.run_netlist(
            &with_parameters(self.project.netlist(), parameters),
            // The point comes first and wins over the deck's own values.
            &["-redefined_params", "usefirst"],
            &self.solver,
            directory.as_deref(),
        )
    }
}

/// The netlist that a sweep runs for a point: the parameters follow the title, in
/// the line ends of the deck. Xyce takes the first definition of a parameter, which
/// the sweep also demands with `-redefined_params usefirst`.
pub fn with_parameters(netlist: &str, parameters: &[(String, String)]) -> String {
    let title = netlist.find(['\r', '\n']).unwrap_or(netlist.len());
    let (title, body) = netlist.split_at(title);
    let newline = ["\r\n", "\r", "\n"]
        .into_iter()
        .find(|newline| body.starts_with(newline))
        .unwrap_or("\n");
    let mut netlist = title.to_owned();
    for (name, value) in parameters {
        netlist.extend([newline, ".PARAM ", name, "=", value]);
    }
    netlist + body
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parameters_follow_the_title_in_the_line_ends_of_the_deck() {
        let parameters = [("R", "1k"), ("C", "{2*R}")].map(|(n, v)| (n.into(), v.into()));
        for newline in ["\n", "\r\n", "\r"] {
            let deck = ["* title", "V1 1 0 1", ".END"].join(newline);
            let expected = [
                "* title",
                ".PARAM R=1k",
                ".PARAM C={2*R}",
                "V1 1 0 1",
                ".END",
            ];
            assert_eq!(with_parameters(&deck, &parameters), expected.join(newline));
            assert_eq!(with_parameters(&deck, &[]), deck);
        }
    }
}
