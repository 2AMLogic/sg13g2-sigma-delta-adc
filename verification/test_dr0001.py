"""DR-0001 ideal loop, overload sweep and PCM replay. Requires NumPy."""

import hashlib
import json
import unittest
from itertools import product
from pathlib import Path

import numpy as np

from decimator import model, scorer


HERE = Path(__file__).resolve().parent
FS = 4_096_000
Q = 1 << 24
NOMINAL = (100, 100, 100, 100)
TONE = 0.5 * 10 ** (-3 / 20)
DISCARD = 1024
CAPTURE = 8192


def sine(peak, frequency, phase, clocks):
    angle = 2 * np.pi * frequency * np.arange(clocks) / FS + np.deg2rad(phase)
    return np.rint(Q * peak * np.sin(angle)).astype(np.int64).tolist()


def loop(samples, ratios):
    """Exact integer states in units of 1/(800 Q) and 1/(200 × 800 Q).

    The integer numerators give coefficients b/800, a/800, c/200 and d/800.
    Convert feedback into each state's units once. Update x2 before changing x1.
    """
    b, a, c, d = ratios
    feedback1 = a * Q
    feedback2 = d * 200 * Q
    x1 = x2 = peak1 = peak2 = 0
    bits = bytearray()
    for sample in samples:
        y = 1 if x2 >= 0 else -1
        bits.append(y > 0)
        x2 += c * x1 - feedback2 * y
        x1 += b * sample - feedback1 * y
        if abs(x1) > peak1:
            peak1 = abs(x1)
        if abs(x2) > peak2:
            peak2 = abs(x2)
    return bits, peak1 / (800 * Q), peak2 / (200 * 800 * Q)


def sweep(peak):
    clocks = 65_536
    inputs = [[round(sign * peak * Q)] * clocks for sign in (-1, 1)]
    for frequency, phase in product((1000, 8000), (0, 90, 270)):
        inputs.append(sine(peak, frequency, phase, clocks))
    settings = [NOMINAL, *product((99, 101), repeat=4)]
    peak1 = peak2 = 0
    for samples, ratios in product(inputs, settings):
        _, x1, x2 = loop(samples, ratios)
        peak1 = max(peak1, x1)
        peak2 = max(peak2, x2)
    return peak1, peak2


def spectrum(codes):
    # D = 0.54 V at minimum supply. Remove mean before the periodic Hann.
    volts = codes[DISCARD:] * (0.54 / 32768)
    rate = FS // model.RATIO
    signal, residual = scorer.band_powers(
        volts - volts.mean(), rate, 1000 * CAPTURE // rate, 8000,
        tone_width=1, dc_width=0,
    )
    return {
        "signal_v_rms": round(float(np.sqrt(signal)), 8),
        "residual_uv_rms": round(float(np.sqrt(residual) * 1e6), 5),
        "signal_to_residual_db": round(float(10 * np.log10(signal / residual)), 5),
    }


def replay():
    measurements = []
    for label, peak in (("-3 dBFS", TONE), ("0 dBFS", 0.5), ("+2.28 dBFS", 0.65)):
        for stage, value in enumerate(sweep(peak), 1):
            measurements.append({
                "name": f"max abs(x{stage}) at {label}",
                "unit": "D",
                "value": round(value, 8),
                "limits": {"max": 0.60},
                "status": "pass" if value <= 0.60 else "fail",
            })

    samples = sine(TONE, 1000, 0, (DISCARD + CAPTURE) * model.RATIO)
    bits, _, _ = loop(samples, NOMINAL)
    ideal = np.clip(np.rint(model.sampled_codes(bits, delay=0)), -32768, 32767)
    return {
        "schema_version": 1,
        "kind": "model-run",
        "method": (
            "DR-0001 ideal loop, 408 cases, 65536 clocks each. PCM at 1.08 V, "
            "1 kHz, -3 dBFS, 1024 words discarded, 8192 scored. "
            "No device models or circuit noise."
        ),
        "status": "pass" if all(m["status"] == "pass" for m in measurements) else "fail",
        "measurements": measurements,
        "pcm": {
            "ideal_ties_even": spectrum(ideal),
            "rtl_reference": spectrum(model.reference_codes(bits)),
        },
    }


class DecisionRecordTest(unittest.TestCase):
    def test_replay(self):
        record = json.loads((HERE / "dr0001-model.json").read_text(encoding="utf-8"))
        provenance = record["provenance"]
        for source in (provenance["input"], *provenance["dependencies"]):
            path = HERE.parent / source["path"]
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(f"sha256:{digest}", source["content_hash"], path.name)
        result = replay()
        self.assertEqual(result["status"], "pass")
        self.assertEqual(result, {key: record[key] for key in result})


if __name__ == "__main__":
    unittest.main()
