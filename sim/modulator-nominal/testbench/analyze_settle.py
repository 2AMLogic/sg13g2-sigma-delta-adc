#!/usr/bin/env python3
"""Acquisition, settling and finite-gain numbers from settle.txt."""

import json
import sys

import numpy as np

import benches as b

T_EVAL = 110e-9      # 10 ns slew allowance + 100 ns linear settling
T_REF = 400e-9       # "final" value, inside the ~500 ns slow-clock phase
# The early (top-plate) clock closes about 1 ns before p1/p2 rises, so a phase
# starts 2 ns before the p1/p2 crossing, and "before" is read 5 ns before it.
T_EARLY = 2e-9
T_BEFORE = 5e-9
D = b.d.D
# charge-gain factor (Ci + Cin + Cdac + Cp) / Ci, Cp = 0.5 pF allowance
INV_BETA = {1: (12 + 1.5 + 1.5 + 0.5) / 12, 2: (3 + 1.5 + 0.375 + 0.5) / 3}


def load(path):
    nodes = []
    for side in "pn":
        nodes += [f"{k}{side}" for k in ("t1", "bi", "bd", "t2", "bs", "be", "s1", "s2")]
    nodes += ["o1p", "o1n", "o2p", "o2n", "p1", "p2", "vinp", "vinn", "y"]
    a = np.loadtxt(path)
    return a[:, 0], {n: a[:, i + 1] for i, n in enumerate(nodes)}


def rising(t, v, level=0.6):
    i = np.flatnonzero((v[:-1] < level) & (v[1:] >= level))
    return t[i] + (level - v[i]) / (v[i + 1] - v[i]) * (t[i + 1] - t[i])


def analyze(path):
    t, v = load(path)
    diff = lambda a: v[f"{a}p"] - v[f"{a}n"]
    caps = {name: diff(top) - diff(bot) for name, top, bot in (
        ("Cin", "t1", "bi"), ("Cdac1", "t1", "bd"), ("Cs2", "t2", "bs"), ("Cdac2", "t2", "be"))}
    ints = {1: diff("o1"), 2: diff("o2")}
    at = lambda x, ts: float(np.interp(ts, t, x))
    seq = [(1, -1)] * b.NRST + b.SEQ
    edges = {1: rising(t, v["p1"]), 2: rising(t, v["p2"])}
    rows = []
    for k in range(b.NRST, len(seq)):
        lo = b.d.T0 + k * b.TSLOW - 50e-9
        for phase in (1, 2):
            ts = [e for e in edges[phase] if lo <= e < lo + b.TSLOW][0]
            vin, y = seq[k]
            row = {"clock": k, "phase": phase, "start_s": ts - T_EARLY,
                   "eval_s": ts - T_EARLY + T_EVAL, "ref_s": ts + T_REF, "vin_sign": vin, "y": y,
                   "dac_reversal": bool(y != seq[k - 1][1])}
            for name, x in caps.items():
                step = at(x, ts + T_REF) - at(x, ts - T_BEFORE)
                row[f"{name}_step_v"] = step
                row[f"{name}_res_v"] = at(x, ts - T_EARLY + T_EVAL) - at(x, ts + T_REF)
            if phase == 2:
                for stage, x in ints.items():
                    step = at(x, ts + T_REF) - at(x, ts - T_BEFORE)
                    res = at(x, ts - T_EARLY + T_EVAL) - at(x, ts + T_REF)
                    e = v[f"s{stage}p"] - v[f"s{stage}n"]
                    de = at(e, ts + T_REF) - at(e, ts - T_BEFORE)
                    vd = at(v["vinp"] - v["vinn"], edges[1][edges[1] < ts][-1] + 400e-9)
                    ideal = ((vd - y * D) / 8 if stage == 1
                             else 0.5 * at(ints[1], ts - T_BEFORE) - y * D / 8)
                    row[f"int{stage}_step_v"] = step
                    row[f"int{stage}_ideal_v"] = ideal
                    row[f"int{stage}_res_v"] = res
                    row[f"int{stage}_gainerr_v"] = de * INV_BETA[stage]
                    row[f"int{stage}_end_v"] = at(x, ts + T_REF)
            rows.append(row)
    return rows


def worst(rows, step_key, err_key, full):
    """Worst error relative to the step it belongs to (steps >= 25 % of full)."""
    cand = [(abs(r[err_key] / r[step_key]) * 1e6, r) for r in rows
            if err_key in r and abs(r[step_key]) >= 0.25 * full]
    ppm, r = max(cand, key=lambda c: c[0])
    return {"ppm": ppm, "error_v": r[err_key], "step_v": r[step_key], "clock": r["clock"],
            "phase": r["phase"], "y": r["y"], "vin_sign": r["vin_sign"],
            "dac_reversal": r["dac_reversal"], "steps_counted": len(cand)}


def summary(rows):
    out = {"eval_after_phase_start_s": T_EVAL, "reference_after_phase_start_s": T_REF}
    for name in ("Cin", "Cdac1", "Cs2", "Cdac2"):
        full = max(abs(r[f"{name}_step_v"]) for r in rows)
        out[f"acquisition_{name}"] = worst(rows, f"{name}_step_v", f"{name}_res_v", full)
    for s in (1, 2):
        full = max(abs(r.get(f"int{s}_step_v", 0)) for r in rows)
        out[f"dynamic_int{s}"] = worst(rows, f"int{s}_step_v", f"int{s}_res_v", full)
        out[f"finite_gain_int{s}"] = worst(rows, f"int{s}_step_v", f"int{s}_gainerr_v", full)
        total = [dict(r, **{f"int{s}_toterr_v": r[f"int{s}_step_v"] - r[f"int{s}_ideal_v"]})
                 for r in rows if r["phase"] == 2]
        out[f"total_transfer_int{s}"] = worst(total, f"int{s}_step_v", f"int{s}_toterr_v", full)
        out[f"peak_int{s}_v"] = max(abs(r.get(f"int{s}_end_v", 0)) for r in rows)
    return out


if __name__ == "__main__":
    rows = analyze(sys.argv[1])
    json.dump({"summary": summary(rows), "phases": rows}, sys.stdout, indent=1)
