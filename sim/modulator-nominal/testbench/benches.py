#!/usr/bin/env python3
"""Single-point benches at the nominal tuple: settle, clock and static gain.

    python3 benches.py <builddir>      # writes settle/clock/static decks

Each is one ngspice run; the multi-case stimulus sweeps are in decks.py.
"""

import argparse
import pathlib
import shutil

import decks as d
import loaded

# Forced DAC sequence for the settling bench: (input sign, y) per clock.  The
# input opposes y, so every step is the largest one for 0.65 D:
# |v - y D| = 1.65 D-units of 0.6 V.  Two DAC reversals are included.
SEQ = [(+1, -1)] * 2 + [(-1, +1)] * 4 + [(+1, -1)] * 4
NRST = 16                 # clocks in reset, for the SC common-mode loops
VPK = 0.65 * d.D          # differential input magnitude


def pwl(levels, t_edges, edge=1e-9, startup=None):
    """Piecewise-constant source: levels[i] from t_edges[i]."""
    if startup is None:
        pts = [f"0 {levels[0]:.6f}"]
    else:
        initial, start = startup
        pts = [f"0 {initial:.6f}", f"{start:.9e} {initial:.6f} {start+edge:.9e} {levels[0]:.6f}"]
    for i in range(1, len(levels)):
        pts.append(f"{t_edges[i]:.9e} {levels[i-1]:.6f} {t_edges[i] + edge:.9e} {levels[i]:.6f}")
    return "pwl(" + " ".join(pts) + ")"


# Each unit follows the same nominal history and extends just its last phase.
FORCED = {f"settle_{k}_p{phase}": (k, phase)
          for k in range(NRST, NRST + len(SEQ)) for phase in (1, 2)}


def settle_deck(name, *, reltol=5e-5):
    k, phase = FORCED[name]
    seq = [(+1, -1)] * NRST + SEQ
    # In phase two, the next input transition falls BEFORE the 110 ns read.
    # Keep it in the stopped history. Freeze all sources after evaluation.
    inputs = seq[:k + phase]
    decisions = seq[:k + 1]
    # Input changes during phase 2; the forced latch decision arrives just
    # after phase one rises, before reference acquisition.
    vin_t = [0] + [d.T0 + (i - 0.5) * d.T + 50e-9 for i in range(1, len(inputs))]
    y_t = [0] + [d.T0 + i * d.T + 6e-9 for i in range(1, len(decisions))]
    vp = pwl([0.6 + s * VPK / 2 for s, _ in inputs], vin_t, startup=(0.6, 20e-9))
    vn = pwl([0.6 - s * VPK / 2 for s, _ in inputs], vin_t, startup=(0.6, 20e-9))
    y = pwl([1.2 if yy > 0 else 0.0 for _, yy in decisions], y_t, startup=(1.2, 2e-9))
    yb = pwl([0.0 if yy > 0 else 1.2 for _, yy in decisions], y_t, startup=(0.0, 2e-9))
    nodes = []
    for side in "pn":
        nodes += [f"v(x.{k}{side})" for k in ("t1", "bi", "bd", "t2", "bs", "be", "s1", "s2")]
    nodes += [f"v(o{k})" for k in ("1p", "1n", "2p", "2n")]
    nodes += ["v(p1e)", "v(p2e)", "v(vinp)", "v(vinn)", "v(y)"]
    nodes += ["v(x.td1p)", "v(x.td1n)", "v(p1)", "v(p1b)", "v(p1eb)", "v(p2)", "v(p2b)", "v(p2eb)"]
    rst_end = d.T0 + NRST * d.T - 100e-9
    rise = d.T0 + k * d.T
    stop = rise + (phase-1) * d.T / 2 + 425e-9
    # Complete k regular pulses. The final rising edge is either held
    # high (p1), or is a complete regular pulse followed by low (p2).
    pulses = k + (phase == 2)
    hold = f"pwl(0 0 {rise:.15e} 0 {rise+0.2e-9:.15e} 1.2)" if phase == 1 else "0"
    body = [f"save {' '.join(nodes)}", f"tran 1n {stop:.15e} {(k-1)*d.T:.15e} 1n"]
    body += d.complete_transient(stop)
    body += ["set wr_singlescale", f"wrdata {name}.txt {' '.join(nodes)}"]
    return (d.header(f"{name}: forced nominal transfer, extended phase {phase}")
            + d.sources(vp, vn)
            + f"Vclk clk hold pulse(0 1.2 {d.T0:g} 0.2n 0.2n {d.T/2-0.2e-9:.12e} {d.T:.12e} {pulses})\n"
            + f"Vhold hold 0 {hold}\n"
            + f"Vrst rst 0 pwl(0 1.2 {rst_end:.9e} 1.2 {rst_end + 1e-9:.9e} 0)\n"
            + f"Vy y 0 {y}\nVyb yb 0 {yb}\n"
            + "XB vbn vbp vref1 vbpc vbnc ibcmp vdd 0 bias\n"
            + "XCK clk p1e p1eb p1 p1b p2e p2eb p2 p2b vdd 0 clkgen\n"
            + "X vinp vinn vrefp vrefn vcm rst y yb p1e p1eb p1 p1b p2e p2eb p2 p2b"
              " o1p o1n o2p o2n vbn vbp vref1 vbpc vbnc vdd 0 sd2_loop\n"
            # The comparator loads o2 and kicks it at the latch clock. Its
            # outputs stay open so the DAC sequence remains forced.
            + "XCMP o2p o2n p1 ibcmp latch latchb vdd 0 comparator\n"
            + d.reset_nodeset("x.", "", "latch")
            + f".option method=gear reltol={reltol:g} vntol=1e-9 abstol=1e-13 chgtol=1e-16\n"
            + d.control("\n".join(body)))


