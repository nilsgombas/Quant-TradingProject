import csv
import json
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from unittest import TestCase

from quant_market_maker.ablation import run_ablation
from quant_market_maker.book import Order, OrderBook, Side
from quant_market_maker.market_replay import (
    REGIMES, STRATEGIES, ReplaySettings, VenueStep, generate_venue_tape, replay_venue,
)
from quant_market_maker.quoting import OrderFlow, Quote, probability_quote
from quant_market_maker.study import CONDITIONS, paired_interval, path_seeds, run_study


class QueueTests(TestCase):
    def test_queue_depth_counts_better_prices_and_only_earlier_orders(self):
        book = OrderBook()
        for name, quantity, price in (("better", 2, 101), ("ahead", 3, 102), ("mine", 4, 102), ("behind", 5, 102)):
            book.submit(Order(name, Side.SELL, quantity, price))
        self.assertEqual(book.queue_depth(Side.SELL, 102, "mine", retain_priority=True), 5)
        self.assertEqual(book.queue_depth(Side.SELL, 102, "mine"), 10)
        self.assertEqual(book.queue_depth(Side.SELL, 100), 0)

    def test_joint_fill_counts_match_enumeration_and_slide_after_fifty_events(self):
        flow = OrderFlow()
        flow.observe(Side.BUY, 7)
        flow.observe(Side.SELL, 2)
        source = [(side, size) for side in Side for size in range(1, 10)] + [(Side.BUY, 7), (Side.SELL, 2)]
        for depth in (0, 3, 9, 20):
            counts = flow.fill_counts(Side.SELL, depth, 4)
            outcomes = [min(4, max(0, (size if side == Side.BUY else 0) - depth)) for side, size in source]
            self.assertEqual(counts, [outcomes.count(fill) for fill in range(5)])
        for _ in range(50):
            flow.observe(Side.SELL, 1)
        self.assertEqual(flow.total, 68)
        self.assertEqual(flow.fill_counts(Side.SELL, 6, 4), [65, 1, 1, 1, 0])

    def test_weighted_monte_carlo_agrees_with_the_matching_engine(self):
        flow = OrderFlow()
        extra = [(Side.BUY, 7)] * 20 + [(Side.SELL, 3)] * 5
        for arrival in extra:
            flow.observe(*arrival)
        population = [(side, size) for side in Side for size in range(1, 10)] + extra
        expected = flow.fill_counts(Side.SELL, 3, 4)
        rng = Random(42)
        trials = 5_000
        actual = [0] * 5
        for _ in range(trials):
            book = OrderBook()
            book.submit(Order("earlier", Side.SELL, 3, 101))
            book.submit(Order("maker", Side.SELL, 4, 102))
            side, size = rng.choice(population)
            trades = book.submit(Order("market", side, size))
            filled = sum(trade.quantity for trade in trades if trade.maker_id == "maker")
            actual[filled] += 1
        for simulated, derived in zip(actual, expected):
            self.assertAlmostEqual(simulated / trials, derived / flow.total, delta=0.025)

    def test_more_aggressive_ask_can_win_on_queue_position(self):
        book = OrderBook()
        book.submit(Order("ahead", Side.SELL, 8, 103))
        flow = OrderFlow()
        chosen = probability_quote(book, flow, Side.SELL, 100, 0, 4, 1, 0, None)
        self.assertEqual(chosen, Quote(102, 4))
        control = probability_quote(book, flow, Side.SELL, 100, 0, 4, 1, 0, None, use_queue_depth=False)
        self.assertEqual(control, Quote(104, 4))
        self.assertIsNone(probability_quote(book, flow, Side.SELL, 100, 0, 4, 4, 0, None))


