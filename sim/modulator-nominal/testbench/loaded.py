"""Nominal-clock stopped-phase transfers and a forced walk through the loaded range."""

import numpy as np

import decks as d

# Zero-based last transfer. Clocks 25 and 31 of +0.65 D exercise the two
# cancellation steps identified in review. Mirroring the input exchanges DAC rails.
STOPS = {f"stop_{sign}{k}": (pol, k) for sign, pol in (("p", 1), ("m", -1))
         for k in (25, 31)}
REQUIRED_STOPS = (*STOPS, "stop_sin1k_65_82")
RANGES = {"range_p": 1, "range_m": -1}
T_EVAL = 110e-9
T_REF = 400e-9
# Varying summing-node parasitic is represented by the DR-0001 0.5 pF allowance.
CI = (12, 3)
CS_RATIO = (1/8, 1/2)
CD_RATIO = 1/8
# Total loaded transfer screening allowance, distinct from the OTA component
# limits. Use the sum of the 10 + 10 + 50 ppm allocations on the range walk.
TRANSFER_PPM = 70
CM_LIMIT = 0.05

GATES = ["p1", "p1e", "p2e", "p2"]
DIFF = ["o1", "o2", "s1", "s2", "t1", "t2", "td1", "bi", "bd", "bs", "be"]
COLS = GATES + ["y"] + DIFF + ["cm1", "cm2"]


def stop_parameters(name):
    if name in STOPS:
        sign, clock = STOPS[name]
        return sign, clock, d.stimulus("dc_p65" if sign > 0 else "dc_m65")
    case, clock_text = name.removeprefix("stop_").rsplit("_", 1)
    _, amplitude, _, count = d.CASES[case]
    clock = int(clock_text)
    if not d.FIRST <= clock < count:
        raise ValueError(f"{name}: stopped transfer outside the scored stimulus")
    return int(np.sign(amplitude)), clock, d.stimulus(case)


def deck(name, *, reltol=1e-5):
    tolerance = f"{reltol:g}".replace("e-0", "e-")
    stopped = name.startswith("stop_")
    if stopped:
        sign, last, (vp, vn) = stop_parameters(name)
    else:
        sign, last = RANGES[name], 21
    count = f" {last + 1}" if stopped else ""
    stop = (last + 0.5) * d.T + d.T0 + 425e-9 if stopped else (last + 1) * d.T
    start = (last - 1) * d.T if stopped else 0
    if stopped:
        dut = "X vinp vinn vrefp vrefn vcm clk rst y yb vdd 0 sd2_modulator"
        clk, loop, out = "x.", "x.xl.", "x."
    else:
        dut = f"""XB vbn vbp vref1 vbpc vbnc ibcmp vdd 0 bias
XCK clk p1e p1eb p1 p1b p2e p2eb p2 p2b vdd 0 clkgen
X vinp vinn vrefp vrefn vcm rst y yb p1e p1eb p1 p1b p2e p2eb p2 p2b o1p o1n o2p o2n vbn vbp vref1 vbpc vbnc vdd 0 sd2_loop
XCMP o2p o2n p1 ibcmp latch latchb vdd 0 comparator
Vy y 0 pwl(0 1.2 2n 1.2 3n {0 if sign > 0 else 1.2})
Vyb yb 0 pwl(0 0 2n 0 3n {1.2 if sign > 0 else 0})"""
        clk, loop, out = "", "x.", ""
    control = trace_control(name, clk, loop, out, "y", stop,
                            f"tran 1n {stop:.15e} {start:.15e} 1n")
    half = sign * 0.65 * d.D / 2
    rst_end = d.RST_END if stopped else d.T0 + 16 * d.T - 50e-9
    if not stopped:
        # Same initial operating point on both walks. Apply the two opposite
        # forcing stimuli while reset is still asserted.
        vp = f"pwl(0 0.6 20n 0.6 21n {0.6+half:.6f})"
        vn = f"pwl(0 0.6 20n 0.6 21n {0.6-half:.6f})"
    return (d.header(name) + d.sources(vp, vn, ramp_during_reset=stopped)
            + f"Vclk clk 0 pulse(0 1.2 {d.T0:g} 0.2n 0.2n {d.T/2-0.2e-9:.12e} {d.T:.12e}{count})\n"
            + f"Vrst rst 0 pwl(0 1.2 {rst_end:.12e} 1.2 {rst_end+1e-9:.12e} 0)\n"
            + dut + "\n" + d.reset_nodeset(loop, out, "y" if stopped else "latch")
            + f".option method=gear reltol={tolerance} vntol=1e-9 abstol=1e-13 chgtol=1e-16\n"
            + control)


def trace_control(name, clk, loop, out, latch, stop, tran):
    nodes = [f"v({clk}{g})" for g in GATES] + [f"v({latch})"]
    diff = {}
    for q in DIFF:
        path = out if q.startswith("o") else loop
        p, n = (f"v({path}{q}{side})" for side in "pn")
        nodes.extend((p, n))
        diff[q] = f"{p}-{n}"
        if q.startswith("o"):
            diff["cm" + q[1]] = f"({p}+{n})/2"
    body = [f"save {' '.join(nodes)}", tran]
    body += d.complete_transient(float(f"{stop:.15e}"))
    body += [f"let {q} = {expr}" for q, expr in diff.items()]
    cols = nodes[:5] + DIFF + ["cm1", "cm2"]
    body += ["set wr_singlescale", f"wrdata {name}.txt {' '.join(cols)}"]
    return d.control("\n".join(body))


