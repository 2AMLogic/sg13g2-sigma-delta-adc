"""PDK-free checks of the evidence used to publish and re-judge a record."""

import gzip
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from flow import run


RECORD = run.RECORDS / "20270102-160252-30fccce"


def load(name):
    return json.loads(run.read(run.report_path(RECORD, name)))


def stage(tmp, name, report, summary=None):
    """Refresh the file digest so only a content check can catch the change."""
    record = shutil.copytree(RECORD, Path(tmp) / RECORD.name)
    path = run.report_path(record, name)
    data = json.dumps(report).encode()
    path.write_bytes(gzip.compress(data) if path.suffix == ".gz" else data)
    if name != "summary":
        if summary is None:
            summary = load("summary")
        summary["files_sha256"][path.name] = run.sha256(path)
        (record / "summary.json").write_text(json.dumps(summary))
    return record


def check_with(name, report, summary=None):
    with tempfile.TemporaryDirectory() as tmp:
        return run.check(stage(tmp, name, report, summary))


class RecordTest(unittest.TestCase):
    def test_extraction_must_read_the_checked_gds(self):
        extract = load("extract")
        extract["provenance"]["input"]["content_hash"] = "sha256:" + "0" * 64
        self.assertEqual(check_with("extract", extract),
                         [f"Extraction input is not {run.TOP}.gds.gz"])

    def test_extraction_must_produce_the_lvs_netlist(self):
        extract = load("extract")
        extract["netlist_sha256"] = "0" * 64
        self.assertEqual(check_with("extract", extract),
                         [f"Extraction output is not {run.TOP}.gate.spice.gz"])

    def test_sta_requires_complete_constraints_at_every_corner(self):
        for index, corner in enumerate(run.CORNERS):
            with self.subTest(corner=corner):
                sta = load("sta")
                result = sta["corners"][index]
                self.assertEqual(result["timing_status"], "constrained")
                result["constraint_completeness"]["status"] = "incomplete"
                self.assertEqual(check_with("sta", sta), [f"STA {corner}: incomplete constraints"])

    def test_routed_cell_area_must_fit_the_core(self):
        summary = load("summary")
        del summary["routed_cell_area_um2"]
        self.assertIn("area: invalid routed cell area", check_with("summary", summary))
        too_large = summary["core_area_um2"] + 1
        for area in (None, True, "1", 0, -1, float("nan"), float("inf"), too_large):
            with self.subTest(area=area):
                summary["routed_cell_area_um2"] = area
                self.assertIn("area: invalid routed cell area", check_with("summary", summary))

    def test_pdk_with_and_without_install_metadata(self):
        self.assertEqual(run.check(RECORD), [])
        par, summary = load("par"), load("summary")
        pdk = par["provenance"]["pdk"]
        self.assertEqual(summary["pdk"]["install_sha256"], pdk["install"]["sha256"])
        summary["pdk"]["install_sha256"] = None
        pdk["install"] = None
        self.assertEqual(check_with("par", par, summary), [])
        del pdk["install"]
        self.assertEqual(check_with("par", par, summary), [])

    def test_replay_requires_its_dut(self):
        rtl = load("sim-rtl")["environment"]["sources"][-1]
        synth = load("sim-synth")["environment"]["sources"][-1]
        for name in (*run.SIMS, "activity"):
            with self.subTest(name=name):
                sim = load(f"sim-{name}")
                sim["environment"]["sources"][-1] = synth if name == "rtl" else rtl
                self.assertIn(f"{name} replay: wrong DUT source", check_with(f"sim-{name}", sim))

    def test_slow_replay_cannot_stand_in_for_fast(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = stage(tmp, "sim-routed-fast", load("sim-routed-slow"))
            destination = Path(tmp) / "records"
            self.assertIn("routed-fast replay: expected fast_1p32V_m40C SDF (min)", run.check(record))
            with self.assertRaisesRegex(SystemExit, "routed-fast replay"):
                run.publish(record, destination)
            self.assertFalse((destination / record.name).exists())

    def test_sdf_file_must_match_sta_even_with_right_selector(self):
        for name in ("routed-slow", "routed-fast", "activity"):
            with self.subTest(name=name):
                sim = load(f"sim-{name}")
                sim["environment"]["sdf"]["file"]["sha256"] = "sha256:" + "0" * 64
                problems = check_with(f"sim-{name}", sim)
                self.assertIn(f"{name} replay: expected", "\n".join(problems))

    def test_clock_port_and_period(self):
        for name in ("sta", *run.POWER_REPORTS):
            for field, value in (("port", "other"), ("period_ns", 250)):
                with self.subTest(name=name, field=field):
                    report = load(name)
                    report["clock_targets"]["clocks"][0][field] = value
                    self.assertIn(f"{name}: expected clk at 244.140625 ns", check_with(name, report))

    def test_spef_must_match_routed_artifact(self):
        for name in ("sta", *run.POWER_REPORTS):
            with self.subTest(name=name):
                report = load(name)
                report["spef_content_hash"] = "sha256:" + "0" * 64
                self.assertIn(f"{name}: wrong routed SPEF", check_with(name, report))

    def test_power_library_name_and_content(self):
        slow = load("sta")["corners"][0]["deck"]
        for field in ("name", "content_hash"):
            with self.subTest(field=field):
                power = load("power")
                power["provenance"]["deck"][field] = slow[field]
                self.assertIn("power: expected typ_1p20V_25C library", check_with("power", power))

    def test_vcd_must_match_its_stimulus_and_clock(self):
        for name in ("power", "power-idle"):
            with self.subTest(name=name):
                other = "power-idle" if name == "power" else "power"
                power = load(name)
                trace = power["power_basis"]["activity_file"]
                trace["content_hash"] = load(other)["power_basis"]["activity_file"]["content_hash"]
                self.assertIn(f"{name}: wrong VCD", check_with(name, power))
                trace["file_clock_period_ns"] = 250
                self.assertIn(f"{name}: wrong VCD clock period", check_with(name, power))

    def test_summary_cannot_change_clock_or_corner(self):
        summary = load("summary")
        summary["clock_period_ns"] = 250
        summary["power_basis"]["corner"] = "slow_1p08V_125C"
        problems = check_with("summary", summary)
        self.assertIn("summary.json: clock_period_ns disagrees with the reports", problems)
        self.assertIn("summary.json: wrong power corner", problems)

    def test_supplies_in_activity_total_never_hide_missing_signals(self):
        for supplies in (0, 2):
            with self.subTest(supplies=supplies):
                power = load("power")
                trace = power["power_basis"]["activity_file"]
                trace["design_nets_total"] += supplies
                self.assertEqual(check_with("power", power), [])
                trace["design_nets_annotated"] -= 1
                self.assertIn("power: activity does not cover every signal net",
                              check_with("power", power))
