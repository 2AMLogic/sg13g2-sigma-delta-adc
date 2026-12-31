#!/usr/bin/env python3
"""Forced full-step acquisition and large-signal settling, plus stopped nominal steps."""

import json
import sys

import numpy as np

import benches as b
import loaded

T_EVAL = loaded.T_EVAL
T_REF = loaded.T_REF


def analyze(path):
    nodes = [f"{k}{side}" for side in "pn"
             for k in ("t1", "bi", "bd", "t2", "bs", "be", "s1", "s2")]
    nodes += ["o1p", "o1n", "o2p", "o2n", "p1e", "p2e", "vinp", "vinn", "y"]
    a = np.loadtxt(path)
    t = a[:, 0]
    v = dict(zip(nodes, a[:, 1:].T, strict=True))
    diff = lambda a: v[f"{a}p"] - v[f"{a}n"]
    caps = {name: diff(top) - diff(bot) for name, top, bot in (
        ("Cin", "t1", "bi"), ("Cdac1", "t1", "bd"), ("Cs2", "t2", "bs"), ("Cdac2", "t2", "be"))}
    at = lambda x, ts: float(np.interp(ts, t, x))
    seq = [(1, -1)] * b.NRST + b.SEQ
    edges = {p: loaded.crossings(t, v[f"p{p}e"]) for p in (1, 2)}
    rows = []
    for k in range(b.NRST, len(seq)):
        lo = b.d.T0 + k * b.TSLOW - 50e-9
        for phase in (1, 2):
            ts, = edges[phase][(lo <= edges[phase]) & (edges[phase] < lo + b.TSLOW)]
            before, ev, ref = ts - 5e-9, ts + T_EVAL, ts + T_REF
            if ref > t[-1]:
                raise ValueError("Incomplete settling reference")
            vin, y = seq[k]
            row = dict(case="settle", clock=k, phase=phase, start_s=ts, eval_s=ev,
                       ref_s=ref, vin_sign=vin, y=y, dac_reversal=y != seq[k-1][1])
            if phase == 1:
                # Targets come from the sources, never from the capacitor itself:
                # the commanded input and reference, and the loaded stage-one output.
                # Capacitor voltages here are top minus bottom.
                for name, target in (("Cin", -vin*b.VPK), ("Cdac1", y*b.d.D),
                                     ("Cs2", -at(diff("o1"), ref)), ("Cdac2", y*b.d.D)):
                    row[f"{name}_target_v"] = target
                    row[f"{name}_source_res_v"] = at(caps[name], ev) - target
            for name, x in caps.items():
                row[f"{name}_step_v"] = at(x, ref) - at(x, before)
                row[f"{name}_res_v"] = at(x, ev) - at(x, ref)
            if phase == 2:
                for stage in (1, 2):
                    x, e = diff(f"o{stage}"), diff(f"s{stage}")
                    # Top plates have opened while bottom plates remain connected.
                    hold = b.d.T0 + (k + 0.5)*b.TSLOW + 1e-9
                    sig, dac = ("Cin", "Cdac1") if stage == 1 else ("Cs2", "Cdac2")
                    demand = (-loaded.CS_RATIO[stage-1] * at(caps[sig], hold)
                              - loaded.CD_RATIO * (at(caps[dac], hold) + b.d.dac_target(stage, y)))
                    row[f"int{stage}_ideal_v"] = demand
                    row[f"int{stage}_step_v"] = at(x, ref) - at(x, before)
                    row[f"int{stage}_res_v"] = at(x, ev) - at(x, ref)
                    row[f"int{stage}_gainerr_v"] = loaded.finite_gain(stage, at(e, before), at(e, ref))
                    row[f"int{stage}_end_v"] = at(x, ref)
            rows.append(row)
    return rows


def worst(rows, step_key, err_key, *, full_step=None):
    candidates = [r for r in rows if err_key in r]
    def ppm(r):
        denom = abs(r[step_key]) if full_step is None else full_step
        if denom == 0:
            return float("inf") if r[err_key] != 0 else 0.
        return 1e6 * abs(r[err_key]) / denom
    r = max(candidates, key=ppm)
    return {**{k: r[k] for k in ("case", "clock", "phase", "y", "vin_sign", "dac_reversal")},
            "ppm": ppm(r), "error_v": r[err_key], "step_v": r[step_key],
            "normalization_v": full_step if full_step is not None else abs(r[step_key]),
            "steps_counted": len(candidates)}


def summary(rows):
    """Worst measurements in the forced sequence at its own source clock."""
    out = {"eval_after_phase_start_s": T_EVAL, "reference_after_phase_start_s": T_REF}
    for name in ("Cin", "Cdac1", "Cs2", "Cdac2"):
        # DR-0001 specifies acquisition relative to a full step on the capacitor.
        full = max(abs(r[f"{name}_step_v"]) for r in rows)
        out[f"acquisition_{name}"] = worst(rows, f"{name}_step_v", f"{name}_res_v", full_step=full)
        sampled = [r for r in rows if r["phase"] == 1]
        if not all(f"{name}_target_v" in r for r in sampled):
            continue  # archived phases predate the targets; the bound stays incomplete
        targets = [r[f"{name}_target_v"] for r in sampled]
        span = max(targets) - min(targets)
        if not span > 0:
            raise ValueError(f"{name}: driven source never stepped")
        out[f"source_acquisition_{name}"] = worst(
            sampled, f"{name}_target_v", f"{name}_source_res_v", full_step=span)
    for s in (1, 2):
        tests = [dict(r, step_v=r[f"int{s}_ideal_v"], res_v=r[f"int{s}_res_v"],
                      gainerr_v=r[f"int{s}_gainerr_v"]) for r in rows if r["phase"] == 2]
        out[f"dynamic_int{s}"] = worst(tests, "step_v", "res_v")
        out[f"finite_gain_int{s}"] = worst(tests, "step_v", "gainerr_v")
        out[f"peak_int{s}_v"] = max(abs(r[f"int{s}_end_v"]) for r in rows if r["phase"] == 2)
    return out


if __name__ == "__main__":
    json.dump(analyze(sys.argv[1]), sys.stdout, indent=1)
