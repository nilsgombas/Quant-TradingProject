from dataclasses import replace
from pathlib import Path
from statistics import fmean

from .market_replay import REGIMES, ReplayResult, ReplaySettings, generate_venue_tape, replay_venue
from .study import paired_interval, path_seeds, write_rows


FROZEN_RISK_PENALTY = 0.35
LATENCIES = (0, 2)


def quote_fill_rate(outcomes: tuple[ReplayResult, ...]) -> float | None:
    accepted = sum(result.accepted_quotes for result in outcomes)
    return 100 * sum(result.filled_quotes for result in outcomes) / accepted if accepted else None


def run_ablation(out: Path, seed: int, steps: int, evaluation_paths: int, resamples: int) -> None:
    if steps < 1 or not 2 <= evaluation_paths < (1 << 48) or resamples < 1:
        raise ValueError("use positive steps and resamples, and at least two evaluation paths")

    path_rows = []
    summaries = []
    for regime in REGIMES:
        tapes = {
            path_seed: generate_venue_tape(regime, path_seed, steps)
            for path_seed in path_seeds(seed, regime, held_out=True, paths=evaluation_paths)
        }
        for latency in LATENCIES:
            aware_settings = ReplaySettings(latency=latency)
            control_settings = replace(aware_settings, use_queue_depth=False)
            pairs = []
            for path_seed, tape in tapes.items():
                aware = replay_venue(tape, "probability", aware_settings, risk_penalty=FROZEN_RISK_PENALTY)
                control = replay_venue(tape, "probability", control_settings, risk_penalty=FROZEN_RISK_PENALTY)
                pairs.append((aware, control))
                for policy, result in (("queue_aware", aware), ("zero_depth", control)):
                    path_rows.append({
                        "regime": regime, "latency_events": latency, "path_seed": path_seed, "policy": policy,
                        "terminal_pnl_cents": result.terminal_pnl, "peak_inventory": result.peak_inventory,
                        "accepted_quotes": result.accepted_quotes, "filled_quotes": result.filled_quotes,
                    })

            aware_results, control_results = zip(*pairs)
            differences = [aware.terminal_pnl - control.terminal_pnl for aware, control in pairs]
            low, high = paired_interval(differences, seed, resamples)
            aware_fill_rate = quote_fill_rate(aware_results)
            control_fill_rate = quote_fill_rate(control_results)
            fill_rate_delta = None
            if aware_fill_rate is not None and control_fill_rate is not None:
                fill_rate_delta = aware_fill_rate - control_fill_rate
            summaries.append({
                "regime": regime, "latency_events": latency, "paths": len(pairs),
                "queue_aware_mean_pnl_cents": fmean(result.terminal_pnl for result in aware_results),
                "zero_depth_mean_pnl_cents": fmean(result.terminal_pnl for result in control_results),
                "pnl_delta_cents": fmean(differences), "ci95_low_cents": low, "ci95_high_cents": high,
                "queue_aware_mean_peak_inventory": fmean(result.peak_inventory for result in aware_results),
                "zero_depth_mean_peak_inventory": fmean(result.peak_inventory for result in control_results),
                "peak_inventory_delta": fmean(aware.peak_inventory - control.peak_inventory for aware, control in pairs),
                "queue_aware_fill_rate_pct": aware_fill_rate, "zero_depth_fill_rate_pct": control_fill_rate,
                "fill_rate_delta_pp": fill_rate_delta,
            })
        print(f"Evaluated {regime}", flush=True)

    out.mkdir(parents=True, exist_ok=True)
    write_rows(out / "ablation_paths.csv", path_rows)
    write_rows(out / "ablation_summary.csv", summaries)
    print(f"Ablation results written to {out}", flush=True)
