import hashlib
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from quant_market_maker.historical import audit_lobster, read_lobster, timestamp_ns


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

    def test_sparse_levels_and_rounded_timestamp_ties_remain_in_source_order(self):
        self.messages.write_text(
            "34200.000000001004,1,31,40,103,-1\n34200.000000001,3,31,40,103,-1\n",
            encoding="utf-8",
        )
        self.book.write_text(
            "103,40,-9999999999,0,9999999999,0,-9999999999,0\n"
            "9999999999,0,-9999999999,0,9999999999,0,-9999999999,0\n",
            encoding="utf-8",
        )
        first, second = read_lobster(self.messages, self.book)
        self.assertEqual((first.event_type, second.event_type), (1, 3))
        self.assertEqual(first.timestamp_ns, second.timestamp_ns)
        self.assertEqual(len(second.book), 8)
        self.assertEqual(second.book[1::2], (0, 0, 0, 0))
        report = audit_lobster(self.messages, self.book)
        self.assertEqual((report["levels"], report["adjacent_timestamp_ties"]), (2, 1))
        self.assertEqual(report["message_book_check"]["skipped_by_reason"], {
            "event_type_not_checked": 1, "price_not_unambiguously_displayed_in_both": 1,
        })

    def test_extra_fractional_digits_round_to_nearest_nanosecond(self):
        self.assertEqual(timestamp_ns("34397.878728270996"), 34_397_878_728_271)
        self.assertEqual(timestamp_ns("51027.166903456004"), 51_027_166_903_456)
        self.assertEqual(timestamp_ns("1.000000002500"), 1_000_000_002)
        self.assertEqual(timestamp_ns("1.000000003500"), 1_000_000_004)
        self.assertEqual(timestamp_ns("1.9999999996"), 2_000_000_000)

    def test_cli_outputs_reproducible_audit(self):
        command = [sys.executable, "-B", "-m", "quant_market_maker", "historical", self.messages, self.book]
        first = subprocess.check_output(command)
        self.assertEqual(first, subprocess.check_output(command))
        audit = json.loads(first)
        self.assertEqual((audit["rows"], audit["levels"], audit["adjacent_timestamp_ties"]), (3, 1, 1))
        self.assertEqual(audit["event_counts"], {"1": 1, "4": 1, "7": 1})
        self.assertEqual([(gap["next_row"], gap["gap_ns"]) for gap in audit["largest_gaps"]], [(3, 1_000_000_002)])

    def test_checks_displayed_reductions_and_reports_why_rows_were_skipped(self):
        self.messages.write_text(
            "1,4,10,5,101,-1\n"
            "2,2,10,10,101,-1\n"
            "3,4,20,5,99,1\n"
            "4,3,11,25,101,-1\n"
            "5,3,20,45,99,1\n"
            "6,5,0,12,98,1\n"
            "7,2,23,5,98,0\n",
            encoding="utf-8",
        )
        self.book.write_text(
            "101,50,99,50\n101,40,99,50\n101,40,99,45\n101,20,99,45\n"
            "101,20,98,50\n101,20,98,50\n101,20,98,50\n",
            encoding="utf-8",
        )
        check = audit_lobster(self.messages, self.book)["message_book_check"]
        self.assertEqual((check["verified_rows"], check["unexpected_rows"], check["skipped_rows"]), (2, 1, 4))
        self.assertEqual(check["skipped_by_reason"], {
            "event_type_not_checked": 1,
            "invalid_reduction_fields": 1,
            "no_previous_snapshot": 1,
            "price_not_unambiguously_displayed_in_both": 1,
        })
        self.assertEqual(check["unexpected_examples"], [{
            "row": 4, "event_type": 3, "order_id": 11, "price": 101, "direction": -1,
            "expected_reduction": 25, "observed_reduction": 20,
        }])

    def test_detects_an_equal_length_pair_with_snapshots_shifted_by_one_row(self):
        self.messages.write_text(
            "1,1,1,100,101,-1\n2,2,1,10,101,-1\n3,4,1,20,101,-1\n4,3,2,30,101,-1\n",
            encoding="utf-8",
        )
        snapshots = ["101,100,99,50", "101,90,99,50", "101,70,99,50", "101,40,99,50", "101,35,99,50"]
        self.book.write_text("\n".join(snapshots[:-1]) + "\n", encoding="utf-8")
        aligned = audit_lobster(self.messages, self.book)["message_book_check"]
        self.book.write_text("\n".join(snapshots[1:]) + "\n", encoding="utf-8")
        shifted = audit_lobster(self.messages, self.book)["message_book_check"]
        self.assertEqual((aligned["verified_rows"], aligned["unexpected_rows"]), (3, 0))
        self.assertEqual((shifted["verified_rows"], shifted["unexpected_rows"]), (0, 3))
        self.assertEqual([example["row"] for example in shifted["unexpected_examples"]], [2, 3, 4])

    def test_checks_deeper_prices_and_skips_ambiguous_duplicate_levels(self):
        self.messages.write_text(
            "1,1,8,40,103,-1\n2,2,8,15,103,-1\n3,4,8,5,103,-1\n", encoding="utf-8",
        )
        self.book.write_text(
            "101,50,99,50,103,40,98,60\n"
            "101,50,99,50,103,25,98,60\n"
            "103,20,99,50,103,10,98,60\n",
            encoding="utf-8",
        )
        check = audit_lobster(self.messages, self.book)["message_book_check"]
        self.assertEqual((check["verified_rows"], check["unexpected_rows"]), (1, 0))
        self.assertEqual(check["skipped_by_reason"], {
            "event_type_not_checked": 1, "price_not_unambiguously_displayed_in_both": 1,
        })

    def test_reports_first_unpaired_row_in_either_file(self):
        for path in (self.messages, self.book):
            with self.subTest(path=path.name):
                original = path.read_text(encoding="utf-8")
                path.write_text(original.splitlines()[0] + "\n", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, rf"{path.name}, row 2: missing"):
                    audit_lobster(self.messages, self.book)
                path.write_text(original, encoding="utf-8")

    def test_cli_identifies_corrupted_input_at_the_offending_line(self):
        command = [sys.executable, "-B", "-m", "quant_market_maker", "historical", self.messages, self.book]
        cases = (
            (self.book, b"-9999999999,0", b"-9999999999,-1", "book.csv, row 2: order-book sizes"),
            (self.book, b"-9999999999,0", b"-9999999999,\xff", "book.csv, row 2: invalid literal"),
            (self.messages, b",4,2,50,", b',4,2,"50"broken,', "messages.csv, near line 2:"),
        )
        for path, original_value, invalid_value, diagnostic in cases:
            with self.subTest(diagnostic=diagnostic):
                original = path.read_bytes()
                path.write_bytes(original.replace(original_value, invalid_value, 1))
                try:
                    result = subprocess.run(command, capture_output=True, text=True)
                finally:
                    path.write_bytes(original)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertIn(diagnostic, result.stderr)

    @skipUnless(sys.platform in ("win32", "linux", "darwin"), "peak resident memory platform support")
    def test_profiler_records_peak_memory_and_hashes_the_audit(self):
        command = [sys.executable, "-B", "-m", "scripts.profile_historical", self.messages, self.book]
        profile = json.loads(subprocess.check_output(command))
        payload = json.dumps(audit_lobster(self.messages, self.book), sort_keys=True, separators=(",", ":"))
        self.assertEqual(profile["audit_sha256"], hashlib.sha256(payload.encode("utf-8")).hexdigest())
        self.assertEqual(profile["rows"], 3)
        self.assertGreaterEqual(profile["elapsed_seconds"], 0)
        self.assertGreater(profile["peak_resident_bytes"], 0)

    def test_rejects_malformed_rows_and_backward_timestamps(self):
        for path, row, original_value, bad_value, error in (
            (self.messages, 3, "34201.000000009", "34199", "timestamp precedes"),
            (self.messages, 3, "34201.000000009", "34201.bad", "expected decimal seconds after midnight"),
            (self.book, 2, "-9999999999,0", "-9999999999", "expected 4 order-book fields"),
        ):
            with self.subTest(error=error):
                original = path.read_text(encoding="utf-8")
                path.write_text(original.replace(original_value, bad_value, 1), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, rf"{path.name}, row {row}: {error}"):
                    audit_lobster(self.messages, self.book)
                path.write_text(original, encoding="utf-8")
