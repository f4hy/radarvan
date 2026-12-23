"""The pre-game prior from the rosters, frozen from train, as a model input."""
# Early on, who is playing says more than what has happened.
# Training games get out-of-fold logits: in-sample ones look too sharp, and the GRU
# would overtrust them.
# Records have no colours, so every "pc" resolves to Pancake, in training and serving
# alike.

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from radarvan import player_ids

# Ridge strength on the summed log-likelihood (matches sklearn's C=1.0), as in
# ml/baselines.py; the corpus cannot separate anything between C=0.5 and C=4
# (see ml/model_design.md).
L2 = 1.0
OOF_FOLDS = 5


@dataclass(slots=True)
class PregamePrior:
    """Frozen Bradley-Terry coefficients: player -> column, plus an intercept."""

    players: dict[str, int]
    coef: list[float]  # len(players) + 1; the last entry is the intercept

    def logit(self, team_a: list[str], team_b: list[str]) -> float:
        """Log-odds that side A wins, from the rosters alone; unknown players add 0."""
        v = np.zeros(len(self.players) + 1)
        v[-1] = 1.0
        for team, sign in ((team_a, 1.0), (team_b, -1.0)):
            for raw in team:
                j = self.players.get(player_ids.resolve_player_name(raw))
                if j is not None:
                    v[j] += sign / max(len(team), 1)
        return float(v @ np.asarray(self.coef))

    def save(self, path: Path) -> None:
        path.write_text(
            json.dumps({"players": self.players, "coef": self.coef}, indent=2)
        )

    @classmethod
    def load(cls, path: Path) -> PregamePrior:
        d = json.loads(Path(path).read_text())
        return cls(
            players={str(k): int(v) for k, v in d["players"].items()},
            coef=[float(x) for x in d["coef"]],
        )

    @classmethod
    def neutral(cls) -> PregamePrior:
        """A prior that always says 0.0 — for runs trained without one."""
        return cls(players={}, coef=[0.0])


def _newton(x: np.ndarray, y: np.ndarray, l2: float, iters: int = 50) -> np.ndarray:
    """Ridge-penalised logistic by Newton-Raphson; the intercept is unpenalised."""
    xi = np.hstack([x, np.ones((len(x), 1))])
    penalty = np.full(xi.shape[1], l2)
    penalty[-1] = 0.0
    beta = np.zeros(xi.shape[1])
    for _ in range(iters):
        p = 1.0 / (1.0 + np.exp(-np.clip(xi @ beta, -30, 30)))
        grad = xi.T @ (y - p) - penalty * beta
        hess = (xi * (p * (1 - p))[:, None]).T @ xi + np.diag(penalty)
        step = np.linalg.solve(hess, grad)
        beta += step
        if np.abs(step).max() < 1e-9:
            break
    return beta


def fit(records: list[dict[str, Any]], l2: float = L2) -> PregamePrior:
    """Fit the prior on snapshot records — rosters and labels are all it uses."""
    names = sorted(
        {
            player_ids.resolve_player_name(p)
            for r in records
            for p in (*r["team_a_players"], *r["team_b_players"])
        }
    )
    index = {n: i for i, n in enumerate(names)}
    if not index or not records:
        return PregamePrior.neutral()
    x = np.zeros((len(records), len(index)))
    y = np.zeros(len(records))
    for i, r in enumerate(records):
        for team, sign in ((r["team_a_players"], 1.0), (r["team_b_players"], -1.0)):
            for raw in team:
                j = index.get(player_ids.resolve_player_name(raw))
                if j is not None:
                    x[i, j] += sign / max(len(team), 1)
        y[i] = float(r["label_a_win"])
    return PregamePrior(players=index, coef=_newton(x, y, l2).tolist())


def oof_logits(
    records: list[dict[str, Any]], folds: int = OOF_FOLDS, seed: int = 0
) -> list[float]:
    """Each record's prior logit from a fit that never saw it (random K-fold)."""
    fold_of = np.random.default_rng(seed).permutation(len(records)) % folds
    out = [0.0] * len(records)
    for k in range(folds):
        held = [i for i in range(len(records)) if fold_of[i] == k]
        prior = fit([r for i, r in enumerate(records) if fold_of[i] != k])
        for i in held:
            r = records[i]
            out[i] = prior.logit(r["team_a_players"], r["team_b_players"])
    return out
