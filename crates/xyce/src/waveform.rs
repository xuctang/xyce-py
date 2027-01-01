use std::{
    fs::File,
    io::{self, BufRead, BufReader, Read, Seek, SeekFrom},
    path::Path,
};

use crate::error::{Malformed, OutputError};

const BUFFER: usize = 1 << 18;

/// A table of waveforms with Xyce's own column labels, repeated ones included.
#[derive(Debug, Clone, PartialEq)]
pub struct Waveforms {
    names: Vec<String>,
    rows: usize,
    /// Column after column.
    values: Vec<f64>,
}

impl Waveforms {
    /// Read a CSV file of Xyce. Every row must be complete, up to its line end.
    pub fn read(path: impl AsRef<Path>) -> Result<Self, OutputError> {
        let path = path.as_ref();
        File::open(path)
            .map_err(ReadError::Io)
            .and_then(parse)
            .map_err(|error| match error {
                ReadError::Io(source) => OutputError::Io {
                    path: path.into(),
                    source,
                },
                ReadError::Malformed(source) => OutputError::Malformed {
                    path: path.into(),
                    source,
                },
            })
    }

    pub fn names(&self) -> &[String] {
        &self.names
    }

    pub fn row_count(&self) -> usize {
        self.rows
    }

    pub fn column(&self, index: usize) -> &[f64] {
        &self.values[index * self.rows..][..self.rows]
    }

    /// The first column with this label, in Xyce's spelling.
    pub fn named(&self, name: &str) -> Option<&[f64]> {
        let index = self.names.iter().position(|label| label == name)?;
        Some(self.column(index))
    }

    pub fn row(&self, index: usize) -> impl ExactSizeIterator<Item = f64> + '_ {
        assert!(index < self.rows, "row {index} of {}", self.rows);
        (0..self.names.len()).map(move |column| self.values[column * self.rows + index])
    }

    pub fn rows(&self) -> impl ExactSizeIterator<Item = impl ExactSizeIterator<Item = f64> + '_> {
        (0..self.rows).map(|index| self.row(index))
    }

    /// The labels and the values, column after column.
    pub fn into_parts(self) -> (Vec<String>, Vec<f64>) {
        (self.names, self.values)
    }
}

enum ReadError {
    Io(io::Error),
    Malformed(Malformed),
}

impl From<io::Error> for ReadError {
    fn from(error: io::Error) -> Self {
        Self::Io(error)
    }
}

fn malformed(line: usize, reason: impl Into<String>) -> ReadError {
    ReadError::Malformed(Malformed {
        line,
        reason: reason.into(),
    })
}

/// Count the lines first, so that the table is allocated once at its size.
fn parse(mut file: File) -> Result<Waveforms, ReadError> {
    let (lines, size) = count_lines(&mut file)?;
    file.seek(SeekFrom::Start(0))?;
    // A file that still grows is read as far as it was counted.
    let mut file = BufReader::with_capacity(BUFFER, file.take(size));
    let mut line = Vec::new();
    file.read_until(b'\n', &mut line)?;
    let names = header(&line).map_err(|reason| malformed(1, reason))?;
    let rows = lines.saturating_sub(1);
    if rows == 0 {
        return Err(malformed(1, "no waveform data follows the header"));
    }
    let mut values = vec![0.0; rows * names.len()];
    for row in 0..rows {
        line.clear();
        file.read_until(b'\n', &mut line)?;
        let text = line
            .strip_suffix(b"\n")
            // Xyce ends every complete row with a line end.
            .ok_or_else(|| malformed(row + 2, "the row is cut off"))?;
        let text = str::from_utf8(text.strip_suffix(b"\r").unwrap_or(text))
            .map_err(|_| malformed(row + 2, "invalid UTF-8"))?;
        let mut width = 0;
        for field in text.split(',') {
            let Some(name) = names.get(width) else {
                return Err(wrong_width(row, text, &names));
            };
            values[width * rows + row] = number(field).ok_or_else(|| {
                malformed(
                    row + 2,
                    format!("{field:?} in column {name:?} is not a number"),
                )
            })?;
            width += 1;
        }
        if width != names.len() {
            return Err(wrong_width(row, text, &names));
        }
    }
    Ok(Waveforms {
        names,
        rows,
        values,
    })
}

fn wrong_width(row: usize, text: &str, names: &[String]) -> ReadError {
    let (found, expected) = (text.split(',').count(), names.len());
    malformed(
        row + 2,
        format!("the row has {found} fields, the header {expected}"),
    )
}

/// Lines and bytes. A last line without a line end counts as a line.
fn count_lines(file: &mut File) -> io::Result<(usize, u64)> {
    let mut buffer = vec![0; BUFFER];
    let (mut lines, mut size, mut last) = (0, 0, b'\n');
    loop {
        let read = match file.read(&mut buffer) {
            Ok(0) => break,
            Ok(read) => read,
            Err(error) if error.kind() == io::ErrorKind::Interrupted => continue,
            Err(error) => return Err(error),
        };
        lines += memchr::memchr_iter(b'\n', &buffer[..read]).count();
        size += read as u64;
        last = buffer[read - 1];
    }
    Ok((lines + usize::from(last != b'\n'), size))
}

