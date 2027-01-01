use crate::error::Malformed;

/// One entry of a measurement report.
#[derive(Debug, Clone, PartialEq)]
pub struct Measurement {
    pub name: String,
    /// The value as written. For a Fourier measurement this is its whole table.
    pub text: String,
    /// `None` for `FAILED` and for a table.
    pub value: Option<f64>,
}

/// Every entry of a report in file order, including repeated events.
pub fn parse_measurements(report: &str) -> Result<Vec<Measurement>, Malformed> {
    let mut entries: Vec<Measurement> = Vec::new();
    let mut in_table = false;
    for (index, line) in report.lines().enumerate() {
        let malformed = |reason: &str| Malformed {
            line: index + 1,
            reason: reason.into(),
        };
        let text = line.trim();
        if text.is_empty() || text.starts_with('*') {
            continue;
        }
        if in_table && line.starts_with(char::is_whitespace) {
            let table = &mut entries.last_mut().expect("a table follows its header").text;
            table.push('\n');
            table.push_str(line.trim_end());
            continue;
        }
        // `.MEASURE … FOUR` writes `NAME:  summary` and an indented table.
        let (name, value) = match text.split_once('=') {
            Some(entry) => {
                in_table = false;
                entry
            }
            None => {
                in_table = true;
                text.split_once(": ")
                    .ok_or_else(|| malformed("a measurement must contain '='"))?
            }
        };
        let (name, value) = (name.trim(), value.trim());
        if name.is_empty() || value.is_empty() {
            return Err(malformed("a measurement needs a name and a value"));
        }
        entries.push(Measurement {
            name: name.into(),
            text: value.into(),
            value: if in_table { None } else { value.parse().ok() },
        });
    }
    Ok(entries)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn entry(name: &str, text: &str, value: Option<f64>) -> Measurement {
        Measurement {
            name: name.into(),
            text: text.into(),
            value,
        }
    }

    #[test]
    fn repeated_and_failed_events_keep_their_order() {
        let report = "\n* comment\nCOUNT = 1e-6\nCOUNT = FAILED\r\n COUNT=3e-6";
        assert_eq!(
            parse_measurements(report).unwrap(),
            [
                entry("COUNT", "1e-6", Some(1e-6)),
                entry("COUNT", "FAILED", None),
                entry("COUNT", "3e-6", Some(3e-6)),
            ]
        );
    }

    #[test]
    fn a_fourier_table_is_one_entry_between_others() {
        let report = "A = 1\nFO:  No. Harmonics: 2, THD: 5.3\n  Harmonic  Frequency\n         0  0.0e+00\nB = 2\n";
        let table = "No. Harmonics: 2, THD: 5.3\n  Harmonic  Frequency\n         0  0.0e+00";
        assert_eq!(
            parse_measurements(report).unwrap(),
            [
                entry("A", "1", Some(1.0)),
                entry("FO", table, None),
                entry("B", "2", Some(2.0)),
            ]
        );
    }

    #[test]
    fn incomplete_entries_name_their_line() {
        for report in ["A = 1\nMAX 1.0\n", "A = 1\n= 1.0\n", "A = 1\nMAX = \n"] {
            assert_eq!(parse_measurements(report).unwrap_err().line, 2);
        }
    }
}
