"""Bootstrap an ensemble of models, for error bars on the faction matrix."""
# Usage: uv run --group ml --python 3.13 python -m ml.bootstrap_matrix <split_dir> [--k
# 30] [--promote]
# Each replicate resamples the training games and reseeds; vocab.json stays fixed so
# their cells line up. dev is never read.
# `--promote` copies the models to `ml_ensemble/`, which is what production serves. `--k
# 0 --promote` does so without retraining.

from __future__ import annotations

import argparse
import gzip
import json
import os
import random
import shutil
import statistics
import subprocess
from pathlib import Path

import structlog

from radarvan.api_types import General, MatchInfo

from .config import Config
from .export import export
from .snapshot import load_snapshot
from .train import train

logger = structlog.get_logger(__name__)

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ENSEMBLE_DIR = REPO_ROOT / "ml_ensemble"


def _write_jsonl_gz(matches: list[MatchInfo], path: Path) -> None:
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        for m in matches:
            fh.write(m.model_dump_json())
            fh.write("\n")


def _bootstrap_replicate(
    split_dir: Path, boot_dir: Path, train_matches: list[MatchInfo], seed: int
) -> Path:
    """One replicate: resample the fit games, keep the validation tail intact."""
    # The tail is held out first, or early stopping would see duplicates of the fit
    # games.
    cfg = Config()
    cfg.train.seed = seed

    ordered = sorted(train_matches, key=lambda m: m.timestamp)
    n_val = int(len(ordered) * cfg.train.val_frac)
    fit, val = (ordered[: len(ordered) - n_val], ordered[len(ordered) - n_val :])

    rng = random.Random(seed)  # noqa: S311 - resampling data, not crypto
    resampled = sorted(
        (rng.choice(fit) for _ in range(len(fit))), key=lambda m: m.timestamp
    )
    written = [*resampled, *val]
    boot_dir.mkdir(parents=True, exist_ok=True)
    _write_jsonl_gz(written, boot_dir / "train.jsonl.gz")
    # dev is copied only because MatchDataModule expects the file; with
    # val_frac > 0 nothing in training reads it.
    (boot_dir / "dev.jsonl.gz").write_bytes((split_dir / "dev.jsonl.gz").read_bytes())
    (boot_dir / "vocab.json").write_bytes((split_dir / "vocab.json").read_bytes())

    # Re-point val_frac at exactly the games we appended, whatever the resample
    # did to the fit block's length.
    cfg.train.val_frac = len(val) / len(written) if written else 0.0
    run_dir = train(boot_dir, cfg, accelerator="auto")
    export(run_dir)
    return run_dir


def _dump_matrix(run_dir: Path) -> list[dict[str, float]]:
    out_path = run_dir / "matrix.json"
    cmd = [
        "uv",
        "run",
        "python",
        "-m",
        "ml.dump_matrix_worker",
        str(run_dir / "model.onnx"),
        str(run_dir / "vocab.json"),
        str(out_path),
    ]
    subprocess.run(  # noqa: S603 - fixed internal command, not untrusted input
        cmd,
        cwd=REPO_ROOT,
        env=os.environ,
        check=True,
        capture_output=True,
    )
    result: list[dict[str, float]] = json.loads(out_path.read_text())
    return result


