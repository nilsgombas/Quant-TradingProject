import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from quant_market_maker.historical import audit_lobster, read_lobster


class HistoricalTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.messages = Path(directory.name) / "messages.csv"
        self.book = Path(directory.name) / "book.csv"
        self.messages.write_text(
            "34200.000000007,1,8,100,1000100,-1\n"
            "34200.000000007,4,2,50,999900,1\n"
            "34201.000000009,7,0,0,-1,-1\n",
            encoding="utf-8",
        )
        self.book.write_text(
            "1000100,100,999900,50\n1000100,100,-9999999999,0\n1000100,100,-9999999999,0\n",
            encoding="utf-8",
        )

    def test_tied_timestamps_preserve_source_order_and_pairing(self):
        first, second, third = read_lobster(self.messages, self.book)
        self.assertEqual((first.order_id, second.order_id), (8, 2))
        self.assertEqual(first.timestamp_ns, 34_200_000_000_007)
        self.assertEqual(first.timestamp_ns, second.timestamp_ns)
        self.assertEqual(second.book, (1000100, 100, -9999999999, 0))
        self.assertEqual((third.event_type, third.price), (7, -1))

    def test_cli_outputs_reproducible_audit(self):
        command = [sys.executable, "-B", "-m", "quant_market_maker", "historical", self.messages, self.book]
        first = subprocess.check_output(command)
        self.assertEqual(first, subprocess.check_output(command))
        audit = json.loads(first)
        self.assertEqual((audit["rows"], audit["levels"], audit["adjacent_timestamp_ties"]), (3, 1, 1))
        self.assertEqual(audit["event_counts"], {"1": 1, "4": 1, "7": 1})
        self.assertEqual([(gap["next_row"], gap["gap_ns"]) for gap in audit["largest_gaps"]], [(3, 1_000_000_002)])

    def test_reports_first_unpaired_row_in_either_file(self):
        for path in (self.messages, self.book):
            with self.subTest(path=path.name):
                original = path.read_text(encoding="utf-8")
                path.write_text(original.splitlines()[0] + "\n", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, rf"{path.name}, row 2: missing"):
                    audit_lobster(self.messages, self.book)
                path.write_text(original, encoding="utf-8")

    def test_rejects_malformed_rows_and_backward_timestamps(self):
        for path, row, original_value, bad_value, error in (
            (self.messages, 3, "34201.000000009", "34199", "timestamp precedes"),
            (self.messages, 3, "34201.000000009", "34201.0000000009", "expected seconds after midnight"),
            (self.book, 2, "-9999999999,0", "-9999999999", "expected 4 order-book fields"),
        ):
            with self.subTest(error=error):
                original = path.read_text(encoding="utf-8")
                path.write_text(original.replace(original_value, bad_value, 1), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, rf"{path.name}, row {row}: {error}"):
                    audit_lobster(self.messages, self.book)
                path.write_text(original, encoding="utf-8")
