"""Hann-windowed in-band SNDR / ENOB of a coherently sampled PCM capture."""

from __future__ import annotations

import numpy as np

HALF_WIDTH = 3  # bins each side of the tone (and above DC) excluded


def band_powers(samples, fs_hz, tone_bin, band_hz, *, tone_width, dc_width):
    """One-sided mean-square signal and residual for a coherent Hann capture."""
    x = np.asarray(samples, dtype=float)
    n = x.size
    band = int(band_hz * n / fs_hz)
    if not (dc_width + tone_width < tone_bin < band - tone_width and band <= n // 2):
        raise ValueError("tone or band outside the gradable range")
    window = 0.5 - 0.5 * np.cos(2 * np.pi * np.arange(n) / n)  # periodic Hann
    power = 2 * np.abs(np.fft.rfft(window * x)) ** 2 / (n * np.sum(window**2))
    if n % 2 == 0:
        power[-1] /= 2  # Nyquist has no negative-frequency partner
    tone = slice(tone_bin - tone_width, tone_bin + tone_width + 1)
    signal = power[tone].sum()
    residual = power[: band + 1].copy()
    residual[: dc_width + 1] = 0
    residual[tone] = 0
    return signal, residual.sum()


def score(samples, fs_hz: float, tone_bin: int, band_hz: float) -> dict:
    """Use the RTL regression's three-bin guards around DC and the tone."""
    signal, residual = band_powers(
        samples, fs_hz, tone_bin, band_hz, tone_width=HALF_WIDTH, dc_width=HALF_WIDTH
    )
    sndr = float(10 * np.log10(signal / residual))
    return {"sndr_db": sndr, "enob_bits": (sndr - 1.76) / 6.02}
