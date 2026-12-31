#!/usr/bin/env python3
"""Replay circuit bits through the RTL (cocotb + Icarus). Exit 0 only if it passes.

    python3 verification/replay_circuit.py [--allow-superseded] [record-dir] [report.json]

Without a record directory it replays the newest committed record that holds circuit bits
simulated from the current design netlist, and fails if there is none. --allow-superseded
instead falls back to the newest bits from an earlier netlist: a decimator regression only,
not evidence about the current circuit. A record whose netlist differs is refused without it.
"""

import hashlib
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from xml.etree import ElementTree

HERE = Path(__file__).resolve().parent
CORNERS = HERE.parent / "sim" / "modulator-nominal" / "corners"
NETLIST = HERE.parent / "design" / "sd2_modulator.spice"
BITS = ("bits_dc_p50.txt", "bits_dc_m50.txt")


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verified_netlist(record, netlist_name):
    """Verify the two replay inputs against the circuit identified by the simulation."""
    provenance = json.loads((record / "provenance.json").read_text())
    simulated = provenance["netlist_sha256"]
    if sha256(record / netlist_name) != simulated:
        raise ValueError("archived netlist differs from simulation provenance")
    manifest = json.loads((record / "bitstreams.json").read_text())
    if manifest["record"] != provenance["record"] or manifest["netlist_sha256"] != simulated:
        raise ValueError("bitstream manifest differs from simulation provenance")
    for name in BITS:
        if sha256(record / name) != manifest["bitstream_sha256"][name]:
            raise ValueError(f"{name} differs from its recorded digest")
    return simulated


def select(corners=CORNERS, netlist=NETLIST, record=None, allow_superseded=False):
    """Prefer the newest verified current pair, with an opt-in historical fallback."""
    current = sha256(netlist)
    candidates = [record] if record is not None else (
        p for p in sorted(corners.iterdir(), reverse=True) if all((p / n).is_file() for n in BITS))
    historical = None
    for candidate in candidates:
        try:
            simulated = verified_netlist(candidate, netlist.name)
        except (OSError, KeyError, ValueError, TypeError) as exc:
            message = f"replay: invalid record {candidate}: {exc}"
            if record is not None:
                raise SystemExit(message) from exc
            print(message, file=sys.stderr)
            continue
        if simulated == current:
            return candidate, True
        if historical is None:
            historical = candidate
    if historical is None:
        raise SystemExit(f"replay: no verified circuit bitstreams under {corners}")
    if allow_superseded:
        return historical, False
    raise SystemExit(f"replay: {historical.name} was not simulated from the current {netlist.name}; "
                     "no current circuit bits to replay (--allow-superseded runs a "
                     "decimator-only regression on the old bits)")


def main(argv) -> int:
    allow = "--allow-superseded" in argv
    argv = [a for a in argv if a != "--allow-superseded"]
    record, current = select(record=Path(argv[0]).resolve() if argv else None,
                             allow_superseded=allow)
    if not current:
        print(f"::warning::SUPERSEDED BITS: {record.name} predates the current netlist. "
              "This checks the decimator only; the current circuit has no replay evidence.")
    from cocotb_tools.runner import get_runner

    with tempfile.TemporaryDirectory(prefix="circuit-replay-") as scratch:
        build = Path(scratch)
        report = build / "replay.json"
        # cocotb's runner gives inherited variables precedence over extra_env.
        os.environ.update(REPLAY_DIR=str(record), REPLAY_REPORT=str(report))
        runner = get_runner("icarus")
        runner.build(sources=[HERE.parent / "rtl" / "sinc3_decimator.v"],
                     hdl_toplevel="sinc3_decimator", build_dir=build)
        results = runner.test(
            hdl_toplevel="sinc3_decimator", test_module="test_circuit_replay",
            test_dir=HERE / "decimator", build_dir=build,
            results_xml=str(build / "results.xml"))
        try:
            cases = list(ElementTree.parse(results).iter("testcase"))
        except (OSError, ElementTree.ParseError) as exc:
            print(f"replay: unreadable cocotb results: {exc}", file=sys.stderr)
            return 1
        if (len(cases) != 1 or cases[0].get("classname") != "test_circuit_replay"
                or cases[0].get("name") != "circuit_bits_match_reference"
                or any(cases[0].find(tag) is not None for tag in ("skipped", "failure", "error"))
                or not report.is_file()):
            print("replay: circuit_bits_match_reference did not execute and pass", file=sys.stderr)
            return 1
        if len(argv) > 1:
            shutil.copyfile(report, Path(argv[1]).resolve())
    print(f"1/1 replay tests passed ({record.name}{'' if current else ', superseded netlist'})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
