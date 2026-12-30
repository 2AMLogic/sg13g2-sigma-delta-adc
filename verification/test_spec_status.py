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

    def test_only_evidenced_rows_are_ratified(self):
        """Analog and layout rows stay proposed until circuit evidence exists."""
        text = (SPEC / "target-spec.md").read_text(encoding="utf-8")
        rows = {}
        for line in text.splitlines():
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            if line.startswith("|") and cells[-1] in ("Ratified", "Proposed"):
                rows[cells[0]] = cells[-1]
        self.assertEqual(len(rows), 10, f"Rows with a status: {rows}")
        ratified = {name for name, status in rows.items() if status == "Ratified"}
        self.assertEqual(ratified, {"Rates", "PCM scale"})
        self.assertIn("**Status: partially ratified**", text)
        record = SPEC / "decision-records/DR-0001-modulator-supply-and-ktc.md"
        self.assertIn("**Status: proposed**", record.read_text(encoding="utf-8"))
