//! Runs against a stand-in solver that follows the `*!` lines of its deck.

use std::{
    env, fs,
    io::{Read, Write},
    net::{TcpListener, TcpStream},
    num::NonZeroUsize,
    path::Path,
    process::{Command, ExitCode, exit},
    sync::mpsc,
    thread,
    time::Duration,
};

use libtest_mimic::{Arguments, Trial};
use xyce::{
    Failure, FailureCause, Output, OutputError, OutputKind, OutputSpec, Parameters, Project,
    RunError, Solver, Sweep,
};

const STAND_IN: &str = "XYCE_TEST_STAND_IN";
/// Longer than any test waits. A process that is not stopped fails its test.
const LONG: Duration = Duration::from_secs(60);

fn main() -> ExitCode {
    if env::var_os(STAND_IN).is_some() {
        stand_in();
        return ExitCode::SUCCESS;
    }
    // SAFETY: no other thread runs yet.
    unsafe { env::set_var(STAND_IN, "1") };
    let tests: [(&str, fn()); _] = [
        ("any_exit_is_a_result", any_exit_is_a_result),
        ("full_streams_do_not_block", full_streams_do_not_block),
        ("a_timeout_stops_the_tree", a_timeout_stops_the_tree),
        (
            "a_timeout_stops_what_an_exited_launcher_left",
            a_timeout_stops_what_an_exited_launcher_left,
        ),
        ("an_interrupt_stops_the_tree", an_interrupt_stops_the_tree),
        #[cfg(unix)]
        (
            "a_timeout_stops_every_group_of_the_session",
            a_timeout_stops_every_group_of_the_session,
        ),
        #[cfg(unix)]
        (
            "a_detached_process_outlives_the_timeout_without_delaying_it",
            a_detached_process_outlives_the_timeout_without_delaying_it,
        ),
        (
            "nothing_starts_after_an_interrupt",
            nothing_starts_after_an_interrupt,
        ),
        (
            "an_interrupted_sweep_takes_no_more_points",
            an_interrupted_sweep_takes_no_more_points,
        ),
        (
            "a_sweep_takes_its_directory_when_it_is_made",
            a_sweep_takes_its_directory_when_it_is_made,
        ),
        (
            "a_missing_directory_is_reported",
            a_missing_directory_is_reported,
        ),
        (
            "outputs_are_loaded_from_a_temporary_run",
            outputs_are_loaded_from_a_temporary_run,
        ),
        ("a_failed_run_keeps_its_files", a_failed_run_keeps_its_files),
        (
            "a_given_directory_must_be_empty_and_is_kept",
            a_given_directory_must_be_empty_and_is_kept,
        ),
        (
            "a_sweep_returns_points_in_order",
            a_sweep_returns_points_in_order,
        ),
        (
            "a_sweep_takes_points_as_workers_get_free",
            a_sweep_takes_points_as_workers_get_free,
        ),
        (
            "an_interrupted_sweep_stops_every_tree",
            an_interrupted_sweep_stops_every_tree,
        ),
    ];
    let trials = tests
        .into_iter()
        .map(|(name, test)| {
            Trial::test(name, move || {
                test();
                Ok(())
            })
        })
        .collect();
    libtest_mimic::run(&Arguments::from_args(), trials).exit_code()
}

// The solver

