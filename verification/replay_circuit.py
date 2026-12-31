#!/usr/bin/env python3
"""Replay circuit bits through the RTL (cocotb + Icarus). Exit 0 only if it passes.

    python3 verification/replay_circuit.py [--allow-superseded] [record-dir] [report.json]

Without a record directory it replays the newest committed record that holds circuit bits
simulated from the current design netlist, and fails if there is none. --allow-superseded
instead falls back to the newest bits from an earlier netlist: a decimator regression only,
not evidence about the current circuit. A record whose netlist differs is refused without it.
"""

import hashlib
import sys
from pathlib import Path

from cocotb_tools.runner import get_results, get_runner

HERE = Path(__file__).resolve().parent
BUILD = HERE / "build" / "replay"
CORNERS = HERE.parent / "sim" / "modulator-nominal" / "corners"
NETLIST = HERE.parent / "design" / "sd2_modulator.spice"
BITS = ("bits_dc_p50.txt", "bits_dc_m50.txt")


def matches(record, netlist):
    """True if the record's copy of the simulated netlist is the given one."""
    copy = record / netlist.name
    return (copy.is_file() and hashlib.sha256(copy.read_bytes()).digest()
            == hashlib.sha256(netlist.read_bytes()).digest())


def select(corners=CORNERS, netlist=NETLIST, record=None, allow_superseded=False):
    """Return (record directory, whether it was simulated from the current netlist)."""
    if record is None:
        found = [p for p in sorted(corners.iterdir(), reverse=True)
                 if all((p / name).is_file() for name in BITS)]
        if not found:
            raise SystemExit(f"replay: no record under {corners} holds circuit bits")
        record = next((p for p in found if matches(p, netlist)), found[0])
    current = matches(record, netlist)
    if not current and not allow_superseded:
        raise SystemExit(f"replay: {record.name} was not simulated from the current {netlist.name}; "
                         "no current circuit bits to replay (--allow-superseded runs a "
                         "decimator-only regression on the old bits)")
    return record, current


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
