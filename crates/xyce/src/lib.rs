//! Run Xyce netlists and read their waveforms and measurements.
//!
//! ```no_run
//! use xyce::{Output, OutputKind, OutputSpec, Project, Solver};
//!
//! # fn main() -> Result<(), Box<dyn std::error::Error>> {
//! let deck = "* divider\nV1 in 0 10\nR1 in out 1k\nR2 out 0 1k\n.OP\n\
//!             .PRINT DC FORMAT=CSV FILE=op.csv V(out)\n.END\n";
//! let project = Project::new(deck, vec![OutputSpec::new("op", "op.csv", OutputKind::Waveforms)?])?;
//! let result = project.run(&Solver::find()?, None)?;
//! if let Some(Output::Waveforms(table)) = result.output("op") {
//!     for row in table.rows() {
//!         println!("{:?}", row.collect::<Vec<f64>>());
//!     }
//! }
//! # Ok(())
//! # }
//! ```

#![forbid(unsafe_code)]

mod error;
mod label;
mod locate;
mod measurement;
mod output;
mod process;
mod random;
mod run;
mod sweep;
mod waveform;

pub use error::{
    Failure, FailureCause, InvalidDistribution, InvalidOutput, Malformed, OutputError, RunError,
};
pub use label::{LabelError, NodeVoltage, check_node_names, node_voltages, translate_labels};
pub use locate::{find_program, find_xyce};
pub use measurement::{Measurement, parse_measurements};
pub use output::{Output, OutputKind, OutputSpec, check_output_path, report_path};
pub use process::{Execution, Interrupt, Solver};
pub use random::{Distribution, RandomPoints};
pub use run::{NETLIST_NAME, Project, RunResult};
pub use sweep::{Parameters, Sweep, SweepPoint, with_parameters};
pub use waveform::Waveforms;
