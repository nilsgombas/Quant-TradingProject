# Quant Market Maker

A Python limit order book and a reproducible market-making experiment. The project works through two questions: **How does queue position affect the probability of a fill?** **When does shifting quotes to manage inventory help?**

![Inventory and after-fee P&L for fixed and inventory-skewed quotes in a quiet market and an uptrend](docs/comparison.png)

## Run it

Use Python 3.10 or later. The matching engine, experiments, and tests use the standard library.

```sh
python -m quant_market_maker fills
python -m quant_market_maker compare
python -m unittest discover -s tests -v
```

`compare` writes a sample replay to `output/paths.csv`, with the best bid and ask, inventory, and P&L after each event. To regenerate the chart shown above:

```sh
python -m pip install matplotlib
python -m quant_market_maker compare --plot
```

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

## 3. Controlling inventory

The fixed policy quotes two ticks around the synthetic reference price. The skewed policy shifts both quotes by one tick for every four units of signed inventory, rounding toward zero. A long position moves both quotes down, which makes the bid less aggressive and the ask more aggressive. A short position does the reverse. Both policies cap each quote's size so that even a full fill respects the same 20-unit position limit.

At each event, the simulator refreshes two levels of external liquidity per side. The strategy then posts passive quotes before a market order arrives. Matching determines the fills. The quiet tape has a bounded reference price and balanced order flow. The uptrend tape has positive average drift and more buyer-initiated orders. Within each path, both policies receive the same market events.

For reference price $m_t$, inventory $q_t$, and cash $C_t$ after fees, marked P&L is $C_t + q_t m_t$. The same number can be broken down into three terms. A fill for signed quantity $\Delta q$ at price $p$ contributes execution edge $\Delta q(m_t-p)$. Inventory carried into the event contributes $q_{t-1}(m_t-m_{t-1})$. Per-unit fees are subtracted. The tests verify that the two calculations agree at every replay step.

### Default results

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
| [`tests/`](tests) | Matching invariants, known-fill accounting, and probability checks |