def run_bootstrap(split_dir: Path, k: int, base_seed: int) -> dict:
    train_matches = load_snapshot(split_dir / "train.jsonl.gz")
    out_dir = split_dir / "bootstrap"
    out_dir.mkdir(parents=True, exist_ok=True)

    generals = [g for g in General if g.value >= 0]
    per_cell: dict[tuple[int, int], list[float]] = {
        (ga.value, gb.value): [] for ga in generals for gb in generals
    }

    for i in range(k):
        seed = base_seed + i
        boot_dir = out_dir / f"boot-{i:03d}"
        logger.info("replicate", i=i + 1, k=k, seed=seed)
        run_dir = _bootstrap_replicate(split_dir, boot_dir, train_matches, seed)
        cells = _dump_matrix(run_dir)
        for c in cells:
            per_cell[(int(c["general_a"]), int(c["general_b"]))].append(
                c["prob_a_wins"]
            )

    cell_stats = []
    for ga in generals:
        for gb in generals:
            vals = sorted(per_cell[(ga.value, gb.value)])
            n = len(vals)
            lo = vals[max(0, int(n * 0.05))]
            hi = vals[min(n - 1, int(n * 0.95))]
            cell_stats.append(
                {
                    "general_a": ga.value,
                    "general_b": gb.value,
                    "mean": statistics.mean(vals),
                    "std": statistics.stdev(vals) if n > 1 else 0.0,
                    "p05": lo,
                    "p95": hi,
                    "significant": lo > 0.5 or hi < 0.5,
                    "values": vals,
                }
            )

    result = {
        "split_dir": str(split_dir),
        "k": k,
        "base_seed": base_seed,
        "cells": cell_stats,
    }
    (out_dir / "results.json").write_text(json.dumps(result, indent=2))

    sig = [c for c in cell_stats if c["significant"]]
    logger.info("bootstrap done", n_significant=len(sig), n_cells=len(cell_stats))
    for c in sorted(sig, key=lambda c: -abs(c["mean"] - 0.5)):
        logger.info(
            "significant cell",
            general_a=General(c["general_a"]).name,
            general_b=General(c["general_b"]).name,
            mean=round(c["mean"], 3),
            p05=round(c["p05"], 3),
            p95=round(c["p95"], 3),
            std=round(c["std"], 3),
        )
    return result


def promote_ensemble(split_dir: Path, ensemble_dir: Path = DEFAULT_ENSEMBLE_DIR) -> int:
    """Replace `ensemble_dir` with every replicate's model and the shared vocab."""
    # Takes only each replicate's newest run: retraining leaves older ones beside it.
    boot_dirs = sorted((split_dir / "bootstrap").glob("boot-*"))
    model_paths = []
    stale = 0
    for boot_dir in boot_dirs:
        runs = sorted(boot_dir.glob("runs/*/model.onnx"), key=lambda p: p.parent.name)
        if runs:
            model_paths.append(runs[-1])
            stale += len(runs) - 1
    if stale:
        logger.warning(
            "ignoring older run bundles; promoting the newest per replicate",
            n_ignored=stale,
            n_replicates=len(model_paths),
        )
    if not model_paths:
        raise SystemExit(
            f"no replicate models found under {split_dir / 'bootstrap'} "
            "- run without --promote (or with --k > 0) first"
        )

    ensemble_dir.mkdir(parents=True, exist_ok=True)
    for stale in ensemble_dir.glob("model-*.onnx"):
        stale.unlink()
    for i, model_path in enumerate(model_paths):
        shutil.copy(model_path, ensemble_dir / f"model-{i:03d}.onnx")
    shutil.copy(split_dir / "vocab.json", ensemble_dir / "vocab.json")

    logger.info(
        "promoted ensemble", ensemble_dir=str(ensemble_dir), n_models=len(model_paths)
    )
    return len(model_paths)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split_dir", type=Path)
    parser.add_argument("--k", type=int, default=30)
    parser.add_argument("--base-seed", type=int, default=1234)
    parser.add_argument(
        "--promote",
        action="store_true",
        help="After training, copy the replicate models into --ensemble-dir "
        "(what the app actually serves).",
    )
    parser.add_argument("--ensemble-dir", type=Path, default=DEFAULT_ENSEMBLE_DIR)
    args = parser.parse_args()
    if args.k > 0:
        run_bootstrap(args.split_dir, args.k, args.base_seed)
    if args.promote:
        promote_ensemble(args.split_dir, args.ensemble_dir)


if __name__ == "__main__":
    main()
