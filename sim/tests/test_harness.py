"""Harness tests against a fixture PDK tree and a stub ngspice.

No installed PDK or simulator is needed. Run from sim/:
    python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIM_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SIM_DIR))

import deckcheck  # noqa: E402
from harness import cli, runner  # noqa: E402
from harness.corners import Corner, build_grid, resolve_corners  # noqa: E402
from harness.pdk import find_pdk  # noqa: E402
from harness.testbench import load  # noqa: E402

MOS = ("mos_tt", "mos_ff", "mos_ss", "mos_fs", "mos_sf")
CAP = ("cap_typ", "cap_bcs", "cap_wcs")


def make_pdk(root: Path, version: str | None = "0.3.0") -> Path:
    pdk = root / "ihp-sg13g2"
    models = pdk / "libs.tech/ngspice/models"
    osdi = pdk / "libs.tech/ngspice/osdi"
    models.mkdir(parents=True)
    osdi.mkdir()
    for name, sections in (("cornerMOSlv.lib", MOS), ("cornerCAP.lib", CAP)):
        (models / name).write_text("".join(f".LIB {s}\n.ENDL {s}\n" for s in sections))
    for name in ("psp103.osdi", "psp103_nqs.osdi"):
        (osdi / name).write_bytes(b"stub")
    if version is not None:
        (pdk / ".fetched-version").write_text(version + "\n")
    return pdk


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        self.marker = self.tmp / "simulated"
        stub = bin_dir / "ngspice"
        stub.write_text(
            "#!/bin/sh\n"
            'if [ "$1" = --version ]; then echo "** ngspice-47 : stub"; exit 0; fi\n'
            f'touch "{self.marker}"\nexit 1\n'
        )
        stub.chmod(0o755)
        env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_cli(self, pdk: Path) -> tuple[int, str]:
        os.environ["SG13G2_PDK_PATH"] = str(pdk)
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            rc = cli.main(["run", str(SIM_DIR / "smoke-switch-cap"), "--no-write",
                           "--workdir", str(self.tmp / "work")])
        return rc, err.getvalue()


class Preflight(Fixture):
    def assert_refused(self, pdk: Path, rc_expected: int, text: str):
        rc, err = self.run_cli(pdk)
        self.assertEqual(rc, rc_expected, err)
        self.assertIn(text, err)
        self.assertFalse(self.marker.exists(), "a simulation was started")

    def test_good_fixture_reaches_the_simulator(self):
        self.run_cli(make_pdk(self.tmp))
        self.assertTrue(self.marker.exists())

    def test_wrong_revision(self):
        self.assert_refused(make_pdk(self.tmp, "0.2.0"), 3, "different PDK revision")

    def test_no_revision_marker(self):
        self.assert_refused(make_pdk(self.tmp, None), 3, "no version marker")

    def test_unreadable_revision_marker(self):
        pdk = make_pdk(self.tmp, None)
        (pdk / ".fetched-version").write_bytes(b"\xff\xfe\x00")
        self.assert_refused(pdk, 3, "no version marker")

    def test_missing_osdi(self):
        pdk = make_pdk(self.tmp)
        (pdk / "libs.tech/ngspice/osdi/psp103.osdi").unlink()
        self.assert_refused(pdk, 1, "required OSDI binary is missing")

    def test_missing_cap_library(self):
        pdk = make_pdk(self.tmp)
        (pdk / "libs.tech/ngspice/models/cornerCAP.lib").unlink()
        self.assert_refused(pdk, 1, "corner library cannot be read")

    def test_missing_section(self):
        pdk = make_pdk(self.tmp)
        (pdk / "libs.tech/ngspice/models/cornerCAP.lib").write_text(".LIB cap_bcs\n")
        self.assert_refused(pdk, 1, "no '.LIB cap_typ' section")


class Deck(Fixture):
    def test_osdi_loaded_before_analysis_and_both_libraries_selected(self):
        os.environ["SG13G2_PDK_PATH"] = str(make_pdk(self.tmp))
        pdk = find_pdk(SIM_DIR)
        point = build_grid(resolve_corners(["tt"]), [27.0], [1.2])[0]
        deck = runner.compose_deck(load(SIM_DIR / "smoke-switch-cap"), pdk, point)
        self.assertIn('cornerMOSlv.lib" mos_tt', deck)
        self.assertIn('cornerCAP.lib" cap_typ', deck)
        last_osdi = deck.rindex("pre_osdi ")
        self.assertIn("psp103_nqs.osdi", deck[last_osdi:])
        self.assertLess(last_osdi, deck.index("tran 10p"))

    def test_dropped_device_warning_fails_the_point(self):
        self.assertTrue(runner._IGNORED_MODEL_RE.search(
            "Warning: Unknown model type psp103va - ignored\n"))


class DeckCheck(unittest.TestCase):
    def test_45_tuples_match(self):
        self.assertEqual(deckcheck.check(), [])

    def test_forced_typical_fails(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(deckcheck.main(["--sabotage"]), 1)

    def test_wrong_cap_section_fails(self):
        corners = resolve_corners(["mos"])
        corners = [Corner("ff", ("mos_ff", "cap_wcs")) if c.name == "ff" else c
                   for c in corners]
        problems = deckcheck.check(corners)
        self.assertEqual(len(problems), 9, problems)


if __name__ == "__main__":
    unittest.main()
