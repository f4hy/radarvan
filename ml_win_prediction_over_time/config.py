"""Paths and hyperparameters for this model; no torch import."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

# All artifacts (snapshots, splits, runs) live under data/ (git-ignored).
DATA_DIR = Path(__file__).resolve().parent / "data"

# Bump when the on-disk snapshot record schema changes incompatibly.
SCHEMA_VERSION = 2

# --- Time bucketing ---------------------------------------------------------
# The match is discretised into fixed real-time windows. Each window becomes one
# timestep in the sequence; the model emits a win probability per window.
BUCKET_SECONDS = 30.0
# Sanity cap on sequence length (windows); the longest game in the corpus is
# ~66 minutes. Events past it are dropped, never folded into the last window.
MAX_BUCKETS = 240  # 2 hours at 30s/bucket

# The GBDT's ONNX output (skl2onnx, zipmap off): [rows, 2], P(side a wins) in column 1.
GBDT_OUTPUT = "probabilities"


@dataclass(slots=True)
class ModelConfig:
    hidden: int = 64
    num_layers: int = 1
    dropout: float = 0.1
    bidirectional: bool = False  # must stay causal (no peeking ahead) for serving


@dataclass(slots=True)
class TrainConfig:
    lr: float = 2e-3
    weight_decay: float = 1e-4
    batch_size: int = 64
    max_epochs: int = 100
    patience: int = 15  # early-stop patience on val log-loss
    seed: int = 1234
    # The most recent share of train, held out for early stopping. 0.0 validates on dev,
    # which leaks.
    val_frac: float = 0.15
    # Then refit on all of train for the chosen number of epochs. The temperature stays
    # from the held-out fit.
    refit_on_full: bool = True
    # Later timesteps are weighted up to this multiple of early ones: a game's
    # outcome is genuinely uncertain early, so we don't punish the model as hard
    # for a coin-flip at minute 1 as for a wrong call at minute 20.
    late_weight: float = 3.0


@dataclass(slots=True)
class Config:
    model: ModelConfig = field(default_factory=ModelConfig)
    train: TrainConfig = field(default_factory=TrainConfig)