def sweep_stop(case, clock, *, refine_edges=False):
    """Extend the final phase while preserving the continuous sweep's electrical and solver history."""
    name = f"stop_{case}_{clock}"
    stop_parameters(name)
    stop = (clock + 0.5) * d.T + d.T0 + 425e-9
    return (d.sweep_circuit(case, refine_edges=refine_edges, last_clock=clock)
            + trace_control(name, "x.", "x.xl.", "x.", "dout", stop,
                            f"tran {d.T/12:.12e} {stop:.15e} 0 4n"))


def finite_gain(stage, before, final):
    # e = V(inp)-V(inn). The positive-side integrating, sampling and DAC
    # plates connect to inn, so their differential summing voltage is -e.
    # Ci and Cp see -delta(e). Cs and Cd start at common mode and see -e_final.
    i = stage - 1
    return (1 + 0.5 / CI[i]) * (before - final) - (CS_RATIO[i] + CD_RATIO) * final


def crossings(t, v):
    i = np.flatnonzero((v[:-1] < 0.6) & (v[1:] >= 0.6))
    return t[i] + (0.6-v[i]) * (t[i+1]-t[i]) / (v[i+1]-v[i])


def trace(name, path):
    a = np.loadtxt(path)
    if a.ndim != 2 or not np.isfinite(a).all():
        raise ValueError(f"{name}: invalid waveform")
    t = a[:, 0]
    if np.any(np.diff(t) <= 0):
        raise ValueError(f"{name}: time grid is not strictly increasing")
    # Earlier records expose one shared stage-one top plate and read it
    # 1 ns after the falling source edge.
    shared_plate = a.shape[1] == len(COLS)
    columns = [q for q in COLS if q != "td1"] if shared_plate else COLS
    v = dict(zip(columns, a[:, 1:].T, strict=True))
    if shared_plate:
        v["td1"] = v["t1"]
    edges = crossings(t, v["p2e"])
    def at(node, ts):
        if not t[0] <= ts <= t[-1]:
            raise ValueError(f"{name}: incomplete trace at {ts:g} s")
        return float(np.interp(ts, t, v[node]))
    stopped = name.startswith("stop_")
    clocks = [stop_parameters(name)[1]] if stopped else range(16, 22)
    rows = []
    for k in clocks:
        hit = edges[(k*d.T < edges) & (edges < (k+1)*d.T)]
        if len(hit) != 1:
            raise ValueError(f"{name}: missing or duplicate phase 2 on clock {k}")
        edge = hit[0]
        # Top plates are floating while their bottom plates are still driven.
        held = k*d.T + (d.T/2 + 6e-9 if shared_plate else d.HOLD_OFFSET)
        if at("p1", held) < d.VDD-0.35 or max(at(n, held) for n in ("p1e", "p2e", "p2")) > 0.35:
            raise ValueError(f"{name}: held charge read outside the bottom-plate sampling aperture")
        source_fall = k*d.T + d.T0 + d.T/2
        # Read the input-referred OTA error before the first switch releases.
        before_s = edge - 5e-9 if shared_plate else source_fall - 1e-9
        if stopped and edge + T_EVAL >= source_fall + d.T/2:
            raise ValueError(f"{name}: evaluation extends beyond the nominal phase")
        final = edge + T_REF if stopped else (k+1)*d.T
        if stopped and (np.any(v["p2e"][(t > edge) & (t < final)] < 0.6)
                              or at("p2e", final) < 0.6):
            raise ValueError(f"{name}: phase 2 ended before the settled reference")
        sign = 1 if at("y", edge) > 0.6 else -1
        previous = 1 if at("y", edge-d.T) > 0.6 else -1
        for stage, bot, dac in ((1, "bi", "bd"), (2, "bs", "be")):
            top = at(f"t{stage}", held)
            dac_top = at("td1", held) if stage == 1 else top
            demand = (CS_RATIO[stage-1] * (at(bot, held) - top)
                      + CD_RATIO * (at(dac, held) - dac_top - d.dac_target(stage, sign)))
            x = f"o{stage}"
            e = f"s{stage}"
            end = at(x, final)
            # Read the settled phase-one state before the sampling gates switch.
            before = at(x, before_s)
            row = dict(case=name, clock=k, phase=2, stage=stage, y=sign, previous_y=previous,
                       dac_reversal=sign != previous, vin_sign=int(np.sign(at("bi", held) - at("t1", held))),
                       start_s=edge, before_s=before_s, held_s=held, eval_s=edge+T_EVAL, ref_s=final,
                       step_v=demand, measured_step_v=end-before, end_v=end,
                       transfer_v=end-before-demand, cm_v=at(f"cm{stage}", final))
            if stopped:
                row["res_v"] = at(x, edge+T_EVAL) - end
                row["gainerr_v"] = finite_gain(stage, at(e, before_s), at(e, final))
            rows.append(row)
    return rows


def range_limits(rows, stage):
    """Signed endpoints of the contiguous passing walk in each direction."""
    limits = []
    for name, sign in RANGES.items():
        last = 0.
        for r in rows:
            if r["case"] != name or r["stage"] != stage:
                continue
            if (abs(r["transfer_v"]) > TRANSFER_PPM*1e-6*abs(r["step_v"])
                    or abs(r["cm_v"]-0.6) > CM_LIMIT or sign*r["end_v"] <= last):
                break
            last = sign*r["end_v"]
        limits.append(sign * last)
    return min(limits), max(limits)


def loaded_range(rows, stage):
    lower, upper = range_limits(rows, stage)
    return min(-lower, upper)
