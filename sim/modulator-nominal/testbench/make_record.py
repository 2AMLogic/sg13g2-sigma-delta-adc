#!/usr/bin/env python3
"""Publish verified nominal runs. Use --sweep DIR or --benches-only."""

import argparse
import gzip
import hashlib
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
import benches
import check_prefixes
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
    """Require a stopped replay of each stage's limiting signed transfer."""
    # The four fixed DC decks are stops of the corresponding 0.65 D sweeps.
    aliases = {name: f"stop_dc_{'p' if sign > 0 else 'm'}65_{clock}"
               for name, (sign, clock) in loaded.STOPS.items()}
    out = []
    for stage in (1, 2):
        key = f"int{stage}_smallest_all"
        demands = [(name, r[key]) for name, r in sweeps.items() if key in r]
        if not demands:
            continue
        minimum = min(abs(row["step_v"]) for _, row in demands)
        for case, row in demands:
            if abs(row["step_v"]) != minimum:
                continue
            stop_name = f"stop_{case}_{row['clock']}"
            if not any(s["stage"] == stage and aliases.get(s["case"], s["case"]) == stop_name
                       and s["clock"] == row["clock"]
                       and s["y"] == row["y"] and s["previous_y"] == row["previous_y"]
                       and abs(s["step_v"] - row["step_v"]) <= DEMAND_MATCH * minimum
                       for s in stops):
                out.append(dict(stage=stage, stop=stop_name, **row))
    return out


def ppm_bound(label, limit, measurements, complete):
    if not measurements:
        return (label, f"<= {limit} ppm", "unmeasured", "incomplete")
    worst = max(measurements, key=lambda r: r["ppm"])
    value = f"{worst['ppm']:.2f} ppm ({worst['case']}, clock {worst['clock']})"
    grade = "pass" if complete else "incomplete"
    return (label, f"<= {limit} ppm", value, "**FAIL**" if worst["ppm"] > limit else grade)


def forced_clock(clocks):
    if any(name in clocks for name in benches.FORCED):
        rates = {clocks.get(name) for name in benches.FORCED}
        return rates.pop() if len(rates) == 1 else None
    return clocks.get("settle")  # single-unit historical records


def settling_bounds(forced, sweeps, stops, clocks):
    """Grade only measurements at the nominal source clock, keeping gaps visible."""
    forced_is_nominal = forced_clock(clocks) == d.FCLK
    nominal_stops = [s for s in stops if clocks.get(s["case"]) == d.FCLK]
    nominal_sweeps = {n: r for n, r in sweeps.items() if clocks.get(n) == d.FCLK}
    uncovered = uncovered_transfers(nominal_sweeps, nominal_stops)
    caps = ("Cin", "Cdac1", "Cs2", "Cdac2")
    keys = [f"{kind}_{c}" for kind in ("acquisition", "source_acquisition") for c in caps]
    acquisition = [forced[k] for k in keys if k in forced] if forced_is_nominal else []
    rows = [ppm_bound("Acquisition residual, 110 ns", 10, acquisition,
                      forced_is_nominal and len(acquisition) == len(keys))]
    directions = {r["y"] for r in nominal_stops if r["dac_reversal"]}
    rows.append(("Nominal-clock DAC reversals", "both polarities",
                 ", ".join(f"{v:+d}" for v in sorted(directions)) or "unmeasured",
                 "pass" if directions == {-1, 1} else "incomplete"))
    for stage in (1, 2):
        measured = [r for r in nominal_stops if r["stage"] == stage]
        complete = (forced_is_nominal and set(loaded.REQUIRED_STOPS) <= {r["case"] for r in measured}
                    and {r["y"] for r in measured if r["dac_reversal"]} == {-1, 1}
                    and all(f"int{stage}_smallest_all" in nominal_sweeps.get(n, {}) for n in d.CASES)
                    and all(u["stage"] != stage for u in uncovered))
        for metric, error, label, limit in (("dynamic", "res_v", "dynamic residual, 10 + 100 ns", 10),
                                            ("finite_gain", "gainerr_v", "finite-gain error", 50)):
            scores = [forced[f"{metric}_int{stage}"]] if forced_is_nominal else []
            if measured:
                scores.append(analyze_settle.worst(measured, "step_v", error))
            rows.append(ppm_bound(f"Stage {stage} {label}", limit, scores, complete))
    for u in uncovered:
        rows.append((f"Stage {u['stage']} limiting sweep transfer has a stopped measurement",
                     f"`{u['stop']}`, DAC {u['previous_y']:+d} / {u['y']:+d}",
                     f"unmeasured at {u['step_v']*1e6:+.2f} uV", "incomplete"))
    return rows


