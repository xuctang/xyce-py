//! Read the waveforms, measurements and voltage labels that Xyce writes.

#![forbid(unsafe_code)]

mod error;
mod label;
mod measurement;
mod waveform;

pub use error::{Malformed, OutputError};
pub use label::{NodeVoltage, RepeatedVoltage, node_voltages, translate_label};
pub use measurement::{Measurement, parse_measurements};
pub use waveform::Waveforms;
