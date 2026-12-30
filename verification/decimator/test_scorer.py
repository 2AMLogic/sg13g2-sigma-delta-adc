"""Known-power fixtures for the scorer (no simulator)."""

import unittest

import numpy as np

import scorer


class KnownPower(unittest.TestCase):
    def test_sndr_of_tone_plus_known_spur(self):
        n = np.arange(2048)
        tone = np.sin(2 * np.pi * 67 * n / 2048)
        for level_db in (-40, -60, -80):
            x = tone + 10 ** (level_db / 20) * np.sin(2 * np.pi * 201 * n / 2048 + 1.0)
            got = scorer.score(x, 32000.0, 67, 8000.0)
            self.assertAlmostEqual(got["sndr_db"], -level_db, delta=0.01)
            self.assertAlmostEqual(got["enob_bits"], (-level_db - 1.76) / 6.02, delta=0.01)

    def test_out_of_band_power_is_ignored(self):
        n = np.arange(2048)
        x = (np.sin(2 * np.pi * 67 * n / 2048) + 0.001 * np.sin(2 * np.pi * 201 * n / 2048)
             + 0.5 * np.sin(2 * np.pi * 800 * n / 2048))
        self.assertAlmostEqual(scorer.score(x, 32000.0, 67, 8000.0)["sndr_db"], 60, delta=0.01)


if __name__ == "__main__":
    unittest.main()
