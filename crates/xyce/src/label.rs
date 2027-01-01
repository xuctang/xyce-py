//! Reading the voltage labels that Xyce gives to its columns.

use std::collections::{HashMap, hash_map::Entry};

use thiserror::Error;

const QUANTITIES: [&str; 6] = ["V", "VR", "VI", "VM", "VP", "VDB"];

/// A label such as `V(N_1)`, `VM(A,B)` or `Re(V(N_1))`.
struct Voltage<'a> {
    /// `Re` or `Im` around the quantity.
    wrapper: Option<Part>,
    quantity: &'static str,
    node: &'a str,
    reference: Option<&'a str>,
}

#[derive(Debug, Clone, Copy, PartialEq)]
enum Part {
    Real,
    Imaginary,
}

/// Split `name ( inside )` into its name and the trimmed inside.
fn call(text: &str) -> Option<(&str, &str)> {
    let (name, inside) = text.trim().split_once('(')?;
    Some((name.trim_end(), inside.strip_suffix(')')?.trim()))
}

impl<'a> Voltage<'a> {
    fn parse(label: &'a str) -> Option<Self> {
        let (mut name, mut inside) = call(label)?;
        let wrapper = match name.to_ascii_uppercase().as_str() {
            "RE" => Some(Part::Real),
            "IM" => Some(Part::Imaginary),
            _ => None,
        };
        if wrapper.is_some() {
            (name, inside) = call(inside)?;
        }
        let quantity = QUANTITIES
            .into_iter()
            .find(|quantity| name.eq_ignore_ascii_case(quantity))?;
        if inside.contains(['(', ')']) {
            return None;
        }
        let (node, reference) = match inside.split_once(',') {
            Some((node, reference)) => (node.trim(), Some(reference.trim())),
            None => (inside, None),
        };
        let complete = !node.is_empty()
            && reference.is_none_or(|node| !node.is_empty() && !node.contains(','));
        complete.then_some(Self {
            wrapper,
            quantity,
            node,
            reference,
        })
    }

    /// Which part of the node's voltage this is. `Some(None)` is the voltage itself.
    fn part(&self) -> Option<Option<Part>> {
        match (self.quantity, self.wrapper) {
            ("V", part) => Some(part),
            ("VR", None) => Some(Some(Part::Real)),
            ("VI", None) => Some(Some(Part::Imaginary)),
            _ => None,
        }
    }
}

/// Two different labels that the new node names make equal.
#[derive(Debug, Error)]
#[error("Ambiguous translated waveform label '{0}'; use the original waveforms columns")]
pub struct AmbiguousLabel(pub String);

/// Replace the node names in the voltage labels of a table. `name` gives the new
/// name of a node, if it has one. Other labels come back unchanged.
pub fn translate_labels<'a, 'n>(
    labels: impl IntoIterator<Item = &'a str>,
    name: impl Fn(&str) -> Option<&'n str>,
) -> Result<Vec<String>, AmbiguousLabel> {
    let mut originals = HashMap::new();
    labels
        .into_iter()
        .map(|label| {
            let translated = translate(label, &name);
            match *originals.entry(translated.clone()).or_insert(label) == label {
                true => Ok(translated),
                false => Err(AmbiguousLabel(translated)),
            }
        })
        .collect()
}

fn translate<'n>(label: &str, name: impl Fn(&str) -> Option<&'n str>) -> String {
    let Some(voltage) = Voltage::parse(label) else {
        return label.into();
    };
    let names = (name(voltage.node), voltage.reference.and_then(&name));
    if names == (None, None) {
        return label.into();
    }
    let mut nodes = names.0.unwrap_or(voltage.node).to_owned();
    if let Some(reference) = voltage.reference {
        nodes.push(',');
        nodes.push_str(names.1.unwrap_or(reference));
    }
    match voltage.wrapper {
        Some(Part::Real) => format!("Re({}({nodes}))", voltage.quantity),
        Some(Part::Imaginary) => format!("Im({}({nodes}))", voltage.quantity),
        None => format!("{}({nodes})", voltage.quantity),
    }
}

/// The columns that hold the voltage of one node against ground.
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum NodeVoltage {
    Real(usize),
    Complex { real: usize, imaginary: usize },
}

#[derive(Debug, Error)]
#[error("Multiple voltage columns describe node {0:?}")]
pub struct RepeatedVoltage(pub String);

