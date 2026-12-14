from collections import deque
from dataclasses import dataclass
from random import Random
from typing import Literal

from .book import Order, OrderBook, Side, Trade
from .quoting import MAX_TAKER_SIZE, OrderFlow, Quote, RestingQuote, probability_quote


Regime = Literal["quiet", "uptrend", "downtrend", "volatile"]
Strategy = Literal["fixed", "skewed", "probability"]
REGIMES: tuple[Regime, ...] = ("quiet", "uptrend", "downtrend", "volatile")
STRATEGIES: tuple[Strategy, ...] = ("fixed", "skewed", "probability")
SIDES = (Side.BUY, Side.SELL)
QuotePair = tuple[Quote | None, Quote | None]


@dataclass(frozen=True, slots=True)
class VenueStep:
    reference: int
    refresh_bid: int | None
    refresh_ask: int | None
    taker_side: Side
    taker_size: int


@dataclass(frozen=True, slots=True)
class ReplaySettings:
    fee: int = 1
    latency: int = 0
    inventory_limit: int = 20
    quote_size: int = 4
    liquidation_slippage: int = 2
    use_queue_depth: bool = True

    def __post_init__(self) -> None:
        for name in ("fee", "latency", "liquidation_slippage"):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"{name} must be a nonnegative integer")
        for name in ("inventory_limit", "quote_size"):
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} must be a positive integer")


@dataclass(frozen=True, slots=True)
class QuoteAction:
    action: str
    side: str
    order_id: str
    price: int
    quantity: int
    depth_ahead: int | None = None


@dataclass(frozen=True, slots=True)
class MakerFill:
    order_id: str
    taker_id: str
    signed_quantity: int
    price: int
    edge: int
    fee: int


@dataclass(frozen=True, slots=True)
class AuditStep:
    step: int
    reference: int
    refresh_bid: int | None
    refresh_ask: int | None
    taker_side: str
    taker_size: int
    actions: tuple[QuoteAction, ...]
    fills: tuple[MakerFill, ...]
    inventory: int
    marked_pnl: int


@dataclass(frozen=True, slots=True)
class ReplayResult:
    terminal_pnl: int
    marked_pnl: int
    cash: int
    terminal_inventory: int
    liquidation_cost: int
    execution_edge: int
    inventory_mark: int
    fees: int
    accepted_quotes: int
    filled_quotes: int
    traded_units: int
    peak_inventory: int
    maximum_drawdown: int
    audit: tuple[AuditStep, ...]


def generate_venue_tape(regime: Regime, seed: int, steps: int) -> tuple[VenueStep, ...]:
    if steps < 1:
        raise ValueError("steps must be positive")
    if regime not in REGIMES:
        raise ValueError(f"unknown regime: {regime}")
    price_changes, buy_probability = {
        "quiet": ((-1, 0, 0, 0, 0, 1), 0.5),
        "uptrend": ((-1, 0, 0, 1, 1, 2), 0.77),
        "downtrend": ((-2, -1, -1, 0, 0, 1), 0.23),
        "volatile": ((-5, -3, -1, 1, 3, 5), 0.5),
    }[regime]
    rng = Random(seed)
    start = reference = 10_000
    tape = []
    for step in range(steps):
        reference = max(10, reference + rng.choice(price_changes))
        if regime == "quiet":
            reference = min(start + 8, max(start - 8, reference))
        # Refreshing each side independently leaves orders resting across events.
        bid = rng.randint(1, 6) if step == 0 or rng.random() < 0.35 else None
        ask = rng.randint(1, 6) if step == 0 or rng.random() < 0.35 else None
        side = Side.BUY if rng.random() < buy_probability else Side.SELL
        tape.append(VenueStep(reference, bid, ask, side, rng.randint(1, MAX_TAKER_SIZE)))
    return tuple(tape)


