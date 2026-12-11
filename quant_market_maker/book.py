from bisect import bisect_left, insort
from collections import OrderedDict
from dataclasses import dataclass, replace
from enum import IntEnum


class Side(IntEnum):
    BUY = 1
    SELL = -1


@dataclass(frozen=True, slots=True)
class Order:
    order_id: str
    side: Side
    quantity: int
    price: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.order_id, str) or not self.order_id:
            raise ValueError("order ID must be a nonempty string")
        if not isinstance(self.side, Side):
            raise ValueError("side must be a Side")
        if type(self.quantity) is not int or self.quantity <= 0:
            raise ValueError("quantity must be a positive integer")
        if self.price is not None and (type(self.price) is not int or self.price <= 0):
            raise ValueError("limit price must be a positive integer")


@dataclass(frozen=True, slots=True)
class Trade:
    maker_id: str
    taker_id: str
    taker_side: Side
    quantity: int
    price: int


class OrderBook:
    """Single-symbol matching engine with FIFO queues at each price."""

    def __init__(self) -> None:
        self._prices: dict[Side, list[int]] = {side: [] for side in Side}
        self._levels: dict[Side, dict[int, OrderedDict[str, Order]]] = {
            side: {} for side in Side
        }
        self._locations: dict[str, tuple[Side, int]] = {}

    def best_price(self, side: Side) -> int | None:
        keys = self._prices[side]
        return -side * keys[0] if keys else None

    def queue_depth(
        self, side: Side, price: int, own_id: str | None = None, *, retain_priority: bool = False
    ) -> int:
        """Count units ahead of a quote on its side, across executable prices."""
        depth = 0
        for key in self._prices[side]:
            if key > -side * price:
                break
            for order in self._levels[side][-side * key].values():
                if order.order_id == own_id:
                    if retain_priority:
                        return depth
                else:
                    depth += order.quantity
        return depth

    def cancel(self, order_id: str) -> bool:
        location = self._locations.pop(order_id, None)
        if location is None:
            return False
        side, price = location
        orders = self._levels[side][price]
        del orders[order_id]
        if not orders:
            del self._levels[side][price]
            keys = self._prices[side]
            keys.pop(bisect_left(keys, -side * price))
        return True

    def submit(self, order: Order, *, immediate_or_cancel: bool = False) -> list[Trade]:
        """Match at resting prices and return trades in execution order.

        A market order has no price and any unfilled quantity expires.
        An unfilled limit remainder rests unless immediate_or_cancel is set.
        """
        if order.order_id in self._locations:
            raise ValueError(f"order ID already resting: {order.order_id}")

        opposite = Side(-order.side)
        remaining = order.quantity
        trades = []
        while remaining:
            price = self.best_price(opposite)
            if price is None or (order.price is not None and (price - order.price) * order.side > 0):
                break

            level = self._levels[opposite][price]
            maker = next(iter(level.values()))
            quantity = min(remaining, maker.quantity)
            trades.append(Trade(maker.order_id, order.order_id, order.side, quantity, price))
            remaining -= quantity
            if quantity == maker.quantity:
                self.cancel(maker.order_id)
            else:
                level[maker.order_id] = replace(maker, quantity=maker.quantity - quantity)

        if remaining and order.price is not None and not immediate_or_cancel:
            levels = self._levels[order.side]
            if order.price not in levels:
                insort(self._prices[order.side], -order.side * order.price)
                levels[order.price] = OrderedDict()
            levels[order.price][order.order_id] = replace(order, quantity=remaining)
            self._locations[order.order_id] = (order.side, order.price)
        return trades
