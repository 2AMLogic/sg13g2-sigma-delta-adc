"""cocotb regression for rtl/sinc3_decimator.v (see verification/README.md)."""

from __future__ import annotations

import json
import os

import cocotb
import numpy as np
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge

import model
import scorer

R = model.RATIO
FS_IN = 4.096e6
FS_OUT = FS_IN / R            # 32 kS/s
BAND_HZ = 8000.0              # signal bandwidth (README target table)
DISCARD = 16                  # start-up words dropped (filter needs 3)
CAPTURE = 2048                # words scored
TONE_BIN = 67                 # 1046.875 Hz, coherent in CAPTURE words
AMPLITUDE = 0.5               # -6 dBFS
HARMONIC = 0.0005             # injected third harmonic, -60 dB re the tone
# Score of model.reference_codes() on the clean stimulus above (no RTL):
# scorer.score(reference_codes(modulate(u))[DISCARD:], FS_OUT, TONE_BIN, BAND_HZ)
REFERENCE_SNDR_DB = 94.35


async def reset(dut):
    cocotb.start_soon(Clock(dut.clk, 244, unit="ns").start())
    dut.din.value = 0
    dut.din_valid.value = 0
    dut.rst.value = 1
    for _ in range(3):
        await FallingEdge(dut.clk)
    dut.rst.value = 0


async def stream(dut, bits, gap_every=0):
    """Apply ``bits`` and return the captured words.

    Checks on every clock that dout_valid is high exactly in the cycle after
    every 128th accepted bit. ``gap_every`` inserts idle cycles (din_valid low,
    din inverted) to show that only accepted bits count.
    """
    words, accepted = [], 0
    for n, bit in enumerate(np.asarray(bits).tolist()):
        if gap_every and n % gap_every == 0:
            dut.din.value = 1 - bit
            dut.din_valid.value = 0
            await FallingEdge(dut.clk)
            if int(dut.dout_valid.value) != 0:
                raise AssertionError(f"dout_valid during a gap at bit {n}")
        dut.din.value = bit
        dut.din_valid.value = 1
        await FallingEdge(dut.clk)
        accepted += 1
        expected = accepted % R == 0
        if int(dut.dout_valid.value) != expected:
            raise AssertionError(f"dout_valid wrong at bit {accepted}")
        if expected:
            words.append(dut.dout.value.to_signed())
    dut.din_valid.value = 0
    if os.environ.get("PCM_DUMP"):  # one line per capture, for the gate-level comparison
        with open(os.environ["PCM_DUMP"], "a") as handle:
            handle.write(json.dumps(words) + "\n")
    return np.array(words)


def compare(got, want):
    got, want = np.asarray(got), np.asarray(want)
    if got.shape != want.shape:
        raise AssertionError(f"{got.size} words, expected {want.size}")
    bad = np.flatnonzero(got != want)
    if bad.size:
        raise AssertionError(
            f"{bad.size} mismatches, first at word {bad[0]}: {got[bad[0]]} != {want[bad[0]]}"
        )


