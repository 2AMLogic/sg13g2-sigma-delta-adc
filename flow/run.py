#!/usr/bin/env python3
"""Implement sinc3_decimator on sg13g2_stdcell and record the result.

    .venv/bin/python flow/run.py              # run everything, append a record
    python3 flow/run.py --check [RECORD_DIR]  # judge the committed record(s), no tools

A run needs IHP-Open-PDK 0.3.0, `openroad`, `yosys`, Icarus 13 and `uvx` on PATH,
NumPy, and a clean work tree. klt comes from the pin in layout/toolchain.json.
Scratch goes to flow/build/. A run that fails a check writes no record.
--check needs only the standard library.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

FLOW = Path(__file__).resolve().parent
ROOT = FLOW.parent
BUILD = FLOW / "build"
RECORDS = FLOW / "records"
TOP = "sinc3_decimator"
GDS = f"flow/build/route/{TOP}.gds"
CORNERS = ("slow_1p08V_125C", "typ_1p20V_25C", "fast_1p32V_m40C")
PERIOD_NS = 1000 / 4.096
POWER_CORNER = "typ_1p20V_25C"
SIMS = ("rtl", "synth", "routed-slow", "routed-fast")
TESTS = {"dc_step_reaches_reference_codes", "overload_recovers_without_wraparound",
         "corrupted_output_fails_comparison", "modulator_spectrum"}
# power_bench.v: clocks before the recorded window, and in it (two tone periods)
SETTLE, WINDOW = 2048, 8192
TONE_HZ, TONE_PEAK = 1000, 0.5 * 10 ** (-3 / 20)  # the spec's SNDR stimulus, -3 dBFS
# Committed beside the reports; the large ones are gzipped.
ARTIFACTS = {
    f"{TOP}_synth.v": f"synth/{TOP}_synth.v",
    f"{TOP}.v": f"route/{TOP}.v",
    f"{TOP}.def.gz": f"route/{TOP}.def",
    f"{TOP}.gds.gz": f"route/{TOP}.gds",
    f"{TOP}.spef.gz": f"route/{TOP}_route.spef",
    f"{TOP}.gate.spice.gz": f"{TOP}.gate.spice",
    "pcm.jsonl.gz": "pcm-rtl.jsonl",
}
REPORTS = ("synthesize", "par", "par-nopower", "sta", "extract", "lvs", "erc", "erc-notie",
           "drc", *(f"sim-{s}" for s in SIMS), "sim-activity", "power", "power-idle",
           "power-default")
GZIPPED = {"extract", "lvs"}


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --- judging -----------------------------------------------------------------


def gate1(par):
    """flow/README.md gate 1: a complete power grid in the P&R response."""
    power = par.get("power") or {}
    ok = (power.get("pdn") is True
          and (power.get("tapless") is True or power.get("tapcell_master"))
          and (power.get("placed") or {}).get("status") == "complete")
    return [] if ok else ["P&R: no complete power grid (gate 1)"]


def judge(reports, summary):
    """Every reason the run is not acceptable; empty when it is."""
    out = []

    def need(ok, text):
        if not ok:
            out.append(text)

    par, lvs, erc = reports["par"], reports["lvs"], reports["erc"]
    need(par["status"] == "ok" and par["stage_reached"] == "route", "P&R did not route")
    need(par["route_drc_violation_count"] == 0 and par["antenna_violation_count"] == 0,
         "P&R: router DRC or antenna violations")
    out += gate1(par)
    need(lvs["status"] == "match", "LVS: signals do not match")
    need(lvs["power_connectivity"]["status"] == "match", "LVS: power does not match (gate 2)")
    need(lvs["reference_conversion"]["form"] == "gate-level-verilog", "LVS: wrong reference form")
    need(erc["erc_status"] == "clean" and not erc["erc_coverage"]["skipped"], "ERC: not clean")
    for rule in ('erc.missing_tie:["nwell_vdd"]', 'erc.missing_tie:["psub_vss"]'):
        need(rule in erc["erc_coverage"]["checked"], f"ERC: {rule} not checked")
    islands = {n["name"]: n["matched_islands"] for n in erc["nets"]}
    need(islands == {"VDD": 1, "VSS": 1}, f"ERC: supply islands {islands} (gate 3)")
    need(reports["drc"]["status"] == "clean" and reports["drc"]["violation_count"] == 0,
         "DRC: not clean")

    need(gate1(reports["par-nopower"]), "control: the route without power passes gate 1")
    need(any(f["rule"] == "erc.missing_tie" for f in reports["erc-notie"]["erc_findings"]),
         "control: an impossible well tie raised no missing_tie")

    sta = reports["sta"]
    need(sta["geometry_source"] == "routed" and sta["clock_mode"] == "propagated",
         "STA: not on the routed design with a propagated clock")
    need([c["corner"] for c in sta["corners"]] == list(CORNERS), "STA: corners missing")
    for c in sta["corners"]:
        name = f"STA {c['corner']}"
        need(c["timing_status"] == "constrained" and c["spef_annotation"]["annotation_complete"],
             f"{name}: unconstrained or incomplete parasitics")
        for side, field in (("setup", "worst_slack_ns"), ("hold", "worst_hold_slack_ns")):
            need(0 <= c[field] < PERIOD_NS and c[f"{side}_violation_count"] == 0,
                 f"{name}: {side} slack {c[field]} ns")

    for name in SIMS:
        sim = reports[f"sim-{name}"]
        passed = {t["name"] for t in sim["tests"] if t["status"] == "passed"}
        need(sim["status"] == "pass" and passed == TESTS and len(sim["tests"]) == len(TESTS),
             f"{name} replay: not all four tests passed")
        need(bool((sim["environment"].get("sdf") or {}).get("annotated"))
             == name.startswith("routed"), f"{name} replay: wrong delay annotation")
        need(summary["pcm_sha256"][name] == summary["pcm_sha256"]["rtl"],
             f"{name} replay: PCM words differ from the RTL's")
    need(reports["sim-activity"]["status"] == "pass" and summary["tone_words_match"],
         "activity run: wrong output words")

    power = reports["power"]
    basis = power["power_basis"]["activity_file"]
    need(power["power_basis"]["activity_source"] == "vcd"
         and power["power_basis"]["parasitics"] == "spef_annotated"
         and not basis["clock_period_mismatch"]
         and basis["design_nets_annotated"] + basis["design_nets_clock"]
         == basis["design_nets_total"], "power: activity does not cover every net")
    need(summary["routed_cell_count"] + par["power"]["placed"]["fillers"]
         == par["power"]["placed"]["components"], "area: cell count disagrees with the DEF")
    need(0 < reports["power-idle"]["estimated_power_mw"] < power["estimated_power_mw"],
         "control: an idle input does not lower the power")
    return out


def read(path):
    return gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()


def check(record):
    """Re-judge a committed record: its bytes, then its content."""
    summary = json.loads((record / "summary.json").read_text())
    bound = summary["files_sha256"]
    present = {p.name for p in record.iterdir()} - {"summary.json"}
    out = [f"{n}: missing or not in summary.json" for n in sorted(present ^ set(bound))]
    out += [f"{n}: changed since the run" for n in sorted(present & set(bound))
            if sha256(record / n) != bound[n]]
    if out:
        return out
    reports = {r: json.loads(read(record / (f"{r}.json" + ".gz" * (r in GZIPPED))))
               for r in REPORTS}
    out = judge(reports, summary)
    # The reports describe these artifacts, and the summary repeats the reports.
    digest = {n: hashlib.sha256(read(record / n)).hexdigest() for n in ARTIFACTS}
    for label, got, name in (
        ("P&R input", reports["par"]["provenance"]["input"]["content_hash"], f"{TOP}_synth.v"),
        ("STA input", reports["sta"]["provenance"]["input"]["content_hash"], f"{TOP}.def.gz"),
        ("power input", reports["power"]["provenance"]["input"]["content_hash"],
         f"{TOP}.def.gz"),
        ("DRC input", reports["drc"]["provenance"]["input"]["content_hash"], f"{TOP}.gds.gz"),
        ("ERC input", reports["erc"]["provenance"]["input"]["content_hash"], f"{TOP}.gds.gz"),
        ("LVS reference", reports["lvs"]["environment"]["reference_sha256"], f"{TOP}.v"),
        ("LVS layout", reports["lvs"]["environment"]["layout_sha256"], f"{TOP}.gate.spice.gz"),
        ("PCM words", summary["pcm_sha256"]["rtl"], "pcm.jsonl.gz"),
    ):
        if got.removeprefix("sha256:") != digest[name]:
            out.append(f"{label} is not {name}")
    for key, value in headline(reports).items():
        if summary[key] != value:
            out.append(f"summary.json: {key} disagrees with the reports")
    return out


def headline(reports):
    par, power = reports["par"], reports["power"]
    return {
        "timing": {c["corner"]: {"setup_slack_ns": c["worst_slack_ns"],
                                 "hold_slack_ns": c["worst_hold_slack_ns"]}
                   for c in reports["sta"]["corners"]},
        "die_area_um2": par["die_area_um2"],
        "core_area_um2": par["core_area_um2"],
        "filler_count": par["power"]["placed"]["fillers"],
        "synthesized_cell_area_um2": reports["synthesize"]["area_um2"],
        "power_mw": {"tone": power["power_breakdown_mw"],
                     "idle_input": reports["power-idle"]["power_breakdown_mw"]["total"],
                     "engine_default_activity":
                         reports["power-default"]["power_breakdown_mw"]["total"]},
    }


# --- running -----------------------------------------------------------------


def run():
    import numpy as np
    sys.path.insert(0, str(ROOT / "verification" / "decimator"))
    import model

    def git(*args):
        return subprocess.run(["git", *args], cwd=ROOT, check=True, text=True,
                              stdout=subprocess.PIPE).stdout.strip()

    if git("status", "--porcelain"):
        raise SystemExit("flow/run.py: commit the inputs first; the record names a commit")
    commit = git("rev-parse", "HEAD")

    pin = json.loads((ROOT / "layout" / "toolchain.json").read_text())
    base = ["uvx", "--python", "3.13", "--with", "numpy>=2.0,<3", "--from",
            f"klayout-tools[functional-verification] @ {pin['klt_install']}", "klt"]
    env = dict(os.environ)

    def klt(name, *args, ok=(0,), stdout=True, **extra):
        print("+ klt", *args, file=sys.stderr, flush=True)
        done = subprocess.run([*base, *args], cwd=ROOT, env={**env, **extra}, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if done.returncode not in ok:
            sys.stderr.write(done.stdout[-3000:] + done.stderr[-3000:])
            raise SystemExit(f"klt {args[0]} ({name}) exited {done.returncode}")
        if stdout and name:
            (BUILD / f"{name}.json").write_text(done.stdout)
        return done.stdout

    commands = klt(None, "--help")
    for command in pin["klt_required_commands"]:
        if not re.search(rf"^    {re.escape(command)}\b", commands, re.M):
            raise SystemExit(f"klt has no `{command}`; install the pin {pin['klt_install']}")
    if not env.get("PDK_ROOT"):
        env["PDK_ROOT"] = json.loads(
            klt(None, "pdk", "find", "--pdk", "ihp-sg13g2", "--format", "json"))["root"]
    stdcell = Path(env["PDK_ROOT"]) / "ihp-sg13g2" / "libs.ref" / "sg13g2_stdcell"

    shutil.rmtree(BUILD, ignore_errors=True)
    BUILD.mkdir()
    J = ("--format", "json")

    klt("synthesize", "synthesize", "flow/request-synthesize.json", *J)
    klt("par", "place-and-route", "flow/request-par.json", *J)
    klt("par-nopower", "place-and-route", "flow/request-par-nopower.json", *J)
    klt("sta", "sta", "flow/request-sta.json", "--work-dir", "flow/build/sta", *J)
    klt("extract", "extract", GDS, "--deck", "sg13g2", "--abstract-cells", "sg13g2_*",
        "--def-net-names", "-o", f"flow/build/{TOP}.gate.spice", *J)
    klt("lvs", "lvs", "flow/request-lvs.json", *J)
    klt("drc", "drc", GDS, "--deck", "sg13g2", *J)

    # Control: an n-well tap that must sit under 250/0, a layer this stream never draws.
    spec = json.loads((FLOW / "erc-spec.json").read_text())
    for tie in spec["ties"]:
        if tie["name"] == "nwell_vdd":
            tie["tap_requires"] = ["31/0", "250/0"]
    (BUILD / "erc-spec-notie.json").write_text(json.dumps(spec))
    # --findings-only leaves the antenna tables out: clean exits 4, findings exit 3.
    for name, path, ok in (("erc", "flow/erc-spec.json", (4,)),
                           ("erc-notie", "flow/build/erc-spec-notie.json", (3,))):
        klt(name, "erc", GDS, path, "--top", TOP, "--findings-only", "--compact",
            "-o", f"flow/build/{name}.json", *J, ok=ok, stdout=False)

    def simulate(name):
        klt(f"sim-{name}", "functional-verification", f"flow/request-sim-{name}.json",
            "-o", f"flow/build/sim-{name}", *J, PCM_DUMP=str(BUILD / f"pcm-{name}.jsonl"))

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(simulate, SIMS))

    # Switching activity at the SNDR stimulus, then with the input held low.
    n = np.arange(SETTLE + WINDOW)
    tone = model.modulate(TONE_PEAK * np.sin(2 * np.pi * TONE_HZ / 4.096e6 * n))
    request = json.loads((FLOW / "request-power.json").read_text())
    del request["constraints"]["power_activity_file"]
    request["def"] = f"route/{TOP}.def"
    request["spef"] = f"route/{TOP}_route.spef"
    (BUILD / "request-power-default.json").write_text(json.dumps(request))
    vcd = {}
    for name, bits in (("power-idle", np.zeros_like(tone)), ("power", tone)):
        (BUILD / "tone.bits").write_text("\n".join(map(str, bits)) + "\n")
        klt("sim-activity", "functional-verification", "flow/request-sim-activity.json",
            "-o", "flow/build/sim-activity", *J)
        # Drop the date stamp so that the same activity has the same digest.
        trace = BUILD / "tone.vcd"
        trace.write_bytes(re.sub(rb"\A\$date.*?\$end\n", b"", trace.read_bytes(), flags=re.S))
        vcd[name] = sha256(trace)
        klt(name, "sta", "flow/request-power.json", "--work-dir", "flow/build/power", *J)
    words = [int(w) for w in (BUILD / "tone.words").read_text().split()]
    klt("power-default", "sta", "flow/build/request-power-default.json",
        "--work-dir", "flow/build/power", *J)

    reports = {r: json.loads((BUILD / f"{r}.json").read_text()) for r in REPORTS}
    liberty = (stdcell / "lib" / f"sg13g2_stdcell_{POWER_CORNER}.lib").read_text()
    area = {c: float(a) for c, a in
            re.findall(r"^  cell \((\w+)\) \{\s*area : ([0-9.]+);", liberty, re.M)}
    cells = re.findall(r"^\s*(sg13g2_\w+) ", (BUILD / f"route/{TOP}.v").read_text(), re.M)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    par = reports["par"]
    summary = {
        "record": f"{stamp}-{commit[:7]}",
        "commit": commit,
        "scope": "sinc3_decimator only; no converter or macro row is claimed",
        "tools": {
            "klt": par["provenance"]["klt_version"],
            "klt_commit": par["provenance"]["klt_git_commit"],
            "openroad": par["engine_version"],
            "yosys": reports["synthesize"]["engine_version"],
            "klayout": par["provenance"]["klayout_version"],
            "icarus": subprocess.run(["iverilog", "-V"], text=True, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL).stdout.splitlines()[0],
            "cocotb": reports["sim-synth"]["environment"]["cocotb_version"],
        },
        "pdk": {k: par["provenance"]["pdk"][k] for k in ("name", "version")}
        | {"install_sha256": par["provenance"]["pdk"]["install"]["sha256"]},
        "clock_period_ns": PERIOD_NS,
        **headline(reports),
        # The as-built Verilog leaves the gap fillers out; the DEF count includes them.
        "routed_cell_area_um2": round(sum(area[c] for c in cells), 3),
        "routed_cell_count": len(cells),
        "power_basis": {
            "corner": POWER_CORNER, "stimulus": f"{TONE_HZ} Hz sine, peak {TONE_PEAK:.6f}, "
            "through the ideal modulator of verification/decimator/model.py",
            "activity": f"SDF-annotated routed netlist, {WINDOW} clocks after {SETTLE}",
            "vcd_sha256": vcd,
        },
        "tone_words_match": words == model.reference_codes(tone).tolist(),
        "pcm_sha256": {s: sha256(BUILD / f"pcm-{s}.jsonl") for s in SIMS},
    }
    problems = judge(reports, summary)
    if problems:
        print("\n".join(problems))
        raise SystemExit("flow/run.py: FAIL, no record written")

    record = RECORDS / summary["record"]
    record.mkdir(parents=True)
    for name, source in ARTIFACTS.items():
        data = (BUILD / source).read_bytes()
        (record / name).write_bytes(gzip.compress(data, mtime=0) if name.endswith(".gz") else data)
    for name in REPORTS:
        text = (BUILD / f"{name}.json").read_text()
        for host, short in ((f"{ROOT}/", ""), (env["PDK_ROOT"], "$PDK_ROOT"),
                            (str(Path.home()), "~")):
            text = text.replace(host, short)
        if name in GZIPPED:
            (record / f"{name}.json.gz").write_bytes(gzip.compress(text.encode(), mtime=0))
        else:
            (record / f"{name}.json").write_text(text.rstrip("\n") + "\n")
    summary["files_sha256"] = {p.name: sha256(p) for p in sorted(record.iterdir())}
    (record / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return [record]


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true", help="judge records, run no tools")
    parser.add_argument("record", nargs="?", type=Path, help="with --check: one record directory")
    args = parser.parse_args()
    if args.check:
        records = [args.record] if args.record else sorted(
            p for p in RECORDS.iterdir() if p.is_dir())
    else:
        records = run()
    failed = not records
    for record in records:
        problems = check(record)
        failed |= bool(problems)
        print(f"{record.name}: {'FAIL' if problems else 'ok'}", *problems, sep="\n  ")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