fn stand_in() {
    let arguments: Vec<String> = env::args().collect();
    println!("arguments {:?}", &arguments[1..]);
    let deck = fs::read_to_string(arguments.last().unwrap()).unwrap();
    for line in deck.lines().filter_map(|line| line.strip_prefix("*! ")) {
        let (action, text) = line.split_once(' ').unwrap_or((line, ""));
        match action {
            "print" => println!("{text}"),
            "warn" => eprintln!("{text}"),
            "fill" => {
                let block = vec![b'x'; text.parse().unwrap()];
                std::io::stdout().write_all(&block).unwrap();
                std::io::stderr().write_all(&block).unwrap();
            }
            "deck" => fs::copy("circuit.cir", text).map(drop).unwrap(),
            "write" => {
                let (path, content) = text.split_once(' ').unwrap();
                fs::write(path, content.replace("\\n", "\n")).unwrap();
            }
            "connect" => {
                // Ends with the test at the latest.
                let mut watch = TcpStream::connect(text).unwrap();
                watch.set_read_timeout(Some(LONG)).unwrap();
                let _ = watch.read(&mut [0]);
            }
            "child" | "group" | "detached" => {
                let script = format!("{action}.cir");
                fs::write(&script, format!("*! connect {text}\n")).unwrap();
                let mut command = Command::new(env::current_exe().unwrap());
                command.arg(script);
                #[cfg(unix)]
                if action == "group" {
                    std::os::unix::process::CommandExt::process_group(&mut command, 0);
                }
                #[cfg(unix)]
                if action == "detached" {
                    use process_wrap::std::{CommandWrap, ProcessSession};
                    CommandWrap::from(command)
                        .wrap(ProcessSession)
                        .spawn()
                        .unwrap();
                    continue;
                }
                // Left behind on purpose, as a launcher would.
                #[expect(clippy::zombie_processes)]
                command.spawn().unwrap();
            }
            "hold" => thread::sleep(LONG),
            "exit" => exit(text.parse().unwrap()),
            _ => panic!("unknown action {action}"),
        }
    }
}

fn solver() -> Solver {
    Solver::new(env::current_exe().unwrap()).unwrap()
}

/// Sees a process of the tree start and end through its connection.
struct Watch(TcpListener);

impl Watch {
    fn new() -> Self {
        Self(TcpListener::bind("127.0.0.1:0").unwrap())
    }

    fn address(&self) -> String {
        self.0.local_addr().unwrap().to_string()
    }

    fn started(&self) -> TcpStream {
        self.0.accept().unwrap().0
    }
}

fn assert_ended(mut process: TcpStream) {
    process
        .set_read_timeout(Some(Duration::from_secs(10)))
        .unwrap();
    // A killed process closes or resets its connection.
    match process.read(&mut [0]) {
        Ok(read) => assert_eq!(read, 0),
        Err(error) => assert_eq!(error.kind(), std::io::ErrorKind::ConnectionReset),
    }
}

fn script(directory: &Path, text: &str) -> [&'static str; 1] {
    fs::write(directory.join("script.cir"), text).unwrap();
    ["script.cir"]
}

fn failure<T>(result: Result<T, RunError>) -> Failure {
    match result {
        Err(RunError::Failed(failure)) => *failure,
        Err(error) => panic!("{error}"),
        Ok(_) => panic!("the run succeeded"),
    }
}

// One process

fn any_exit_is_a_result() {
    let directory = tempfile::tempdir().unwrap();
    let arguments = script(directory.path(), "*! print ü\n*! warn careful\n*! exit 7\n");
    let result = solver().execute(arguments, directory.path()).unwrap();
    assert_eq!(result.status.code(), Some(7));
    assert_eq!(result.command[1..], arguments);
    assert_eq!(result.directory, directory.path());
    assert!(result.stdout.trim_end().ends_with('ü'), "{}", result.stdout);
    assert_eq!(result.stderr.trim_end(), "careful");
    assert_eq!(fs::read_dir(directory.path()).unwrap().count(), 1);
}

fn full_streams_do_not_block() {
    let directory = tempfile::tempdir().unwrap();
    let arguments = script(directory.path(), "*! fill 3000000\n");
    let result = solver().execute(arguments, directory.path()).unwrap();
    assert_eq!(result.stderr.len(), 3_000_000);
    assert!(result.stdout.len() > 3_000_000);
}

