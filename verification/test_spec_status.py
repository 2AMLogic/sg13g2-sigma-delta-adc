"""Check that each issue #1 record declares one ratification status."""

import re
import unittest
from pathlib import Path


SPEC = Path(__file__).resolve().parents[1] / "spec"


class SpecStatusTest(unittest.TestCase):
    def test_each_record_has_one_status(self):
        for record in (
            SPEC / "target-spec.md",
            SPEC / "decision-records/DR-0001-modulator-supply-and-ktc.md",
        ):
            with self.subTest(record=record.name):
                statuses = re.findall(
                    r"\bStatus:\s*(proposed|partially ratified|ratified)\b",
                    record.read_text(encoding="utf-8"),
                    flags=re.IGNORECASE,
                )
                self.assertEqual(len(statuses), 1, f"Declared statuses: {statuses}")
