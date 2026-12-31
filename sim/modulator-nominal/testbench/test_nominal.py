"""Regression tests for the nominal evidence gates. No PDK installation required."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

import numpy as np

import analyze_benches
import analyze_settle
import analyze_sweeps
import benches
import decks
import evidence
import loaded
import make_record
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
        stops = [dict(case="stop", stage=2, previous_y=-y, y=y, dac_reversal=True, step_v=.0018,
                      res_v=0, gainerr_v=0) for y in (-1, 1)]
        args = (data("provenance.json"), settle, benches["clock"], benches["static"],
                sweeps, data("replay.json"), ranges, stops)
        _, failed = make_record.render(*args)
        # A slow-clock acquisition result never counts as a pass.
        self.assertEqual(len(failed), 1)
        self.assertIn("Acquisition residual", failed[0])
        sweeps["dc_p65"]["int1_resid_max_uv"] = 100_000
        _, failed = make_record.render(*args)
        self.assertEqual(len(failed), 2)
        self.assertIn("Stage 1 loaded charge transfer", failed[1])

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
            self.assertEqual(result["int2_smallest_all"]["clock"], decks.FIRST)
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
            receipt = dict(input_sha256={net.name: digest, deck.name: sha(deck)},
                           output_sha256={f: sha(unit/f) for f in ("clock.txt", "stdout.bin")})
            evidence.verify_unit(unit, digest, receipt)
            net.write_text("changed since simulation")
            with self.assertRaisesRegex(ValueError, "run-time digest"):
                evidence.verify_unit(unit, digest, receipt)
            batch = dict(receipt, id="clock", status="pass", exit_code=0,
                         deck_sha256=sha(deck), include_sha256={net.name: digest})
            with self.assertRaisesRegex(ValueError, "different simulated netlist"):
                evidence.verify_unit(unit, sha(net), batch, batch=True)
            (unit/"clock.txt").write_text("stale output")
            with self.assertRaisesRegex(ValueError, "run-time digest"):
                evidence.verify_unit(unit, digest, batch, batch=True)

    def test_smaller_sweep_transfer_needs_its_own_stopped_measurement(self):
        row = dict(clock=82, step_v=-92.51e-6, y=1, previous_y=1)
        sweeps = {"sin1k_65": {"int2_smallest_all": row}}
        dc = dict(case="stop_p25", clock=25, stage=2, step_v=-1.85e-3, y=1, previous_y=-1)
        gap, = make_record.uncovered_transfers(sweeps, [dc])
        self.assertEqual((gap["stage"], gap["stop"]), (2, "stop_sin1k_65_82"))
        matching = dict(row, case="stop_sin1k_65_82", stage=2, step_v=-92.57e-6)
        self.assertEqual(make_record.uncovered_transfers(sweeps, [dc, matching]), [])
        for change in (dict(previous_y=-1), dict(step_v=-95e-6), dict(stage=1)):
            self.assertEqual(len(make_record.uncovered_transfers(
                sweeps, [dc, dict(matching, **change)])), 1, change)

    def test_forced_bench_keeps_the_comparator_load(self):
        self.assertIn("XCMP o2p o2n p1 ibcmp latch latchb vdd 0 comparator",
                      benches.settle_deck())

    def test_stopped_sine_preserves_source_phase_and_clock_history(self):
        name = "stop_sin1k_65_82"
        deck = loaded.deck(name)
        p, n = decks.stimulus("sin1k_65")
        self.assertIn(f"Vip ip0 0 {p}", deck)
        self.assertIn(f"Vin in0 0 {n}", deck)
        self.assertIn("2.441406250000e-07 83)", deck)
        with self.assertRaises(ValueError):
            loaded.deck("stop_sin1k_65_15")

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
            self.assertEqual(analyze_benches.clock(path)["overlap_samples"], 0)
            added[p2 > .85, 0] = decks.VDD
            np.savetxt(path, np.c_[data, added])
            score = analyze_benches.clock(path)
            self.assertGreater(score["overlap_samples"], 0)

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
                (corners/name).mkdir(parents=True)
                (corners/name/netlist.name).write_text(text)
                if name != "3-nobits":
                    for bits in replay_circuit.BITS:
                        (corners/name/bits).write_text("1\n")
            self.assertEqual(replay_circuit.select(corners, netlist), (corners/"1-current", True))
            with self.assertRaisesRegex(SystemExit, "not simulated from the current"):
                replay_circuit.select(corners, netlist, record=corners/"2-stale")
            netlist.write_text("newer")
            with self.assertRaisesRegex(SystemExit, "not simulated from the current"):
                replay_circuit.select(corners, netlist)
            self.assertEqual(replay_circuit.select(corners, netlist, allow_superseded=True),
                             (corners/"2-stale", False))


if __name__ == "__main__":
    unittest.main()
