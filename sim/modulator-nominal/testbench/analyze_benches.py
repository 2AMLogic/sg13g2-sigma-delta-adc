#!/usr/bin/env python3
"""Non-overlap (clock.txt) and static amplifier gain (static.txt) numbers."""

import numpy as np

import decks as d

CLOCK_NODES = ["p1e", "p1eb", "p1", "p1b", "p2e", "p2eb", "p2", "p2b",
               "hi", "hib", "lo", "lob", "clk", "ivdd"]
DAC_PHASE1_GATES = ["hi1", "hib1", "lo1", "lob1"]
VTH = 0.35      # a gate conducts beyond this from its rail (conservative)


def intervals(t, on):
    """(start, stop) of every interval where ``on`` is true."""
    e = np.flatnonzero(np.diff(on.astype(int)))
    starts = [t[i + 1] for i in e if on[i + 1]]
    stops = [t[i + 1] for i in e if not on[i + 1]]
    if on[0]:
        starts.insert(0, t[0])
    if on[-1]:
        stops.append(t[-1])
    return list(zip(starts, stops))


def clock(path):
    a = np.loadtxt(path)
    t = a[:, 0]
    if a.ndim != 2 or a.shape[1] not in (len(CLOCK_NODES) + 1,
                                       len(CLOCK_NODES) + len(DAC_PHASE1_GATES) + 1):
        raise ValueError("Invalid clock waveform")
    nodes = CLOCK_NODES + DAC_PHASE1_GATES if a.shape[1] > len(CLOCK_NODES) + 1 else CLOCK_NODES
    v = {n: a[:, i + 1] for i, n in enumerate(nodes)}
    keep = t > d.RST_END
    t = t[keep]
    v = {n: x[keep] for n, x in v.items()}

    def conducting(names):
        on = np.zeros(t.size, bool)
        for n, inv in names:
            on |= (v[n] < d.VDD - VTH) if inv else (v[n] > VTH)
        return on

    phase1 = ["p1e", "p1eb", "p1", "p1b"]
    if "hi1" in v:
        phase1.extend(DAC_PHASE1_GATES)
    ph1 = conducting([(n, n.rstrip("1").endswith("b")) for n in phase1])
    ph2 = conducting([(n, n.endswith("b")) for n in
                      ("p2e", "p2eb", "p2", "p2b", "hi", "hib", "lo", "lob")])
    gap12, gap21 = [], []
    i2 = intervals(t, ph2)
    for start, stop in intervals(t, ph1):
        after = [s for s, _ in i2 if s >= stop]
        before = [e for _, e in i2 if e <= start]
        if after:
            gap12.append(after[0] - stop)
        if before:
            gap21.append(start - before[-1])
    widths = lambda n: [e - s for s, e in intervals(t, v[n] > 0.6)
                        if s > t[0] and e < t[-1]]
    fall = lambda n: np.array([e for _, e in intervals(t, v[n] > 0.6) if e < t[-1]])
    early = {p: float(np.mean(fall(f"p{p}") - fall(f"p{p}e")[:len(fall(f"p{p}"))]))
             for p in (1, 2)}
    dac_overlap = 0
    for suffix in ("", "1"):
        if f"hi{suffix}" not in v:
            continue
        hi = conducting([(f"hi{suffix}", False), (f"hib{suffix}", True)])
        lo = conducting([(f"lo{suffix}", False), (f"lob{suffix}", True)])
        dac_overlap += int(np.count_nonzero(hi & lo))
    return {"overlap_samples": int(np.sum(ph1 & ph2)),
            "dac_selector_overlap_samples": dac_overlap,
            "min_gap_p1_to_p2_ns": float(min(gap12, default=0.) * 1e9),
            "min_gap_p2_to_p1_ns": float(min(gap21, default=0.) * 1e9),
            "p1_high_ns": float(np.mean(widths("p1")) * 1e9),
            "p2_high_ns": float(np.mean(widths("p2")) * 1e9),
            "early_fall_lead_p1_ns": early[1] * 1e9,
            "early_fall_lead_p2_ns": early[2] * 1e9,
            "vdd_current_ma": float(-np.trapezoid(v["ivdd"], t) / (t[-1] - t[0]) * 1e3),
            "gate_on_threshold_v": VTH}


def static(path):
    a = np.loadtxt(path)
    # one row per sweep value (both half-sweeps start at 0), ordered by it
    a = a[np.unique(np.round(a[:, 0], 9), return_index=True)[1]]
    op, on, ip, inn = (a[:, i] for i in range(1, 5))
    vo, vi = op - on, ip - inn
    order = np.argsort(vo)
    vo, vi = vo[order], vi[order]
    gain = np.gradient(vo) / np.gradient(vi)

    out = {"gain_at_zero": float(np.interp(0, vo, gain)),
           "gain_at_0p36v": float(min(np.interp(s * 0.36, vo, gain) for s in (-1, 1))),
           "swept_output_v": float(vo.max())}
    return out
