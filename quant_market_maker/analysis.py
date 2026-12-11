from dataclasses import dataclass
from fractions import Fraction
from math import sqrt
from random import Random
from statistics import fmean, stdev

from .book import Order, OrderBook, Side
from .simulation import Scenario, Settings, generate_tape, replay


def fill_tail(depth: int, taker_max: int, units: int) -> Fraction:
    """Return P(fill >= units | a taker arrives) for uniform taker sizes."""
    if depth < 0 or taker_max < 1 or units < 1:
        raise ValueError("depth must be nonnegative, and taker_max and units positive")
    return Fraction(max(0, taker_max - depth - units + 1), taker_max)


def expected_fill(depth: int, taker_max: int, quote_size: int) -> Fraction:
    """Use the tail-sum formula for a fill bounded by quote_size."""
    if quote_size < 1:
        raise ValueError("quote_size must be positive")
    return sum((fill_tail(depth, taker_max, units) for units in range(1, quote_size + 1)), Fraction())


def sample_fills(depth: int, taker_max: int, quote_size: int, trials: int, seed: int) -> tuple[float, float]:
    """Measure any-fill probability and mean fill through the matching engine."""
    fill_tail(depth, taker_max, 1)
    if quote_size < 1 or trials < 1:
        raise ValueError("quote_size and trials must be positive")
    rng = Random(seed)
    filled_trials = filled_units = 0
    for _ in range(trials):
        book = OrderBook()
        if depth:
            book.submit(Order("queue", Side.SELL, depth, 100))
        book.submit(Order("quote", Side.SELL, quote_size, 100))
        trades = book.submit(Order("market", Side.BUY, rng.randint(1, taker_max)))
        fill = sum(trade.quantity for trade in trades if trade.maker_id == "quote")
        filled_trials += fill > 0
        filled_units += fill
    return filled_trials / trials, filled_units / trials


@dataclass(frozen=True, slots=True)
class Comparison:
    fixed_pnl: float
    skewed_pnl: float
    delta: float
    ci_low: float
    ci_high: float
    fixed_peak_inventory: float
    skewed_peak_inventory: float


def compare_policies(
    scenario: Scenario, seed: int, steps: int, runs: int, settings: Settings = Settings()
) -> Comparison:
    if runs < 30:
        raise ValueError("the normal-approximation interval requires at least 30 simulated paths")

    fixed_pnls, skewed_pnls, deltas = [], [], []
    fixed_peaks, skewed_peaks = [], []
    rng = Random(seed)
    for _ in range(runs):
        tape = generate_tape(scenario, rng.getrandbits(64), steps)
        fixed = replay(tape, "fixed", settings)
        skewed = replay(tape, "skewed", settings)
        fixed_pnls.append(fixed[-1].pnl)
        skewed_pnls.append(skewed[-1].pnl)
        deltas.append(skewed[-1].pnl - fixed[-1].pnl)
        fixed_peaks.append(max(abs(row.inventory) for row in fixed))
        skewed_peaks.append(max(abs(row.inventory) for row in skewed))

    delta = fmean(deltas)
    margin = 1.96 * stdev(deltas) / sqrt(runs)
    return Comparison(
        fmean(fixed_pnls), fmean(skewed_pnls), delta, delta - margin, delta + margin,
        fmean(fixed_peaks), fmean(skewed_peaks),
    )
