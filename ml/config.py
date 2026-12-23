"""Paths and hyperparameters for the match-outcome model; no torch import."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

# All ML artifacts live under ml/data/ (git-ignored).
DATA_DIR = Path(__file__).resolve().parent / "data"

# Bump when the on-disk snapshot/feature schema changes incompatibly.
SCHEMA_VERSION = 1


@dataclass(slots=True)
class ModelConfig:
    """Embedding sizes and the additive-term toggles (see model_design.md)."""

    emb_player: int = 16
    emb_general: int = 8
    emb_faction: int = 4
    emb_map: int = 8
    emb_format: int = 4
    synergy_k: int = 8

    mlp_hidden: tuple[int, ...] = (64, 32)
    dropout: float = 0.1

    # Additive logit terms — each can be ablated independently.
    use_mlp: bool = True  # False => linear (Bradley-Terry / openskill-like) floor
    use_synergy: bool = True
    use_matchup: bool = True

    # Feed the map to the per-player encoder. Both teams share it, so it only matters
    # through interactions, and most maps are rare.
    use_map: bool = True

    # Numeric map features instead of a per-map embedding. Off because it scored worse,
    # even on unseen maps.
    use_map_features: bool = False

    # The only term that isn't antisymmetric: with it, swapping the teams doesn't give
    # complementary odds.
    use_global_bias: bool = False

    # Divide each term by team size, so the logit means the same in a 1v1 and a 4v4. One
    # temperature can't calibrate both otherwise.
    size_norm: bool = True

    # Optional features (off by default; see model_design.md leakage note).
    use_starting_position: bool = False
    use_openskill_numeric: bool = False


@dataclass(slots=True)
class TrainConfig:
    lr: float = 3e-3
    # Stronger than a typical default: the dataset is small (thousands of games,
    # dozens of players) so the embeddings overfit easily. Applies to matrices
    # only (see OutcomeModel.param_groups).
    weight_decay: float = 5e-3
    batch_size: int = 256
    max_epochs: int = 200
    patience: int = 20  # early-stop patience on val log-loss
    # Auxiliary regression heads (duration, etc.); weight 0 disables.
    aux_duration_weight: float = 0.0
    seed: int = 1234
    # The most recent share of train, held out for early stopping and the temperature
    # fit. 0.0 validates on dev, which leaks.
    val_frac: float = 0.15
    # Then refit on all of train for the chosen number of epochs, to win back the most
    # recent games. The temperature stays from the held-out fit.
    refit_on_full: bool = True
    # Half-life in days for weighting old games down; None is uniform. Players change
    # over the years. 730 won the sweep in ml.rolling_eval.
    recency_half_life_days: float | None = 730.0


@dataclass(slots=True)
class Config:
    model: ModelConfig = field(default_factory=ModelConfig)
    train: TrainConfig = field(default_factory=TrainConfig)
