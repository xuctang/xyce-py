//! Random points for a sweep, equal to those of Python's `random.Random`.

use std::hint::black_box;

use rand_mt::Mt;

use crate::{error::InvalidDistribution, sweep::Parameters};

/// How a parameter is distributed.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Distribution(Kind);

#[derive(Debug, Clone, Copy, PartialEq)]
enum Kind {
    Uniform { low: f64, high: f64 },
    Normal { mean: f64, stddev: f64 },
}

impl Distribution {
    pub fn uniform(low: f64, high: f64) -> Result<Self, InvalidDistribution> {
        match low < high && (high - low).is_finite() {
            true => Ok(Self(Kind::Uniform { low, high })),
            false => Err(InvalidDistribution(
                "a uniform distribution needs finite bounds, the lower one first",
            )),
        }
    }

    pub fn normal(mean: f64, stddev: f64) -> Result<Self, InvalidDistribution> {
        match mean.is_finite() && stddev.is_finite() && stddev > 0.0 {
            true => Ok(Self(Kind::Normal { mean, stddev })),
            false => Err(InvalidDistribution(
                "a normal distribution needs a finite mean and a positive deviation",
            )),
        }
    }
}

/// Independent samples of some parameters, drawn point after point and within a
/// point in the order of the parameters.
///
/// The seed is an integer of any size, given by its 32-bit words, least first.
/// `&[7]` gives the values that `uniform` and `gauss` of `random.Random(7)` give
/// in Python, with the same mathematical library.
#[derive(Debug, Clone)]
pub struct RandomPoints {
    parameters: Vec<(String, Distribution)>,
    left: usize,
    generator: Generator,
}

impl RandomPoints {
    pub fn new(parameters: Vec<(String, Distribution)>, samples: usize, seed: &[u32]) -> Self {
        Self {
            parameters,
            left: samples,
            generator: Generator {
                twister: Mt::new_with_key(seed.iter().copied()),
                second: None,
            },
        }
    }

    /// The next point as numbers, in the order of the parameters.
    pub fn next_values(&mut self) -> Option<Vec<f64>> {
        self.left = self.left.checked_sub(1)?;
        let generator = &mut self.generator;
        let values = self
            .parameters
            .iter()
            .map(|(_, distribution)| match distribution.0 {
                Kind::Uniform { low, high } => low + (high - low) * generator.unit(),
                Kind::Normal { mean, stddev } => mean + generator.normal() * stddev,
            });
        Some(values.collect())
    }
}

impl Iterator for RandomPoints {
    type Item = Parameters;

    fn next(&mut self) -> Option<Parameters> {
        let values = self.next_values()?.into_iter();
        let names = self.parameters.iter().map(|(name, _)| name.clone());
        Some(
            names
                .zip(values.map(|value| format!("{value:?}")))
                .collect(),
        )
    }
}

#[derive(Debug, Clone)]
struct Generator {
    twister: Mt,
    /// Normal values are made in pairs.
    second: Option<f64>,
}

impl Generator {
    /// 53 random bits in [0, 1).
    fn unit(&mut self) -> f64 {
        let high = f64::from(self.twister.next_u32() >> 5);
        let low = f64::from(self.twister.next_u32() >> 6);
        (high * 67_108_864.0 + low) / 9_007_199_254_740_992.0
    }

    /// The method of Box and Muller, with the operations in the order of Python.
    fn normal(&mut self) -> f64 {
        if let Some(value) = self.second.take() {
            return value;
        }
        let angle = self.unit() * std::f64::consts::TAU;
        let radius = (-2.0 * (1.0 - self.unit()).ln()).sqrt();
        // Hidden from the compiler, which would join sine and cosine into one call.
        // That of macOS rounds some values differently than the two calls of Python.
        self.second = Some(black_box(angle).sin() * radius);
        angle.cos() * radius
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn points_are_those_of_python() {
        let parameters = vec![
            (
                "R".to_owned(),
                Distribution::uniform(900.0, 1100.0).unwrap(),
            ),
            ("C".to_owned(), Distribution::normal(0.0, 1.0).unwrap()),
        ];
        let mut points = RandomPoints::new(parameters, 3, &[7]);
        // random.Random(7): uniform(900, 1100) and gauss(0, 1) by turns.
        for expected in [
            [964.7665529666325, 0.8465186258155725],
            [914.4872573335085, 1.178302784639487],
            [1007.1764008613378, -0.22972548234202542],
        ] {
            let expected = [("R", expected[0]), ("C", expected[1])];
            let point = points.next().unwrap();
            for ((name, value), (expected_name, expected)) in point.iter().zip(expected) {
                assert_eq!(name, expected_name);
                // Other platforms may round a sine or logarithm differently.
                assert!((value.parse::<f64>().unwrap() - expected).abs() < 1e-12);
            }
        }
        assert!(points.next().is_none());
    }

    #[test]
    fn distributions_need_a_finite_range() {
        for (low, high) in [
            (1.0, 1.0),
            (2.0, 1.0),
            (f64::NAN, 1.0),
            (0.0, f64::INFINITY),
        ] {
            assert!(Distribution::uniform(low, high).is_err());
        }
        for (mean, stddev) in [
            (0.0, 0.0),
            (0.0, -1.0),
            (f64::NAN, 1.0),
            (0.0, f64::INFINITY),
        ] {
            assert!(Distribution::normal(mean, stddev).is_err());
        }
    }
}