class VenueTests(TestCase):
    def test_zero_depth_scoring_keeps_real_execution_priority(self):
        tape = (
            VenueStep(100, None, 1, Side.BUY, 9),
            VenueStep(100, None, None, Side.BUY, 5),
        )
        settings = ReplaySettings(use_queue_depth=False)
        result = replay_venue(tape, "probability", settings, risk_penalty=0.35, capture_audit=True)
        first, second = result.audit
        ask = next(action for action in first.actions if action.action == "post" and action.side == "SELL")
        self.assertEqual((ask.price, ask.depth_ahead), (104, 13))
        self.assertEqual(first.fills, ())
        self.assertEqual([(fill.order_id, fill.signed_quantity) for fill in second.fills], [(ask.order_id, -1)])

    def test_kept_quotes_retain_priority_and_replacement_joins_the_end(self):
        tape = (
            VenueStep(100, 1, 1, Side.BUY, 2),
            VenueStep(100, None, None, Side.BUY, 1),
            VenueStep(101, None, 3, Side.BUY, 4),
        )
        result = replay_venue(tape, "fixed", capture_audit=True)
        first, second, third = result.audit
        self.assertEqual(first.fills[0].order_id, second.fills[0].order_id)
        self.assertEqual(second.actions, ())
        self.assertEqual(third.fills[0].signed_quantity, -1)
        self.assertNotEqual(third.fills[0].order_id, first.fills[0].order_id)
        self.assertEqual(next(action.depth_ahead for action in third.actions
                              if action.order_id == third.fills[0].order_id), 3)
        self.assertEqual(result.filled_quotes, 2)

    def test_delayed_quote_cannot_fill_before_arrival(self):
        tape = (VenueStep(100, None, None, Side.BUY, 1),) * 3
        result = replay_venue(tape, "fixed", ReplaySettings(latency=2), capture_audit=True)
        self.assertEqual([len(step.fills) for step in result.audit], [0, 0, 1])
        self.assertEqual([len(step.actions) for step in result.audit], [0, 0, 2])

    def test_stale_quote_that_crosses_is_rejected_on_arrival(self):
        tape = (VenueStep(100, None, None, Side.BUY, 1), VenueStep(110, 5, None, Side.BUY, 1))
        result = replay_venue(tape, "fixed", ReplaySettings(latency=1), capture_audit=True)
        self.assertIn(("post_only_reject", "SELL", 102),
                      [(action.action, action.side, action.price) for action in result.audit[1].actions])
        self.assertEqual(result.traded_units, 0)

    def test_current_taker_does_not_inform_quotes(self):
        event = VenueStep(100, 1, 1, Side.BUY, 9)
        other = VenueStep(100, 1, 1, Side.SELL, 1)
        first = replay_venue((event,), "probability", capture_audit=True)
        second = replay_venue((other,), "probability", capture_audit=True)
        self.assertEqual(first.audit[0].actions, second.audit[0].actions)
        self.assertNotEqual(first.terminal_inventory, second.terminal_inventory)

    def test_cash_fees_and_terminal_liquidation_on_known_fill(self):
        result = replay_venue((VenueStep(100, 1, 1, Side.BUY, 3),), "fixed")
        self.assertEqual((result.terminal_inventory, result.cash, result.fees), (-2, 202, 2))
        self.assertEqual((result.marked_pnl, result.liquidation_cost, result.terminal_pnl), (2, 6, -4))
        self.assertEqual(result.maximum_drawdown, 6)

    def test_cap_and_accounting_for_all_regimes_strategies_and_stresses(self):
        for regime in REGIMES:
            tape = generate_venue_tape(regime, 9, 140)
            self.assertEqual(tape, generate_venue_tape(regime, 9, 140))
            for _, settings in CONDITIONS:
                limits = ReplaySettings(fee=settings.fee, latency=settings.latency, inventory_limit=3, quote_size=7)
                for strategy in STRATEGIES:
                    result = replay_venue(tape, strategy, limits, capture_audit=True)
                    self.assertLessEqual(result.peak_inventory, 3)
                    self.assertEqual(result.marked_pnl, result.execution_edge + result.inventory_mark - result.fees)
                    self.assertEqual(result.marked_pnl, result.cash + result.terminal_inventory * tape[-1].reference)
                    self.assertEqual(result.terminal_pnl, result.marked_pnl - result.liquidation_cost)