def pattern(ones, period, words):
    return np.tile([1] * ones + [0] * (period - ones), words * R // period)


@cocotb.test()
async def dc_step_reaches_reference_codes(dut):
    await reset(dut)
    bits = np.concatenate([pattern(1, 2, 8), pattern(3, 4, 8), pattern(1, 4, 8)])
    got = await stream(dut, bits, gap_every=37)
    compare(got, model.reference_codes(bits))
    # settled by the fourth word after each change: 0, +0.5, -0.5 of full scale
    for start, code in ((0, 0), (8, 16384), (16, -16384)):
        assert (got[start + 3 : start + 8] == code).all(), (start, got[start : start + 8])


@cocotb.test()
async def overload_recovers_without_wraparound(dut):
    await reset(dut)
    for ones, rail in ((1, 32767), (0, -32768)):
        bits = np.concatenate(
            [pattern(1, 2, 8), np.full(8 * R, ones), pattern(3, 4, 8)]
        )
        dut.rst.value = 1
        await FallingEdge(dut.clk)
        dut.rst.value = 0
        got = await stream(dut, bits)
        compare(got, model.reference_codes(bits))
        assert (got[11:16] == rail).all(), got[8:16]
        sign = 1 if ones else -1
        # entering overload: monotonic from 0 to the rail, never a sign flip
        assert (np.diff(sign * got[7:16]) >= 0).all(), got[7:16]
        assert (sign * got[8:16] >= 0).all(), got[8:16]
        # recovery: between the rail and +0.5, settled within three words
        low, high = sorted((rail, 16384))
        assert ((got[16:] >= low) & (got[16:] <= high)).all(), got[16:]
        assert (got[19:] == 16384).all(), got[16:]


@cocotb.test()
async def corrupted_output_fails_comparison(dut):
    await reset(dut)
    bits = pattern(3, 4, 6)
    got = await stream(dut, bits)
    want = model.reference_codes(bits)
    compare(got, want)
    corrupted = got.copy()
    corrupted[4] ^= 1
    for bad in (corrupted, got[:-1]):
        try:
            compare(bad, want)
        except AssertionError:
            continue
        raise AssertionError("a corrupted capture passed the comparison")


@cocotb.test()
async def modulator_spectrum(dut):
    words = DISCARD + CAPTURE
    n = np.arange(words * R)
    tone_hz = TONE_BIN * FS_OUT / CAPTURE

    async def run(harmonic):
        u = AMPLITUDE * np.sin(2 * np.pi * tone_hz / FS_IN * n)
        u += harmonic * np.sin(2 * np.pi * 3 * tone_hz / FS_IN * n)
        bits = model.modulate(u)
        dut.rst.value = 1
        await FallingEdge(dut.clk)
        dut.rst.value = 0
        got = await stream(dut, bits)
        want = model.reference_codes(bits)
        compare(got, want)
        return (scorer.score(got[DISCARD:], FS_OUT, TONE_BIN, BAND_HZ),
                scorer.score(want[DISCARD:], FS_OUT, TONE_BIN, BAND_HZ))

    await reset(dut)
    clean, reference = await run(0.0)
    injected, _ = await run(HARMONIC)

    # Harmonic power relative to the tone, both after the sinc^3 droop, added
    # to the clean run's own noise-plus-distortion.
    ratio = HARMONIC / AMPLITUDE * (
        model.response(3 * tone_hz, FS_IN) / model.response(tone_hz, FS_IN))
    expected = -10 * np.log10(10 ** (-clean["sndr_db"] / 10) + ratio**2)

    report = {
        "scope": "behavioral regression: ideal modulator, no circuit noise or nonideality",
        "tone_hz": tone_hz, "amplitude_fs": AMPLITUDE, "sample_rate_hz": FS_OUT,
        "bandwidth_hz": BAND_HZ, "startup_discard_words": DISCARD,
        "capture_words": CAPTURE, "window": "hann", **clean,
        "reference_sndr_db": reference["sndr_db"],
        "injected_h3_sndr_db": injected["sndr_db"],
        "expected_injected_sndr_db": float(expected),
    }
    dut._log.info("spectrum: %s", json.dumps(report))
    with open(os.environ.get("SPECTRUM_REPORT", "spectrum.json"), "w") as handle:
        json.dump(report, handle, indent=2)
        handle.write("\n")

    assert abs(clean["sndr_db"] - reference["sndr_db"]) < 0.01
    # Bounds: the reference model's score for this stimulus, +/-0.5 dB.
    assert abs(clean["sndr_db"] - REFERENCE_SNDR_DB) <= 0.5, clean
    assert abs(injected["sndr_db"] - expected) <= 0.3, (injected, expected)
    assert clean["sndr_db"] - injected["sndr_db"] > 10, "injection did not lower the score"
