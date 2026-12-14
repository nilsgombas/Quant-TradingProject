import hashlib
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from scripts.verify_historical import scan_messages, verify_historical


class HistoricalVerificationTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.messages = Path(directory.name) / "messages.csv"
        self.book = Path(directory.name) / "book.csv"
        times = (
            "34200.000000000500000000000000000001", "34201.000000000996", "34201.000000001", "34202.000000001",
            "34203.000000001", "34204.000000001", "34205.000000001", "34206.000000001",
        )
        self.messages.write_text(
            "".join(f"{time},1,{row},100,1000100,-1\n" for row, time in enumerate(times, start=1)),
            encoding="utf-8",
        )
        self.book.write_text("1000100,100,999900,50\n" * len(times), encoding="utf-8")

    def test_verifier_matches_cli_and_reports_input_identity(self):
        command = [sys.executable, "-B", "scripts/verify_historical.py", self.messages, self.book]
        report = json.loads(subprocess.check_output(command))
        self.assertEqual(report["mismatches"], {})
        metrics = report["metrics"]
        self.assertEqual((metrics["rows"], metrics["levels"], metrics["adjacent_timestamp_ties"]), (8, 1, 1))
        self.assertEqual(metrics["event_counts"], {"1": 8})
        self.assertEqual(metrics["first_timestamp_ns"], 34_200_000_000_001)
        self.assertEqual(metrics["last_timestamp_ns"], 34_206_000_000_001)
        self.assertEqual([gap["next_row"] for gap in metrics["largest_gaps"]], [2, 4, 5, 6, 7])
        for role, path in (("messages", self.messages), ("orderbook", self.book)):
            self.assertEqual(report["inputs"][role], {
                "filename": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "rows": 8,
            })

    def test_verifier_reports_the_values_when_a_cli_metric_disagrees(self):
        cli_report = scan_messages(self.messages)
        cli_report.update(levels=1, adjacent_timestamp_ties=0)
        with patch("scripts.verify_historical.subprocess.run") as run:
            run.return_value.stdout = json.dumps(cli_report)
            report = verify_historical(self.messages, self.book)
        self.assertEqual(report["mismatches"], {"adjacent_timestamp_ties": {"independent": 1, "cli": 0}})

    def test_rejects_different_raw_row_totals(self):
        self.book.write_text("1000100,100,999900,50\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "messages.csv has 8, book.csv has 1"):
            verify_historical(self.messages, self.book)