class Replay:
    def __init__(self, settings: ReplaySettings, capture_audit: bool) -> None:
        self.settings = settings
        self.capture_audit = capture_audit
        self.book = OrderBook()
        self.flow = OrderFlow()
        self.resting: dict[Side, RestingQuote] = {}
        self.reference = 0
        self.next_quote_id = 0
        self.cash = self.inventory = self.fees = self.traded_units = 0
        self.execution_edge = self.inventory_mark = 0
        self.accepted_quotes = self.filled_quotes = 0
        self.peak_inventory = self.pnl_peak = self.maximum_drawdown = 0
        self.actions: list[QuoteAction] = []
        self.fills: list[MakerFill] = []
        self.audit: list[AuditStep] = []

    def record(self, trades: list[Trade]) -> None:
        for trade in trades:
            side = Side(-trade.taker_side)
            quote = self.resting.get(side)
            if quote is None or quote.order_id != trade.maker_id:
                continue
            signed = side * trade.quantity
            fee = self.settings.fee * trade.quantity
            edge = signed * (self.reference - trade.price)
            self.inventory += signed
            self.cash -= signed * trade.price + fee
            self.fees += fee
            self.execution_edge += edge
            self.traded_units += trade.quantity
            self.peak_inventory = max(self.peak_inventory, abs(self.inventory))
            if not quote.filled:
                self.filled_quotes += 1
                quote.filled = True
            quote.remaining -= trade.quantity
            if not quote.remaining:
                del self.resting[side]
            if self.capture_audit:
                self.fills.append(MakerFill(trade.maker_id, trade.taker_id, signed, trade.price, edge, fee))

    def prepare(self, event: VenueStep) -> None:
        self.inventory_mark += self.inventory * (event.reference - self.reference)
        self.reference = event.reference
        refresh = ((Side.BUY, event.refresh_bid), (Side.SELL, event.refresh_ask))
        for side, depth in refresh:
            if depth is not None:
                for level in (2, 4):
                    self.book.cancel(f"external-{side.name}-{level}")
        for side, depth in refresh:
            if depth is not None:
                for level, size in ((2, depth), (4, 12)):
                    if size:
                        self.record(self.book.submit(Order(
                            f"external-{side.name}-{level}", side, size, self.reference - side * level
                        )))

    def decide(self, strategy: Strategy, risk_penalty: float) -> QuotePair:
        shift = 0
        if strategy == "skewed":
            shift = (abs(self.inventory) // 4) * (-1 if self.inventory < 0 else 1)
        bid = self.choose(Side.BUY, strategy, risk_penalty, shift)
        ask = self.choose(Side.SELL, strategy, risk_penalty, shift)
        return bid, ask

    def choose(self, side: Side, strategy: Strategy, risk_penalty: float, shift: int) -> Quote | None:
        size = min(self.settings.quote_size, self.settings.inventory_limit - side * self.inventory)
        if size <= 0:
            return None
        if strategy == "probability":
            return probability_quote(
                self.book, self.flow, side, self.reference, self.inventory, size,
                self.settings.fee, risk_penalty, self.resting.get(side),
                use_queue_depth=self.settings.use_queue_depth,
            )
        price = self.reference - shift - side * 2
        opposing = self.book.best_price(Side(-side))
        if opposing is not None and side * (price - opposing) >= 0:
            price = opposing - side
        return Quote(price, size) if price > 0 else None

    def apply(self, quotes: QuotePair) -> None:
        pending = []
        for side, desired in zip(SIDES, quotes):
            resting = self.resting.get(side)
            capacity = self.settings.inventory_limit - side * self.inventory
            size = min(capacity, desired.quantity) if desired else 0
            if resting is not None:
                if size >= resting.remaining and desired.price == resting.price:
                    continue
                self.book.cancel(resting.order_id)
                del self.resting[side]
                if self.capture_audit:
                    self.actions.append(QuoteAction("cancel", side.name, resting.order_id, resting.price, resting.remaining))
            if size > 0:
                pending.append((side, desired.price, size))

        for side, price, size in pending:
            opposing = self.book.best_price(Side(-side))
            if opposing is not None and side * (price - opposing) >= 0:
                if self.capture_audit:
                    self.actions.append(QuoteAction("post_only_reject", side.name, "", price, size))
                continue
            self.next_quote_id += 1
            order_id = f"maker-{self.next_quote_id}"
            if self.capture_audit:
                depth = self.book.queue_depth(side, price)
                self.actions.append(QuoteAction("post", side.name, order_id, price, size, depth))
            self.book.submit(Order(order_id, side, size, price))
            self.resting[side] = RestingQuote(order_id, price, size)
            self.accepted_quotes += 1

    def close_step(self, step: int, event: VenueStep) -> None:
        self.record(self.book.submit(Order(f"flow-{step}", event.taker_side, event.taker_size)))
        self.flow.observe(event.taker_side, event.taker_size)
        marked = self.cash + self.inventory * self.reference
        self.pnl_peak = max(self.pnl_peak, marked)
        self.maximum_drawdown = max(self.maximum_drawdown, self.pnl_peak - marked)
        if self.capture_audit:
            self.audit.append(AuditStep(
                step, event.reference, event.refresh_bid, event.refresh_ask,
                event.taker_side.name, event.taker_size, tuple(self.actions), tuple(self.fills), self.inventory, marked,
            ))
            self.actions.clear()
            self.fills.clear()

    def result(self) -> ReplayResult:
        marked = self.cash + self.inventory * self.reference
        liquidation_cost = abs(self.inventory) * (self.settings.liquidation_slippage + self.settings.fee)
        terminal = marked - liquidation_cost
        return ReplayResult(
            terminal, marked, self.cash, self.inventory, liquidation_cost,
            self.execution_edge, self.inventory_mark, self.fees, self.accepted_quotes,
            self.filled_quotes, self.traded_units, self.peak_inventory,
            max(self.maximum_drawdown, self.pnl_peak - terminal), tuple(self.audit),
        )


def replay_venue(
    tape: tuple[VenueStep, ...], strategy: Strategy, settings: ReplaySettings = ReplaySettings(),
    *, risk_penalty: float = 0.15, capture_audit: bool = False,
) -> ReplayResult:
    if not tape or strategy not in STRATEGIES:
        raise ValueError("provide a nonempty tape and a supported strategy")
    replay = Replay(settings, capture_audit)
    pending: deque[QuotePair] = deque()
    for step, event in enumerate(tape, start=1):
        replay.prepare(event)
        if settings.latency and len(pending) == settings.latency:
            replay.apply(pending.popleft())
        decision = replay.decide(strategy, risk_penalty)
        if settings.latency:
            pending.append(decision)
        else:
            replay.apply(decision)
        replay.close_step(step, event)
    return replay.result()
