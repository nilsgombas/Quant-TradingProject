# Quant Market Maker roadmap

Build a reproducible market-making research project. A reader should be able to run the historical comparison, trace a simulated fill from the source event to final P&L, and explain where queue information helped.

## Completed

- [x] Build a price-time priority order book with partial fills and cancellations.
- [x] Compare fixed, inventory-skewed, and queue-aware quoting on synthetic tapes.
- [x] Isolate the effect of queue depth at zero and two-event delays and publish the [ablation results](docs/ablation_summary.csv).

## Week 1 — Import historical order-book data

- [x] Add a [`historical` CLI command](README.md#audit-historical-data) for paired LOBSTER message and order-book CSVs. [Sample files](https://php.lobsterdata.com/info/DataSamples.php)
- [x] Preserve input order when timestamps tie, pair the CSVs row by row, and report event counts and the largest timestamp gaps. Report the file and row when malformed input or a row-count mismatch occurs.
- [x] Test the importer with a small fixture and run it twice against the full 10-level AAPL sample. The two audits were byte-identical across 400,391 paired rows.

## Week 2 — Simulate fills on historical events

- [ ] Track simulated quotes alongside the recorded book. Use displayed depth and visible executions to advance queue position. Credit cancellations only when their priority ahead of the simulated quote can be established.
- [ ] Replay with quote delays of 0, 1, and 10 ms. Verify queue priority, partial fills, and cash and inventory reconciliation against a hand-worked example.

## Week 3 — Run the historical comparison

- [ ] Develop on AAPL from 09:35 to 10:00 exchange time. Freeze settings before evaluating 10:00 to 10:30 on AAPL and MSFT.
- [ ] Compare queue-aware and zero-depth scoring on the same events at each delay. Report paired P&L after modeled liquidation, fill rates, peak inventory, and midprice movement after fills for each symbol and delay.

## Week 4 — Publish the case study

- [ ] Add the commands and sample links needed to reproduce the comparison from a fresh checkout.
- [ ] Publish the aggregate results, a comparison chart, and one annotated trade. Identify the recorded events, the assumptions used to simulate fills, and the limits of the sampled sessions.

## After the case study

- [ ] Expand to more trading days and test sensitivity to fill assumptions, fees, and latency.
- [ ] Use the results to pick the next strategy change, starting with the failure mode that costs the most in replay.
