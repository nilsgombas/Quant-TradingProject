"""Generate charts for the AAPL and MSFT historical data audits."""

import argparse
from pathlib import Path

import matplotlib

from quant_market_maker.historical import audit_lobster

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter


SYMBOL_COLORS = {"AAPL": "#24558a", "MSFT": "#177568"}
EVENT_NAMES = {
    1: "Submission", 2: "Partial cancellation", 3: "Deletion",
    4: "Visible execution", 5: "Hidden execution", 6: "Cross trade", 7: "Trading halt",
}


def event_mix(audits: dict, out: Path) -> None:
    event_types = sorted({kind for audit in audits.values() for kind in audit["event_counts"]})
    figure, axis = plt.subplots(figsize=(8.6, 4.4), layout="constrained")
    for offset, (symbol, audit) in zip((-0.18, 0.18), audits.items()):
        shares = [100 * audit["event_counts"].get(kind, 0) / audit["rows"] for kind in event_types]
        bars = axis.barh([index + offset for index in range(len(shares))], shares, height=0.31,
                         color=SYMBOL_COLORS[symbol], label=f"{symbol} · {audit['rows']:,} events")
        axis.bar_label(bars, labels=[f"{share:.1f}%" for share in shares], padding=4, fontsize=9)
    axis.set_yticks(range(len(event_types)), [EVENT_NAMES[kind] for kind in event_types])
    axis.invert_yaxis()
    axis.set(xlabel="Share of all messages", xlim=(0, 60))
    axis.xaxis.set_major_formatter(PercentFormatter(xmax=100))
    axis.set_title("Submissions and deletions dominate both feeds", loc="left", weight="bold", pad=15)
    figure.legend(loc="outside lower center", ncol=2, frameon=False)
    figure.savefig(out / "historical-event-mix.png", dpi=160)
    plt.close(figure)


def largest_gaps(audits: dict, out: Path) -> None:
    figure, axis = plt.subplots(figsize=(8.6, 4.4), layout="constrained")
    longest = 0.0
    rank_count = 0
    for offset, (symbol, audit) in zip((-0.18, 0.18), audits.items()):
        gaps = audit["largest_gaps"]
        seconds = [gap["gap_ns"] / 1_000_000_000 for gap in gaps]
        if not seconds:
            continue
        longest = max(longest, max(seconds))
        rank_count = max(rank_count, len(seconds))
        bars = axis.barh([rank + offset for rank in range(len(seconds))], seconds, height=0.31,
                         color=SYMBOL_COLORS[symbol], label=symbol)
        labels = []
        for duration, gap in zip(seconds, gaps):
            minutes, second = divmod(gap["next_timestamp_ns"] // 1_000_000_000, 60)
            hour, minute = divmod(minutes, 60)
            labels.append(f"{duration:.2f} s · {hour:02d}:{minute:02d}:{second:02d}")
        axis.bar_label(bars, labels=labels, padding=4, fontsize=9)
    axis.set_yticks(range(rank_count), [f"#{rank + 1}" for rank in range(rank_count)])
    axis.invert_yaxis()
    axis.set(xlabel="Seconds between adjacent messages", xlim=(0, longest * 1.37 or 1))
    axis.set_title("Largest gaps between recorded messages", loc="left", weight="bold", pad=15)
    figure.legend(loc="outside lower center", ncol=2, frameon=False)
    figure.savefig(out / "historical-timestamp-gaps.png", dpi=160)
    plt.close(figure)


def alignment_coverage(audits: dict, out: Path) -> None:
    figure, axis = plt.subplots(figsize=(8.6, 3.6), layout="constrained")
    labels = ("Verified", "Unexpected", "Eligible, skipped", "Other event types")
    colors = ("#177568", "#a33733", "#aebfce", "#e2e8ee")
    for index, (symbol, audit) in enumerate(audits.items()):
        check = audit["message_book_check"]
        outside_scope = check["skipped_by_reason"].get("event_type_not_checked", 0)
        counts = (check["verified_rows"], check["unexpected_rows"], check["skipped_rows"] - outside_scope, outside_scope)
        left = 0.0
        for part, (label, color, count) in enumerate(zip(labels, colors, counts)):
            share = 100 * count / audit["rows"]
            axis.barh(index, share, left=left, height=0.47, color=color, label=label if index == 0 else None)
            if share >= 11:
                axis.text(left + share / 2, index, f"{count:,}\n{share:.1f}%", ha="center", va="center", fontsize=9,
                          color="white" if part < 2 else "#152f43")
            left += share
        axis.text(102, index, f"{check['unexpected_rows']:,}\nunexpected", va="center", fontsize=9, color="#152f43")
    axis.set_yticks(range(len(audits)), list(audits))
    axis.invert_yaxis()
    axis.set(xlabel="Share of all messages", xlim=(0, 115), xticks=range(0, 101, 20))
    axis.xaxis.set_major_formatter(PercentFormatter(xmax=100))
    axis.set_title("What the message-to-book check could verify", loc="left", weight="bold", pad=15)
    figure.legend(loc="outside lower center", ncol=4, frameon=False)
    figure.savefig(out / "historical-alignment-coverage.png", dpi=160)
    plt.close(figure)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aapl_messages", type=Path)
    parser.add_argument("aapl_orderbook", type=Path)
    parser.add_argument("msft_messages", type=Path)
    parser.add_argument("msft_orderbook", type=Path)
    parser.add_argument("--out", type=Path, default=Path("output"))
    args = parser.parse_args()
    try:
        audits = {
            "AAPL": audit_lobster(args.aapl_messages, args.aapl_orderbook),
            "MSFT": audit_lobster(args.msft_messages, args.msft_orderbook),
        }
        args.out.mkdir(parents=True, exist_ok=True)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    with plt.rc_context({
        "font.family": "DejaVu Sans", "font.size": 10, "axes.titlesize": 14,
        "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
        "axes.spines.bottom": False, "axes.axisbelow": True, "axes.grid": True,
        "axes.grid.axis": "x", "grid.color": "#e1e8f0", "xtick.major.size": 0, "ytick.major.size": 0,
        "xtick.color": "#29445a", "ytick.color": "#29445a", "text.color": "#152f43", "axes.labelcolor": "#29445a",
    }):
        event_mix(audits, args.out)
        largest_gaps(audits, args.out)
        alignment_coverage(audits, args.out)


if __name__ == "__main__":
    main()
