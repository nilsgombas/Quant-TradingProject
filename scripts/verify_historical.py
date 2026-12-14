"""Cross-check the historical CLI using a separate scan of each source CSV."""

import argparse
import csv
import hashlib
import json
import subprocess
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path


def scan_messages(path: Path) -> dict:
    counts: Counter[str] = Counter()
    gaps = []
    first = previous = None
    ties = 0
    rows = 0
    with path.open(newline="", encoding="utf-8-sig") as handle:
        for rows, (time, event_type, *_fields) in enumerate(csv.reader(handle), start=1):
            numerator, denominator = Decimal(time).as_integer_ratio()
            whole, remainder = divmod(numerator * 1_000_000_000, denominator)
            timestamp = whole + (2 * remainder > denominator or (2 * remainder == denominator and whole % 2 == 1))
            counts[str(int(event_type))] += 1
            if previous is None:
                first = timestamp
            elif timestamp == previous:
                ties += 1
            else:
                gaps.append((timestamp - previous, rows, previous, timestamp))
            previous = timestamp
    gaps.sort(key=lambda gap: (-gap[0], gap[1]))
    return {
        "rows": rows,
        "event_counts": dict(sorted(counts.items())),
        "first_timestamp_ns": first,
        "last_timestamp_ns": previous,
        "adjacent_timestamp_ties": ties,
        "largest_gaps": [
            {"gap_ns": gap, "previous_timestamp_ns": start, "next_timestamp_ns": end, "next_row": row}
            for gap, row, start, end in gaps[:5]
        ],
    }


def scan_orderbook(path: Path) -> tuple[int, int]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.reader(handle)
        first = next(reader, [])
        if not first or len(first) % 4:
            raise ValueError(f"{path}: expected four fields per order-book level")
        return 1 + sum(1 for _ in reader), len(first) // 4


def file_identity(path: Path, rows: int) -> dict:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return {"filename": path.name, "sha256": digest.hexdigest(), "rows": rows}


def verify_historical(messages: Path, orderbook: Path) -> dict:
    expected = scan_messages(messages)
    book_rows, levels = scan_orderbook(orderbook)
    if expected["rows"] != book_rows:
        raise ValueError(f"row counts differ: {messages.name} has {expected['rows']}, {orderbook.name} has {book_rows}")
    expected["levels"] = levels

    command = [sys.executable, "-B", "-m", "quant_market_maker", "historical", str(messages), str(orderbook)]
    result = subprocess.run(command, capture_output=True, text=True, check=True)
    actual = json.loads(result.stdout)
    mismatches = {
        field: {"independent": value, "cli": actual.get(field)}
        for field, value in expected.items() if field not in actual or actual[field] != value
    }
    return {
        "inputs": {"messages": file_identity(messages, expected["rows"]), "orderbook": file_identity(orderbook, book_rows)},
        "metrics": expected,
        "mismatches": mismatches,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("messages", type=Path)
    parser.add_argument("orderbook", type=Path)
    args = parser.parse_args()
    try:
        report = verify_historical(args.messages, args.orderbook)
    except subprocess.CalledProcessError as error:
        parser.error(error.stderr.strip() or f"historical command exited with status {error.returncode}")
    except (OSError, ValueError, ArithmeticError, csv.Error) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))
    return int(bool(report["mismatches"]))


if __name__ == "__main__":
    sys.exit(main())
