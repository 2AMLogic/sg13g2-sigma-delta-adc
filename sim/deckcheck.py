"""Deck-composition selftest over the 45 mandated PVT tuples. No PDK, no ngspice.

Composes a deck for every tt/ff/ss/fs/sf x -40/27/125 C x nominal +/-10 %
point and compares the model sections, temperature and supply written into it
with the table below. The table is stated here independently of
harness/corners.py, so a wrong mapping there fails this check.

    python3 -m deckcheck              # from sim/; exit 0 when all 45 match
    python3 -m deckcheck --sabotage   # forced-typical fixture; must exit 1
"""

from __future__ import annotations

import argparse
import itertools
import re
from pathlib import Path

from harness.corners import Corner, build_grid, resolve_corners, sabotage, supply_points
from harness.pdk import Pdk
from harness.runner import compose_deck
from harness.testbench import load

SIM_DIR = Path(__file__).resolve().parent
EXPERIMENT = SIM_DIR / "smoke-switch-cap"

#: process -> (section of cornerMOSlv.lib, section of cornerCAP.lib)
EXPECTED = {
    "tt": ("mos_tt", "cap_typ"),
    "ff": ("mos_ff", "cap_bcs"),
    "ss": ("mos_ss", "cap_wcs"),
    "fs": ("mos_fs", "cap_typ"),
    "sf": ("mos_sf", "cap_typ"),
}
TEMPERATURES_C = (-40.0, 27.0, 125.0)
NOMINAL_V = 1.2
SUPPLIES_V = (1.08, 1.2, 1.32)

_LIB_RE = re.compile(r'^\.lib "([^"]+)" (\S+)$', re.MULTILINE)


def check(corners: list[Corner] | None = None) -> list[str]:
    """Problems found in the composed decks for ``corners``; empty means pass."""
    corners = resolve_corners(["mos"]) if corners is None else corners
    tb = load(EXPERIMENT)
    pdk = Pdk(
        name="sg13g2", path=Path("/nonexistent/ihp-sg13g2"), variant="ihp-sg13g2",
        source="deckcheck", model_lib_rel="cornerMOSlv.lib", cap_lib_rel="cornerCAP.lib",
    )
    points = build_grid(corners, TEMPERATURES_C, supply_points(NOMINAL_V, 0.10))
    problems: list[str] = []
    seen: set[tuple[str, float, float]] = set()
    for point in points:
        deck = compose_deck(tb, pdk, point)
        process = point.corner.name
        libs = [(Path(path).name, section) for path, section in _LIB_RE.findall(deck)]
        temps = re.findall(r"^\.temp (\S+)$", deck, re.MULTILINE)
        vdds = re.findall(r"^\.param vdd_val=(\S+)$", deck, re.MULTILINE)
        if process not in EXPECTED or len(temps) != 1 or len(vdds) != 1:
            problems.append(f"{point.corner_id}: unexpected process or PVT lines")
            continue
        mos, cap = EXPECTED[process]
        want = [("cornerMOSlv.lib", mos), ("cornerCAP.lib", cap)]
        if libs != want:
            problems.append(f"{point.corner_id}: model sections {libs}, expected {want}")
        seen.add((process, float(temps[0]), float(vdds[0])))
    wanted = set(itertools.product(EXPECTED, TEMPERATURES_C, SUPPLIES_V))
    if len(points) != 45 or seen != wanted:
        problems.append(
            f"tuple coverage: {len(points)} decks, {len(seen & wanted)}/45 expected tuples"
        )
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sabotage", action="store_true",
                        help="force every corner to typical sections (negative control)")
    args = parser.parse_args(argv)
    if args.sabotage:
        problems = check(sabotage(resolve_corners(["mos"])))
    else:
        problems = check()
    for problem in problems:
        print(f"FAIL: {problem}")
    if not problems:
        print("ok: 45/45 PVT decks select the expected MOS and capacitor sections")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