class StudyTests(TestCase):
    def test_seed_splits_and_regimes_are_disjoint(self):
        groups = [set(path_seeds(42, regime, held_out=test, paths=200))
                  for regime in REGIMES for test in (False, True)]
        self.assertEqual(len(set.union(*groups)), 4 * 2 * 200)

    def test_paired_bootstrap_of_constant_differences(self):
        self.assertEqual(paired_interval([4] * 7, 42, 100), (4, 4))

    def test_study_outputs_are_repeatable_and_paths_are_paired(self):
        with TemporaryDirectory() as directory:
            first = Path(directory) / "first"
            second = Path(directory) / "second"
            run_study(first, 42, 12, 2, 3, 20)
            run_study(second, 42, 12, 2, 3, 20)
            for filename in ("study_paths.csv", "study_summary.csv", "study_tuning.csv", "study_replay.json"):
                self.assertEqual((first / filename).read_bytes(), (second / filename).read_bytes())
            with (first / "study_paths.csv").open(newline="", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 4 * 3 * 3 * 3)
            partners = {}
            for row in rows:
                partners.setdefault((row["regime"], row["path_seed"]), set()).add((row["condition"], row["strategy"]))
            self.assertEqual(len(partners), 4 * 3)
            self.assertTrue(all(len(group) == 9 for group in partners.values()))
            sample = json.loads((first / "study_replay.json").read_text(encoding="utf-8"))
            self.assertEqual(set(sample["strategies"]), set(STRATEGIES))

    def test_ablation_outputs_are_repeatable_and_report_paired_differences(self):
        with TemporaryDirectory() as directory:
            first = Path(directory) / "first"
            second = Path(directory) / "second"
            run_ablation(first, 42, 12, 3, 20)
            run_ablation(second, 42, 12, 3, 20)
            for filename in ("ablation_paths.csv", "ablation_summary.csv"):
                self.assertEqual((first / filename).read_bytes(), (second / filename).read_bytes())
            with (first / "ablation_paths.csv").open(newline="", encoding="utf-8") as handle:
                paths = list(csv.DictReader(handle))
            with (first / "ablation_summary.csv").open(newline="", encoding="utf-8") as handle:
                summaries = list(csv.DictReader(handle))

        self.assertEqual(len(paths), 4 * 2 * 3 * 2)
        self.assertEqual({(row["regime"], row["latency_events"]) for row in summaries},
                         {(regime, latency) for regime in REGIMES for latency in ("0", "2")})
        self.assertEqual(len(summaries), 8)
        for summary in summaries:
            regime, latency = summary["regime"], summary["latency_events"]
            group = {(int(row["path_seed"]), row["policy"]): row for row in paths
                     if row["regime"] == regime and row["latency_events"] == latency}
            seeds = path_seeds(42, regime, held_out=True, paths=3)
            self.assertEqual(set(group), {(seed, policy) for seed in seeds for policy in ("queue_aware", "zero_depth")})
            for field, delta in (("terminal_pnl_cents", "pnl_delta_cents"), ("peak_inventory", "peak_inventory_delta")):
                expected = sum(int(group[seed, "queue_aware"][field]) - int(group[seed, "zero_depth"][field])
                               for seed in seeds) / len(seeds)
                self.assertAlmostEqual(float(summary[delta]), expected)
            for policy in ("queue_aware", "zero_depth"):
                accepted = sum(int(group[seed, policy]["accepted_quotes"]) for seed in seeds)
                filled = sum(int(group[seed, policy]["filled_quotes"]) for seed in seeds)
                self.assertAlmostEqual(float(summary[f"{policy}_fill_rate_pct"]), 100 * filled / accepted)

    def test_ablation_leaves_fill_rate_blank_without_accepted_quotes(self):
        with TemporaryDirectory() as directory:
            out = Path(directory)
            run_ablation(out, 42, 1, 2, 20)
            with (out / "ablation_summary.csv").open(newline="", encoding="utf-8") as handle:
                delayed = [row for row in csv.DictReader(handle) if row["latency_events"] == "2"]
        self.assertEqual(len(delayed), 4)
        for row in delayed:
            self.assertEqual((row["queue_aware_fill_rate_pct"], row["zero_depth_fill_rate_pct"],
                              row["fill_rate_delta_pp"]), ("", "", ""))