/// Xyce leaves commas bare inside expressions such as `Re(V(A,B))`.
fn header(line: &[u8]) -> Result<Vec<String>, &'static str> {
    let line = line.strip_prefix(b"\xef\xbb\xbf").unwrap_or(line);
    let line = str::from_utf8(line).map_err(|_| "invalid UTF-8")?;
    if line.contains('\0') {
        return Err("NUL in the header");
    }
    let mut names = Vec::new();
    let (mut depth, mut start, mut quote) = (0_usize, 0, None);
    for (index, character) in line.char_indices() {
        match (quote, character) {
            (Some(open), _) => {
                if character == open {
                    quote = None;
                }
            }
            (None, '"' | '\'') => quote = Some(character),
            (None, '(') => depth += 1,
            (None, ')') => depth = depth.checked_sub(1).ok_or("unbalanced header")?,
            (None, ',') if depth == 0 => {
                names.push(label(&line[start..index])?);
                start = index + 1;
            }
            _ => {}
        }
    }
    if depth != 0 || quote.is_some() {
        return Err("incomplete header");
    }
    names.push(label(&line[start..])?);
    Ok(names)
}

fn label(field: &str) -> Result<String, &'static str> {
    let field = field.trim();
    let name = match field.strip_prefix('"') {
        None => field.to_owned(),
        Some(quoted) => {
            let text = quoted
                .strip_suffix('"')
                .ok_or("text after a quoted label")?;
            let name = text.replace("\"\"", "\"");
            if text.matches('"').count() != 2 * name.matches('"').count() {
                return Err("text after a quoted label");
            }
            name
        }
    };
    if name.trim().is_empty() {
        return Err("empty label in the header");
    }
    Ok(name)
}

/// A decimal number, padded or quoted, or one of C's markers as printed.
pub(crate) fn number(field: &str) -> Option<f64> {
    let field = match field.strip_prefix('"') {
        Some(quoted) => quoted.strip_suffix('"')?,
        None => field,
    };
    let text = field.trim_matches([' ', '\t', '\x0b', '\x0c']);
    let value: f64 = text.parse().ok()?;
    if value.is_finite() || text.contains(|c: char| c.is_ascii_digit()) {
        return Some(value);
    }
    let marker = text.strip_prefix(['+', '-']).unwrap_or(text);
    let printed = value.is_infinite() || matches!(marker, "nan" | "NaN" | "NAN");
    let value = if value.is_nan() { f64::NAN } else { value };
    (printed && text.len() == field.len()).then_some(value)
}

#[cfg(test)]
mod tests {
    use std::fs;

    use super::*;

    fn read(content: impl AsRef<[u8]>) -> Result<Waveforms, OutputError> {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("wave.csv");
        fs::write(&path, content).unwrap();
        Waveforms::read(path)
    }

    #[test]
    fn labels_keep_expressions_quotes_and_repetitions() {
        let table = read(
            "\u{feff}TIME, Re(V(A,B)) ,\"V(X,Y)\",\"a\"\"b\",{IF(V(A)>0,'x,(',2)},V(A),V(A)\r\n\
             0,1,2,3,4,5,6\r\n7,8,9,10,11,12,13\r\n",
        )
        .unwrap();
        assert_eq!(
            table.names(),
            [
                "TIME",
                "Re(V(A,B))",
                "V(X,Y)",
                "a\"b",
                "{IF(V(A)>0,'x,(',2)}",
                "V(A)",
                "V(A)"
            ]
        );
        assert_eq!(table.column(6), [6.0, 13.0]);
        assert_eq!(table.named("V(A)"), Some([5.0, 12.0].as_slice()));
        assert!(table.row(1).eq((7..14).map(f64::from)));
        assert_eq!(table.rows().len(), 2);
    }

    #[test]
    fn numbers_are_rounded_exactly_and_markers_keep_their_meaning() {
        let fields = [
            ("1.2000000476837158", 1.2000000476837158),
            ("-0", -0.0),
            ("+.5", 0.5),
            ("1.E-3", 1e-3),
            (" 2\t", 2.0),
            ("\" 3\"", 3.0),
            ("4.9e-324", f64::from_bits(1)),
            ("-1e999", f64::NEG_INFINITY),
            ("inf", f64::INFINITY),
            ("-Infinity", f64::NEG_INFINITY),
            ("-nan", f64::NAN),
            ("\"NaN\"", f64::NAN),
        ];
        for (text, expected) in fields {
            let table = read(format!("A,B\n{text},1\n")).unwrap();
            assert_eq!(table.column(0)[0].to_bits(), expected.to_bits(), "{text}");
        }
    }

    #[test]
    fn anything_but_a_number_is_refused_with_its_line() {
        for text in [
            "", " ", "NA", "True", "1k", "1.0e-", "1_0", "0x10", "1 2", "nAn", " nan", "inf ",
            "3\"", "\"3", "\"3\" ", " \"3\"", "\"1,2\"", "1\0", "\u{a0}1", "1,2", "1\r2",
        ] {
            let error = read(format!("A,B\n0,0\n1,{text}\n")).unwrap_err();
            let OutputError::Malformed { source, .. } = error else {
                panic!("{error}")
            };
            assert_eq!(source.line, 3, "{text:?}");
        }
    }

    #[test]
    fn incomplete_files_are_refused() {
        for content in [
            "",
            "\n",
            "A,B",
            "A,B\n",
            "A,B\n\n",
            "A,B\n1\n",
            "A,B\n1,2\n\n",
            "A,,B\n1,2,3\n",
            "V(a,b\n1\n",
            "V(a))\n1\n",
            "'a\n1\n",
            "A,\"\"\n1,2\n",
            "\"a\"x\n1\n",
            "A\0\n1\n",
        ] {
            assert!(read(content).is_err(), "{content:?}");
        }
        assert!(read(b"A\xff\n1\n").is_err());
        assert!(read(b"A\n\xff\n").is_err());
    }

    #[test]
    fn a_row_without_its_line_end_is_cut_off() {
        let error = read("A,B\n1,2\n3,4.5").unwrap_err().to_string();
        assert!(error.ends_with("line 3: the row is cut off"), "{error}");
        assert_eq!(read("A,B\n1,2\n3,4.5\n").unwrap().column(1), [2.0, 4.5]);
    }
}