fn a_timeout_stops_the_tree() {
    let directory = tempfile::tempdir().unwrap();
    let watch = Watch::new();
    let address = watch.address();
    let arguments = script(
        directory.path(),
        &format!("*! print begun\n*! child {address}\n*! connect {address}\n"),
    );
    let timeout = Duration::from_secs(2);
    let mut solver = solver();
    solver.timeout = Some(timeout);
    let failure = failure(solver.execute(arguments, directory.path()));
    assert!(matches!(failure.cause, FailureCause::TimedOut(limit) if limit == timeout));
    assert!(failure.execution.stdout.contains("begun"));
    assert!(failure.execution.elapsed >= timeout);
    assert_ended(watch.started());
    assert_ended(watch.started());
}

fn a_timeout_stops_what_an_exited_launcher_left() {
    let directory = tempfile::tempdir().unwrap();
    let watch = Watch::new();
    let arguments = script(directory.path(), &format!("*! child {}\n", watch.address()));
    let mut solver = solver();
    solver.timeout = Some(Duration::from_secs(2));
    let failure = failure(solver.execute(arguments, directory.path()));
    assert!(matches!(failure.cause, FailureCause::TimedOut(_)));
    assert_ended(watch.started());
}

fn an_interrupt_stops_the_tree() {
    let directory = tempfile::tempdir().unwrap();
    let watch = Watch::new();
    let address = watch.address();
    let arguments = script(
        directory.path(),
        &format!("*! child {address}\n*! connect {address}\n"),
    );
    let solver = solver();
    let processes = thread::scope(|scope| {
        let run = scope.spawn(|| solver.execute(arguments, directory.path()));
        let processes = [watch.started(), watch.started()];
        solver.interrupt.trigger();
        assert!(matches!(run.join().unwrap(), Err(RunError::Interrupted)));
        processes
    });
    processes.into_iter().for_each(assert_ended);
}

#[cfg(unix)]
fn a_timeout_stops_every_group_of_the_session() {
    for launcher in ["connect", "print"] {
        let directory = tempfile::tempdir().unwrap();
        let watch = Watch::new();
        let address = watch.address();
        let text = format!("*! group {address}\n*! {launcher} {address}\n");
        let arguments = script(directory.path(), &text);
        let mut solver = solver();
        solver.timeout = Some(Duration::from_secs(2));
        failure(solver.execute(arguments, directory.path()));
        assert_ended(watch.started());
        if launcher == "connect" {
            assert_ended(watch.started());
        }
    }
}

#[cfg(unix)]
fn a_detached_process_outlives_the_timeout_without_delaying_it() {
    let directory = tempfile::tempdir().unwrap();
    let watch = Watch::new();
    let arguments = script(
        directory.path(),
        &format!("*! detached {}\n", watch.address()),
    );
    let mut solver = solver();
    solver.timeout = Some(Duration::from_secs(1));
    let started = std::time::Instant::now();
    failure(solver.execute(arguments, directory.path()));
    assert!(started.elapsed() < Duration::from_secs(10));
    let mut detached = watch.started();
    let moment = Some(Duration::from_millis(200));
    detached.set_read_timeout(moment).unwrap();
    let alive = detached.read(&mut [0]).unwrap_err().kind();
    assert_eq!(alive, std::io::ErrorKind::WouldBlock);
}

fn nothing_starts_after_an_interrupt() {
    let root = tempfile::tempdir().unwrap();
    let solver = solver();
    solver.interrupt.trigger();
    // The program would be refused if it were launched.
    let result = solver.execute(["a"], root.path().join("missing"));
    assert!(matches!(result, Err(RunError::Interrupted)));
    let directory = root.path().join("run");
    let result = project("", vec![]).run(&solver, Some(&directory));
    assert!(matches!(result, Err(RunError::Interrupted)));
    assert!(!directory.exists());
}

fn a_missing_directory_is_reported() {
    let root = tempfile::tempdir().unwrap();
    fs::write(root.path().join("file"), "").unwrap();
    for (name, kind) in [
        ("missing", std::io::ErrorKind::NotFound),
        ("file", std::io::ErrorKind::NotADirectory),
    ] {
        let directory = root.path().join(name);
        let Err(RunError::Io { path, source }) = solver().execute(["a"], &directory) else {
            panic!("no error")
        };
        assert_eq!((path, source.kind()), (directory, kind));
    }
}

