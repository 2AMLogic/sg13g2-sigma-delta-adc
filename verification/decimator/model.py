"""Independent reference for rtl/sinc3_decimator.v, and the ideal modulator.

The reference is a direct FIR convolution with the sinc^3 impulse response. It
shares no structure with the RTL's integrator/comb datapath.
"""

from __future__ import annotations

import numpy as np

RATIO = 128
DELAY = 2  # input bits, from the RTL's registered integrator chain
_BOX = np.ones(RATIO, dtype=np.int64)
TAPS = np.convolve(np.convolve(_BOX, _BOX), _BOX)  # 382 taps, sum RATIO**3


def sampled_codes(bits, delay: int) -> np.ndarray:
    """Unrounded bipolar PCM values from the FIR, with zero bit history."""
    x = np.asarray(bits, dtype=np.int64)
    words = x.size // RATIO
    full = np.concatenate([np.zeros(delay, dtype=np.int64), np.convolve(x, TAPS)])
    unipolar = full[RATIO * np.arange(1, words + 1) - 1]
    scale = RATIO**3 // 2  # 2**20 <-> full scale
    return (unipolar - scale) * 32768 / scale


def reference_codes(bits) -> np.ndarray:
    """Expected PCM words for the registered RTL, rounding ties upward."""
    codes = np.floor(sampled_codes(bits, DELAY) + 0.5).astype(np.int64)
    return np.clip(codes, -32768, 32767)


def response(freq_hz: float, fs_hz: float) -> float:
    """sinc^3 magnitude at ``freq_hz``, relative to DC."""
    x = np.pi * freq_hz / fs_hz
    return float(abs(np.sin(RATIO * x) / (RATIO * np.sin(x))) ** 3)


def modulate(u) -> np.ndarray:
    """Ideal second-order 1-bit modulator (two delaying integrators, gain 1/2).

    No noise, mismatch or finite gain. Deterministic for a given input.
    """
    s1 = s2 = 0.0
    bits = np.empty(len(u), dtype=np.int64)
    for n, value in enumerate(np.asarray(u, dtype=float).tolist()):
        v = 1.0 if s2 >= 0.0 else -1.0
        bits[n] = v > 0
        s1, s2 = s1 + 0.5 * (value - v), s2 + 0.5 * (s1 - v)
    return bits