def render(prov, settle, clock, static, sweeps, replay, ranges, stops, *, replay_exit=0, precision=None):
    """The human-readable record with pass/fail against the nominal bounds."""
    top = lambda key: max(r[key] for r in sweeps.values())
    low = lambda key: min(r[key] for r in sweeps.values())
    ok = lambda cond: "pass" if cond else "**FAIL**"
    clocks = prov.get("bench_fclk_hz", {})
    rows = []
    gap = min(clock["min_gap_p1_to_p2_ns"], clock["min_gap_p2_to_p1_ns"])
    rows.append(("Positive non-overlap at the switch gates", "> 0, no overlap",
                 f"shortest gap {gap:.2f} ns", ok(gap > 0 and not clock["overlap_ns"]
                                                  and not clock["dac_selector_overlap_ns"])))
    rows.extend(settling_bounds(settle, sweeps, stops, clocks))
    missing = prov.get("unmeasured_benches", [])
    absent_cases = set(missing).intersection(d.CASES)

    def sweep_grade(passed):
        return "incomplete" if passed and absent_cases else ok(passed)

    for s in (1, 2):
        if set(missing).intersection(loaded.RANGES):
            rows.append((f"Stage {s} loaded range", "both polarities", "incomplete walks", "unmeasured"))
            continue
        lower, upper = loaded.range_limits(ranges, s)
        rng = min(-lower, upper)
        rows.append((f"Stage {s} loaded range demonstrated on both polarities",
                     f"transfer <= {loaded.TRANSFER_PPM} ppm of each walk step, CM +/- 50 mV",
                     f"{lower:+.4f} to {upper:+.4f} V", ok(rng > 0)))
        if sweeps:
            if all(f"start_d{s}_min_v" in r for r in sweeps.values()):
                lo = min(low(f"start_d{s}_min_v"), low(f"run_d{s}_min_v"))
                hi = max(top(f"start_d{s}_max_v"), top(f"run_d{s}_max_v"))
            else:
                # Earlier records retained only the absolute differential peak.
                hi = max(top(f"int{s}_peak_wave_v"), top(f"startup_int{s}_peak_v"))
                lo = -hi
            if forced_clock(clocks) == d.FCLK:
                lo = min(lo, settle.get(f"min_int{s}_v", -settle[f"peak_int{s}_v"]))
                hi = max(hi, settle.get(f"max_int{s}_v", settle[f"peak_int{s}_v"]))
            # Bound the aggregate error independently in every sweep. The 70 ppm
            # full-step screen includes acquisition, dynamic and finite-gain terms.
            max_step = (1.65*d.D/8 if s == 1 else 0.5*loaded.loaded_range(ranges, 1) + d.D/8)
            resid = top(f"int{s}_resid_max_uv")
            bound = loaded.TRANSFER_PPM * max_step
            rows.append((f"Stage {s} loaded charge transfer and overload (including startup)",
                         f"{lower:+.4f} to {upper:+.4f} V, residual <= {bound:.2f} uV",
                         f"{lo:+.4f} to {hi:+.4f} V, {resid:.2f} uV",
                         sweep_grade(rng > 0 and lower <= lo <= hi <= upper and resid <= bound)))
    if sweeps:
        scores = [(r[f"acq_{c}_ppm"], n, c) for n, r in sweeps.items()
                  for c in d.PLATES if f"acq_{c}_ppm" in r]
        if len(scores) == len(sweeps) * len(d.PLATES):
            worst_ppm, name, cap = max(scores)
            definite = max(sweeps[n].get("acq_input1_min_ppm", ppm) if c == "input1" else ppm
                           for ppm, n, c in scores)
            grade = "incomplete" if definite <= 10 < worst_ppm else sweep_grade(worst_ppm <= 10)
            result = (f"up to {worst_ppm:.2f} ppm ({name}, {cap}), at least {definite:.2f} ppm", grade)
        else:
            result = ("unmeasured", "incomplete")
        rows.append(("Sweep acquisition against the driven sources", "<= 10 ppm of a full step", *result))
        cm = max(max(abs(top(f"cm{s}_max_v") - 0.6), abs(low(f"cm{s}_min_v") - 0.6))
                 for s in (1, 2))
        rows.append(("Sampled common mode", "0.600 V +/- 50 mV", f"{cm*1e3:.1f} mV error",
                     sweep_grade(cm <= loaded.CM_LIMIT)))
        if replay_exit:
            log = f"../corners/{prov['record']}/replay.log"
            replay_result = f"exit status {replay_exit}, [Icarus transcript]({log})"
        else:
            words = ", ".join(f"{k} {v['settled_mean']:+.0f}" for k, v in replay.items())
            replay_result = f"settled mean {words}"
        rows.append(("RTL replay, FIR reference, valid timing and polarity", "exact match",
                     replay_result, ok(replay_exit == 0)))
    else:
        rows.append(("Continuous stimulus sweeps and RTL replay", "full nominal record",
                     "outside this bench-only run", "unmeasured"))

    if precision:
        for name, result in precision.items():
            values = result["capacitors"]
            if all("tight_plus_change_ppm" in v for v in values.values()):
                worst, cap = max((v["tight_plus_change_ppm"], c) for c, v in values.items())
                measured = f"{worst:.2f} ppm ({cap})"
            else:
                measured = f"unpaired histories, differing DAC clocks {result['differing_latch_clocks']}"
            grade = "**FAIL**" if result["grade"] == "fail" else result["grade"]
            rows.append((f"{name} numerical convergence", "tight error + observed change <= 10 ppm",
                         measured, grade))
    elif sweeps:
        rows.append(("Numerical convergence in the two 48-clock prefixes", "10 ppm acquisition budget",
                     "unmeasured", "incomplete"))

    if absent_cases:
        rows.append(("Continuous sweep coverage", "all 12 cases",
                     "missing " + ", ".join(sorted(absent_cases)), "incomplete"))
    L = [f"# {prov['record']}", "",
         "Nominal schematic smoke of the second-order modulator. **One PVT tuple; "
         "schematic only; no noise, mismatch or parasitics.** It is not SNDR, ENOB, "
         "dynamic-range or power-qualification evidence.", "",
         "## Provenance", ""]
    L += [f"- {k}: `{json.dumps(v)}`" for k, v in prov.items() if k != "record"]
    L += ["", "## Results against the 4.096 MHz nominal bounds", "",
          "Acquisition requires a nominal forced full step. The OTA limits also require both DAC "
          "reversals, the four DC stops and the limiting stopped transfer from the full sweeps. "
          "A measured excess fails even when other transfers are outstanding.", "",
          "| Check | Bound | Measured | Result |", "|---|---|---|---|"]
    L += [f"| {a} | {b} | {c} | {e} |" for a, b, c, e in rows]
    rate = forced_clock(clocks)
    rate_text = f"{rate/1e6:g} MHz" if rate is not None else "source clock unrecorded"
    L += ["", f"## Forced-step measurements ({rate_text})", "",
          "| Quantity | Step | Error | ppm | Bench / clock / phase | y | DAC reversal |",
          "|---|---:|---:|---:|---|---:|---|"]
    for key, r in settle.items():
        if isinstance(r, dict):
            L.append(f"| {key} | {r['step_v']:+.5f} V | {r['error_v'] * 1e6:+.3f} uV | "
                     f"{r['ppm']:.2f} | {r['case']} / {r['clock']} / {r['phase']} | {r['y']:+d} | "
                     f"{'yes' if r['dac_reversal'] else 'no'} |")
    if stops:
        L += ["", "## Stopped phase-two transfers", "",
              "| Case | Source clock (MHz) | Stage | Previous / current DAC | Demanded mV | Dynamic ppm | Finite-gain ppm |",
              "|---|---:|---:|---|---:|---:|---:|"]
        for r in stops:
            absolute = abs(r["step_v"])
            def relative(key):
                if absolute == 0:
                    return "zero demand"
                return f"{abs(r[key])*1e6/absolute:.2f}"
            rate = clocks.get(r["case"])
            mhz = f"{rate/1e6:g}" if rate is not None else "unrecorded"
            L.append(f"| {r['case']} | {mhz} | {r['stage']} | {r['previous_y']:+d} / {r['y']:+d} | "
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
        L += ["", "## OTA pin extrema over the recorded sweep cases (V)", "",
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


def write_bitstream(path, bits):
    """Bind the replay input to the latch samples extracted from a verified run."""
    first = int(round(d.RST_END/d.T)) + 1
    data = "".join(f"{b}\n" for b in bits[first:]).encode("ascii")
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def write_provenance_and_replay(out, prov, bit_hashes):
    """Stage the verified identity and keep the replay transcript even on failure."""
    (out/"provenance.json").write_text(json.dumps(prov, indent=1, allow_nan=False) + "\n")
    if prov["scope"] == "benches only":
        return {}, 0
    manifest = {"record": prov["record"], "netlist_sha256": prov["netlist_sha256"],
                "bitstream_sha256": bit_hashes}
    (out/"bitstreams.json").write_text(json.dumps(manifest, indent=2) + "\n")
    report = out/"replay.json"
    with (out/"replay.log").open("wb") as log:
        result = subprocess.run([sys.executable, str(d.ROOT/"verification/replay_circuit.py"),
                                 str(out), str(report)], stdout=log, stderr=subprocess.STDOUT)
    if result.returncode:
        return {}, result.returncode
    return json.loads(report.read_text()), 0


def main(bench, sweep=None, *, partial_sweep=False, prefixes=None):
    units, reference, run_info = evidence.verify_runs(bench, sweep, partial_sweep=partial_sweep)
    precision = check_prefixes.compare(prefixes) if prefixes else None
    generator = d.ROOT / "design/gen_netlist.py"
    subprocess.run([sys.executable, str(generator), "--check"], check=True)
    now = datetime.now(timezone.utc)
    head = git("rev-parse", "HEAD")
    rid = f"{now:%Y%m%d-%H%M%S}-{head[:7]}"
    rows = [row for name in benches.FORCED
            for row in analyze_settle.analyze(units[name] / f"{name}.txt")]
    stops = [r for n in units if n.startswith("stop_")
             for r in loaded.trace(n, units[n]/f"{n}.txt")]
    ranges = [r for n in loaded.RANGES if n in units for r in loaded.trace(n, units[n]/f"{n}.txt")]
    settle = analyze_settle.summary(rows)
    clock = analyze_benches.clock(units["clock"]/"clock.txt")
    static = {f"stage{stage}_{key}": value
              for stage, name in ((1, "static"), (2, "static2"))
              for key, value in analyze_benches.static(units[name]/f"{name}.txt").items()}
    prov = dict(record=rid, utc=now.isoformat(), analysis_commit=head,
                circuit_commit=git("log", "-1", "--format=%H", "--", "design/sd2_modulator.spice"),
                netlist_generator_sha256=sha(generator), **run_info,
                scope=("partial sweeps" if partial_sweep else "full") if sweep else "benches only",
                rtl_commit=git("log", "-1", "--format=%H", "--", "rtl/sinc3_decimator.v") if sweep else None,
                rtl_sha256=sha(d.ROOT/"rtl/sinc3_decimator.v") if sweep else None,
                tuple=dict(mos="mos_tt", mim="cap_typ", res="res_typ", temp_c=27,
                           vdda_v=d.VDD, vddd_v=d.VDD, fclk_hz=d.FCLK))
    sweeps, bit_hashes = {}, {}
    with tempfile.TemporaryDirectory(dir=EXP) as scratch:
        out = pathlib.Path(scratch)/rid
        out.mkdir()
        shutil.copyfile(reference, out/d.NETLIST.name)
        if precision:
            (out/"convergence.json").write_text(json.dumps(precision, indent=2, allow_nan=False) + "\n")
            for label in check_prefixes.SETTINGS:
                for case in check_prefixes.CASES:
                    unit = prefixes/label/"out"/case
                    dest = out/"prefixes"/label/case
                    dest.mkdir(parents=True)
                    for file in ("run.json", f"{case}.spice"):
                        shutil.copyfile(unit/file, dest/file)
                    for file in (*d.SWEEP_FILES, "stdout.bin"):
                        gz(unit/file, dest/(file + ".gz"))
        for name, unit in units.items():
            shutil.copyfile(unit/f"{name}.spice", out/f"{name}.spice")
            gz(unit/"stdout.bin", out/f"{name}.log.gz")
            if (unit/"run.json").exists():
                shutil.copyfile(unit/"run.json", out/f"{name}.run.json")
            if name in d.CASES:
                sweeps[name], bits = analyze_sweeps.case(unit)
                for f in d.SWEEP_FILES:
                    gz(unit/f, out/f"{name}.{f}.gz")
                if name in ("dc_p50", "dc_m50"):
                    path = out/f"bits_{name}.txt"
                    bit_hashes[path.name] = write_bitstream(path, bits)
            else:
                gz(unit/f"{name}.txt", out/f"{name}.txt.gz")
        if sweep and (sweep/"short.report.json").exists():
            for fname in ("short.report.json", "short.request.json"):
                shutil.copyfile(sweep/fname, out/fname)
        replay, replay_exit = write_provenance_and_replay(out, prov, bit_hashes)
        for file, data in (("settle", dict(summary=settle, phases=rows, stops=stops)),
                           ("benches", dict(clock=clock, static=static, range_walk=ranges)), ("sweeps", sweeps)):
            (out/f"{file}.json").write_text(json.dumps(data, indent=1, allow_nan=False) + "\n")
        report, failed = render(prov, settle, clock, static, sweeps, replay, ranges, stops,
                                replay_exit=replay_exit, precision=precision)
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
    mode.add_argument("--partial-sweep", type=pathlib.Path,
                      help="record completed sweeps and both replays, returning failure for missing cases")
    parser.add_argument("--prefixes", type=pathlib.Path, help="root of the two verified prefix pairs")
    args = parser.parse_args()
    sys.exit(main(args.bench, args.sweep or args.partial_sweep, partial_sweep=args.partial_sweep is not None,
                  prefixes=args.prefixes))
