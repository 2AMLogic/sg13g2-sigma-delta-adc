"""Hann-windowed in-band SNDR / ENOB of a coherently sampled PCM capture."""

from __future__ import annotations

import numpy as np

HALF_WIDTH = 3  # bins each side of the tone (and above DC) excluded


def score(samples, fs_hz: float, tone_bin: int, band_hz: float) -> dict:
    """Signal is the tone bins; noise plus distortion is every other in-band
    bin above DC. The tone must be coherent: ``tone_bin`` cycles per record."""
    x = np.asarray(samples, dtype=float)
    n = x.size
    band = int(band_hz * n / fs_hz)
    if not (2 * HALF_WIDTH < tone_bin < band - HALF_WIDTH and band <= n // 2):
        raise ValueError("tone or band outside the gradable range")
    window = 0.5 - 0.5 * np.cos(2 * np.pi * np.arange(n) / n)  # periodic Hann
    power = np.abs(np.fft.rfft(window * x)) ** 2
    tone = slice(tone_bin - HALF_WIDTH, tone_bin + HALF_WIDTH + 1)
    signal = power[tone].sum()
    residual = power[: band + 1].copy()
    residual[: HALF_WIDTH + 1] = 0
    residual[tone] = 0
    sndr = float(10 * np.log10(signal / residual.sum()))
    return {"sndr_db": sndr, "enob_bits": (sndr - 1.76) / 6.02}
