//! Reading the voltage labels that Xyce gives to its columns.

use std::collections::HashMap;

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

/// Why labels or node names cannot be read without guessing.
#[derive(Debug, PartialEq, Error)]
pub enum LabelError {
    #[error("The node name {0:?} repeats another one, apart from case")]
    RepeatedNode(String),
    #[error("Multiple voltage columns describe node {0:?}")]
    RepeatedVoltage(String),
    /// Two different labels that the new node names make equal.
    #[error("Ambiguous translated waveform label '{0}'; use the original waveforms columns")]
    Ambiguous(String),
}

/// The place of each node in a list, by its name as Xyce compares it: without
/// the case of ASCII letters. Other letters keep their case.
struct Nodes(HashMap<String, usize>);

impl Nodes {
    fn new<'a>(names: impl IntoIterator<Item = &'a str>) -> Result<Self, LabelError> {
        let mut nodes = HashMap::new();
        for (index, name) in names.into_iter().enumerate() {
            if nodes.insert(name.to_ascii_uppercase(), index).is_some() {
                return Err(LabelError::RepeatedNode(name.into()));
            }
        }
        Ok(Self(nodes))
    }

    fn get(&self, name: &str) -> Option<usize> {
        self.0.get(&name.to_ascii_uppercase()).copied()
    }
}

/// Refuse names of which Xyce takes two for one node.
pub fn check_node_names<'a>(names: impl IntoIterator<Item = &'a str>) -> Result<(), LabelError> {
    Nodes::new(names).map(drop)
}

/// Replace the node names in the voltage labels of a table. `names` pairs the
/// name of a node in Xyce with its new name. Other labels come back unchanged.
pub fn translate_labels<'a>(
    labels: impl IntoIterator<Item = &'a str>,
    names: &[(&str, &str)],
) -> Result<Vec<String>, LabelError> {
    let nodes = Nodes::new(names.iter().map(|(node, _)| *node))?;
    let name = |node: &str| nodes.get(node).map(|index| names[index].1);
    let mut originals = HashMap::new();
    labels
        .into_iter()
        .map(|label| {
            let translated = translate(label, name);
            match *originals.entry(translated.clone()).or_insert(label) == label {
                true => Ok(translated),
                false => Err(LabelError::Ambiguous(translated)),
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

/// For each of `nodes`, the columns of `labels` that hold its voltage.
///
/// A node has `None` when no column holds its voltage, or only one part of it.
pub fn node_voltages<'a>(
    labels: impl IntoIterator<Item = &'a str>,
    nodes: &[&str],
) -> Result<Vec<Option<NodeVoltage>>, LabelError> {
    #[derive(Clone, Default)]
    struct Columns {
        whole: Option<usize>,
        real: Option<usize>,
        imaginary: Option<usize>,
    }

    let mut found = vec![Columns::default(); nodes.len()];
    let nodes = Nodes::new(nodes.iter().copied())?;
    for (column, label) in labels.into_iter().enumerate() {
        let Some(voltage) = Voltage::parse(label) else {
            continue;
        };
        let (Some(part), None) = (voltage.part(), voltage.reference) else {
            continue;
        };
        let Some(node) = nodes.get(voltage.node) else {
            continue;
        };
        let slot = match part {
            None => &mut found[node].whole,
            Some(Part::Real) => &mut found[node].real,
            Some(Part::Imaginary) => &mut found[node].imaginary,
        };
        if slot.replace(column).is_some() {
            return Err(LabelError::RepeatedVoltage(voltage.node.into()));
        }
    }
    Ok(found
        .into_iter()
        .map(|columns| match (columns.real, columns.imaginary) {
            (Some(real), Some(imaginary)) => Some(NodeVoltage::Complex { real, imaginary }),
            _ => columns.whole.map(NodeVoltage::Real),
        })
        .collect())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_known_nodes_in_voltage_labels_are_renamed() {
        let name = |node: &str| match node.to_ascii_uppercase().as_str() {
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
        let names = [("N_1", "out"), ("N_2", "out")];
        let translate = |labels: [&'static str; 2]| translate_labels(labels, &names);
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

    #[test]
    fn only_ascii_letters_are_compared_without_case() {
        let labels = ["V(ß)", "V(SS)", "V(ä)", "V(Ä)"];
        let nodes = ["ß", "ss", "Ä", "ä"];
        assert_eq!(
            node_voltages(labels, &nodes).unwrap(),
            [0, 1, 3, 2].map(|column| Some(NodeVoltage::Real(column)))
        );
        check_node_names(nodes).unwrap();
        let repeated = Err(LabelError::RepeatedNode("A".into()));
        assert_eq!(check_node_names(["a", "b", "A"]), repeated);
    }
}
