use crate::{error::Malformed, waveform::number};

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
///
/// The value of an entry is a number, `FAILED` or a complete Fourier table.
pub fn parse_measurements(report: &str) -> Result<Vec<Measurement>, Malformed> {
    let mut lines = report
        .lines()
        .zip(1..)
        .filter(|(line, _)| !line.trim().is_empty() && !line.trim_start().starts_with('*'));
    let mut entries = Vec::new();
    while let Some((line, position)) = lines.next() {
        let malformed = |reason| Malformed {
            line: position,
            reason: String::from(reason),
        };
        let (name, text) = line
            .split_once('=')
            .or_else(|| line.split_once(':'))
            .ok_or_else(|| malformed("a measurement needs a name and a value"))?;
        let mut entry = Measurement {
            name: name.trim().into(),
            text: text.trim().into(),
            value: None,
        };
        if entry.name.is_empty() {
            return Err(malformed("a measurement needs a name"));
        }
        if let Some(harmonics) = harmonics(&entry.text) {
            let table = lines.by_ref().map(|(line, _)| line);
            add_table(&mut entry.text, harmonics, table)
                .ok_or_else(|| malformed("the Fourier table is incomplete"))?;
        } else if entry.text != "FAILED" {
            let value = number(&entry.text)
                .ok_or_else(|| malformed("the value is neither a number nor FAILED"))?;
            entry.value = Some(value);
        }
        entries.push(entry);
    }
    Ok(entries)
}

/// The number of rows that the first line of a Fourier measurement announces.
fn harmonics(summary: &str) -> Option<usize> {
    let (count, _) = summary.strip_prefix("No. Harmonics:")?.split_once(',')?;
    count.trim().parse().ok()
}

/// Add the heading and one row for each harmonic: its number and five values.
fn add_table<'a>(
    text: &mut String,
    harmonics: usize,
    mut lines: impl Iterator<Item = &'a str>,
) -> Option<()> {
    let heading = lines.next()?;
    heading
        .contains("Harmonic")
        .then(|| add_line(text, heading))?;
    for harmonic in 0..harmonics {
        let row = lines.next()?;
        let mut fields = row.split_whitespace();
        let complete = fields.next()?.parse() == Ok(harmonic)
            && fields.clone().count() == 5
            && fields.all(|field| number(field).is_some());
        complete.then(|| add_line(text, row))?;
    }
    Some(())
}

fn add_line(text: &mut String, line: &str) {
    text.push('\n');
    text.push_str(line.trim_end());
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

    const FOURIER: &str = "\
FO:  No. Harmonics: 2, THD: 5.3, Gridsize: 200, Interpolation Type: Cubic Spline
  Harmonic       Frequency       Magnitude           Phase       Norm. Mag     Norm. Phase
         0    0.000000e+00    2.264840e-09    0.000000e+00    0.000000e+00    0.000000e+00
         1    1.000000e+03    5.000000e-01    8.593508e-07             nan    0.000000e+00
";

    #[test]
    fn a_fourier_table_is_one_entry_between_others() {
        let report = format!("A = 1\n{FOURIER}LATE: FAILED\nB = 2\n");
        assert_eq!(
            parse_measurements(&report).unwrap(),
            [
                entry("A", "1", Some(1.0)),
                entry("FO", FOURIER[5..].trim_end(), None),
                entry("LATE", "FAILED", None),
                entry("B", "2", Some(2.0)),
            ]
        );
    }

    #[test]
    fn a_cut_fourier_table_is_refused_at_every_field() {
        let report = FOURIER.trim_end();
        let ends = report.match_indices(char::is_whitespace);
        for (end, _) in ends.skip_while(|(end, _)| *end < 20) {
            let cut = &report[..end];
            assert!(parse_measurements(cut).is_err(), "{cut}");
            assert!(parse_measurements(&format!("{cut}\nB = 2\n")).is_err());
        }
    }

    #[test]
    fn incomplete_entries_name_their_line() {
        for entry in [
            "MAX 1.0",
            "= 1.0",
            "MAX = ",
            "MAX = 1.0e-",
            "MAX = FAIL",
            "MAX: 2, THD",
        ] {
            let error = parse_measurements(&format!("A = 1\n{entry}\n")).unwrap_err();
            assert_eq!(error.line, 2, "{entry}");
        }
    }
}
