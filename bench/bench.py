#!/usr/bin/env python3
"""Kiln Protocol benchmark.

Simulation with invented constants; not measured kiln data.

Runs every mix (uniform/mixed/wet/thick) against every strategy
(careful/standard/rush batch curves, plus continuous), averaged over at
least five seeds, and writes bench/results.json.

Refusal rule (CONTRACT.md slice B, SPEC.md section 9 rule 5): if
``kiln.core`` cannot be imported, this script exits 2 and writes no
results file. It never fabricates numbers.
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MIXES = ("uniform", "mixed", "wet", "thick")
STRATEGIES = ("careful", "standard", "rush", "continuous")
METRIC_KEYS = (
    "pieces",
    "loads",
    "good",
    "cracked",
    "mean_quality",
    "crack_rate",
    "good_rate",
    "duration_hours_per_load",
    "throughput_good_per_day",
    "energy_proxy",
    "cost_per_good",
)
DEFAULT_N = 120
DEFAULT_SEEDS = (42, 43, 44, 45, 46)
MIN_SEEDS = 5
LABEL = (
    "Simulation with invented constants; not measured kiln data. "
    "See SPEC.md section 11 (honest limits)."
)


class CoreUnavailable(Exception):
    """kiln.core could not be imported; the bench must refuse."""


def load_core():
    """Import kiln.core or raise CoreUnavailable (never fabricate)."""
    try:
        from kiln import core
    except ImportError as exc:
        raise CoreUnavailable(
            f"kiln.core is unavailable ({exc}); refusing to run the "
            "benchmark or write results. Build/merge slice A (core) "
            "first; numbers are never fabricated."
        ) from exc
    return core


def _curve_for(core, strategy):
    factory = {
        "careful": core.curve_careful,
        "standard": core.curve_standard,
        "rush": core.curve_rush,
    }[strategy]
    return factory()


def run_scenario(core, mix, strategy, n, seed):
    """One seeded run; returns the core's metrics dict (validated)."""
    pieces = core.generate_pieces(n, seed=seed, mix=mix)
    if strategy == "continuous":
        metrics = core.simulate_continuous(pieces, seed=seed)
    else:
        metrics = core.simulate_batch(
            pieces, _curve_for(core, strategy), seed=seed
        )
    missing = [key for key in METRIC_KEYS if key not in metrics]
    if missing:
        raise ValueError(
            f"core metrics for {mix}/{strategy} missing keys: {missing}"
        )
    return {key: metrics[key] for key in METRIC_KEYS}


def average_runs(runs):
    """Arithmetic mean of each metric over per-seed runs."""
    if not runs:
        raise ValueError("cannot average zero runs")
    return {
        key: sum(float(run[key]) for run in runs) / len(runs)
        for key in METRIC_KEYS
    }


def run_benchmark(core, n=DEFAULT_N, seeds=DEFAULT_SEEDS):
    """Run all 16 scenarios; return the results dict (not yet written)."""
    seeds = tuple(seeds)
    if n <= 0:
        raise ValueError("n must be positive")
    if len(seeds) < MIN_SEEDS:
        raise ValueError(
            f"at least {MIN_SEEDS} seeds are required (SPEC.md section 9)"
        )
    scenarios = []
    for mix in MIXES:
        for strategy in STRATEGIES:
            runs = []
            for seed in seeds:
                metrics = run_scenario(core, mix, strategy, n, seed)
                runs.append({"seed": seed, "metrics": metrics})
            scenarios.append(
                {
                    "mix": mix,
                    "strategy": strategy,
                    "seeds": list(seeds),
                    "runs": runs,
                    "average": average_runs([r["metrics"] for r in runs]),
                }
            )
    return {
        "simulation": True,
        "label": LABEL,
        "n_per_seed": n,
        "seeds": list(seeds),
        "mixes": list(MIXES),
        "strategies": list(STRATEGIES),
        "metrics": list(METRIC_KEYS),
        "scenarios": scenarios,
    }


def write_results(results, out_path):
    """Write results atomically: no partial file on failure."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(out_path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(results, indent=2) + "\n")
    tmp_path.replace(out_path)


def print_summary(results):
    print("Kiln Protocol benchmark — " + LABEL)
    print(
        f"pieces per seed: {results['n_per_seed']}  "
        f"seeds: {results['seeds']}"
    )
    header = (
        f"{'mix':<9} {'strategy':<11} {'good_rate':>9} {'crack_rate':>10} "
        f"{'mean_q':>7} {'good/day':>9} {'cost/good':>10}"
    )
    print(header)
    print("-" * len(header))
    for scenario in results["scenarios"]:
        avg = scenario["average"]
        print(
            f"{scenario['mix']:<9} {scenario['strategy']:<11} "
            f"{avg['good_rate']:>9.3f} {avg['crack_rate']:>10.3f} "
            f"{avg['mean_quality']:>7.3f} "
            f"{avg['throughput_good_per_day']:>9.1f} "
            f"{avg['cost_per_good']:>10.4f}"
        )


def _parse_seeds(text):
    try:
        seeds = tuple(int(part) for part in text.split(",") if part.strip())
    except ValueError:
        raise argparse.ArgumentTypeError(
            "seeds must be comma-separated integers"
        )
    if len(seeds) < MIN_SEEDS:
        raise argparse.ArgumentTypeError(
            f"at least {MIN_SEEDS} seeds are required"
        )
    return seeds


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Kiln Protocol benchmark (simulation, invented "
        "constants). Refuses with exit 2 if kiln.core is unavailable."
    )
    parser.add_argument(
        "--n", type=int, default=DEFAULT_N,
        help=f"pieces per seed (default {DEFAULT_N})",
    )
    parser.add_argument(
        "--seeds", type=_parse_seeds, default=DEFAULT_SEEDS,
        help="comma-separated seeds, at least 5 (default 42,43,44,45,46)",
    )
    parser.add_argument(
        "--out", type=Path, default=ROOT / "bench" / "results.json",
        help="results path (default bench/results.json)",
    )
    args = parser.parse_args(argv)
    if args.n <= 0:
        parser.error("--n must be positive")  # exits 2 (usage)

    try:
        core = load_core()
    except CoreUnavailable as exc:
        print(f"refusal: {exc}", file=sys.stderr)
        return 2

    try:
        results = run_benchmark(core, n=args.n, seeds=args.seeds)
        write_results(results, args.out)
    except Exception as exc:  # core present but failed: error, no results
        print(f"error: benchmark failed: {exc}", file=sys.stderr)
        return 1

    print_summary(results)
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
