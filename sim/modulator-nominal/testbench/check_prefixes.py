"""Stage or compare paired 48-clock acquisition prefixes on the current circuit."""

import argparse
import json
from pathlib import Path
import shutil

import numpy as np

import analyze_sweeps as a
import decks as d
import evidence
from run_local import sha

CASES = ("dc_p65", "sin8k_65")
COUNT = 48
SETTINGS = {"prefix": {}, "tight": {"tight": True, "reltol": 1e-5}}


def stage(root):
    for label, settings in SETTINGS.items():
        dest = root / label / "staged"
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(d.NETLIST, dest / d.NETLIST.name)
        for name in CASES:
            (dest / f"{name}.spice").write_text(d.sweep_deck(name, clocks=COUNT, **settings))


def paired_result(coarse, tight):
    y0, e0, f0 = coarse
    y1, e1, f1 = tight
    mismatch = np.flatnonzero(y0 != y1).tolist()
    scored_history_matches = all(k < d.FIRST - 1 for k in mismatch)
    caps = {}
    for cap in d.PLATES:
        scale = 1e6 / min(f0[cap], f1[cap])
        caps[cap] = dict(coarse_ppm=float(np.max(np.abs(e0[cap])) * scale),
                         tight_ppm=float(np.max(np.abs(e1[cap])) * scale))
        if scored_history_matches:
            shift = np.abs(e1[cap] - e0[cap]) * scale
            # Leave headroom for the observed solver movement at each instant.
            budget = np.abs(e1[cap]) * scale + shift
            caps[cap].update(change_ppm=float(np.max(shift)), tight_plus_change_ppm=float(np.max(budget)))
    if any(max(c["coarse_ppm"], c["tight_ppm"]) > 10 for c in caps.values()):
        grade = "fail"
    elif not scored_history_matches:
        grade = "incomplete"
    else:
        grade = "pass" if all(c["tight_plus_change_ppm"] <= 10 for c in caps.values()) else "fail"
    return dict(differing_latch_clocks=mismatch, capacitors=caps, grade=grade, passed=grade == "pass")


def compare(root):
    pins = evidence.load_pins()
    digest = sha(d.NETLIST)
    rows = {}
    for name in CASES:
        solves = []
        for label, settings in SETTINGS.items():
            unit = root / label / "out" / name
            receipt = json.loads((unit / "run.json").read_text())
            if (receipt["pdk_variant"], receipt["pdk_version"]) != ("ihp-sg13g2", pins["pdk_version"]):
                raise ValueError(f"{unit}: unexpected PDK")
            evidence.verify_unit(unit, digest, receipt, ngspice_min=pins["ngspice_min_major"],
                                 deck_text=d.sweep_deck(name, clocks=COUNT, **settings))
            held, source = a.held_charges(unit, COUNT)
            samples = a.samples(unit / "samples.txt", a.COLS, COUNT, d.T)
            y = np.where(samples["dout"] > d.VDD/2, 1, -1)
            errors, full = a.acquisition_errors(name, np.arange(d.FIRST, COUNT), held, source, y)
            solves.append((y, errors, full))
        rows[name] = paired_result(*solves)
    return rows


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("stage", "compare"))
    cli.add_argument("root", type=Path)
    args = cli.parse_args()
    if args.action == "stage":
        stage(args.root)
    else:
        result = compare(args.root)
        print(json.dumps(result, indent=2, allow_nan=False))
        raise SystemExit(not all(r["passed"] for r in result.values()))