// Managed runs

fn project(deck: &str, outputs: Vec<OutputSpec>) -> Project {
    Project::new(format!("* title\n{deck}"), outputs).unwrap()
}

fn outputs_are_loaded_from_a_temporary_run() {
    let waves = OutputSpec::new("waves", "sub/a.csv", OutputKind::Waveforms).unwrap();
    let peaks = OutputSpec::new("peaks", "circuit.cir.mt", OutputKind::Measurements).unwrap();
    let notes = OutputSpec::new("notes", "notes.txt", OutputKind::Text).unwrap();
    let absent = OutputSpec::new("absent", "b.csv", OutputKind::Waveforms).unwrap();
    let root = tempfile::tempdir().unwrap();
    let mut solver = solver();
    solver.temporary = root.path().into();
    let deck = "*! write sub/a.csv A,B\\n1,2\\n\n*! write circuit.cir.mt0 M = 1\\n\n\
                *! write circuit.cir.mt1 M = 2\\n\n*! write notes.txt text\n";
    let result = project(deck, vec![notes, waves, peaks, absent.optional()])
        .run(&solver, None)
        .unwrap();
    let names: Vec<_> = result.outputs.iter().map(|(name, _)| name).collect();
    assert_eq!(names, ["notes", "waves", "peaks"]);
    let Some(Output::Waveforms(table)) = result.output("waves") else {
        panic!("no table")
    };
    assert_eq!(table.named("B"), Some([2.0].as_slice()));
    let Some(Output::Measurements(reports)) = result.output("peaks") else {
        panic!("no reports")
    };
    assert_eq!(reports[&1][0].value, Some(2.0));
    assert_eq!(result.output("notes"), Some(&Output::Text("text".into())));
    assert!(result.execution.directory.starts_with(root.path()));
    assert_eq!(fs::read_dir(root.path()).unwrap().count(), 0);
}

fn a_failed_run_keeps_its_files() {
    let missing = OutputSpec::new("waves", "a.csv", OutputKind::Waveforms).unwrap();
    for (deck, outputs) in [("*! exit 3\n", vec![]), ("*! print done\n", vec![missing])] {
        let failure = failure(project(deck, outputs).run(&solver(), None));
        match &failure.cause {
            FailureCause::Unsuccessful => {
                assert_eq!(failure.execution.status.code(), Some(3));
            }
            FailureCause::Output(OutputError::Missing { name, .. }) => {
                assert_eq!(name, "waves");
                assert!(failure.execution.stdout.contains("done"));
            }
            cause => panic!("{cause:?}"),
        }
        let directory = &failure.execution.directory;
        assert!(directory.join("circuit.cir").is_file());
        fs::remove_dir_all(directory).unwrap();
    }
}

fn a_given_directory_must_be_empty_and_is_kept() {
    let root = tempfile::tempdir().unwrap();
    let directory = root.path().join("study/a");
    let project = project("*! write out.txt 1\n", vec![]);
    project.run(&solver(), Some(&directory)).unwrap();
    assert!(directory.join("out.txt").is_file());
    let Err(RunError::Io { source, .. }) = project.run(&solver(), Some(&directory)) else {
        panic!("a used directory was accepted")
    };
    assert_eq!(source.kind(), std::io::ErrorKind::AlreadyExists);
}

// Sweeps

fn point(value: &str) -> Parameters {
    vec![("R".into(), value.into())]
}

