#!/usr/bin/env python3
"""Turn finished runs into one append-only evidence record.

    python3 make_record.py <benchdir> <sweepdir>

benchdir   ran benches.py decks (settle.txt, clock.txt, static.txt, *.log)
sweepdir   holds out-<request>/<case>/ and <request>.report.json
"""

import gzip
import hashlib
import json
import pathlib
import shutil
import subprocess
import sys
from datetime import datetime, timezone

import analyze_benches
import analyze_settle
import analyze_sweeps
import decks as d

EXP = d.ROOT / "sim" / "modulator-nominal"
REQUESTS = ("short", "k25", "k50", "k65")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git(*args):
    return subprocess.run(["git", "-C", str(d.ROOT), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def gz(src, dst):
    dst.write_bytes(gzip.compress(src.read_bytes(), mtime=0))


def render(prov, settle, clock, static, sweeps, replay):
    """The human-readable record with pass/fail against the nominal bounds."""
    top = lambda key: max(r[key] for r in sweeps.values())
    low = lambda key: min(r[key] for r in sweeps.values())
    ok = lambda cond: "pass" if cond else "**FAIL**"
    acq = max((settle[f"acquisition_{c}"] for c in ("Cin", "Cdac1", "Cs2", "Cdac2")),
              key=lambda r: r["ppm"])
    rows = []
    gap = min(clock["min_gap_p1_to_p2_ns"], clock["min_gap_p2_to_p1_ns"])
    rows.append(("Positive non-overlap at the switch gates", "> 0, no overlap",
                 f"shortest gap {gap:.2f} ns", ok(gap > 0 and not clock["overlap_samples"])))
    rows.append(("Acquisition residual, 110 ns", "<= 10 ppm",
                 f"{acq['ppm']:.2f} ppm", ok(acq["ppm"] <= 10)))
    for s in (1, 2):
        r = settle[f"dynamic_int{s}"]
        rows.append((f"Stage {s} dynamic residual, 10 + 100 ns", "<= 10 ppm",
                     f"{r['ppm']:.2f} ppm", ok(r["ppm"] <= 10)))
        r = settle[f"finite_gain_int{s}"]
        rows.append((f"Stage {s} finite-gain error", "<= 50 ppm",
                     f"{r['ppm']:.1f} ppm", ok(r["ppm"] <= 50)))
    for s in (1, 2):
        peak = max(top(f"int{s}_peak_wave_v"), top(f"startup_int{s}_peak_v"),
                   settle[f"peak_int{s}_v"])
        rng = static[f"stage{s}_linear_range_v"]
        rows.append((f"Stage {s} output inside its linear range (incl. startup)",
                     f"<= {rng:.3f} V diff.", f"{peak:.3f} V", ok(peak <= rng)))
    cm = max(max(abs(top(f"cm{s}_max_v") - 0.6), abs(low(f"cm{s}_min_v") - 0.6))
             for s in (1, 2))
    rows.append(("Output common mode at sample instants", "0.600 V +/- 50 mV",
                 f"within {cm * 1e3:.1f} mV", ok(cm <= 0.05)))
    resid = max(top("int1_resid_max_uv"), top("int2_resid_max_uv"))
    rows.append(("Linear charge transfer in the sweeps, per clock",
                 "reported (no ratified bound)", f"max {resid:.1f} uV", "-"))
    words = ", ".join(f"{k} {v['settled_mean']:+.0f}" for k, v in replay.items())
    rows.append(("RTL replay: matches FIR reference, valid every 128 bits, polarity",
                 "exact match", f"settled mean {words}", "pass"))

    L = [f"# {prov['record']}", "",
         "Nominal schematic smoke of the second-order modulator. **One PVT tuple; "
         "schematic only; no noise, mismatch or parasitics.** It is not SNDR, ENOB, "
         "dynamic-range or power-qualification evidence.", "",
         "## Provenance", ""]
    L += [f"- {k}: `{json.dumps(v)}`" for k, v in prov.items() if k != "record"]
    L += ["", "## Results against the nominal bounds", "",
          "| Check | Bound | Measured | Result |", "|---|---|---|---|"]
    L += [f"| {a} | {b} | {c} | {e} |" for a, b, c, e in rows]
    L += ["", "## Limiting steps (slow-clock settling bench, forced DAC sequence)", "",
          "| Quantity | Step | Error | ppm | Clock / phase | y | DAC reversal |",
          "|---|---:|---:|---:|---|---:|---|"]
    for key, r in settle.items():
        if isinstance(r, dict):
            L.append(f"| {key} | {r['step_v']:+.5f} V | {r['error_v'] * 1e6:+.3f} uV | "
                     f"{r['ppm']:.2f} | {r['clock']} / {r['phase']} | {r['y']:+d} | "
                     f"{'yes' if r['dac_reversal'] else 'no'} |")
    L += ["", "Phase start is the early (top-plate) clock edge, taken as 2 ns before the "
          "p1/p2 midpoint crossing. Errors are sampled 110 ns after it and the final value "
          "400 ns after the crossing. ppm is relative to the step, over steps of at least "
          "25 % of the largest. `total_transfer` compares each step with the ideal "
          "(v - y D)/8 or x1/2 - y D/8 and so includes charge injection and parasitics.", "",
          "## Clock and supply (4.096 MHz bench)", ""]
    L += [f"- {k}: {v if isinstance(v, int) else round(v, 3)}" for k, v in clock.items()]
    L += ["", "`vdd_current_ma` is the modulator's VDD current only. It excludes the "
          "ideal reference and input sources and the decimator, so it is not the "
          "combined-power figure.", "", "## Static amplifier gain", ""]
    L += [f"- {k}: {round(v, 3)}" for k, v in static.items()]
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
    L += ["", "## OTA pin extrema over all sweep cases (V)", "",
          "| Pin | startup min / max | run min / max |", "|---|---|---|"]
    for p in d.PINS:
        L.append(f"| {p} | {low(f'start_{p}_min_v'):.3f} / {top(f'start_{p}_max_v'):.3f} | "
                 f"{low(f'run_{p}_min_v'):.3f} / {top(f'run_{p}_max_v'):.3f} |")
    L += ["", "`s*` are amplifier input pins, `o*` output pins. Startup covers reset and "
          "the first 8 clocks after release. Device terminal stresses are not graded here.",
          "", f"Raw evidence: `corners/{prov['record']}/`. Replay commands: "
          "[testbench README](../README.md).", ""]
    failed = [r[0] for r in rows if r[3] == "**FAIL**"]
    return "\n".join(L), failed


def main(bench, sweep):
    head = git("rev-parse", "--short", "HEAD")
    now = datetime.now(timezone.utc)
    rid = f"{now:%Y%m%d-%H%M%S}-{head}"
    out = EXP / "corners" / rid
    out.mkdir(parents=True)

    shutil.copy(d.NETLIST, out / d.NETLIST.name)
    for name in ("settle", "clock", "static"):
        shutil.copy(bench / f"{name}.spice", out / f"{name}.spice")
        gz(bench / f"{name}.log", out / f"{name}.log.gz")
    gz(bench / "clock.txt", out / "clock.txt.gz")
    gz(bench / "static.txt", out / "static.txt.gz")
    jobs, engines = {}, set()
    for req in REQUESTS:
        rep = json.loads((sweep / f"{req}.report.json").read_text())
        shutil.copy(sweep / f"{req}.report.json", out / f"{req}.report.json")
        shutil.copy(sweep / f"{req}.request.json", out / f"{req}.request.json")
        remote = rep["environment"].get("remote") or {}
        jobs[req] = remote.get("job_id")
        engines |= {u["engine_version"] for u in rep["units"]}
        assert rep["passed"] == rep["unit_count"], f"{req}: unit failures"
        for unit in sorted((sweep / f"out-{req}").iterdir()):
            if (unit / "samples.txt").is_file():
                shutil.copy(unit / f"{unit.name}.spice", out / f"{unit.name}.spice")
                gz(unit / "stdout.bin", out / f"{unit.name}.log.gz")
                if unit.name in ("dc_p65", "dc_m65"):
                    gz(unit / "samples.txt", out / f"{unit.name}.samples.txt.gz")

    sweeps, bits = analyze_sweeps.collect([sweep / f"out-{r}" for r in REQUESTS])
    assert set(sweeps) == set(d.CASES), "missing or extra cases"
    for name in ("dc_p50", "dc_m50"):
        # accepted bits start with the first whole clock after reset release
        first = int(round(d.RST_END / d.T)) + 1
        (out / f"bits_{name}.txt").write_text(
            "".join(f"{b}\n" for b in bits[name][first:]))
    rows = analyze_settle.analyze(bench / "settle.txt")
    settle = analyze_settle.summary(rows)
    clock = analyze_benches.clock(bench / "clock.txt")
    static = analyze_benches.static(bench / "static.txt")
    (out / "settle.json").write_text(
        json.dumps({"summary": settle, "phases": rows}, indent=1) + "\n")
    (out / "sweeps.json").write_text(json.dumps(sweeps, indent=1) + "\n")
    (out / "benches.json").write_text(
        json.dumps({"clock": clock, "static": static}, indent=1) + "\n")
    subprocess.run([sys.executable, str(d.ROOT / "verification" / "replay_circuit.py"),
                    str(out), str(out / "replay.json")], check=True)

    prov = {
        "record": rid,
        "utc": now.isoformat(),
        "tuple": {"mos": "mos_tt", "mim": "cap_typ", "res": "res_typ",
                  "temp_c": 27, "vdda_v": d.VDD, "vddd_v": d.VDD,
                  "fclk_hz": d.FCLK},
        "pdk": "IHP-Open-PDK 0.3.0 (ihp-sg13g2)",
        "simulator_local": subprocess.run(
            ["ngspice", "--version"], capture_output=True, text=True
        ).stdout.split("\n")[1].strip("* "),
        "simulator_fleet": sorted(engines),
        "batch_jobs": jobs,
        "netlist_sha256": sha(d.NETLIST),
        "netlist_generator_sha256": sha(d.ROOT / "design" / "gen_netlist.py"),
        "rtl_sha256": sha(d.ROOT / "rtl" / "sinc3_decimator.v"),
        "rtl_commit": git("log", "-1", "--format=%h", "--", "rtl/sinc3_decimator.v"),
        "base_commit": head,
    }
    (out / "provenance.json").write_text(json.dumps(prov, indent=1) + "\n")
    text, failed = render(prov, settle, clock, static, sweeps,
                          json.loads((out / "replay.json").read_text()))
    (EXP / "records").mkdir(exist_ok=True)
    (EXP / "records" / f"{rid}.md").write_text(text)
    print(rid, "failed:", failed)


if __name__ == "__main__":
    main(*(pathlib.Path(a).resolve() for a in sys.argv[1:3]))
