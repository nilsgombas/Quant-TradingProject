import argparse
import csv
import json
from dataclasses import asdict
from pathlib import Path

from .ablation import run_ablation
from .analysis import compare_policies, expected_fill, fill_tail, sample_fills
from .historical import audit_lobster
from .simulation import Settings, generate_tape, replay
from .study import run_study


def positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be positive")
    return value


def nonnegative_int(text: str) -> int:
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError("must be nonnegative")
    return value


def fills(args: argparse.Namespace) -> None:
    probability = fill_tail(args.depth, args.taker_max, 1)
    full = fill_tail(args.depth, args.taker_max, args.quote_size)
    mean = expected_fill(args.depth, args.taker_max, args.quote_size)
    observed_probability, observed_mean = sample_fills(
        args.depth, args.taker_max, args.quote_size, args.trials, args.seed
    )
    print(f"Any fill      {probability!s:>5} = {float(probability):.2%}   simulated {observed_probability:.2%}")
    print(f"Full fill     {full!s:>5} = {float(full):.2%}")
    print(f"Expected fill {mean!s:>5} = {float(mean):.3f} units   simulated {observed_mean:.3f}")


def compare(args: argparse.Namespace) -> None:
    args.out.mkdir(parents=True, exist_ok=True)
    settings = Settings(inventory_limit=args.inventory_limit, fee=args.fee)
    sample = {}
    print(f"{args.runs} paired paths per scenario, {args.steps} events per path")
    print("All P&L in USD. Peak inventory is the mean maximum absolute position.")
    for scenario in ("quiet", "uptrend"):
        comparison = compare_policies(scenario, args.seed, args.steps, args.runs, settings)
        print(
            f"{scenario:8}  fixed {comparison.fixed_pnl / 100:+.2f}  "
            f"skewed {comparison.skewed_pnl / 100:+.2f}  "
            f"difference {comparison.delta / 100:+.2f}  "
            f"95% CI [{comparison.ci_low / 100:+.2f}, {comparison.ci_high / 100:+.2f}]  "
            f"peak {comparison.fixed_peak_inventory:.1f} / {comparison.skewed_peak_inventory:.1f}"
        )
        tape = generate_tape(scenario, args.seed, args.steps)
        sample[scenario] = {policy: replay(tape, policy, settings) for policy in ("fixed", "skewed")}

    with (args.out / "paths.csv").open("w", newline="", encoding="utf-8") as handle:
        first = asdict(sample["quiet"]["fixed"][0])
        writer = csv.DictWriter(handle, fieldnames=["scenario", "policy", "step", *first])
        writer.writeheader()
        for scenario, policies in sample.items():
            for policy, history in policies.items():
                for step, snapshot in enumerate(history, start=1):
                    writer.writerow({"scenario": scenario, "policy": policy, "step": step, **asdict(snapshot)})

    if args.plot:
        figure_path = args.out / "comparison.png"
        plot(sample, args.seed, settings.inventory_limit, figure_path)
        print(f"Sample path chart written to {figure_path}")
    print(f"Sample path data written to {args.out / 'paths.csv'}")


