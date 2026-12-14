import csv
from collections import Counter
from dataclasses import dataclass
from heapq import heappush, heappushpop
from itertools import zip_longest
from pathlib import Path
from typing import Iterator


NANOSECONDS_PER_SECOND = 1_000_000_000
DISPLAYED_REDUCTIONS = (2, 3, 4)


@dataclass(frozen=True, slots=True)
class HistoricalRow:
    row: int
    timestamp_ns: int
    event_type: int
    order_id: int
    size: int
    price: int
    direction: int
    # Each level contains ask price, ask size, bid price, and bid size.
    book: tuple[int, ...]


def timestamp_ns(value: str) -> int:
    value = value.strip()
    seconds, point, fraction = value.partition(".")
    if not value.isascii() or not seconds.isdecimal() or (point and not fraction.isdecimal()):
        raise ValueError("expected decimal seconds after midnight")
    whole_nanoseconds = int(seconds) * NANOSECONDS_PER_SECOND + int(fraction[:9].ljust(9, "0"))
    # Older samples can include extra fractional digits. Round exactly, with ties to even.
    remainder = fraction[9:].rstrip("0")
    if remainder > "5" or (remainder == "5" and whole_nanoseconds % 2):
        whole_nanoseconds += 1
    return whole_nanoseconds


def csv_rows(path: Path) -> Iterator[list[str]]:
    # Keep malformed bytes in their fields so numeric validation can report the offending row.
    with path.open(newline="", encoding="utf-8-sig", errors="surrogateescape") as handle:
        reader = csv.reader(handle, strict=True)
        try:
            yield from reader
        except csv.Error as error:
            raise ValueError(f"{path}, near line {reader.line_num or 1}: {error}") from error


def read_lobster(messages: Path, orderbook: Path) -> Iterator[HistoricalRow]:
    """Read the paired rows in source order. Each snapshot follows its message event."""
    previous = -1
    width = None
    for row, (message, book) in enumerate(zip_longest(csv_rows(messages), csv_rows(orderbook)), start=1):
        if message is None:
            raise ValueError(f"{messages}, row {row}: missing message for order-book row in {orderbook}")
        if book is None:
            raise ValueError(f"{orderbook}, row {row}: missing snapshot for message in {messages}")
        try:
            if len(message) != 6:
                raise ValueError("expected six message fields")
            time = timestamp_ns(message[0])
            event_type, order_id, size, price, direction = map(int, message[1:])
            if not 1 <= event_type <= 7:
                raise ValueError(f"unsupported event type {event_type}")
            if time < previous:
                raise ValueError("timestamp precedes the previous row")
        except ValueError as error:
            raise ValueError(f"{messages}, row {row}: {error}") from error
        try:
            if width is None:
                if not book or len(book) % 4:
                    raise ValueError("expected four fields per order-book level")
                width = len(book)
            if len(book) != width:
                raise ValueError(f"expected {width} order-book fields, got {len(book)}")
            snapshot = tuple(map(int, book))
            if any(size < 0 for size in snapshot[1::2]):
                raise ValueError("order-book sizes must be nonnegative")
        except ValueError as error:
            raise ValueError(f"{orderbook}, row {row}: {error}") from error
        previous = time
        yield HistoricalRow(row, time, event_type, order_id, size, price, direction, snapshot)
    if width is None:
        raise ValueError(f"{messages} and {orderbook}, row 1: both files are empty")


def displayed_size(book: tuple[int, ...], price: int, direction: int) -> int | None:
    offset = 0 if direction == -1 else 2
    sizes = [book[index + 1] for index in range(offset, len(book), 4)
             if book[index] == price and book[index + 1] > 0]
    return sizes[0] if len(sizes) == 1 else None


def audit_lobster(messages: Path, orderbook: Path) -> dict:
    counts: Counter[int] = Counter()
    skipped: Counter[str] = Counter()
    gaps: list[tuple[int, int, int]] = []
    mismatch_examples = []
    verified = mismatches = 0
    previous_book = None
    first = last = None
    levels = 0
    ties = 0
    for event in read_lobster(messages, orderbook):
        counts[event.event_type] += 1
        if last is None:
            first = event.timestamp_ns
            levels = len(event.book) // 4
        else:
            gap = event.timestamp_ns - last
            if gap == 0:
                ties += 1
            else:
                entry = (gap, -event.row, last)
                if len(gaps) < 5:
                    heappush(gaps, entry)
                else:
                    heappushpop(gaps, entry)
        last = event.timestamp_ns

        if event.event_type not in DISPLAYED_REDUCTIONS:
            skipped["event_type_not_checked"] += 1
        elif previous_book is None:
            skipped["no_previous_snapshot"] += 1
        elif event.direction not in (-1, 1) or event.price <= 0 or event.size <= 0:
            skipped["invalid_reduction_fields"] += 1
        else:
            before = displayed_size(previous_book, event.price, event.direction)
            after = displayed_size(event.book, event.price, event.direction)
            if before is None or after is None:
                skipped["price_not_unambiguously_displayed_in_both"] += 1
            elif before - after == event.size:
                verified += 1
            else:
                mismatches += 1
                if len(mismatch_examples) < 5:
                    mismatch_examples.append({
                        "row": event.row, "event_type": event.event_type, "order_id": event.order_id,
                        "price": event.price, "direction": event.direction, "expected_reduction": event.size,
                        "observed_reduction": before - after,
                    })
        previous_book = event.book

    return {
        "rows": counts.total(),
        "levels": levels,
        "first_timestamp_ns": first,
        "last_timestamp_ns": last,
        "event_counts": dict(sorted(counts.items())),
        "adjacent_timestamp_ties": ties,
        "message_book_check": {
            "verified_rows": verified,
            "unexpected_rows": mismatches,
            "skipped_rows": skipped.total(),
            "skipped_by_reason": dict(sorted(skipped.items())),
            "unexpected_examples": mismatch_examples,
        },
        "largest_gaps": [
            {"gap_ns": gap, "previous_timestamp_ns": start, "next_timestamp_ns": start + gap, "next_row": -row}
            for gap, row, start in sorted(gaps, reverse=True)
        ],
    }
