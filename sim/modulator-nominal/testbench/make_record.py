#!/usr/bin/env python3
"""Publish verified nominal runs. Use --sweep DIR or --benches-only."""

import argparse
import gzip
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

import analyze_benches
import analyze_settle
import analyze_sweeps
import decks as d
import evidence
import loaded
from run_local import sha

EXP = d.ROOT / "sim" / "modulator-nominal"


def git(*args):
    return subprocess.run(["git", "-C", str(d.ROOT), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def gz(src, dst):
    dst.write_bytes(gzip.compress(src.read_bytes(), mtime=0))


# A sweep's held demand and its stopped replay use different solver tolerances.
DEMAND_MATCH = 0.01


def uncovered_transfers(sweeps, stops):
    """Smallest sweep transfers that no stopped measurement reaches.

    For each stage, take the smallest demand over all sweeps. It is covered by
    a stop with a demand no larger, or by the stop of that same case and clock
    with matching DAC history and held demand.
    """
    out = []
    for stage in (1, 2):
        found = [(abs(r[key]["step_v"]), name, r[key]) for name, r in sweeps.items()
                 if (key := f"int{stage}_smallest_all") in r]
        if not found:
            continue
        demand, name, row = min(found, key=lambda item: item[:2])
        measured = [s for s in stops if s["stage"] == stage]
        same = any(s["case"] == f"stop_{name}_{row['clock']}" and s["clock"] == row["clock"]
                   and s["y"] == row["y"] and s["previous_y"] == row["previous_y"]
                   and abs(s["step_v"] - row["step_v"]) <= DEMAND_MATCH * demand
                   for s in measured)
        if not same and not any(abs(s["step_v"]) <= demand for s in measured):
            out.append(dict(stage=stage, stop=f"stop_{name}_{row['clock']}", **row))
    return out


def render(prov, settle, clock, static, sweeps, replay, ranges, stops):
    """The human-readable record with pass/fail against the nominal bounds."""
    top = lambda key: max(r[key] for r in sweeps.values())
    low = lambda key: min(r[key] for r in sweeps.values())
    ok = lambda cond: "pass" if cond else "**FAIL**"
    acq = max((settle[f"acquisition_{c}"] for c in ("Cin", "Cdac1", "Cs2", "Cdac2")),
              key=lambda r: r["ppm"])
    rows = []
    gap = min(clock["min_gap_p1_to_p2_ns"], clock["min_gap_p2_to_p1_ns"])
    rows.append(("Positive non-overlap at the switch gates", "> 0, no overlap",
                 f"shortest gap {gap:.2f} ns", ok(gap > 0 and not clock["overlap_samples"]
                                                  and not clock.get("dac_selector_overlap_samples", 0))))
    # Only the slow-clock forced bench measures acquisition, so it can fail the
    # bound but cannot demonstrate it at the nominal clock.
    rows.append(("Acquisition residual, 110 ns (forced bench, slow clock)", "<= 10 ppm",
                 f"{acq['ppm']:.2f} ppm", "incomplete" if acq["ppm"] <= 10 else ok(False)))
    missing = prov.get("unmeasured_benches", [])
    missing_stops = set(missing).intersection(loaded.STOPS)
    uncovered = uncovered_transfers(sweeps, stops)
    def component_grade(passed, stage=None):
        open_stage = any(stage in (None, u["stage"]) for u in uncovered)
        return "incomplete" if (missing_stops or open_stage) and passed else ok(passed)
    directions = {r["y"] for r in stops if r["dac_reversal"]}
    rows.append(("Nominal-clock DAC reversals", "both polarities",
                 ", ".join(f"{v:+d}" for v in sorted(directions)) or "unmeasured",
                 component_grade(directions == {-1, 1}) if not missing_stops else "incomplete"))
    for s in (1, 2):
        r = settle[f"dynamic_int{s}"]
        rows.append((f"Stage {s} dynamic residual, 10 + 100 ns", "<= 10 ppm",
                     f"{r['ppm']:.2f} ppm", component_grade(r["ppm"] <= 10, s)))
        r = settle[f"finite_gain_int{s}"]
        rows.append((f"Stage {s} finite-gain error", "<= 50 ppm",
                     f"{r['ppm']:.1f} ppm", component_grade(r["ppm"] <= 50, s)))
    for u in uncovered:
        rows.append((f"Stage {u['stage']} limiting sweep transfer has a stopped measurement",
                     f"`{u['stop']}`, DAC {u['previous_y']:+d} / {u['y']:+d}",
                     f"unmeasured at {u['step_v']*1e6:+.2f} uV", "incomplete"))
    for s in (1, 2):
        if set(missing).intersection(loaded.RANGES):
            rows.append((f"Stage {s} loaded range", "both polarities", "incomplete walks", "unmeasured"))
            continue
        rng = loaded.loaded_range(ranges, s)
        rows.append((f"Stage {s} loaded range demonstrated on both polarities",
                     f"transfer <= {loaded.TRANSFER_PPM} ppm of each walk step, CM +/- 50 mV",
                     f"+/-{rng:.4f} V", ok(rng > 0)))
        if sweeps:
            peak = max(top(f"int{s}_peak_wave_v"), top(f"startup_int{s}_peak_v"),
                       settle[f"peak_int{s}_v"])
            # Bound the aggregate error independently in every sweep. The 70 ppm
            # full-step screen includes acquisition, dynamic and finite-gain terms.
            max_step = (1.65*d.D/8 if s == 1 else 0.5*loaded.loaded_range(ranges, 1) + d.D/8)
            resid = top(f"int{s}_resid_max_uv")
            bound = loaded.TRANSFER_PPM * max_step
            rows.append((f"Stage {s} loaded charge transfer and overload (including startup)",
                         f"peak <= {rng:.4f} V, residual <= {bound:.2f} uV",
                         f"{peak:.4f} V, {resid:.2f} uV", ok(rng > 0 and peak <= rng and resid <= bound)))
    if sweeps:
        cm = max(max(abs(top(f"cm{s}_max_v") - 0.6), abs(low(f"cm{s}_min_v") - 0.6))
                 for s in (1, 2))
        rows.append(("Sampled common mode", "0.600 V +/- 50 mV", f"{cm*1e3:.1f} mV error",
                     ok(cm <= loaded.CM_LIMIT)))
        words = ", ".join(f"{k} {v['settled_mean']:+.0f}" for k, v in replay.items())
        rows.append(("RTL replay, FIR reference, valid timing and polarity", "exact match",
                     f"settled mean {words}", "pass"))
    else:
        rows.append(("Continuous stimulus sweeps and RTL replay", "full nominal record",
                     "outside this bench-only run", "unmeasured"))

    L = [f"# {prov['record']}", "",
         "Nominal schematic smoke of the second-order modulator. **One PVT tuple; "
         "schematic only; no noise, mismatch or parasitics.** It is not SNDR, ENOB, "
         "dynamic-range or power-qualification evidence.", "",
         "## Provenance", ""]
    L += [f"- {k}: `{json.dumps(v)}`" for k, v in prov.items() if k != "record"]
    L += ["", "## Results against the nominal bounds", "",
          "| Check | Bound | Measured | Result |", "|---|---|---|---|"]
    L += [f"| {a} | {b} | {c} | {e} |" for a, b, c, e in rows]
    L += ["", "## Limiting steps (forced acquisition and nominal-clock stopped transfers)", "",
          "| Quantity | Step | Error | ppm | Bench / clock / phase | y | DAC reversal |",
          "|---|---:|---:|---:|---|---:|---|"]
    for key, r in settle.items():
        if isinstance(r, dict):
            L.append(f"| {key} | {r['step_v']:+.5f} V | {r['error_v'] * 1e6:+.3f} uV | "
                     f"{r['ppm']:.2f} | {r['case']} / {r['clock']} / {r['phase']} | {r['y']:+d} | "
                     f"{'yes' if r['dac_reversal'] else 'no'} |")
    if stops:
        L += ["", "### Stopped phase-two transfers", "",
              "| Case | Stage | Previous / current DAC | Demanded mV | Dynamic ppm | Finite-gain ppm |",
              "|---|---:|---|---:|---:|---:|"]
        for r in stops:
            absolute = abs(r["step_v"])
            def relative(key):
                if absolute == 0:
                    return "zero demand"
                return f"{abs(r[key])*1e6/absolute:.2f}"
            L.append(f"| {r['case']} | {r['stage']} | {r['previous_y']:+d} / {r['y']:+d} | "
                     f"{r['step_v']*1000:+.4f} | {relative('res_v')} | {relative('gainerr_v')} |")
    L += ["", "Phase start is the measured rising edge of p1e or p2e. "
          "The evaluation and reference are 110 ns and 400 ns after that edge. "
          "The OTA component limits use each demanded step. Acquisition uses a full "
          "step on the same capacitor (DR-0001).", "",
          "The range walk uses the physical latch load and switched common-mode feedback. "
          "Each polarity starts from reset. The first failed transfer or common-mode "
          "check ends the demonstrated interval. The static sweep is diagnostic.", "",
          "## Clock and supply (4.096 MHz bench)", ""]
    L += [f"- {k}: {v if isinstance(v, int) else round(v, 3)}" for k, v in clock.items()]
    L += ["", "`vdd_current_ma` is the modulator's VDD current only. It excludes the "
          "ideal reference and input sources and the decimator, so it is not the "
          "combined-power figure.", "", "## Static amplifier gain", ""]
    L += [f"- {k}: {round(v, 3)}" for k, v in static.items()]
    if sweeps:
        L += ["", "## Stimulus sweeps (loaded waveforms)", "",
              "Peaks are differential volts over the whole waveform; u and y are means "
              "after reset.", "",
              "| Case | mean u | mean y | x1 peak | x2 peak | startup x1 / x2 | "
              "residual max x1 / x2 (uV) |", "|---|---:|---:|---:|---:|---|---|"]
        for n, r in sweeps.items():
            L.append(f"| {n} | {r['mean_u']:+.3f} | {r['mean_y']:+.3f} | "
                     f"{r['int1_peak_wave_v']:.3f} | {r['int2_peak_wave_v']:.3f} | "
                     f"{r['startup_int1_peak_v']:.3f} / {r['startup_int2_peak_v']:.3f} | "
                     f"{r['int1_resid_max_uv']:.1f} / {r['int2_resid_max_uv']:.1f} |")
        L += ["", "### Smallest acquired-charge steps in each trajectory", "",
              "| Case | Stage | Step (µV) | Clock | Previous / current DAC |",
              "|---|---:|---:|---:|---|"]
        for name, result in sweeps.items():
            for stage in (1, 2):
                row = result.get(f"int{stage}_smallest_all")
                if row:
                    L.append(f"| {name} | {stage} | {row['step_v']*1e6:+.3f} | "
                             f"{row['clock']} | {row['previous_y']:+d} / {row['y']:+d} |")
        L += ["", "## OTA pin extrema over all sweep cases (V)", "",
                  "| Pin | startup min / max | run min / max |", "|---|---|---|"]
        for p in d.PINS:
            L.append(f"| {p} | {low(f'start_{p}_min_v'):.3f} / {top(f'start_{p}_max_v'):.3f} | "
                         f"{low(f'run_{p}_min_v'):.3f} / {top(f'run_{p}_max_v'):.3f} |")
        L += ["", "`s*` are amplifier input pins, `o*` output pins. Startup covers reset and "
              "the first 8 clocks after release. Device terminal stresses are not graded here.",
              "", f"Raw evidence: `corners/{prov['record']}/`. Replay commands: "
              "[testbench README](../README.md).", ""]
    failed = [r[0] for r in rows if r[3] in ("**FAIL**", "incomplete")]
    return "\n".join(L), failed


def main(bench, sweep=None):
    units, reference, run_info = evidence.verify_runs(bench, sweep)
    generator = d.ROOT / "design/gen_netlist.py"
    subprocess.run([sys.executable, str(generator), "--check"], check=True)
    now = datetime.now(timezone.utc)
    head = git("rev-parse", "HEAD")
    rid = f"{now:%Y%m%d-%H%M%S}-{head[:7]}"
    rows = analyze_settle.analyze(units["settle"] / "settle.txt")
    stops = [r for n in units if n.startswith("stop_")
             for r in loaded.trace(n, units[n]/f"{n}.txt")]
    ranges = [r for n in loaded.RANGES if n in units for r in loaded.trace(n, units[n]/f"{n}.txt")]
    settle = analyze_settle.summary(rows, stops)
    clock = analyze_benches.clock(units["clock"]/"clock.txt")
    static = {f"stage{stage}_{key}": value
              for stage, name in ((1, "static"), (2, "static2"))
              for key, value in analyze_benches.static(units[name]/f"{name}.txt").items()}
    prov = dict(record=rid, utc=now.isoformat(), analysis_commit=head, netlist_generator_sha256=sha(generator), **run_info,
                scope="full" if sweep else "benches only",
                tuple=dict(mos="mos_tt", mim="cap_typ", res="res_typ", temp_c=27,
                           vdda_v=d.VDD, vddd_v=d.VDD, fclk_hz=d.FCLK))
    sweeps, replay = {}, {}
    with tempfile.TemporaryDirectory(dir=EXP) as scratch:
        out = pathlib.Path(scratch)/rid
        out.mkdir()
        shutil.copyfile(reference, out/d.NETLIST.name)
        for name, unit in units.items():
            shutil.copyfile(unit/f"{name}.spice", out/f"{name}.spice")
            gz(unit/"stdout.bin", out/f"{name}.log.gz")
            if (unit/"run.json").exists():
                shutil.copyfile(unit/"run.json", out/f"{name}.run.json")
            if name in d.CASES:
                sweeps[name], bits = analyze_sweeps.case(unit)
                for f in ("samples", "held", "extrema"):
                    gz(unit/f"{f}.txt", out/f"{name}.{f}.txt.gz")
                if name in ("dc_p50", "dc_m50"):
                    first = int(round(d.RST_END/d.T)) + 1
                    (out/f"bits_{name}.txt").write_text("".join(f"{b}\n" for b in bits[first:]))
            else:
                gz(unit/f"{name}.txt", out/f"{name}.txt.gz")
        if sweep:
            if (sweep/"short.report.json").exists():
                for fname in ("short.report.json", "short.request.json"):
                    shutil.copyfile(sweep/fname, out/fname)
            subprocess.run([sys.executable, str(d.ROOT/"verification/replay_circuit.py"),
                            str(out), str(out/"replay.json")], check=True)
            replay = json.loads((out/"replay.json").read_text())
            prov["rtl_sha256"] = sha(d.ROOT/"rtl/sinc3_decimator.v")
        for file, data in (("provenance", prov), ("settle", dict(summary=settle, phases=rows, stops=stops)),
                           ("benches", dict(clock=clock, static=static, range_walk=ranges)), ("sweeps", sweeps)):
            (out/f"{file}.json").write_text(json.dumps(data, indent=1, allow_nan=False) + "\n")
        report, failed = render(prov, settle, clock, static, sweeps, replay, ranges, stops)
        out.rename(EXP/"corners"/rid)
        (EXP/"records"/f"{rid}.md").write_text(report)
    print(rid, "failed or incomplete:", failed)
    return bool(failed or run_info["unmeasured_benches"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bench", type=pathlib.Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--sweep", type=pathlib.Path, help="sweep root containing out-short and out-long")
    mode.add_argument("--benches-only", action="store_true", help="publish a partial bench record")
    args = parser.parse_args()
    sys.exit(main(args.bench, args.sweep))
