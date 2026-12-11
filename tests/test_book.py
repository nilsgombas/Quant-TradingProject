from unittest import TestCase

from quant_market_maker.book import Order, OrderBook, Side


class OrderBookTests(TestCase):
    def setUp(self):
        self.book = OrderBook()

    def test_sweep_respects_price_then_arrival(self):
        for name, quantity, price in (("wide", 4, 103), ("first", 4, 101), ("second", 5, 101)):
            self.book.submit(Order(name, Side.SELL, quantity, price))
        trades = self.book.submit(Order("buy", Side.BUY, 10, 105))
        self.assertEqual(
            [(t.maker_id, t.price, t.quantity) for t in trades],
            [("first", 101, 4), ("second", 101, 5), ("wide", 103, 1)],
        )
        remainder = self.book.submit(Order("finish", Side.BUY, 8))
        self.assertEqual(remainder[0].quantity, 3)
        self.assertIsNone(self.book.best_price(Side.SELL))
        self.assertIsNone(self.book.best_price(Side.BUY))

    def test_partial_fill_preserves_queue_position(self):
        self.book.submit(Order("first", Side.BUY, 5, 101))
        self.book.submit(Order("second", Side.BUY, 5, 101))
        self.book.submit(Order("sell-1", Side.SELL, 3))
        trades = self.book.submit(Order("sell-2", Side.SELL, 3))
        self.assertEqual([(t.maker_id, t.quantity) for t in trades], [("first", 2), ("second", 1)])

    def test_cancel_updates_best_price_and_removes_only_the_target(self):
        self.book.submit(Order("worse", Side.BUY, 5, 100))
        self.book.submit(Order("best", Side.BUY, 6, 101))
        self.book.submit(Order("peer", Side.BUY, 7, 101))
        self.assertTrue(self.book.cancel("best"))
        self.assertFalse(self.book.cancel("best"))
        self.assertEqual(self.book.best_price(Side.BUY), 101)
        self.book.cancel("peer")
        self.assertEqual(self.book.best_price(Side.BUY), 100)

    def test_limit_remainder_rests_but_ioc_remainder_expires(self):
        self.book.submit(Order("ask1", Side.SELL, 2, 101))
        self.book.submit(Order("ask2", Side.SELL, 3, 103))
        self.assertEqual(len(self.book.submit(Order("ioc", Side.BUY, 6, 102), immediate_or_cancel=True)), 1)
        self.assertIsNone(self.book.best_price(Side.BUY))
        self.assertEqual(self.book.best_price(Side.SELL), 103)
        self.book.submit(Order("bid", Side.BUY, 6, 102))
        self.assertEqual(self.book.best_price(Side.BUY), 102)
        self.assertEqual(self.book.submit(Order("cross", Side.SELL, 10, 102))[0].quantity, 6)
        self.assertIsNone(self.book.best_price(Side.BUY))

    def test_invalid_order_and_duplicate_resting_id_do_not_change_book(self):
        self.book.submit(Order("bid", Side.BUY, 3, 100))
        with self.assertRaises(ValueError):
            Order("invalid", Side.SELL, 0, 100)
        with self.assertRaises(ValueError):
            self.book.submit(Order("bid", Side.SELL, 8, 100))
        self.assertEqual(self.book.best_price(Side.BUY), 100)
        self.assertIsNone(self.book.best_price(Side.SELL))
