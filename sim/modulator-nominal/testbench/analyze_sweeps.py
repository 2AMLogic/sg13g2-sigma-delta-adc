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
FIRST = d.FIRST


def meas(text):
    return {m[0]: float(m[1]) for m in
            re.findall(r"^((?:start|run)_\w+)\s*=\s*(\S+)", text, re.M)}


def samples(path, columns, count, offset):
    a = np.loadtxt(path, ndmin=2)
    if (a.shape != (count, len(columns) + 1) or not np.isfinite(a).all()
            or not np.allclose(a[:, 0], np.arange(count) * d.T + offset,
                               rtol=0, atol=2e-13)):
        raise ValueError(f"{path}: expected {count} consecutive samples at the specified phase")
    return dict(zip(columns, a[:, 1:].T, strict=True))


def source_input(name, times):
    """Differential voltage of the generated input sources at ``times``."""
    kind, amp, freq, _ = d.CASES[name]
    if kind == "dc":
        return np.full(times.shape, amp * d.D)
    phase = np.deg2rad((90 - 360 * freq * d.RST_END) % 360)
    return amp * d.D * np.sin(2 * np.pi * freq * times + phase)


def acquisition_errors(name, k, held, source_x1, y):
    """Signed held-charge errors and corresponding full steps, in volts.

    The transfer score takes its demand from the charge that arrived, so it
    cannot see a charge that never arrived. Capacitors here are bottom minus top.
    """
    # The captured gate rails bracket the top-plate release before the held read.
    start = k * d.T + d.SOURCE_OFFSET
    end = k * d.T + d.APERTURE_END
    a, b = source_input(name, start), source_input(name, end)
    lower, upper = np.minimum(a, b), np.maximum(a, b)
    _, amplitude, freq, _ = d.CASES[name]
    if freq:
        # The generated sine peaks at reset release. The aperture can straddle
        # one turning point, where the source is outside its endpoint interval.
        turn = np.ceil(2 * freq * (start - d.RST_END)).astype(int)
        inside = d.RST_END + turn / (2 * freq) <= end
        peak = np.where(turn % 2 == 0, amplitude, -amplitude) * d.D
        lower = np.where(inside, np.minimum(lower, peak), lower)
        upper = np.where(inside, np.maximum(upper, peak), upper)
    vin = held["input1"][k]
    errors = {"input1": np.column_stack((vin - upper, vin - lower)),
              "dac1": held["dac1"][k] + y[k] * d.D,
              "input2": held["input2"][k] - source_x1[k],
              "dac2": held["dac2"][k] + y[k] * d.D}
    swing = float(np.ptp(source_x1[k]))
    if not swing > 0:
        raise ValueError(f"{name}: interstage source never stepped")
    full = {"input1": 2 * 0.65 * d.D, "dac1": 2 * d.D, "input2": swing, "dac2": 2 * d.D}
    return errors, full


def acquisition(name, k, held, source_x1, y):
    errors, full = acquisition_errors(name, k, held, source_x1, y)
    result = {f"acq_{q}_ppm": float(np.abs(e).max() / full[q] * 1e6) for q, e in errors.items()}
    # Distinguish a demonstrated miss from uncertainty about the opening time.
    lo, hi = errors["input1"].T
    nearest = np.maximum(np.maximum(lo, -hi), 0)
    result["acq_input1_min_ppm"] = float(nearest.max() / full["input1"] * 1e6)
    return result


def held_charges(unit, count):
    cap = samples(unit / "held.txt", list(d.PLATES) + list(d.GATES), count, d.HOLD_OFFSET)
    for gate in d.GATES:
        if not d.valid_hold_gate(gate, cap[gate][FIRST:]).all():
            raise ValueError(f"{unit.name}: {gate} outside the bottom-plate sampling aperture")
    source = samples(unit / "sources.txt", ["x1", "p1e", "p1eb"], count, d.SOURCE_OFFSET)
    if (np.any(source["p1e"][FIRST:] < d.VDD - 0.35)
            or np.any(source["p1eb"][FIRST:] > 0.35)):
        raise ValueError(f"{unit.name}: interstage source read after gate release")
    release = samples(unit / "release.txt", ["p1e", "p1eb"], count, d.APERTURE_END)
    if (np.any(release["p1e"][FIRST:] > 0.35)
            or np.any(release["p1eb"][FIRST:] < d.VDD - 0.35)):
        raise ValueError(f"{unit.name}: top-plate gates still active at the end of the aperture")
    return cap, source["x1"]


def case(unit, *, count=None):
    full_count = d.CASES[unit.name][3]
    count = full_count if count is None else count
    if not FIRST < count <= full_count:
        raise ValueError(f"{unit.name}: invalid diagnostic capture length")
    v = samples(unit / "samples.txt", COLS, count, d.T)
    cap, source_x1 = held_charges(unit, count)
    x1 = v["o1p"] - v["o1n"]
    x2 = v["o2p"] - v["o2n"]
    bits = (v["dout"] > 0.6).astype(int)
    y = 2 * bits - 1
    k = np.arange(FIRST, count)
    vin = cap["input1"]
    step1 = (vin[k] + cap["dac1"][k] - d.dac_target(1, y[k])) / 8
    step2 = 0.5 * cap["input2"][k] + (cap["dac2"][k] - d.dac_target(2, y[k])) / 8
    r1 = np.diff(x1)[k-1] - step1
    r2 = np.diff(x2)[k-1] - step2
    cm = {s: (v[f"o{s}p"] + v[f"o{s}n"])[k] / 2 for s in (1, 2)}
    m = meas((unit / "extrema.txt").read_text())
    if not all(np.isfinite(value) for value in m.values()):
        raise ValueError(f"{unit.name}: non-finite measured extrema")
    out = {"clocks": count, "scored_clocks": int(len(k)),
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
    out.update(acquisition(unit.name, k, cap, source_x1, y))
    # Expose cancellation steps and both reversal directions in the real
    # trajectory so a stopped-phase campaign can select the limiting clocks.
    for stage, step, residual in ((1, step1, r1), (2, step2, r2)):
        worst = int(np.argmax(np.abs(residual)))
        clock = k[worst]
        out[f"int{stage}_worst_transfer"] = dict(
            clock=int(clock), previous_y=int(y[clock-1]), y=int(y[clock]),
            step_v=float(step[worst]), measured_v=float(step[worst] + residual[worst]),
            residual_v=float(residual[worst]))
        candidates = {"all": np.arange(len(k))}
        for sign in (-1, 1):
            candidates[f"reversal_{sign:+d}"] = np.flatnonzero((y[k] == sign) & (y[k-1] != sign))
        for label, indices in candidates.items():
            indices = indices[step[indices] != 0]
            if len(indices):
                i = indices[np.argmin(np.abs(step[indices]))]
                out[f"int{stage}_smallest_{label}"] = dict(
                    clock=int(k[i]), step_v=float(step[i]), y=int(y[k[i]]),
                    previous_y=int(y[k[i]-1]))
    for w in ("start", "run"):
        for p in (*d.PINS, "d1", "d2"):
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