def plot(sample: dict, seed: int, inventory_limit: int, path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(2, 2, figsize=(10, 5.4), sharex="col", layout="constrained")
    fig.suptitle(f"Market-making replay · seed {seed}", fontweight="bold")
    for column, (scenario, policies) in enumerate(sample.items()):
        inventory, pnl = axes[:, column]
        inventory.set_title({"quiet": "Quiet market", "uptrend": "Uptrend"}[scenario], loc="left")
        for policy, color in (("fixed", "#b54b14"), ("skewed", "#146579")):
            history = policies[policy]
            inventory.step(range(len(history) + 1), [0, *(row.inventory for row in history)], where="post", color=color, label=policy.title())
            pnl.plot([0, *(row.pnl / 100 for row in history)], color=color)
        for limit in (-inventory_limit, inventory_limit):
            inventory.axhline(limit, color="#7a8085", linewidth=0.8, linestyle=":")
        inventory.set_ylim(-inventory_limit * 1.15, inventory_limit * 1.15)
        pnl.axhline(0, color="#7a8085", linewidth=0.8)
        pnl.set_xlabel("Market event")
        for axis in (inventory, pnl):
            axis.spines[["top", "right"]].set_visible(False)
            axis.grid(axis="y", color="#e5e7ea")
    axes[0, 0].set_ylabel("Inventory (units)")
    axes[1, 0].set_ylabel("P&L after fees (USD)")
    axes[0, 1].legend(loc="upper right", frameon=False)
    fig.savefig(path, dpi=120)
    plt.close(fig)


def study(args: argparse.Namespace) -> None:
    run_study(
        args.out, args.seed, args.steps, args.tuning_paths, args.evaluation_paths, args.bootstrap_resamples,
        plot=args.plot,
    )


def ablation(args: argparse.Namespace) -> None:
    run_ablation(args.out, args.seed, args.steps, args.evaluation_paths, args.bootstrap_resamples)


def main() -> None:
    parser = argparse.ArgumentParser(description="Limit order book and market-making experiments")
    commands = parser.add_subparsers(dest="command", required=True)
    queue = commands.add_parser("fills", help="compare exact and simulated queue fills")
    queue.add_argument("--depth", type=nonnegative_int, default=3)
    queue.add_argument("--taker-max", type=positive_int, default=9)
    queue.add_argument("--quote-size", type=positive_int, default=4)
    queue.add_argument("--trials", type=positive_int, default=20_000)
    queue.set_defaults(run=fills)

    comparison = commands.add_parser("compare", help="run the original paired simulations and export sample paths")
    comparison.add_argument("--steps", type=positive_int, default=250)
    comparison.add_argument("--runs", type=positive_int, default=200)
    comparison.add_argument("--inventory-limit", type=positive_int, default=20)
    comparison.add_argument("--fee", type=nonnegative_int, default=1, help="fee per filled unit in cents")
    comparison.add_argument("--out", type=Path, default=Path("output"))
    comparison.add_argument("--plot", action="store_true", help="save a PNG using matplotlib")
    comparison.set_defaults(run=compare)

    research = commands.add_parser("study", help="tune and evaluate the queue-aware strategy on separate paths")
    research.add_argument("--steps", type=positive_int, default=250)
    research.add_argument("--tuning-paths", type=positive_int, default=100, help="paths per regime for tuning")
    research.add_argument("--evaluation-paths", type=positive_int, default=200, help="held-out paths per regime")
    research.add_argument("--bootstrap-resamples", type=positive_int, default=2_000)
    research.add_argument("--out", type=Path, default=Path("output"))
    research.add_argument("--plot", action="store_true", help="save a PNG using matplotlib")
    research.set_defaults(run=study)

    depth_study = commands.add_parser("ablation", help="measure the effect of queue depth on quote selection")
    depth_study.add_argument("--steps", type=positive_int, default=250)
    depth_study.add_argument("--evaluation-paths", type=positive_int, default=200, help="held-out paths per regime")
    depth_study.add_argument("--bootstrap-resamples", type=positive_int, default=2_000)
    depth_study.add_argument("--out", type=Path, default=Path("output"))
    depth_study.set_defaults(run=ablation)

    historical = commands.add_parser("historical", help="audit paired LOBSTER historical CSVs")
    historical.add_argument("messages", type=Path, help="LOBSTER message CSV")
    historical.add_argument("orderbook", type=Path, help="matching LOBSTER order-book CSV")

    for command in (queue, comparison, research, depth_study):
        command.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if args.command == "historical":
        try:
            audit = audit_lobster(args.messages, args.orderbook)
        except (OSError, ValueError) as error:
            historical.error(str(error))
        print(json.dumps(audit, indent=2))
        return
    if args.command == "compare" and args.runs < 30:
        parser.error("--runs must be at least 30 for the approximate confidence interval")
    if args.command in ("study", "ablation") and args.evaluation_paths < 2:
        parser.error("--evaluation-paths must be at least 2 for the paired bootstrap")
    if getattr(args, "plot", False):
        try:
            import matplotlib  # noqa: F401
        except ImportError:
            parser.error("--plot requires matplotlib. Install it with python -m pip install matplotlib.")
    args.run(args)


if __name__ == "__main__":
    main()
