"""cocotb replay of modulator circuit bits through rtl/sinc3_decimator.v.

The bits come from the committed evidence record of sim/modulator-nominal
(one accepted bit per 4.096 MHz modulator clock, 1 = +1, 0 = -1).  Run with
``python3 verification/replay_circuit.py``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import cocotb
import numpy as np

import model
from test_decimator import compare, reset, stream

SETTLED = 3  # words 0..2 are the filter's start-up transient


@cocotb.test()
async def circuit_bits_match_reference(dut):
    record = Path(os.environ["REPLAY_DIR"])
    report = {}
    for case, sign in (("dc_p50", 1), ("dc_m50", -1)):
        bits = np.loadtxt(record / f"bits_{case}.txt", dtype=np.int64)
        await reset(dut)
        # stream() checks dout_valid on exactly every 128th accepted bit.
        got = await stream(dut, bits)
        compare(got, model.reference_codes(bits))
        if got.size != bits.size // model.RATIO or got.size <= SETTLED + 1:
            raise AssertionError(f"{case}: invalid word count for {bits.size} bits: {got.size}")
        settled = got[SETTLED:]
        expected = sign * 16384
        if not (np.sign(settled) == sign).all():
            raise AssertionError(f"{case}: wrong settled polarity for {expected:+d}: {settled}")
        if not (np.abs(settled - expected) < 500).all():
            raise AssertionError(f"{case}: settled codes differ from {expected:+d}: {settled}")
        report[case] = {"bits": int(bits.size), "words": got.tolist(),
                        "settled_mean": float(settled.mean()),
                        "nominal_code": expected}
    if os.environ.get("REPLAY_REPORT"):
        Path(os.environ["REPLAY_REPORT"]).write_text(json.dumps(report, indent=1) + "\n")
