from fractions import Fraction
from unittest import TestCase

from quant_market_maker.analysis import compare_policies, expected_fill, fill_tail, sample_fills
from quant_market_maker.book import Side
from quant_market_maker.simulation import MarketEvent, Settings, generate_tape, replay


class ResearchTests(TestCase):
    def test_analytic_fill_matches_enumerated_taker_sizes(self):
        for depth in range(11):
            fills = [min(4, max(0, quantity - depth)) for quantity in range(1, 10)]
            self.assertEqual(fill_tail(depth, 9, 1), Fraction(sum(f > 0 for f in fills), 9))
            self.assertEqual(fill_tail(depth, 9, 4), Fraction(fills.count(4), 9))
            self.assertEqual(expected_fill(depth, 9, 4), Fraction(sum(fills), 9))

    def test_monte_carlo_matches_exact_queue_fill(self):
        probability, mean = sample_fills(depth=3, taker_max=9, quote_size=4, trials=5_000, seed=42)
        self.assertAlmostEqual(probability, 2 / 3, delta=0.025)
        self.assertAlmostEqual(mean, 2, delta=0.07)

    def test_fee_and_mark_to_market_on_known_two_step_tape(self):
        tape = (MarketEvent(100, 2, 2, Side.BUY, 4), MarketEvent(105, 2, 2, Side.BUY, 1))
        first, second = replay(tape, "fixed")
        self.assertEqual((first.inventory, first.cash, first.pnl, first.fees), (-2, 202, 2, 2))
        self.assertEqual((second.execution_edge, second.inventory_mark, second.pnl), (4, -10, -8))

    def test_inventory_cap_and_pnl_identity_on_both_policies_and_scenarios(self):
        for scenario in ("quiet", "uptrend"):
            tape = generate_tape(scenario, 42, 250)
            self.assertEqual(tape, generate_tape(scenario, 42, 250))
            for policy in ("fixed", "skewed"):
                path = replay(tape, policy, Settings(quote_size=10, inventory_limit=3))
                self.assertEqual(len(path), len(tape))
                for row in path:
                    self.assertLessEqual(abs(row.inventory), 3)
                    self.assertEqual(row.pnl, row.cash + row.inventory * row.reference)
                    self.assertEqual(row.pnl, row.execution_edge + row.inventory_mark - row.fees)
                    if row.best_bid is not None and row.best_ask is not None:
                        self.assertLess(row.best_bid, row.best_ask)

    def test_paired_study_is_repeatable(self):
        result = compare_policies("uptrend", seed=42, steps=40, runs=30)
        self.assertEqual(result, compare_policies("uptrend", seed=42, steps=40, runs=30))
        self.assertAlmostEqual(result.delta, result.skewed_pnl - result.fixed_pnl)
        self.assertLess(result.ci_low, result.delta)
        self.assertGreater(result.ci_high, result.delta)
