from dataclasses import dataclass
from random import Random
from typing import Literal

from .book import Order, OrderBook, Side


Scenario = Literal["quiet", "uptrend"]
Policy = Literal["fixed", "skewed"]


@dataclass(frozen=True, slots=True)
class MarketEvent:
    reference: int
    bid_depth: int
    ask_depth: int
    taker_side: Side
    taker_quantity: int


@dataclass(frozen=True, slots=True)
class Settings:
    half_spread: int = 2
    quote_size: int = 4
    inventory_limit: int = 20
    fee: int = 1
    units_per_skew_tick: int = 4

    def __post_init__(self) -> None:
        for name in ("half_spread", "quote_size", "inventory_limit", "units_per_skew_tick"):
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if type(self.fee) is not int or self.fee < 0:
            raise ValueError("fee must be a nonnegative integer")


@dataclass(frozen=True, slots=True)
class Snapshot:
    reference: int
    best_bid: int | None
    best_ask: int | None
    inventory: int
    cash: int
    pnl: int
    fees: int
    units_traded: int
    execution_edge: int
    inventory_mark: int


def generate_tape(scenario: Scenario, seed: int, steps: int) -> tuple[MarketEvent, ...]:
    if scenario not in ("quiet", "uptrend") or steps < 1:
        raise ValueError("provide a supported scenario and a positive step count")
    rng = Random(seed)
    start = reference = 10_000
    price_changes = (-2, -1, 0, 0, 1, 2) if scenario == "quiet" else (-1, 0, 0, 1, 1, 2)
    tape = []
    for _ in range(steps):
        reference += rng.choice(price_changes)
        if scenario == "quiet":
            reference = min(start + 8, max(start - 8, reference))
        reference = max(10, reference)
        buy_probability = 0.5 if scenario == "quiet" else 0.77
        tape.append(
            MarketEvent(
                reference,
                rng.randint(1, 6),
                rng.randint(1, 6),
                Side.BUY if rng.random() < buy_probability else Side.SELL,
                rng.randint(1, 9),
            )
        )
    return tuple(tape)


def replay(
    tape: tuple[MarketEvent, ...], policy: Policy, settings: Settings = Settings()
) -> list[Snapshot]:
    if policy not in ("fixed", "skewed"):
        raise ValueError(f"unknown quoting policy: {policy}")

    book = OrderBook()
    inventory = cash = fees = units_traded = execution_edge = inventory_mark = 0
    history = []
    for event in tape:
        if history:
            inventory_mark += inventory * (event.reference - history[-1].reference)
        for order_id in ("external-bid", "external-ask", "deep-bid", "deep-ask", "maker-bid", "maker-ask"):
            book.cancel(order_id)

        for side, label, depth in ((Side.BUY, "bid", event.bid_depth), (Side.SELL, "ask", event.ask_depth)):
            book.submit(Order(f"external-{label}", side, depth, event.reference - side * 2))
            book.submit(Order(f"deep-{label}", side, 12, event.reference - side * 4))

        shift = 0
        if policy == "skewed":
            magnitude = abs(inventory) // settings.units_per_skew_tick
            shift = magnitude if inventory >= 0 else -magnitude

        center = event.reference - shift
        bid = min(center - settings.half_spread, event.reference + 1)
        ask = max(center + settings.half_spread, event.reference - 1, 1)
        for side, label, price in ((Side.BUY, "bid", bid), (Side.SELL, "ask", ask)):
            size = min(settings.quote_size, settings.inventory_limit - side * inventory)
            if size > 0 and price > 0:
                book.submit(Order(f"maker-{label}", side, size, price))

        for trade in book.submit(Order("flow", event.taker_side, event.taker_quantity)):
            if trade.maker_id in ("maker-bid", "maker-ask"):
                signed_quantity = -trade.taker_side * trade.quantity
                fee = settings.fee * trade.quantity
                inventory += signed_quantity
                cash -= signed_quantity * trade.price + fee
                fees += fee
                units_traded += trade.quantity
                execution_edge += signed_quantity * (event.reference - trade.price)

        history.append(
            Snapshot(
                event.reference,
                book.best_price(Side.BUY),
                book.best_price(Side.SELL),
                inventory,
                cash,
                cash + inventory * event.reference,
                fees,
                units_traded,
                execution_edge,
                inventory_mark,
            )
        )
    return history
