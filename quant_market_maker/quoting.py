from collections import deque
from dataclasses import dataclass

from .book import OrderBook, Side


MAX_TAKER_SIZE = 9
FLOW_WINDOW = 50


def fill_size(taker_size: int, depth: int, quote_size: int) -> int:
    return min(quote_size, max(0, taker_size - depth))


class OrderFlow:
    """Rolling empirical joint distribution with one prior count per side and size."""

    def __init__(self) -> None:
        self._counts = {side: [1] * MAX_TAKER_SIZE for side in Side}
        self._history: deque[tuple[Side, int]] = deque()

    @property
    def total(self) -> int:
        return 2 * MAX_TAKER_SIZE + len(self._history)

    def observe(self, taker_side: Side, quantity: int) -> None:
        if not 1 <= quantity <= MAX_TAKER_SIZE:
            raise ValueError(f"taker size must be between 1 and {MAX_TAKER_SIZE}")
        if len(self._history) == FLOW_WINDOW:
            old_side, old_quantity = self._history.popleft()
            self._counts[old_side][old_quantity - 1] -= 1
        self._history.append((taker_side, quantity))
        self._counts[taker_side][quantity - 1] += 1

    def fill_counts(self, quote_side: Side, depth: int, quote_size: int) -> list[int]:
        """Return counts for fills of 0 through quote_size, including same-side arrivals."""
        counts = [0] * (quote_size + 1)
        for size, count in enumerate(self._counts[Side(-quote_side)], start=1):
            counts[fill_size(size, depth, quote_size)] += count
        counts[0] += sum(self._counts[quote_side])
        return counts


@dataclass(frozen=True, slots=True)
class Quote:
    price: int
    quantity: int


@dataclass(slots=True)
class RestingQuote:
    order_id: str
    price: int
    remaining: int
    filled: bool = False


def probability_quote(
    book: OrderBook,
    flow: OrderFlow,
    side: Side,
    reference: int,
    inventory: int,
    quantity: int,
    fee: int,
    risk_penalty: float,
    resting: RestingQuote | None,
    *,
    use_queue_depth: bool = True,
) -> Quote | None:
    best_score = 0.0
    selected = None
    opposing = book.best_price(Side(-side))
    for edge in range(1, 5):
        price = reference - side * edge
        if opposing is not None and side * (price - opposing) >= 0:
            continue
        keep = resting is not None and price == resting.price and resting.remaining <= quantity
        depth = 0
        if use_queue_depth:
            depth = book.queue_depth(side, price, resting.order_id if resting else None, retain_priority=keep)
        size = resting.remaining if keep else quantity
        counts = flow.fill_counts(side, depth, size)
        first = sum(fill * count for fill, count in enumerate(counts))
        second = sum(fill * fill * count for fill, count in enumerate(counts))
        # All candidates share the same probability denominator. Compare the numerators.
        score = (edge - fee) * first - risk_penalty * (2 * inventory * side * first + second)
        if score > best_score:
            best_score = score
            selected = Quote(price, size)
    return selected
