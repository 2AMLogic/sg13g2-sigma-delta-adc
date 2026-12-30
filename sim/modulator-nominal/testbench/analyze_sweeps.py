#!/usr/bin/env python3
"""Loaded-waveform numbers from the stimulus sweeps.

    python3 analyze_sweeps.py <unit-root>...   # directories holding <case>/
"""

import json
import pathlib
import re
import sys

import numpy as np

import decks as d

COLS = d.PINS + ["dout", "vinp", "vinn"]
# first clock whose state update is scored: 8 clocks after reset release
FIRST = int(round(d.RST_END / d.T)) + 8


def meas(text):
    return {m[0]: float(m[1]) for m in
            re.findall(r"^((?:start|run)_\w+)\s*=\s*(\S+)", text, re.M)}


def samples(unit):
    a = np.loadtxt(unit / "samples.txt")
    v = {n: a[:, i + 1] for i, n in enumerate(COLS)}
    n = (len(a) - 1) // 12          # complete clocks
    end = 12 * np.arange(n) + 12    # 117 ns + 122 ns: end of phase 2
    mid = 12 * np.arange(n) + 6     # end of phase 1: the input sample
    return v, end, mid


def case(unit):
    v, end, mid = samples(unit)
    x1 = (v["o1p"] - v["o1n"])[end]
    x2 = (v["o2p"] - v["o2n"])[end]
    vin = (v["vinp"] - v["vinn"])[mid]
    bits = (v["dout"][end] > 0.6).astype(int)
    y = 2 * bits - 1
    k = np.arange(FIRST, len(end))
    r1 = x1[k] - x1[k - 1] - (vin[k] - y[k] * d.D) / 8
    r2 = x2[k] - x2[k - 1] - (0.5 * x1[k - 1] - y[k] * d.D / 8)
    cm = {s: (v[f"o{s}p"] + v[f"o{s}n"])[end][k] / 2 for s in (1, 2)}
    m = meas((unit / "stdout.bin").read_text(errors="replace"))
    out = {"clocks": int(len(end)), "scored_clocks": int(len(k)),
           "mean_y": float(y[k].mean()), "mean_u": float(vin[k].mean() / d.D),
           "int1_resid_rms_uv": float(np.sqrt(np.mean(r1**2)) * 1e6),
           "int1_resid_max_uv": float(np.abs(r1).max() * 1e6),
           "int2_resid_rms_uv": float(np.sqrt(np.mean(r2**2)) * 1e6),
           "int2_resid_max_uv": float(np.abs(r2).max() * 1e6),
           "int1_peak_sampled_v": float(np.abs(x1[k]).max()),
           "int2_peak_sampled_v": float(np.abs(x2[k]).max()),
           "int1_peak_wave_v": max(abs(m["run_d1_min"]), abs(m["run_d1_max"])),
           "int2_peak_wave_v": max(abs(m["run_d2_min"]), abs(m["run_d2_max"])),
           "startup_int1_peak_v": max(abs(m["start_d1_min"]), abs(m["start_d1_max"])),
           "startup_int2_peak_v": max(abs(m["start_d2_min"]), abs(m["start_d2_max"])),
           "cm1_min_v": float(cm[1].min()), "cm1_max_v": float(cm[1].max()),
           "cm2_min_v": float(cm[2].min()), "cm2_max_v": float(cm[2].max())}
    for w in ("start", "run"):
        for p in d.PINS:
            out[f"{w}_{p}_min_v"] = m[f"{w}_{p}_min"]
            out[f"{w}_{p}_max_v"] = m[f"{w}_{p}_max"]
    return out, bits


def collect(roots):
    res, bits = {}, {}
    for root in roots:
        for unit in sorted(pathlib.Path(root).iterdir()):
            if (unit / "samples.txt").is_file():
                res[unit.name], bits[unit.name] = case(unit)
    return res, bits


if __name__ == "__main__":
    res, _ = collect(sys.argv[1:])
    json.dump(res, sys.stdout, indent=1)