/// For each of `nodes`, the columns of `labels` that hold its voltage.
///
/// Node names are compared without case, as in Xyce. A node has `None` when no
/// column holds its voltage, or only one part of it.
pub fn node_voltages<'a>(
    labels: impl IntoIterator<Item = &'a str>,
    nodes: &[&str],
) -> Result<Vec<Option<NodeVoltage>>, RepeatedVoltage> {
    #[derive(Default)]
    struct Columns {
        whole: Option<usize>,
        real: Option<usize>,
        imaginary: Option<usize>,
    }

    let mut found: HashMap<String, Columns> = nodes
        .iter()
        .map(|node| (node.to_uppercase(), Columns::default()))
        .collect();
    for (column, label) in labels.into_iter().enumerate() {
        let Some(voltage) = Voltage::parse(label) else {
            continue;
        };
        let (Some(part), None) = (voltage.part(), voltage.reference) else {
            continue;
        };
        let Entry::Occupied(mut columns) = found.entry(voltage.node.to_uppercase()) else {
            continue;
        };
        let columns = columns.get_mut();
        let slot = match part {
            None => &mut columns.whole,
            Some(Part::Real) => &mut columns.real,
            Some(Part::Imaginary) => &mut columns.imaginary,
        };
        if slot.replace(column).is_some() {
            return Err(RepeatedVoltage(voltage.node.into()));
        }
    }
    Ok(nodes
        .iter()
        .map(|node| {
            let columns = &found[&node.to_uppercase()];
            match (columns.real, columns.imaginary) {
                (Some(real), Some(imaginary)) => Some(NodeVoltage::Complex { real, imaginary }),
                _ => columns.whole.map(NodeVoltage::Real),
            }
        })
        .collect())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_known_nodes_in_voltage_labels_are_renamed() {
        let name = |node: &str| match node.to_uppercase().as_str() {
            "N_1" => Some("out"),
            "N_2" => Some("a b"),
            _ => None,
        };
        for (label, expected) in [
            ("V(N_1)", "V(out)"),
            (" v ( n_1 , N_2 ) ", "V(out,a b)"),
            ("VDB(N_9,N_1)", "VDB(N_9,out)"),
            ("RE ( V(N_1) )", "Re(V(out))"),
            ("Im(VM(N_1,0))", "Im(VM(out,0))"),
            ("V(N_9)", "V(N_9)"),
            ("v( N_9 )", "v( N_9 )"),
            ("I(N_1)", "I(N_1)"),
            ("V(N_1,N_2,0)", "V(N_1,N_2,0)"),
            ("V(N_1,)", "V(N_1,)"),
            ("Re(N_1)", "Re(N_1)"),
            ("Re(V(N_1)", "Re(V(N_1)"),
            ("V(N_1))", "V(N_1))"),
            ("{V(N_1)+1}", "{V(N_1)+1}"),
            ("TIME", "TIME"),
        ] {
            assert_eq!(translate(label, name), expected, "{label}");
        }
    }

    #[test]
    fn only_different_labels_can_become_ambiguous() {
        let name = |node: &str| matches!(node, "N_1" | "N_2").then_some("out");
        let translate = |labels: [&'static str; 2]| translate_labels(labels, name);
        assert_eq!(translate(["V(N_1)"; 2]).unwrap(), ["V(out)"; 2]);
        assert!(translate(["V(N_1)", "V(N_2)"]).is_err());
        assert!(translate(["V(out)", "V(N_2)"]).is_err());
    }

    #[test]
    fn a_node_voltage_is_whole_or_a_complete_pair() {
        let labels = [
            "FREQ",
            "Re(V(a))",
            "Im(V(A))",
            "VR(B)",
            "V(C)",
            "V(C,A)",
            "VM(A)",
            "VI(B)",
            "Re(V(D))",
            "Im(VI(D))",
        ];
        assert_eq!(
            node_voltages(labels, &["A", "B", "c", "D", "E"]).unwrap(),
            [
                Some(NodeVoltage::Complex {
                    real: 1,
                    imaginary: 2
                }),
                Some(NodeVoltage::Complex {
                    real: 3,
                    imaginary: 7
                }),
                Some(NodeVoltage::Real(4)),
                None,
                None,
            ]
        );
    }

    #[test]
    fn two_columns_for_one_requested_node_are_ambiguous() {
        let labels = ["V(A)", "V(B)", "V(a)"];
        assert!(node_voltages(labels, &["A"]).is_err());
        assert_eq!(
            node_voltages(labels, &["B"]).unwrap(),
            [Some(NodeVoltage::Real(1))]
        );
    }
}