def clock_deck():
    """Full modulator at 4.096 MHz: switch-gate waveforms for non-overlap."""
    # Solve the initial operating point at common mode, then apply the
    # differential input while the integrators are still in reset.
    vp = pwl([0.65], [0], startup=(0.6, 20e-9))
    vn = pwl([0.55], [0], startup=(0.6, 20e-9))
    nodes = [f"v(x.{k})" for k in ("p1e", "p1eb", "p1", "p1b", "p2e", "p2eb", "p2", "p2b")]
    nodes += ["v(x.xl.hi)", "v(x.xl.hib)", "v(x.xl.lo)", "v(x.xl.lob)", "v(clk)", "i(vdd)"]
    nodes += [f"v(x.xl.{gate})" for gate in ("hi1", "hib1", "lo1", "lob1")]
    body = [f"save {' '.join(nodes)}", f"tran 0.5n {24 * d.T:.12e} 0 0.25n"]
    body += d.complete_transient(24 * d.T)
    body += ["set wr_singlescale", "option numdgt=8", f"wrdata clock.txt {' '.join(nodes)}"]
    return (d.header("clock bench: full modulator at 4.096 MHz")
            + d.sources(vp, vn)
            + f"Vclk clk 0 pulse(0 1.2 {d.T0:g} 0.2n 0.2n {d.T / 2 - 0.2e-9:.9e} {d.T:.12e})\n"
            + f"Vrst rst 0 pwl(0 1.2 {d.RST_END:g} 1.2 {d.RST_END + 1e-9:.9e} 0)\n"
            + "X vinp vinn vrefp vrefn vcm clk rst dout doutb vdd 0 sd2_modulator\n"
            + d.reset_nodeset("x.xl.", "x.")
            + ".option method=gear reltol=1e-3\n"
            + d.control("\n".join(body)))


def static_deck(stage=1):
    """Diagnostic DC transfer of one amplifier.

    The switched-capacitor CMFB
    cannot run in a DC sweep, so both loops are replaced by ideal continuous
    equivalents (gain 1 from sensed common mode to the control node).
    """
    name = "static" if stage == 1 else "static2"
    ota = "ota" if stage == 1 else "ota2"
    body = ["set wr_singlescale", "option numdgt=12", # sweep outwards from balance: continuation converges from there
            "dc Vs 0 0.55 0.005",
            f"wrdata {name}.txt v(outp) v(outn) v(inp) v(inn) v(x1p) v(x1n)",
            "dc Vs 0 -0.55 -0.005",
            "set appendwrite",
            f"wrdata {name}.txt v(outp) v(outn) v(inp) v(inn) v(x1p) v(x1n)"]
    return (d.header(f"static bench: stage {stage} amplifier gain versus output")
            + f"""Vdd vdd 0 1.2
XB vbn vbp vref1 vbpc vbnc ibc vdd 0 bias
XO inp inn outp outn x1p x1n c1 c2 vbn vbp vbpc vbnc vdd 0 {ota}
B1 c1 0 v=v(vbn)+((v(x1p)+v(x1n))/2-v(vref1))
B2 c2 0 v=v(vbn)+((v(outp)+v(outn))/2-0.6)
* inverting closed loop around VCM: the sweep moves the output
.nodeset v(outp)=0.6 v(outn)=0.6 v(inp)=0.6 v(inn)=0.6 v(x1p)=0.75 v(x1n)=0.75 v(c1)=0.35 v(c2)=0.35
Vs s 0 0
Esp sp 0 vol='0.6+v(s)/2'
Esn sn 0 vol='0.6-v(s)/2'
R1 sp inn 1meg
R2 sn inp 1meg
R3 outp inn 1meg
R4 outn inp 1meg
"""
            + ".option reltol=1e-5 vntol=1e-8 abstol=1e-13 itl1=500\n"
            + d.control("\n".join(body)))


def main(build):
    build.mkdir(parents=True, exist_ok=True)
    shutil.copy(d.NETLIST, build / d.NETLIST.name)
    for name in (*loaded.REQUIRED_STOPS, *loaded.RANGES):
        (build / f"{name}.spice").write_text(loaded.deck(name))
    for name in FORCED:
        (build / f"{name}.spice").write_text(settle_deck(name))
    for name, text in (("clock", clock_deck()),
                       ("static", static_deck()), ("static2", static_deck(2))):
        (build / f"{name}.spice").write_text(text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=pathlib.Path)
    parser.add_argument("--sweep-stop", nargs=2, metavar=("CASE", "CLOCK"),
                        help="generate a stopped transfer on the continuous sweep's solver grid")
    parser.add_argument("--refine-edges", action="store_true", help="match a refined-grid sweep stop")
    args = parser.parse_args()
    if args.sweep_stop:
        case, clock_text = args.sweep_stop
        if case not in d.CASES:
            parser.error(f"unknown nominal sweep {case}")
        try:
            clock = int(clock_text)
            text = loaded.sweep_stop(case, clock, refine_edges=args.refine_edges)
        except ValueError as error:
            parser.error(str(error))
        args.build.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(d.NETLIST, args.build / d.NETLIST.name)
        (args.build / f"stop_{case}_{clock}.spice").write_text(text)
    elif args.refine_edges:
        parser.error("--refine-edges requires --sweep-stop")
    else:
        main(args.build.resolve())