fn a_sweep_returns_points_in_order() {
    let root = tempfile::tempdir().unwrap();
    let outputs = vec![OutputSpec::new("deck", "deck.txt", OutputKind::Text).unwrap()];
    let sweep = Sweep::new(
        project("*! deck deck.txt\n", outputs),
        solver(),
        Some(root.path()),
        NonZeroUsize::new(3).unwrap(),
    )
    .unwrap();
    let values = ["1", "2", "3", "4\n*! exit 5", "5"];
    let points: Vec<_> = sweep.points(values.map(point)).collect();
    for (index, (found, value)) in points.into_iter().zip(values).enumerate() {
        assert_eq!((found.index, found.parameters), (index, point(value)));
        assert!(root.path().join(index.to_string()).is_dir());
        if index == 3 {
            assert_eq!(failure(found.result).execution.status.code(), Some(5));
            continue;
        }
        let result = found.result.unwrap();
        let deck = format!("* title\n.PARAM R={value}\n*! deck deck.txt\n");
        assert_eq!(result.output("deck"), Some(&Output::Text(deck)));
        assert!(
            result
                .execution
                .stdout
                .contains(r#""-redefined_params", "usefirst""#)
        );
    }
}

fn a_sweep_takes_points_as_workers_get_free() {
    let root = tempfile::tempdir().unwrap();
    let (taken, seen) = mpsc::channel();
    let points = (0..).map(move |index| {
        taken.send(index).unwrap();
        point("1")
    });
    let sweep = Sweep::new(
        project("*! write done 1\n", vec![]),
        solver(),
        Some(root.path()),
        NonZeroUsize::new(2).unwrap(),
    )
    .unwrap();
    let mut results = sweep.points(points);
    assert_eq!(seen.try_iter().count(), 0);
    for _ in 0..2 {
        assert!(results.next().unwrap().result.is_ok());
    }
    assert_eq!(seen.try_iter().count(), 3);
    drop(results);
    // The point that was still running has finished its files.
    assert!(root.path().join("2/done").is_file());
}

fn an_interrupted_sweep_stops_every_tree() {
    let watch = Watch::new();
    let address = watch.address();
    let solver = solver();
    let interrupt = solver.interrupt.clone();
    let deck = format!("*! child {address}\n*! connect {address}\n");
    let workers = NonZeroUsize::new(2).unwrap();
    let mut sweep = Sweep::new(project(&deck, vec![]), solver, None, workers).unwrap();
    sweep.start(point("1"));
    sweep.start(point("2"));
    assert!(!sweep.has_room());
    let processes: Vec<_> = (0..4).map(|_| watch.started()).collect();
    interrupt.trigger();
    while let Some(point) = sweep.finish_next() {
        assert!(matches!(point.result, Err(RunError::Interrupted)));
    }
    processes.into_iter().for_each(assert_ended);
}

fn an_interrupted_sweep_takes_no_more_points() {
    for finished in [0, 1] {
        let root = tempfile::tempdir().unwrap();
        let (taken, seen) = mpsc::channel();
        let points = (0..9).map(move |index| {
            taken.send(index).unwrap();
            point("1")
        });
        let solver = solver();
        let interrupt = solver.interrupt.clone();
        let workers = NonZeroUsize::new(3).unwrap();
        let project = project("*! print done\n", vec![]);
        let sweep = Sweep::new(project, solver, Some(root.path()), workers).unwrap();
        let mut results = sweep.points(points);
        for _ in 0..finished {
            assert!(results.next().unwrap().result.is_ok());
        }
        interrupt.trigger();
        // Only the points that had been taken come back.
        assert_eq!(results.count(), 2 * finished);
        assert_eq!(seen.try_iter().count(), 3 * finished);
        assert_eq!(fs::read_dir(root.path()).unwrap().count(), 3 * finished);
    }
}

fn a_sweep_takes_its_directory_when_it_is_made() {
    let root = tempfile::tempdir().unwrap();
    let directory = root.path().join("sweep");
    let sweep = || {
        let workers = NonZeroUsize::MIN;
        Sweep::new(project("", vec![]), solver(), Some(&directory), workers)
    };
    let first = sweep().unwrap();
    assert!(sweep().is_err());
    assert!(
        project("", vec![])
            .run(&solver(), Some(&directory))
            .is_err()
    );
    assert_eq!(first.points([point("1")]).count(), 1);
    assert!(sweep().is_err());
    assert!(directory.join("0/circuit.cir").is_file());
}
