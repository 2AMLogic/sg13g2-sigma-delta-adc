#!/usr/bin/env python3
"""Replay circuit bits through the RTL (cocotb + Icarus). Exit 0 only if it passes.

    python3 verification/replay_circuit.py [record-dir] [report.json]

Without arguments it replays the newest full nominal record (bench-only runs have no circuit bits).
"""

import json
import sys
from pathlib import Path

from cocotb_tools.runner import get_results, get_runner

HERE = Path(__file__).resolve().parent
BUILD = HERE / "build" / "replay"
CORNERS = HERE.parent / "sim" / "modulator-nominal" / "corners"


def main(argv) -> int:
    if argv:
        record = Path(argv[0]).resolve()
    else:
        record = next(path for path in sorted(CORNERS.iterdir(), reverse=True)
                      if json.loads((path / "provenance.json").read_text()).get("scope") != "benches only")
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
    print(f"{total - failed}/{total} replay tests passed ({record.name})")
    return 0 if total and not failed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
