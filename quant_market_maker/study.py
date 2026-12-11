import csv
import json
from dataclasses import asdict, dataclass
from math import ceil
from pathlib import Path
from random import Random
from statistics import fmean

from .market_replay import (
    REGIMES, STRATEGIES, Regime, ReplayResult, ReplaySettings, Strategy, generate_venue_tape, replay_venue,
)


RISK_GRID = (0.0, 0.05, 0.15, 0.35, 0.75)
CONDITIONS = (
    ("base", ReplaySettings()),
    ("higher_fee", ReplaySettings(fee=2)),
    ("delayed_quotes", ReplaySettings(latency=2)),
)


@dataclass(frozen=True, slots=True)
class PathResult:
    condition: str
    regime: Regime
    strategy: Strategy
    path_seed: int
    replay: ReplayResult


@dataclass(frozen=True, slots=True)
class TuningResult:
    risk_penalty: float
    mean_terminal_pnl_cents: float
    selected: bool


@dataclass(frozen=True, slots=True)
class Summary:
    condition: str
    regime: Regime
    strategy: Strategy
    paths: int
    mean_terminal_pnl_cents: float
    p05_terminal_pnl_cents: int
    quote_fill_rate: float | None
    mean_peak_inventory: float
    mean_maximum_drawdown_cents: float
    probability_minus_baseline_cents: float | None
    ci95_low_cents: float | None
    ci95_high_cents: float | None


def path_seeds(seed: int, regime: Regime, *, held_out: bool, paths: int) -> range:
    """Use separate integer ranges for every regime and split."""
    start = seed * (1 << 64) + REGIMES.index(regime) * (1 << 49) + held_out * (1 << 48)
    return range(start, start + paths)


def tune_penalty(seed: int, steps: int, paths: int) -> tuple[float, list[TuningResult]]:
    scores = {penalty: [] for penalty in RISK_GRID}
    for regime in REGIMES:
        for path_seed in path_seeds(seed, regime, held_out=False, paths=paths):
            tape = generate_venue_tape(regime, path_seed, steps)
            for penalty in RISK_GRID:
                result = replay_venue(tape, "probability", risk_penalty=penalty)
                scores[penalty].append(result.terminal_pnl)

    means = {penalty: fmean(pnls) for penalty, pnls in scores.items()}
    chosen = max(RISK_GRID, key=means.__getitem__)
    return chosen, [TuningResult(penalty, mean, penalty == chosen) for penalty, mean in means.items()]


def percentile(sorted_values: list, fraction: float):
    return sorted_values[max(0, ceil(len(sorted_values) * fraction) - 1)]


def paired_interval(differences: list[int], seed: int, resamples: int) -> tuple[float, float]:
    rng = Random(seed)
    means = sorted(fmean(rng.choices(differences, k=len(differences))) for _ in range(resamples))
    return percentile(means, 0.025), percentile(means, 0.975)


def summarize(rows: list[PathResult], seed: int, resamples: int) -> list[Summary]:
    groups: dict[tuple[str, Regime, Strategy], dict[int, ReplayResult]] = {}
    for row in rows:
        groups.setdefault((row.condition, row.regime, row.strategy), {})[row.path_seed] = row.replay

    summaries = []
    for (condition, regime, strategy), paths in groups.items():
        outcomes = list(paths.values())
        pnls = sorted(result.terminal_pnl for result in outcomes)
        accepted = sum(result.accepted_quotes for result in outcomes)
        filled = sum(result.filled_quotes for result in outcomes)
        delta = low = high = None
        if strategy != "probability":
            probability = groups[condition, regime, "probability"]
            differences = [probability[path_seed].terminal_pnl - result.terminal_pnl for path_seed, result in paths.items()]
            delta = fmean(differences)
            low, high = paired_interval(differences, seed, resamples)
        summaries.append(Summary(
            condition, regime, strategy, len(paths), fmean(pnls), percentile(pnls, 0.05),
            filled / accepted if accepted else None, fmean(row.peak_inventory for row in outcomes),
            fmean(row.maximum_drawdown for row in outcomes), delta, low, high,
        ))
    return summaries


