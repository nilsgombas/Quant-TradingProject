# Quant Market Maker

A Python limit order book and market-making research lab. Three quoting policies trade on the same synthetic event tapes. The study asks whether estimating fill probability from queue position and recent order flow can improve P&L while controlling inventory, and how that result changes when quotes arrive late.

Follow the [project roadmap](ROADMAP.md) for the historical replay checklist and upcoming milestones.

![Mean P&L differences and paired 95% intervals against fixed and inventory-skewed quotes across four regimes and three conditions](docs/study_comparison.png)

## Run it

Use Python 3.10 or later. The matching engine, experiments, and tests use the standard library.

```sh
python -m quant_market_maker study
python -m quant_market_maker ablation
python -m quant_market_maker fills
python -m quant_market_maker compare
python -m unittest discover -s tests -v
```

`study` writes the tuning table, per-path metrics, a grouped summary, and an event-level JSON replay for all three policies to `output/`. The default run uses 250 events per path. For a quick check, pass `--steps 40 --tuning-paths 2 --evaluation-paths 3 --bootstrap-resamples 20`. To regenerate the chart:

```sh
python -m pip install matplotlib
python -m quant_market_maker study --plot
```

## Audit historical data

Download and extract the [10-level AAPL sample from LOBSTER](https://php.lobsterdata.com/info/DataSamples.php). Pass the two CSVs from the same archive in message, then order-book order.

```sh
python -m quant_market_maker historical AAPL_2012-06-21_34200000_57600000_message_10.csv AAPL_2012-06-21_34200000_57600000_orderbook_10.csv
```

The command prints a JSON audit with event counts, adjacent timestamp ties, and the five largest positive gaps in nanoseconds. It pairs rows by position because the order-book CSV has no timestamps, preserves source order for tied timestamps, and reports malformed or unpaired rows. The AAPL sample produced 400,391 paired rows at 10 levels and 16,062 adjacent timestamp ties. [LOBSTER file format](https://php.lobsterdata.com/info/DataStructure.php)

A separate verifier cross-checked the raw AAPL and MSFT inputs against the CLI. The [validation report](docs/historical-validation.md) records the source checksums, matched metrics, and reproduction commands. The [Week 1 charts](docs/historical-validation.md#week-1-charts) compare event mix, timestamp gaps, and how much of each feed the alignment audit verified.

The `message_book_check` section checks whether cancellations, deletions, and visible executions reduced the displayed size by the message quantity on the resting side and price. A check needs a unique occupied level at that price in both snapshots. The report includes skip reasons and the first five discrepancies with row numbers. This checks the quantity change at the affected level and covers only the events and prices visible in both snapshots. [LOBSTER event and snapshot definitions](https://php.lobsterdata.com/info/DataStructure.php)

| AAPL input (400,391 rows each) | Verified | Unexpected | Skipped |
| --- | ---: | ---: | ---: |
| Original snapshot order | 93,482 | 0 | 306,909 |
| Snapshots shifted one row earlier, with the first snapshot moved to the end | 6,103 | 74,802 | 319,486 |

## Queue-aware quoting

The replay keeps orders in the book until they fill, cancel, or are replaced. Orders that stay at the same price keep their place in line, including after a partial fill. Moving a quote joins the back of its new queue. The tape specifies the reference price, external order refreshes, and the next market order. After the external refresh and any due quote updates, the strategy observes the current book and decides what to submit. The market order arrives afterward. Delayed updates keep their original prices and are checked against the current book and inventory on arrival. A quote that would cross is rejected.

For a candidate quote of size $Q$, count $D$ units at better prices and ahead at the same price. Estimate the joint probability of the next market order's side and size from the last 50 observed orders. The estimate adds one prior count to each of the 18 side/size outcomes. If that order is on the opposite side, the fill is $F=\min(Q,\max(0,X-D))$ for order size $X$. Same-side orders contribute zero. Enumerating the outcomes gives both $\mathbb{E}[F]$ and $\mathbb{E}[F^2]$.

Let $q$ be current inventory, $s=+1$ for a bid and $s=-1$ for an ask, $e$ the per-unit edge versus the current reference in cents, and $c$ the per-unit fee. The strategy scores passive quotes one to four ticks from the reference using:

$$
\mathbb{E}\left[(e-c)F-\lambda\left((q+sF)^2-q^2\right)\right]
= (e-c)\mathbb{E}[F]-\lambda\left(2qs\mathbb{E}[F]+\mathbb{E}[F^2]\right).
$$

Each side picks its highest positive score or skips the quote. A skipped side scores zero. Both sides can be scored separately because only one market order arrives per event. The score estimates an immediate fill from that order. Resting quotes can also trade against a crossing external limit order during a subsequent refresh.

**Worked example.** With reference 100, a fee of one tick, size four, and eight units already offered at 103, compare quoting an ask at 102 with joining the queue at 103. Under the uniform prior, 102 has expected fill $30/18$ and earns one tick per fill after fees. The ask at 103 earns two ticks per fill, but only a nine-unit buy reaches it, taking one unit. Its expected after-fee edge is $2/18$ versus $30/18$ at 102, before the inventory penalty.

### Held-out results

Five risk penalties (0, 0.05, 0.15, 0.35, 0.75 cents per squared unit) were tested on 100 tuning paths per regime. The **0.35** setting had the highest mean terminal P&L and was frozen for all evaluation runs. Each row below uses 200 fresh paths with the same tape for all three policies. Terminal P&L charges two ticks of simulated slippage plus the execution fee for each unit of remaining inventory. Each interval resamples 2,000 sets of paired path differences.

| Base regime | Fixed P&L | Skewed P&L | Queue-aware P&L | Queue-aware minus fixed (95% interval) |
| --- | ---: | ---: | ---: | ---: |
| Quiet | $5.35 | $3.56 | $7.75 | +$2.40 [$2.25, $2.55] |
| Uptrend | −$17.85 | −$9.47 | $3.31 | +$21.16 [$20.79, $21.56] |
| Downtrend | −$18.04 | −$9.58 | $3.27 | +$21.31 [$20.94, $21.68] |
| Volatile | $5.34 | $3.37 | $7.85 | +$2.51 [$1.65, $3.35] |

In the base uptrend, queue-aware quotes averaged **6.0 units** of peak inventory versus **20.0** for fixed quotes, and mean maximum drawdown was **$0.57** versus **$18.20**. With a two-event quote delay, the queue-aware strategy's mean uptrend P&L fell from **$3.31 to −$1.74** and its mean downtrend P&L fell from **$3.27 to −$1.87**. With the fee raised from one to two cents and zero quote delay, its mean P&L stayed positive in all four regimes. The [full results table](docs/study_summary.csv) includes both paired comparisons, the fraction of accepted quotes that traded at least once, and the 5th-percentile terminal P&L.

### Annotated uptrend replay

The default `study_replay.json` records the first held-out uptrend path. For the queue-aware policy:

| Event | What happened | Effect |
| --- | --- | --- |
| 1 | Posts four units at 10004 with two units ahead. An eight-unit market buy fills all four. | Inventory −4. The three-tick edge earns 12¢ and fees cost 4¢, leaving marked P&L of +8¢. |
| 2 | Reference rises one tick. The policy keeps its sell side empty and replaces the bid at 10000, with no depth ahead. The next order is a buy. | No fill. The short position loses 4¢ on the mark, leaving +4¢. |
| 4–6 | The bid posted at event 3 stays in the queue as successive buyers arrive. | Inventory remains −4. Another tick of appreciation by event 6 takes marked P&L to 0¢. |

The simulator uses an exogenous reference and deliberately simple external order flow. The policy comparison combines queue information, flexible quote prices, and a quadratic inventory penalty. The intervals describe sampling uncertainty under this synthetic model.

### Queue-depth ablation

Run `python -m quant_market_maker ablation` to compare the queue-aware scorer with a control that assumes zero units ahead of every candidate quote. Both policies use the same price candidates, order-flow estimates, and frozen inventory penalty of 0.35. Both execute with the same price-time priority, so control orders still wait behind earlier orders. Each regime uses the same 200 held-out tapes for both policies at both delays.

| Regime | P&L improvement, zero delay (95% interval) | P&L improvement, two-event delay (95% interval) |
| --- | ---: | ---: |
| Quiet | +$1.56 [$1.46, $1.66] | +$0.64 [$0.53, $0.74] |
| Uptrend | +$1.67 [$1.52, $1.82] | +$2.12 [$1.90, $2.34] |
| Downtrend | +$1.58 [$1.43, $1.73] | +$2.11 [$1.88, $2.32] |
| Volatile | +$2.26 [$2.02, $2.50] | +$0.61 [$0.31, $0.90] |

The intervals use 2,000 bootstrap resamples of paired terminal P&L differences after liquidation. All eight intervals are above zero in this synthetic experiment. With delayed quotes, the queue-aware policy still lost an average of $1.74 in the uptrend and $1.87 in the downtrend. Across the eight comparisons, it increased the share of accepted quotes that filled by 14.1–31.9 percentage points and increased mean peak absolute inventory by 0.03–1.18 units. The [full summary](docs/ablation_summary.csv) includes both policies’ metrics. The command writes the summary and per-path data to `output/`.

## 1. Matching orders

Within each side of the book, the best price gets priority. Orders at the same price trade in arrival order, and the resting order sets the execution price. A partial fill preserves the resting order's queue position. An incoming order can trade across several levels, and any remaining quantity on a market order or an immediate-or-cancel order expires.

```python
from quant_market_maker.book import Order, OrderBook, Side

book = OrderBook()
book.submit(Order("first", Side.SELL, 3, 10_002))
book.submit(Order("second", Side.SELL, 5, 10_002))
book.submit(Order("third", Side.SELL, 6, 10_004))

trades = book.submit(Order("sweep", Side.BUY, 10, 10_004))
print([(t.maker_id, t.quantity, t.price) for t in trades])
# [('first', 3, 10002), ('second', 5, 10002), ('third', 2, 10004)]
```

Each side has a sorted list of price levels, with an ordered map per price and a separate order-ID index. Best-price lookup is $O(1)$. Appending and canceling within an existing level are $O(1)$ on average. Creating or removing a price level takes $O(L)$ in the worst case because list entries shift, where $L$ is the number of price levels on that side.

## 2. Deriving fill probability

Suppose a quote for $Q$ units sits behind $D$ units at the same price. Condition on a contra-side order reaching that price, and let its size there be $X$, drawn uniformly from $1,\ldots,M$. The fill size is $F = \min(Q,\max(0,X-D))$.

For $1\leq k\leq Q$, filling at least $k$ units requires $X\geq D+k$. Counting the possible order sizes gives:

$$
\Pr(F\geq k) = \frac{\max(0,M-D-k+1)}{M},
\qquad
\mathbb{E}[F] = \sum_{k=1}^{Q}\Pr(F\geq k).
$$

With **3 units ahead**, a **4-unit quote**, and a taker size uniformly drawn from **1–9**, the formula gives a **66.67%** chance of any fill, a **33.33%** chance of a full fill, and **2.000 units** filled on average. Replaying 20,000 taker orders through the matching engine at seed 42 gives **66.14%** and **1.994 units** for the any-fill probability and mean fill. `fills` lets you vary all three inputs.

## 3. Original inventory-skew experiment

The fixed policy quotes two ticks around the synthetic reference price. The skewed policy shifts both quotes by one tick for every four units of signed inventory, rounding toward zero. A long position moves both quotes down, which makes the bid less aggressive and the ask more aggressive. A short position does the reverse. Both policies cap each quote's size so that even a full fill respects the same 20-unit position limit.

At each event, the simulator refreshes two levels of external liquidity per side. The strategy then posts passive quotes before a market order arrives. Matching determines the fills. The quiet tape has a bounded reference price and balanced order flow. The uptrend tape has positive average drift and more buyer-initiated orders. Within each path, both policies receive the same market events.

For reference price $m_t$, inventory $q_t$, and cash $C_t$ after fees, marked P&L is $C_t + q_t m_t$. The same number can be broken down into three terms. A fill for signed quantity $\Delta q$ at price $p$ contributes execution edge $\Delta q(m_t-p)$. Inventory carried into the event contributes $q_{t-1}(m_t-m_{t-1})$. Per-unit fees are subtracted. The tests verify that the two calculations agree at every replay step.

### Original results with `compare`

![Inventory and marked P&L on the original fixed and skewed replay paths](docs/comparison.png)

200 paired paths per scenario, 250 events per path, seed 42, and $0.01 per unit filled. P&L is the mean terminal marked value in USD. Peak inventory is the mean across paths of the largest absolute position on each path.

| Scenario | Fixed P&L | Skewed P&L | Skew minus fixed (approx. 95% CI) | Peak units, fixed / skewed |
| --- | ---: | ---: | ---: | ---: |
| Quiet | +$4.10 | +$3.23 | −$0.88 [−$1.04, −$0.71] | 20.0 / 10.8 |
| Uptrend | −$19.86 | −$5.76 | +$14.10 [+$13.83, +$14.37] | 20.0 / 10.9 |

The uptrend tends to leave a fixed market maker short as buyers hit its asks. Rising prices then reduce the value of that inventory, even on paths where the fills initially capture spread. Skew cuts the short exposure and reduces the mean loss. In the quiet scenario it also reduces inventory, at the cost of lower mean P&L.

The interval uses the standard error of the **within-path** P&L differences, $\bar{d}\pm1.96s_d/\sqrt{n}$. Pairing means the two strategies face identical price moves, external depth, and incoming orders on every sampled path. The interval measures Monte Carlo uncertainty under these synthetic assumptions. Quotes refresh every event, the tape is exogenous to the policies, and open inventory is marked to the reference price at the end. Latency and liquidation cost are outside this model.

## Code map

| File | Responsibility |
| --- | --- |
| [`book.py`](quant_market_maker/book.py) | Price-time matching, cancellations, and trade records |
| [`simulation.py`](quant_market_maker/simulation.py) | Seeded market events, quoting rules, and P&L accounting |
| [`analysis.py`](quant_market_maker/analysis.py) | Exact queue probabilities, Monte Carlo validation, and paired comparisons |
| [`market_replay.py`](quant_market_maker/market_replay.py) | Persistent orders, quote latency, event audit, and liquidation accounting |
| [`quoting.py`](quant_market_maker/quoting.py) | Order-flow estimator, fill distributions, and quote scoring |
| [`study.py`](quant_market_maker/study.py) | Tuning and evaluation splits, paired bootstrap, and research outputs |
| [`ablation.py`](quant_market_maker/ablation.py) | Paired comparison of actual queue depth and zero-depth scoring |
| [`tests/`](tests) | Matching invariants, known-fill accounting, probability, and reproducibility checks |
