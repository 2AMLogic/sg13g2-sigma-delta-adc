#!/usr/bin/env python3
"""Run the decimator regression with cocotb + Icarus. Exit 0 only if all pass."""

import os
import sys
from pathlib import Path

from cocotb_tools.runner import get_results, get_runner

HERE = Path(__file__).resolve().parent
BUILD = HERE / "build"


def main() -> int:
    runner = get_runner("icarus")
    runner.build(
        sources=[HERE.parent / "rtl" / "sinc3_decimator.v"],
        hdl_toplevel="sinc3_decimator", build_dir=BUILD, always=True,
    )
    results = runner.test(
        hdl_toplevel="sinc3_decimator", test_module="test_decimator",
        test_dir=HERE / "decimator", build_dir=BUILD,
        results_xml=str(BUILD / "results.xml"),
        extra_env={"SPECTRUM_REPORT": os.environ.get(
            "SPECTRUM_REPORT", str(BUILD / "spectrum.json"))},
    )
    total, failed = get_results(results)
    print(f"{total - failed}/{total} cocotb tests passed")
    return 0 if total and not failed else 1


if __name__ == "__main__":
    sys.exit(main())