def write_rows(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def run_study(
    out: Path, seed: int, steps: int, tuning_paths: int, evaluation_paths: int,
    resamples: int, *, plot: bool = False,
) -> list[Summary]:
    if steps < 1 or not 1 <= tuning_paths < (1 << 48) or not 2 <= evaluation_paths < (1 << 48) or resamples < 1:
        raise ValueError("use positive steps, tuning paths and resamples, and at least two evaluation paths")
    out.mkdir(parents=True, exist_ok=True)
    print(f"Tuning on {tuning_paths} paths per regime", flush=True)
    risk_penalty, tuning = tune_penalty(seed, steps, tuning_paths)
    print(f"Frozen risk penalty: {risk_penalty:g}. Evaluating {evaluation_paths} held-out paths per regime.", flush=True)

    rows = []
    sample_path = next(iter(path_seeds(seed, "uptrend", held_out=True, paths=evaluation_paths)))
    sample: dict[Strategy, ReplayResult] = {}
    for regime in REGIMES:
        for path_seed in path_seeds(seed, regime, held_out=True, paths=evaluation_paths):
            tape = generate_venue_tape(regime, path_seed, steps)
            for condition, settings in CONDITIONS:
                for strategy in STRATEGIES:
                    capture = regime == "uptrend" and path_seed == sample_path and condition == "base"
                    result = replay_venue(tape, strategy, settings, risk_penalty=risk_penalty, capture_audit=capture)
                    rows.append(PathResult(condition, regime, strategy, path_seed, result))
                    if capture:
                        sample[strategy] = result
        print(f"Evaluated {regime}", flush=True)

    summaries = summarize(rows, seed, resamples)
    metrics = []
    for row in rows:
        replay = asdict(row.replay)
        del replay["audit"]
        metrics.append({"condition": row.condition, "regime": row.regime, "strategy": row.strategy,
                        "path_seed": row.path_seed, **replay})
    write_rows(out / "study_paths.csv", metrics)
    write_rows(out / "study_summary.csv", [asdict(row) for row in summaries])
    write_rows(out / "study_tuning.csv", [asdict(row) for row in tuning])
    with (out / "study_replay.json").open("w", encoding="utf-8") as handle:
        json.dump({
            "seed": seed, "regime": "uptrend", "path_seed": str(sample_path), "risk_penalty": risk_penalty,
            "strategies": {strategy: asdict(result) for strategy, result in sample.items()},
        }, handle, indent=2)
        handle.write("\n")
    if plot:
        plot_study(summaries, out / "study_comparison.png")
    print(f"Study results written to {out}", flush=True)
    return summaries


def plot_study(summaries: list[Summary], path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(1, 3, figsize=(11, 4.3), sharex=True, sharey=True, layout="constrained")
    fig.suptitle("Does queue-aware quoting improve P&L?", fontsize=16, fontweight="bold")
    titles = {"base": "Base case", "higher_fee": "Higher fee", "delayed_quotes": "Two-event quote delay"}
    for axis, (condition, _) in zip(axes, CONDITIONS):
        axis.set_title(titles[condition], loc="left", fontsize=11)
        axis.axvline(0, color="#596570", linewidth=0.9, linestyle="--")
        axis.set_yticks(range(len(REGIMES)), [regime.title() for regime in REGIMES])
        axis.set_ylim(len(REGIMES) - 0.55, -0.55)
        axis.grid(axis="x", color="#e5e7ea")
        axis.spines[["top", "right", "left"]].set_visible(False)
        axis.tick_params(axis="y", length=0)
        for strategy, offset, color, marker in (
            ("fixed", -0.12, "#146579", "o"), ("skewed", 0.12, "#b54b14", "D"),
        ):
            rows = [row for row in summaries if row.condition == condition and row.strategy == strategy]
            y = [REGIMES.index(row.regime) + offset for row in rows]
            axis.hlines(y, [row.ci95_low_cents / 100 for row in rows],
                        [row.ci95_high_cents / 100 for row in rows], color=color, linewidth=1.5)
            axis.scatter([row.probability_minus_baseline_cents / 100 for row in rows], y,
                         color=color, marker=marker, label=f"vs. {strategy}", s=28, zorder=3)
    fig.supxlabel("Probability strategy minus baseline terminal P&L (USD) · paired 95% intervals", fontsize=10)
    axes[-1].legend(loc="lower right", frameon=False)
    fig.savefig(path, dpi=120)
    plt.close(fig)
