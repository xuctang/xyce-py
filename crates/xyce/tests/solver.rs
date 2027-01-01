//! Runs of the real solver: `cargo test -p xyce --test solver -- --ignored`.

use std::num::NonZeroUsize;

use xyce::{
    NodeVoltage, Output, OutputKind, OutputSpec, Project, Solver, Sweep, Waveforms, node_voltages,
};

fn table(output: Option<&Output>) -> &Waveforms {
    match output {
        Some(Output::Waveforms(table)) => table,
        other => panic!("{other:?}"),
    }
}

fn divider(analysis: &str, outputs: Vec<OutputSpec>) -> Project {
    let deck = format!(
        "* divider\n.PARAM R=1k\nV1 in 0 DC 10 AC 1\nR1 in out {{R}}\nR2 out 0 1k\n{analysis}\n.END\n"
    );
    Project::new(deck, outputs).unwrap()
}

#[test]
#[ignore = "needs Xyce"]
fn a_sweep_point_wins_over_the_value_in_the_deck() {
    let waves = OutputSpec::new("op", "op.csv", OutputKind::Waveforms).unwrap();
    let project = divider(".OP\n.PRINT DC FORMAT=CSV FILE=op.csv V(out)", vec![waves]);
    let solver = Solver::find().unwrap();
    let alone = project.run(&solver, None).unwrap();
    assert!((table(alone.output("op")).column(0)[0] - 5.0).abs() < 1e-7);

    let sweep = Sweep::new(project, solver, None, NonZeroUsize::new(2).unwrap()).unwrap();
    let resistances = [1000.0, 3000.0, 4000.0];
    let points = resistances.map(|r| vec![("R".to_owned(), r.to_string())]);
    for (point, r) in sweep.points(points).zip(resistances) {
        let result = point.result.unwrap();
        let voltage = table(result.output("op")).column(0)[0];
        assert!((voltage - 10.0 * 1000.0 / (r + 1000.0)).abs() < 1e-7);
    }
}

#[test]
#[ignore = "needs Xyce"]
fn every_step_has_its_measurements() {
    let peak = OutputSpec::new("m", "circuit.cir.mt0", OutputKind::Measurements).unwrap();
    let project = divider(
        ".TRAN 1u 10u\n.STEP R 1k 3k 2k\n.MEASURE TRAN top MAX V(out)\n\
         .MEASURE TRAN never WHEN V(out)=99\n.MEASURE TRAN spectrum FOUR V(out) AT=1e6",
        vec![peak],
    );
    let result = project.run(&Solver::find().unwrap(), None).unwrap();
    let Some(Output::Measurements(reports)) = result.output("m") else {
        panic!("no reports")
    };
    for (step, expected) in [(0, 5.0), (1, 2.5)] {
        let [top, never, spectrum] = &reports[&step][..] else {
            panic!("{reports:?}")
        };
        assert_eq!((top.name.as_str(), never.text.as_str()), ("TOP", "FAILED"));
        assert!((top.value.unwrap() - expected).abs() < 1e-5);
        assert!(spectrum.text.contains("Harmonic"));
    }
}

#[test]
#[ignore = "needs Xyce"]
fn an_ac_voltage_is_a_pair_of_columns() {
    let waves = OutputSpec::new("ac", "ac.csv", OutputKind::Waveforms).unwrap();
    let project = divider(
        "C1 out 0 1n\n.AC DEC 2 1k 1Meg\n.PRINT AC FORMAT=CSV FILE=ac.csv V(out)",
        vec![waves],
    );
    let result = project.run(&Solver::find().unwrap(), None).unwrap();
    let table = table(result.output("ac"));
    let voltages = node_voltages(table.names().iter().map(String::as_str), &["out"]).unwrap();
    let Some(NodeVoltage::Complex { real, imaginary }) = voltages[0] else {
        panic!("{:?}", table.names())
    };
    for row in 0..table.row_count() {
        // 1 / (2 + j ω R C) with R = 1 kΩ and C = 1 nF.
        let x = 2.0 * std::f64::consts::PI * table.column(0)[row] * 1e-6;
        assert!((table.column(real)[row] - 2.0 / (4.0 + x * x)).abs() < 1e-7);
        assert!((table.column(imaginary)[row] + x / (4.0 + x * x)).abs() < 1e-7);
    }
}
