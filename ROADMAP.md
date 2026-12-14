# Quant Market Maker roadmap

Build a reproducible market-making research project. A reader should be able to run the historical comparison, trace a simulated fill from the source event to final P&L, and explain where queue information helped.

Each open checkbox is a focused work session estimated at 60 minutes or more, including implementation, verification, and a result someone else can inspect. Use the completion checks to decide when to mark it done.

## Shipped baseline

- [x] Build and test the price-time order book, compare quoting policies on synthetic tapes, and publish the [queue-depth ablation results](docs/ablation_summary.csv).
- [x] Ship the [`historical` CLI](README.md#audit-historical-data) with row pairing, timestamp ordering, and event and gap reporting. Two audits of the full 10-level AAPL sample were byte-identical across 400,391 paired rows.

## Week 1 — Make the historical inputs trustworthy

- [ ] **Validate message-to-book changes (90–120 min).** Add an audit pass for visible executions and cancellations at prices present in both adjacent snapshots. Count verified rows, unexpected changes, and rows skipped because the comparison is ambiguous. Add fixtures for each category and an equal-length pair whose snapshots have been shifted by one event. Done when the audit surfaces the shifted pair and reports what it could verify on the full AAPL sample.
- [ ] **Cross-check AAPL and MSFT independently (90–120 min).** Build a small verification script that reads the raw CSVs independently of the importer. Compare row totals, event counts, first and last timestamps, and the largest time gaps against the CLI on both 10-level samples. Record source filenames, checksums, and results in a short validation report. Done when all reported totals reconcile and another reader can rerun the check. [Sample files](https://php.lobsterdata.com/info/DataSamples.php)
- [ ] **Test and profile the importer (60–90 min).** Add fixtures for sparse books, timestamp ties, missing rows in each file, and corrupted input. Record elapsed time and peak memory on both full samples, plus hashes from a repeat run. Done when failures identify the offending input and row, repeat results match, and the report records a performance baseline for later replay work.

## Week 2 — Simulate fills on historical events

- [ ] **Build queue tracking and partial fills (120–180 min).** Track simulated orders alongside recorded snapshots, initialize their depth ahead, and consume it with visible executions at the quote price. Credit cancellations when their priority can be established. Test partial fills, quote replacement, and ambiguous cancellations. Done when a hand-worked event tape reconciles the depth ahead and shares filled after every event.
- [ ] **Model quote arrival and cancellation latency (90–120 min).** Schedule updates at 0, 1, and 10 ms using recorded timestamps. Define an ordering rule for updates and market events that share a timestamp, and apply the same rule to both policies. Done when fixtures cover equal timestamps, fills while a cancellation is pending, and stale quotes that would cross on arrival.
- [ ] **Reconcile the fill ledger and run a real-data smoke test (90–120 min).** Store quote actions and fills with source row IDs. Compute cash, inventory, fees, marked P&L, and liquidation P&L. Check the ledger on a hand-worked tape and a short AAPL slice. Done when both reconcile and every reported fill can be traced back to a source event.

## Week 3 — Run the historical comparison

- [ ] **Freeze the experiment configuration (60–90 min).** Set fees, quote size, inventory cap, fill rules, and latency cases on AAPL from 09:35 to 10:00 exchange time. Save the configuration and the exact command. Done when a test verifies that the later AAPL and MSFT evaluation windows contribute no data to parameter selection.
- [ ] **Run and verify the paired holdout (90–150 min).** Evaluate both policies on the same events from 10:00 to 10:30 on AAPL and MSFT at each latency. Export P&L after liquidation, fill rates, peak inventory, and post-fill midprice movement. Done when all six symbol-and-latency comparisons pair cleanly, the metrics reconcile to the ledgers, and a rerun reproduces the exports.
- [ ] **Explain where the policies diverge (90–120 min).** Compare the fill, inventory, and P&L differences and trace representative quote decisions back to source rows. Check how the ranking changes under a fee sensitivity and a stricter queue assumption. Done when the analysis identifies which conclusions hold across those conditions and gives a concrete example of each important tradeoff.

## Week 4 — Publish the case study

- [ ] **Verify reproduction from a fresh checkout (60–90 min).** Write the setup and run commands, link the sample files, and check the workflow in a clean environment with no existing outputs. Done when a reader can regenerate the summary tables and match the reference outputs.
- [ ] **Build the research write-up and figures (90–150 min).** Compare both symbols at all three delays, annotate a trade from the source event through liquidation accounting, and describe the assumptions and limits of the fill model. Done when every number in the write-up can be traced to an export or replay record.
- [ ] **Review and publish the portfolio release (60–90 min).** Run the full tests, verify documentation links and commands, and check the published tables and figures on GitHub. Done when the README has a short walkthrough a reviewer can use to reproduce and discuss the study.

## After the case study

- [ ] **Plan and run a multi-day extension (120–180 min).** Identify usable sessions, define chronological tuning and holdout splits, and rerun the same paired experiment on the expanded sample. Done when results are summarized by session and the report shows how conclusions vary across days.
- [ ] **Investigate the largest loss driver (90–150 min).** Use ledger attribution to pick one costly failure mode, define a control and one candidate change, and test both on paired held-out replay. Done when the evidence supports a decision to keep, revise, or drop the change.
