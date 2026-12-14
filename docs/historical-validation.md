# Historical sample validation

The independent verifier matched the historical CLI on every checked metric for the full 10-level AAPL and MSFT samples from June 21, 2012. It counts the two CSVs separately, converts timestamp strings with `Decimal`, and sorts the positive gaps by size and then source row. It runs the CLI as a separate process and compares its JSON with those calculations.

## Reproduce

Download and extract the [AAPL and MSFT 10-level archives](https://php.lobsterdata.com/info/DataSamples.php). From the repository root, replace `path/to/` with the directory containing the CSVs. The verifier prints the hashes and metrics as JSON and exits with a nonzero status if the comparison fails.

```sh
python scripts/verify_historical.py path/to/AAPL_2012-06-21_34200000_57600000_message_10.csv path/to/AAPL_2012-06-21_34200000_57600000_orderbook_10.csv
python scripts/verify_historical.py path/to/MSFT_2012-06-21_34200000_57600000_message_10.csv path/to/MSFT_2012-06-21_34200000_57600000_orderbook_10.csv
```

## Results

| Metric | AAPL | MSFT |
| --- | ---: | ---: |
| Message rows | 400,391 | 668,765 |
| Order-book rows | 400,391 | 668,765 |
| Book levels | 10 | 10 |
| First timestamp (ns since midnight) | 34,200,004,241,176 | 34,200,013,994,120 |
| Last timestamp (ns since midnight) | 57,599,913,117,637 | 57,599,907,796,528 |
| Adjacent timestamp ties | 16,062 | 57,203 |
| Type 1 — Submission | 191,015 | 329,566 |
| Type 2 — Partial cancellation | 3,260 | 5,602 |
| Type 3 — Deletion | 171,126 | 300,183 |
| Type 4 — Visible execution | 23,658 | 29,798 |
| Type 5 — Hidden execution | 11,332 | 3,616 |

| Rank | AAPL gap (ns) | AAPL next row | MSFT gap (ns) | MSFT next row |
| --- | ---: | ---: | ---: | ---: |
| 1 | 8,155,205,382 | 207,463 | 5,798,991,921 | 253,464 |
| 2 | 7,822,202,335 | 133,341 | 5,261,829,691 | 379,885 |
| 3 | 6,970,649,900 | 225,356 | 5,191,643,668 | 336,883 |
| 4 | 6,965,352,122 | 208,032 | 5,051,678,635 | 487,263 |
| 5 | 6,912,438,511 | 147,084 | 5,048,453,958 | 61,336 |

Three MSFT timestamps had 12 fractional digits despite the documented nanosecond resolution. Each was 0.004 ns from a whole nanosecond. The importer and verifier round extra fractional digits to the nearest nanosecond, with exact half-nanosecond ties rounded to even. Rows with the same resulting timestamp keep their source order. [LOBSTER file format](https://php.lobsterdata.com/info/DataStructure.php)

## Week 1 charts

### Event mix

The bars show each message type as a share of its symbol’s feed, so the two samples can be compared despite different row totals.

![Share of submissions, cancellations, deletions, and executions in the AAPL and MSFT feeds](historical-event-mix.png)

### Largest timestamp gaps

Each bar shows the time between two adjacent messages. The clock label gives the exchange time of the first message after the gap. These are gaps in the recorded event stream.

![Five largest timestamp gaps per symbol, annotated with duration and the clock time at the end of each gap](historical-timestamp-gaps.png)

### Message-to-book audit coverage

Verified rows had the expected size reduction at the reported price and side. Eligible rows were skipped when the comparison lacked a prior snapshot, usable message fields, or an occupied price level that could be identified in both snapshots. The separate unexpected count identifies rows whose observed reduction differed from the message.

The audit verified 93,482 AAPL rows and 333,540 MSFT rows, with zero unexpected reductions in either sample. The eligible checks it could not complete account for 26.1% of AAPL messages and 0.3% of MSFT messages.

![Proportion of each feed verified, skipped, or flagged by the message-to-book audit](historical-alignment-coverage.png)

### Regenerate the charts

Install Matplotlib with `python -m pip install matplotlib`. Run from the repository root with the same extracted CSVs used above.

```sh
python -m scripts.plot_historical_validation \
  path/to/AAPL_2012-06-21_34200000_57600000_message_10.csv \
  path/to/AAPL_2012-06-21_34200000_57600000_orderbook_10.csv \
  path/to/MSFT_2012-06-21_34200000_57600000_message_10.csv \
  path/to/MSFT_2012-06-21_34200000_57600000_orderbook_10.csv --out docs
```

## Input checksums

| CSV | SHA-256 |
| --- | --- |
| `AAPL_2012-06-21_34200000_57600000_message_10.csv` | `6562394b996138d5c4527b1282e77a1a385e844110550c34628fbd73bc5411e5` |
| `AAPL_2012-06-21_34200000_57600000_orderbook_10.csv` | `ed75450031996e81bdc5fc985f6afe6851c81d7b2b39bccf13c56d845fe6ff5d` |
| `MSFT_2012-06-21_34200000_57600000_message_10.csv` | `669e5c35b1eab0f7336fa9ed919002e65b08d2aabd96bb4ae88d647184e7a18d` |
| `MSFT_2012-06-21_34200000_57600000_orderbook_10.csv` | `ec2f53467cf7bfb00b5702381bea7b4a061bb4c1730454df3679b272b3561c0e` |

## Performance baseline

Run the profiler twice per symbol from the repository root, using the same files listed above.

```sh
python -B -m scripts.profile_historical path/to/AAPL_2012-06-21_34200000_57600000_message_10.csv path/to/AAPL_2012-06-21_34200000_57600000_orderbook_10.csv
python -B -m scripts.profile_historical path/to/MSFT_2012-06-21_34200000_57600000_message_10.csv path/to/MSFT_2012-06-21_34200000_57600000_orderbook_10.csv
```

Each invocation runs one audit in a fresh Python process. Elapsed time covers the audit, including CSV reads and message-to-book checks. Peak resident memory covers the process lifetime. Windows reports the peak working set. These measurements came from sequential runs on an ARM64 Windows machine with a Snapdragon X X1E80100 and Python 3.14.10. [Windows memory counter definition](https://learn.microsoft.com/en-us/windows/win32/api/psapi/ns-psapi-process_memory_counters)

| Symbol | Rows | Run 1 seconds | Run 2 seconds | Run 1 peak bytes | Run 2 peak bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| AAPL | 400,391 | 4.7439 | 4.3851 | 37,236,736 | 37,871,616 |
| MSFT | 668,765 | 7.7077 | 7.0841 | 37,687,296 | 37,875,712 |

Both runs for each symbol produced the same SHA-256 for the audit JSON serialized with sorted keys, compact separators, and UTF-8 encoding.

| Symbol | Audit SHA-256 on both runs |
| --- | --- |
| AAPL | `91427a6fddcafa09bae3a4850cea7cb576962c682e06726c4be5c5a60e3bea6c` |
| MSFT | `c9b7f6d9c9e93da6011a2dc1361a2707d90a80d5959817616fb4c56a63ca6d64` |
