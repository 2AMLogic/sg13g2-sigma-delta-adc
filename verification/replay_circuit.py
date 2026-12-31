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
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BUILD = HERE / "build" / "replay"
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
    env = {"REPLAY_DIR": str(record)}
    if len(argv) > 1:
        env["REPLAY_REPORT"] = str(Path(argv[1]).resolve())
    from cocotb_tools.runner import get_results, get_runner

    runner = get_runner("icarus")
    runner.build(sources=[HERE.parent / "rtl" / "sinc3_decimator.v"],
                 hdl_toplevel="sinc3_decimator", build_dir=BUILD, always=True)
    results = runner.test(
        hdl_toplevel="sinc3_decimator", test_module="test_circuit_replay",
        test_dir=HERE / "decimator", build_dir=BUILD,
        results_xml=str(BUILD / "results.xml"), extra_env=env)
    total, failed = get_results(results)
    print(f"{total - failed}/{total} replay tests passed ({record.name}{'' if current else ', superseded netlist'})")
    return 0 if total and not failed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
