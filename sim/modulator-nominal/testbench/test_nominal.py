"""Regression tests for the nominal evidence gates. No PDK installation required."""

import gzip
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

import analyze_benches
import analyze_settle
import analyze_sweeps
import benches
import check_prefixes
import decks
import evidence
import loaded
import make_record
import run_local
sys.path.insert(0, str(decks.ROOT/"verification"))
import replay_circuit
from run_local import sha, validate_log


class NominalEvidence(unittest.TestCase):
    def test_step_relative_error_keeps_small_steps(self):
        common = dict(case="test", phase=2, y=1, vin_sign=1, dac_reversal=True)
        rows = [dict(common, clock=24, step=.12375, error=3e-8),
                dict(common, clock=25, step=.001878, error=5.59e-8)]
        worst = analyze_settle.worst(rows, "step", "error")
        self.assertEqual((worst["clock"], worst["steps_counted"]), (25, 2))
        self.assertAlmostEqual(worst["ppm"], 29.77, places=2)

    def test_precision_check_tracks_signed_errors_and_latch_history(self):
        y = np.ones(check_prefixes.COUNT, dtype=int)
        steps = dict.fromkeys(decks.PLATES, 1.0)
        errors = {cap: np.array([8e-6, 0.0]) for cap in steps}
        coarse = (y, errors, steps)
        self.assertTrue(check_prefixes.paired_result(coarse, coarse)["passed"])
        tight = (y, dict(errors, dac2=-errors["dac2"]), steps)
        result = check_prefixes.paired_result(coarse, tight)
        self.assertFalse(result["passed"])
        self.assertEqual(result["capacitors"]["dac2"]["tight_plus_change_ppm"], 24.)
        other = y.copy()
        other[decks.FIRST - 1] = -1
        mismatch = check_prefixes.paired_result(coarse, (other, errors, steps))
        self.assertEqual(mismatch["grade"], "incomplete")
        self.assertNotIn("change_ppm", mismatch["capacitors"]["dac2"])
        # An earlier decision changes the integrator state carried into the
        # scored window, even when all of its decisions subsequently match.
        other = y.copy()
        other[decks.FIRST - 4] = -1
        self.assertEqual(check_prefixes.paired_result(coarse, (other, errors, steps))["grade"],
                         "incomplete")

    def test_partial_sweeps_require_both_replay_inputs(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            bench, sweep = root/"bench", root/"sweep"
            names = (*evidence.BENCH_DECKS, *benches.FORCED, *loaded.REQUIRED_STOPS, *loaded.RANGES)
            for name in (*names, "dc_p50", "dc_m50"):
                unit = (sweep/"out-short" if name in decks.CASES else bench)/name
                unit.mkdir(parents=True)
                shutil.copyfile(decks.NETLIST, unit/decks.NETLIST.name)
                spice = unit/f"{name}.spice"
                spice.write_text(decks.sweep_deck(name, refine_edges=True) if name == "dc_m50"
                                 else evidence.expected_deck(name))
                outputs = [*(decks.SWEEP_FILES if name in decks.CASES else [f"{name}.txt"]), "stdout.bin"]
                for filename in outputs:
                    (unit/filename).write_bytes(b"fixture")
                receipt = dict(engine_version="ngspice-47 : simulation", pdk_variant="ihp-sg13g2",
                               pdk_version=evidence.load_pins()["pdk_version"],
                               input_sha256={f: sha(unit/f) for f in (spice.name, decks.NETLIST.name)},
                               output_sha256={f: sha(unit/f) for f in outputs})
                (unit/"run.json").write_text(json.dumps(receipt))
            _, _, info = evidence.verify_runs(bench, sweep, partial_sweep=True)
            self.assertEqual(set(info["unmeasured_benches"]), set(decks.CASES) - {"dc_p50", "dc_m50"})
            self.assertEqual(info["sweep_time_grids"], {"dc_p50": "default", "dc_m50": "refined clock edges"})
            unit = sweep/"out-short/dc_m50"
            spice = unit/"dc_m50.spice"
            valid = spice.read_text()
            self.assertEqual(valid.replace(decks.edge_breakpoints(), ""), decks.sweep_deck("dc_m50"))
            spice.write_text(valid.replace("Rrp rp0 vrefp 100", "Rrp rp0 vrefp 99"))
            receipt = json.loads((unit/"run.json").read_text())
            receipt["input_sha256"][spice.name] = sha(spice)
            (unit/"run.json").write_text(json.dumps(receipt))
            with self.assertRaisesRegex(ValueError, "does not match"):
                evidence.verify_runs(bench, sweep, partial_sweep=True)
            spice.write_text(valid)
            (unit/"run.json").unlink()
            with self.assertRaises(FileNotFoundError):
                evidence.verify_runs(bench, sweep, partial_sweep=True)

    def test_finite_gain_includes_plate_charge_from_previous_state(self):
        # Constant OTA error: integrating capacitor charge error cancels,
        # but the sampling and DAC top plates move from VCM to -e.
        for stage, ratio in ((1, .25), (2, .625)):
            self.assertAlmostEqual(loaded.finite_gain(stage, 1.41e-6, 1.41e-6),
                                   -ratio*1.41e-6, places=14)
        expected = -(1 + .5/3)*.03e-6 - .625*1.44e-6
        self.assertAlmostEqual(loaded.finite_gain(2, 1.41e-6, 1.44e-6), expected, places=14)

    def test_loaded_range_stops_at_first_bad_transfer(self):
        rows = [dict(case=name, stage=1, step_v=.1, end_v=sign*x,
                     transfer_v=error, cm_v=.6)
                for name, sign in loaded.RANGES.items()
                for x, error in ((.1, 1e-6), (.2, .1), (.3, 0))]
        self.assertEqual(loaded.loaded_range(rows, 1), .1)
        rows[0]["cm_v"] = .7
        self.assertEqual(loaded.loaded_range(rows, 1), 0)

    def test_sweep_residual_fails_overload(self):
        record = next((decks.ROOT/"sim/modulator-nominal/corners").glob("20261230-222418-*"))
        data = lambda f: json.loads((record/f).read_text())
        benches = data("benches.json")
        settle = data("settle.json")["summary"]
        for row in settle.values():
            if isinstance(row, dict):
                row["case"] = "settle"
        ranges = [dict(case=name, stage=stage, step_v=.1, end_v=sign*.4,
                       transfer_v=1e-6, cm_v=.6)
                  for name, sign in loaded.RANGES.items() for stage in (1, 2)]
        sweeps = {"dc_p65": data("sweeps.json")["dc_p65"]}
        clock = dict(benches["clock"], overlap_ns=0., dac_selector_overlap_ns=0.)
        args = (data("provenance.json"), settle, clock, benches["static"],
                sweeps, data("replay.json"), ranges, [])
        _, baseline = make_record.render(*args)
        self.assertFalse(any("loaded charge transfer" in check for check in baseline))
        partial = dict(args[0], unmeasured_benches=["sin1k_65"])
        report, _ = make_record.render(partial, *args[1:])
        row = next(line for line in report.splitlines() if line.startswith("| Stage 1 loaded charge"))
        self.assertTrue(row.endswith("incomplete |"))
        sweeps["dc_p65"]["int1_resid_max_uv"] = 100_000
        report, _ = make_record.render(partial, *args[1:])
        row = next(line for line in report.splitlines() if line.startswith("| Stage 1 loaded charge"))
        self.assertTrue(row.endswith("**FAIL** |"))
        _, failed = make_record.render(*args)
        self.assertEqual(set(failed) - set(baseline),
                         {"Stage 1 loaded charge transfer and overload (including startup)"})

    def test_forced_references_branch_only_after_nominal_evaluation(self):
        seq = [(1, -1)] * benches.NRST + benches.SEQ
        for name, (k, phase) in benches.FORCED.items():
            with self.subTest(name=name):
                deck = benches.settle_deck(name)
                cards = {line.split()[0]: line for line in deck.splitlines() if line.startswith("V")}

                def pwl(source, t):
                    values = cards[source].split("pwl(")[1].removesuffix(")")
                    times, levels = np.fromstring(values, sep=" ").reshape(-1, 2).T
                    return np.interp(t, times, levels)

                pulse = cards["Vclk"].split("pulse(")[1].removesuffix(")").split()
                self.assertEqual(float(pulse[6]), decks.T)
                self.assertEqual(int(pulse[7]), k if phase == 1 else k + 1)
                source_rise = k*decks.T + decks.T0
                if phase == 1:
                    self.assertEqual(pwl("Vhold", source_rise - 1e-12), 0)
                    self.assertEqual(pwl("Vhold", source_rise + 0.21e-9), decks.VDD)
                else:
                    self.assertEqual(cards["Vhold"].split()[-1], "0")
                # A phase-two stop must still encounter any next input edge
                # scheduled inside its normal 110 ns evaluation window.
                for i in range(k+1):
                    at = i*decks.T + decks.T0 + 90e-9
                    self.assertAlmostEqual(pwl("Vip", at)-pwl("Vin", at), seq[i][0]*benches.VPK)
                    self.assertEqual(pwl("Vy", at), decks.VDD if seq[i][1] > 0 else 0)
                ref = source_rise + (phase-1)*decks.T/2 + loaded.T_REF
                stimulus = seq[min(k+phase-1, len(seq)-1)][0]*benches.VPK
                self.assertAlmostEqual(pwl("Vip", ref)-pwl("Vin", ref), stimulus)
                self.assertEqual(pwl("Vy", ref), decks.VDD if seq[k][1] > 0 else 0)

    def test_clock_recorded_for_each_verified_deck(self):
        with TemporaryDirectory() as tmp:
            for name in (*benches.FORCED, *evidence.BENCH_DECKS, *loaded.STOPS, *loaded.RANGES, *decks.CASES,
                         "stop_sin1k_65_82"):
                with self.subTest(name=name):
                    deck = Path(tmp)/f"{name}.spice"
                    deck.write_text(evidence.expected_deck(name))
                    expected = {"static": None, "static2": None}
                    self.assertEqual(evidence.clock_hz(deck), expected.get(name, decks.FCLK))

    def test_nominal_grades_exclude_the_archived_slow_clock_measurements(self):
        record = next(replay_circuit.CORNERS.glob("20261231-033912-*"))
        data = json.loads((record/"settle.json").read_text())
        forced = analyze_settle.summary(data["phases"])
        self.assertEqual(forced, data["summary"])
        self.assertAlmostEqual(forced["finite_gain_int1"]["ppm"], 24.59, places=2)
        clocks = {"settle": evidence.clock_hz(record/"settle.spice")}
        rows = make_record.settling_bounds(forced, {}, [], clocks)
        for name, bound, measured, grade in rows:
            with self.subTest(name=name):
                self.assertEqual((measured, grade), ("unmeasured", "incomplete"))

        # Only the nominal stage-two stop contributes to its OTA rows. A known
        # violation fails even when the other required measurements are missing.
        stop = dict(case="stop_p25", stage=2, clock=25, phase=2, previous_y=1, y=1,
                    dac_reversal=False, vin_sign=1, step_v=-.001, res_v=4e-9, gainerr_v=60e-9)
        clocks[stop["case"]] = decks.FCLK
        rows = {n: (m, g) for n, _, m, g in make_record.settling_bounds(forced, {}, [stop], clocks)}
        self.assertEqual(rows["Stage 2 dynamic residual, 10 + 100 ns"],
                         ("4.00 ppm (stop_p25, clock 25)", "incomplete"))
        self.assertEqual(rows["Stage 2 finite-gain error"], ("60.00 ppm (stop_p25, clock 25)", "**FAIL**"))
        self.assertEqual(rows["Stage 1 finite-gain error"], ("unmeasured", "incomplete"))
        clocks[stop["case"]] = 1e6
        rows = make_record.settling_bounds(forced, {}, [stop], clocks)
        self.assertTrue(all(g == "incomplete" for _, _, _, g in rows))

    def test_nominal_pass_requires_the_limiting_stop_for_each_stage(self):
        full_step = dict(case="settle", clock=16, ppm=2.)
        forced = {f"{kind}_{cap}": full_step for kind in ("acquisition", "source_acquisition")
                  for cap in ("Cin", "Cdac1", "Cs2", "Cdac2")}
        forced.update({f"{metric}_int{s}": full_step for s in (1, 2) for metric in ("dynamic", "finite_gain")})
        step = dict(clock=25, step_v=.01, previous_y=-1, y=1)
        sweeps = {c: {f"int{s}_smallest_all": step for s in (1, 2)} for c in decks.CASES}
        sweeps["dc_p65"]["int1_smallest_all"] = dict(step, step_v=.001)
        limiting = dict(clock=82, step_v=-92.51e-6, previous_y=1, y=1)
        sweeps["sin1k_65"]["int2_smallest_all"] = limiting
        stops = [dict(case=case, clock=clock, stage=stage, phase=2, step_v=.001,
                      y=sign, previous_y=-sign, dac_reversal=True, vin_sign=sign,
                      res_v=3e-9, gainerr_v=2e-8)
                 for case, (sign, clock) in loaded.STOPS.items() for stage in (1, 2)]
        sine = dict(limiting, case="stop_sin1k_65_82", stage=2, phase=2, dac_reversal=False,
                    vin_sign=1, res_v=1e-10, gainerr_v=2e-9)
        stops.extend([sine, dict(sine, stage=1, step_v=-.026)])
        clocks = dict.fromkeys(["settle", *sweeps, *(r["case"] for r in stops)], decks.FCLK)

        def grades():
            return {name: grade for name, _, _, grade in make_record.settling_bounds(forced, sweeps, stops, clocks)}

        self.assertEqual(set(grades().values()), {"pass"})
        sine.update(step_v=-92e-6, previous_y=-1, dac_reversal=True)
        result = grades()
        self.assertEqual(result["Stage 1 finite-gain error"], "pass")
        self.assertEqual(result["Stage 2 dynamic residual, 10 + 100 ns"], "incomplete")
        self.assertEqual(result["Stage 2 finite-gain error"], "incomplete")

    def test_1khz_requires_a_contiguous_period_after_reset(self):
        cases = [c for c in decks.CASES.values() if c[2] == 1000]
        self.assertEqual({c[1] for c in cases}, {.25, .50, .65})
        self.assertTrue(all(c[3]-decks.FIRST == 4096 for c in cases))
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"samples.txt"
            t = (np.arange(5)+1)*decks.T
            np.savetxt(path, np.c_[t, t])
            analyze_sweeps.samples(path, ["out"], 5, decks.T)
            t[3] = t[1]
            np.savetxt(path, np.c_[t, t])
            with self.assertRaisesRegex(ValueError, "consecutive"):
                analyze_sweeps.samples(path, ["out"], 5, decks.T)

    def test_held_capacitors_drive_the_transfer_score(self):
        name = "sin8k_65"
        count = decks.CASES[name][3]
        with TemporaryDirectory() as tmp:
            unit = Path(tmp)/name
            unit.mkdir()
            k = np.arange(count)
            caps = {q: np.zeros(count) for q in decks.PLATES}
            caps["input1"][:] = .2
            caps["input2"][:] = .15
            caps["dac1"][:] = -decks.D
            caps["dac2"][:] = -decks.D
            voltages = {q: np.zeros(count) for q in analyze_sweeps.COLS}
            voltages["dout"][:] = 1.2
            voltages["vinp"][:] = .9  # input pin differs from the acquired voltage
            voltages["o1p"] = k*(.2-decks.D)/8
            # The two held DAC charges include the selected reference.
            # 0.5 * 0.15 + (-D)/8 is a zero demanded stage-two step.
            np.savetxt(unit/"samples.txt", np.column_stack([(k+1)*decks.T, *voltages.values()]))
            np.savetxt(unit/"sources.txt", np.column_stack([k*decks.T + decks.SOURCE_OFFSET,
                       np.linspace(.1, .2, count), np.full(count, decks.VDD), np.zeros(count)]))
            np.savetxt(unit/"release.txt", np.column_stack([k*decks.T + decks.APERTURE_END,
                        np.zeros(count), np.full(count, decks.VDD)]))
            for gate in decks.GATES:
                high = gate in ("p1", "p1eb", "p2eb", "p2b")
                caps[gate] = np.full(count, decks.VDD if high else 0.)
            def write_held():
                np.savetxt(unit/"held.txt", np.column_stack([k*decks.T+decks.HOLD_OFFSET, *caps.values()]))
            write_held()
            extrema = [f"{w}_{q}_{fn} = 0" for w in ("start", "run")
                       for q in [*decks.PINS, "d1", "d2"] for fn in ("min", "max")]
            (unit/"extrema.txt").write_text("\n".join(extrema))
            result, _ = analyze_sweeps.case(unit)
            for stage in (1, 2):
                self.assertLess(result[f"int{stage}_resid_max_uv"], 1e-7)
            self.assertNotIn("int2_smallest_all", result)
            caps["input2"][-1] += 2e-6
            write_held()
            result, _ = analyze_sweeps.case(unit)
            worst = result["int2_worst_transfer"]
            self.assertEqual((worst["clock"], worst["previous_y"], worst["y"]), (count - 1, 1, 1))
            self.assertAlmostEqual(worst["residual_v"], -1e-6)
            self.assertAlmostEqual(worst["measured_v"], 0)
            self.assertEqual(result["int2_smallest_all"]["clock"], count - 1)
            self.assertAlmostEqual(result["int2_smallest_all"]["step_v"], 1e-6)
            self.assertEqual(decks.dac_target(1, 1), 0.)
            self.assertEqual(decks.dac_target(2, -1), 0.)
            caps["p1eb"][-1] = .2
            write_held()
            with self.assertRaisesRegex(ValueError, "sampling aperture"):
                analyze_sweeps.case(unit)

    def test_checked_hashes_bind_bench_and_worker_to_same_netlist(self):
        with TemporaryDirectory() as tmp:
            unit = Path(tmp)/"clock"
            unit.mkdir()
            deck = unit/"clock.spice"
            deck.write_text(evidence.expected_deck("clock"))
            net = unit/decks.NETLIST.name
            net.write_text("staged schematic")
            for f in ("clock.txt", "stdout.bin"):
                (unit/f).write_text("clock evidence")
            digest = sha(net)
            receipt = dict(engine_version="ngspice-47 : Circuit level simulation program",
                           input_sha256={net.name: digest, deck.name: sha(deck)},
                           output_sha256={f: sha(unit/f) for f in ("clock.txt", "stdout.bin")})
            batch = dict(receipt, id="clock", status="pass", exit_code=0, engine_version="47",
                         deck_sha256=sha(deck), include_sha256={net.name: digest})
            for is_batch, valid, old in ((False, receipt, "ngspice-42"), (True, batch, "42")):
                evidence.verify_unit(unit, digest, valid, ngspice_min=46, batch=is_batch)
                for version in (old, "unknown", None):
                    with self.subTest(batch=is_batch, version=version):
                        with self.assertRaisesRegex(ValueError, "clock: expected ngspice >= 46"):
                            evidence.verify_unit(unit, digest, dict(valid, engine_version=version),
                                                 ngspice_min=46, batch=is_batch)
            net.write_text("changed since simulation")
            with self.assertRaisesRegex(ValueError, "run-time digest"):
                evidence.verify_unit(unit, digest, receipt, ngspice_min=46)
            with self.assertRaisesRegex(ValueError, "different simulated netlist"):
                evidence.verify_unit(unit, sha(net), batch, ngspice_min=46, batch=True)
            (unit/"clock.txt").write_text("stale output")
            with self.assertRaisesRegex(ValueError, "run-time digest"):
                evidence.verify_unit(unit, digest, batch, ngspice_min=46, batch=True)

    def test_unknown_or_old_simulator_is_refused_before_start(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for banner in ("** ngspice-42 : Circuit level simulation program\n", "unknown\n"):
                with (self.subTest(banner=banner),
                      patch.object(run_local.subprocess, "check_output", return_value=banner),
                      patch.object(run_local.subprocess, "run") as simulate):
                    with self.assertRaisesRegex(ValueError, "expected ngspice >= 46"):
                        run_local.run(root/"staged", root/"output", "clock")
                    simulate.assert_not_called()
                    self.assertFalse((root/"output").exists())

    def test_smaller_sweep_transfer_needs_its_own_stopped_measurement(self):
        row = dict(clock=82, step_v=-92.51e-6, y=1, previous_y=1)
        sweeps = {"sin1k_65": {"int2_smallest_all": row}}
        dc = dict(case="stop_p25", clock=25, stage=2, step_v=-1.85e-3, y=1, previous_y=-1)
        gap, = make_record.uncovered_transfers(sweeps, [dc])
        self.assertEqual((gap["stage"], gap["stop"]), (2, "stop_sin1k_65_82"))
        for step_v in (-92.00e-6, -92.57e-6):
            matching = dict(row, case="stop_sin1k_65_82", stage=2, step_v=step_v)
            self.assertEqual(make_record.uncovered_transfers(sweeps, [dc, matching]), [])
            for change in (dict(previous_y=-1), dict(y=-1), dict(step_v=-step_v),
                           dict(stage=1), dict(clock=81), dict(case="stop_sin8k_65_82"),
                           dict(step_v=-90e-6), dict(step_v=-95e-6)):
                with self.subTest(step_v=step_v, change=change):
                    self.assertEqual(make_record.uncovered_transfers(sweeps, [dc, dict(matching, **change)]),
                                     [gap])

    def test_tied_limiting_dc_trajectories_each_need_their_matching_stop(self):
        row = dict(clock=25, step_v=.001, y=1, previous_y=-1)
        sweeps = {"dc_p65": {"int1_smallest_all": row},
                  "dc_m65": {"int1_smallest_all": dict(row, step_v=-.001)}}
        positive = dict(row, stage=1, case="stop_p25")
        negative = dict(row, stage=1, case="stop_m25", step_v=-.001)
        gap, = make_record.uncovered_transfers(sweeps, [positive])
        self.assertEqual(gap["stop"], "stop_dc_m65_25")
        self.assertEqual(make_record.uncovered_transfers(sweeps, [positive, negative]), [])

    def test_forced_bench_keeps_the_comparator_load(self):
        self.assertIn("XCMP o2p o2n p1 ibcmp latch latchb vdd 0 comparator",
                      benches.settle_deck("settle_18_p1"))

    def test_stopped_sine_preserves_source_phase_and_clock_history(self):
        name = "stop_sin1k_65_82"
        deck = loaded.deck(name)
        p, n = decks.stimulus("sin1k_65")
        self.assertIn(f"Vip ip0 0 {p}", deck)
        self.assertIn(f"Vin in0 0 {n}", deck)
        self.assertIn("2.441406250000e-07 83)", deck)
        with self.assertRaises(ValueError):
            loaded.deck("stop_sin1k_65_15")

    def test_matched_stop_extends_only_the_final_phase_of_the_sweep(self):
        for refined in (False, True):
            with self.subTest(refined=refined):
                name = "sin8k_65"
                sweep = decks.sweep_deck(name, refine_edges=refined).split(".control\n")[0]
                stopped = loaded.sweep_stop(name, 520, refine_edges=refined)
                circuit, control = stopped.split(".control\n")
                # Every component and solver option is identical up to the final clock.
                self.assertEqual(circuit.replace(" 521)\n", ")\n"), sweep)
                self.assertIn(" 521)\n", circuit)
                self.assertIn(f"tran {decks.T/12:.12e} ", control)
                self.assertIn(" 0 4n\n", control)
                self.assertIn("v(dout)", control)
                self.assertIn("wrdata stop_sin8k_65_520.txt ", control)
        with self.assertRaises(ValueError):
            loaded.sweep_stop("sin8k_65", decks.CASES["sin8k_65"][3])

    def test_zero_rows_and_truncated_transients_cannot_get_receipts(self):
        with TemporaryDirectory() as tmp:
            log = Path(tmp)/"stdout.bin"
            log.write_bytes(b"No. of Data Rows : 0\nngspice-47 done\n")
            with self.assertRaisesRegex(ValueError, "failed solve"):
                validate_log(log)
            log.write_bytes(b"No. of Data Rows : 12\nIncomplete transient\n")
            with self.assertRaisesRegex(ValueError, "failed solve"):
                validate_log(log)
            log.write_bytes(b"No. of Data Rows : 12\nngspice-47 done\n")
            validate_log(log)

    def test_clock_gates_include_phase_one_reference_selection(self):
        old = next((decks.ROOT/"sim/modulator-nominal/corners").glob("20261230-222418-*/clock.txt.gz"))
        data = np.loadtxt(old)
        # Start with four inactive DAC gates. Assert one gate concurrently
        # with phase two, a condition the old 14-node scorer could not see.
        added = np.zeros((len(data), 4))
        added[:, 1::2] = decks.VDD
        p2 = data[:, 1 + analyze_benches.CLOCK_NODES.index("p2")]
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"clock.txt"
            np.savetxt(path, np.c_[data, added])
            self.assertEqual(analyze_benches.clock(path)["overlap_ns"], 0)
            added[p2 > .85, 0] = decks.VDD
            np.savetxt(path, np.c_[data, added])
            score = analyze_benches.clock(path)
            self.assertGreater(score["overlap_ns"], 0)

    def test_selector_overlap_between_saved_samples_is_found(self):
        names = analyze_benches.CLOCK_NODES + analyze_benches.DAC_PHASE1_GATES
        step = 250e-12
        t = decks.RST_END + np.arange(1, 9) * step
        for suffix in ("", "1"):
            v = {n: np.full(t.size, decks.VDD if n.rstrip("1").endswith("b") else 0.)
                 for n in names}
            # Complementary ramps over one interval: no sample sees both conducting.
            v[f"hi{suffix}"] = np.where(np.arange(t.size) < 4, 1.2, 0.)
            v[f"lo{suffix}"] = 1.2 - v[f"hi{suffix}"]
            for n in ("p1", "p2"):
                v[n] = np.where(np.arange(t.size) == (1 if n == "p1" else 6), 1.2, 0.)
            with self.subTest(suffix=suffix), TemporaryDirectory() as tmp:
                path = Path(tmp)/"clock.txt"
                np.savetxt(path, np.c_[t, np.column_stack([v[n] for n in names])])
                score = analyze_benches.clock(path)
                # hi stays above 0.35 V for 17/24 of the ramp and lo exceeds it after 7/24.
                self.assertAlmostEqual(score["dac_selector_overlap_ns"], 0.25*5/12, places=6)

    def test_forced_acquisition_is_scored_against_the_sources(self):
        def score(**gain):
            phase1 = []
            for sign in (1, -1):
                row = dict(phase=1, case="settle", clock=16, y=-sign, vin_sign=sign,
                           dac_reversal=True)
                for name, full in (("Cin", .39), ("Cdac1", .6), ("Cs2", .2), ("Cdac2", .6)):
                    target, got = sign*full, sign*full*gain.get(name, 1.)
                    # A settled but wrong capacitor has no tail at all.
                    row.update({f"{name}_step_v": 2*got, f"{name}_res_v": 0.,
                                f"{name}_target_v": target, f"{name}_source_res_v": got - target})
                phase1.append(row)
            transfer = dict(phase1[0], phase=2)
            for s in (1, 2):
                transfer.update({f"int{s}_{q}_v": .1 for q in ("ideal", "res", "gainerr", "end")})
            return analyze_settle.summary([*phase1, transfer])
        for name in ("Cin", "Cdac1", "Cs2", "Cdac2"):
            for gain in (0., .1):
                with self.subTest(name=name, gain=gain):
                    forced = score(**{name: gain})
                    self.assertEqual(forced[f"acquisition_{name}"]["ppm"], 0)
                    self.assertAlmostEqual(forced[f"source_acquisition_{name}"]["ppm"],
                                           (1 - gain)*5e5, places=3)
                    row = make_record.settling_bounds(forced, {}, [], {"settle": decks.FCLK})[0]
                    self.assertEqual(row[3], "**FAIL**")

    def test_sweep_acquisition_sees_missing_and_attenuated_charge(self):
        k = np.arange(decks.FIRST, 80)
        y = np.where(k % 2, 1, -1)
        x1 = .2*np.sin(np.arange(80))
        for name in ("dc_p65", "sin8k_65"):
            good = {"input1": np.zeros(80), "input2": np.zeros(80),
                    "dac1": np.zeros(80), "dac2": np.zeros(80)}
            good["input1"][k] = analyze_sweeps.source_input(name, k*decks.T + decks.SOURCE_OFFSET)
            good["input2"][k] = x1[k]
            good["dac1"][k] = good["dac2"][k] = -y*decks.D
            full_y = np.zeros(80, int)
            full_y[k] = y
            score = analyze_sweeps.acquisition(name, k, good, x1, full_y)
            end = analyze_sweeps.source_input(name, k * decks.T + decks.APERTURE_END)
            aperture_ppm = np.max(abs(good["input1"][k] - end)) * 1e6 / (2 * .65 * decks.D)
            self.assertAlmostEqual(score["acq_input1_ppm"], aperture_ppm)
            self.assertEqual(score["acq_input1_min_ppm"], 0)
            self.assertTrue(all(score[f"acq_{q}_ppm"] == 0 for q in ("dac1", "input2", "dac2")))
            for q in good:
                for gain in (0., .1):
                    with self.subTest(name=name, q=q, gain=gain):
                        score = analyze_sweeps.acquisition(name, k, dict(good, **{q: gain*good[q]}),
                                                           x1, full_y)
                        self.assertGreater(score[f"acq_{q}_ppm"], 1e5)

    def test_clock_drives_common_mode_at_the_operating_point(self):
        clock = benches.clock_deck().splitlines()
        for source, level in (("Vip ip0 0 ", 0.65), ("Vin in0 0 ", 0.55)):
            stimulus = next(line.removeprefix(source) for line in clock if line.startswith(source))
            self.assertTrue(stimulus.startswith("pwl("))
            t0, v0, start, v_start, end, v_end = map(float, stimulus[4:-1].split())
            self.assertEqual((t0, v0, v_start, v_end), (0.0, 0.6, 0.6, level))
            self.assertTrue(0 < start < end < decks.RST_END)

    def test_current_is_time_weighted_on_the_reviewed_trace(self):
        path = next((decks.ROOT/"sim/modulator-nominal/corners").glob("20261230-222418-*/clock.txt.gz"))
        self.assertAlmostEqual(analyze_benches.clock(path)["vdd_current_ma"], 1.28746, places=4)

    def test_every_corner_directory_has_readable_provenance(self):
        for record in (decks.ROOT/"sim/modulator-nominal/corners").iterdir():
            with self.subTest(record=record.name):
                prov = json.loads((record/"provenance.json").read_text())
                for key in ("netlist_sha256", "tuple"):  # older records name the rest differently
                    self.assertIn(key, prov)

    def test_replay_refuses_bits_from_another_netlist(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            netlist = root/"sd2_modulator.spice"
            netlist.write_text("new")
            corners = root/"corners"
            for name, text in (("1-current", "new"), ("2-stale", "old"), ("3-nobits", "new")):
                record = corners/name
                record.mkdir(parents=True)
                (record/netlist.name).write_text(text)
                prov = {"record": name, "netlist_sha256": sha(record/netlist.name)}
                (record/"provenance.json").write_text(json.dumps(prov))
                if name != "3-nobits":
                    for bits in replay_circuit.BITS:
                        (record/bits).write_text("1\n")
                    manifest = dict(prov, bitstream_sha256={n: sha(record/n) for n in replay_circuit.BITS})
                    (record/"bitstreams.json").write_text(json.dumps(manifest))
            self.assertEqual(replay_circuit.select(corners, netlist), (corners/"1-current", True))
            with self.assertRaisesRegex(SystemExit, "not simulated from the current"):
                replay_circuit.select(corners, netlist, record=corners/"2-stale")
            netlist.write_text("newer")
            with self.assertRaisesRegex(SystemExit, "not simulated from the current"):
                replay_circuit.select(corners, netlist)
            self.assertEqual(replay_circuit.select(corners, netlist, allow_superseded=True),
                             (corners/"2-stale", False))

    def test_replay_rejects_mixed_record_even_with_historical_opt_in(self):
        historical = next(replay_circuit.CORNERS.glob("20261230-222418-*"))
        with TemporaryDirectory() as tmp:
            record = Path(tmp)/"copy"
            record.mkdir()
            for name in (*replay_circuit.BITS, "provenance.json", "bitstreams.json"):
                shutil.copyfile(historical/name, record/name)
            shutil.copyfile(decks.NETLIST, record/decks.NETLIST.name)
            for allow in (False, True):
                with self.assertRaisesRegex(SystemExit, "archived netlist differs"):
                    replay_circuit.select(record=record, allow_superseded=allow)

            original = historical/decks.NETLIST.name
            shutil.copyfile(original, record/original.name)
            self.assertEqual(replay_circuit.select(netlist=original, record=record), (record, True))
            for bits in replay_circuit.BITS:
                with self.subTest(bits=bits):
                    (record/bits).write_text("0\n")
                    for allow in (False, True):
                        with self.assertRaisesRegex(SystemExit, f"{bits} differs"):
                            replay_circuit.select(netlist=original, record=record, allow_superseded=allow)
                    shutil.copyfile(historical/bits, record/bits)

            prov = json.loads((record/"provenance.json").read_text())
            prov["record"] = "another-run"
            (record/"provenance.json").write_text(json.dumps(prov))
            with self.assertRaisesRegex(SystemExit, "bitstream manifest differs"):
                replay_circuit.select(record=record, allow_superseded=True)
            (record/"provenance.json").write_text("{")
            with self.assertRaisesRegex(SystemExit, "no verified circuit bitstreams"):
                replay_circuit.select(Path(tmp), allow_superseded=True)

    def test_recorder_passes_verified_identity_to_strict_replay(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            netlist = out/decks.NETLIST.name
            netlist.write_text("test fixture")
            hashes = {}
            for name, bit in zip(replay_circuit.BITS, (1, 0), strict=True):
                hashes[name] = make_record.write_bitstream(out/name, [1 - bit]*9 + [bit]*3)
                self.assertEqual((out/name).read_text(), f"{bit}\n"*3)
            prov = dict(record="test", scope="full", netlist_sha256=sha(netlist))

            def check_inputs(command, *, stdout, stderr):
                self.assertEqual(command[2:], [str(out), str(out/"replay.json")])
                self.assertEqual(replay_circuit.select(netlist=netlist, record=out), (out, True))
                (out/"replay.json").write_text('{"tested": true}')
                return subprocess.CompletedProcess(command, 0)
            with patch.object(make_record.subprocess, "run", side_effect=check_inputs):
                self.assertEqual(make_record.write_provenance_and_replay(out, prov, hashes),
                                 ({"tested": True}, 0))
                (out/replay_circuit.BITS[0]).write_text("1\n")
                with self.assertRaisesRegex(SystemExit, "differs from its recorded digest"):
                    make_record.write_provenance_and_replay(out, prov, hashes)

    def test_replay_cli_rejects_a_filtered_test(self):
        command = [sys.executable, str(replay_circuit.HERE/"replay_circuit.py"), "--allow-superseded"]
        env = dict(os.environ, PYTHONOPTIMIZE="1", COCOTB_TEST_FILTER="circuit_bits_match_reference")
        with TemporaryDirectory() as tmp:
            record = next(replay_circuit.CORNERS.glob("20261230-222418-*"))
            report = Path(tmp)/"passed.json"
            result = subprocess.run([*command, str(record), str(report)], env=env, text=True,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertEqual(set(json.loads(report.read_text())), {"dc_p50", "dc_m50"})
            skipped = Path(tmp)/"skipped.json"
            result = subprocess.run([*command, str(record), str(skipped)], text=True,
                                    env=dict(env, COCOTB_TEST_FILTER="unrelated_test"),
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertIn("did not execute and pass", result.stdout)
            self.assertNotIn("1/1 replay tests passed", result.stdout)
            self.assertFalse(skipped.exists())

    def test_recorder_publishes_analog_results_when_optimized_replay_fails(self):
        # Stub the analog inputs, then publish a full record using real Icarus.
        historical = next(replay_circuit.CORNERS.glob("20261230-222418-*"))
        recorded = json.loads((historical/"benches.json").read_text())
        recorded["clock"].update(overlap_ns=0., dac_selector_overlap_ns=0.)
        sweeps = json.loads((historical/"sweeps.json").read_text())
        ranges = [dict(case=name, stage=s, step_v=0.1, end_v=sign*0.5, transfer_v=1e-6, cm_v=0.6)
                  for name, sign in loaded.RANGES.items() for s in (1, 2)]
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"corners").mkdir()
            (root/"records").mkdir()
            names = (*benches.FORCED, *evidence.BENCH_DECKS, *loaded.RANGES, "dc_p50", "dc_m50")
            units = {n: root/"input"/n for n in names}
            for name, unit in units.items():
                unit.mkdir(parents=True)
                outputs = decks.SWEEP_FILES if name in decks.CASES else [f"{name}.txt"]
                for file in (f"{name}.spice", "stdout.bin", *outputs):
                    (unit/file).write_text(f"fixture {name} {file}\n")
            run_info = dict(netlist_sha256=sha(decks.NETLIST), unmeasured_benches=[])
            with (patch.object(make_record, "EXP", root),
                  patch.object(evidence, "verify_runs", return_value=(units, decks.NETLIST, run_info)),
                  patch.object(analyze_settle, "analyze", return_value=[]),
                  patch.object(analyze_settle, "summary", return_value={}),
                  patch.object(make_record, "settling_bounds", return_value=[]),
                  patch.object(analyze_benches, "clock", return_value=recorded["clock"]),
                  patch.object(analyze_benches, "static", return_value=recorded["static"]),
                  patch.object(loaded, "trace", side_effect=lambda n, _: [r for r in ranges if r["case"] == n]),
                  patch.object(analyze_sweeps, "case", side_effect=lambda p: (sweeps[p.name], [0]*1100)),
                  patch.dict(os.environ, PYTHONOPTIMIZE="1", COCOTB_TEST_FILTER="circuit_bits_match_reference")):
                self.assertTrue(make_record.main(root/"bench", root/"sweep"))
            archive, = (root/"corners").iterdir()
            report, = (root/"records").iterdir()
            self.assertIn("| RTL replay, FIR reference, valid timing and polarity | exact match | "
                          f"exit status 1, [Icarus transcript](../corners/{archive.name}/replay.log) | **FAIL** |",
                          report.read_text())
            self.assertIn("dc_p50: wrong settled polarity", (archive/"replay.log").read_text())
            self.assertFalse((archive/"replay.json").exists())
            self.assertEqual(json.loads((archive/"benches.json").read_text())["clock"], recorded["clock"])
            self.assertEqual(gzip.decompress((archive/"clock.txt.gz").read_bytes()), b"fixture clock clock.txt\n")


if __name__ == "__main__":
    unittest.main()
