"""The baselines a model has to beat, scored on the same games."""
# Openskill's log-loss is worse than a coin flip's, so beating it proves little. The
# real bar is `bt_logistic`: one indicator per player, no generals and no map.

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass

import numpy as np

from radarvan import player_ids
from radarvan.api_types import MatchInfo

# --- metrics ---------------------------------------------------------------


@dataclass(slots=True)
class Metrics:
    name: str
    n: int
    log_loss: float
    accuracy: float
    brier: float
    auc: float


def _auc(probs: list[float], labels: list[int]) -> float:
    pos = [p for p, y in zip(probs, labels) if y == 1]
    neg = [p for p, y in zip(probs, labels) if y == 0]
    if not pos or not neg:
        return float("nan")
    wins = sum(
        (1.0 if pp > pn else 0.5 if pp == pn else 0.0) for pp in pos for pn in neg
    )
    return wins / (len(pos) * len(neg))


def score(name: str, probs: list[float], labels: list[int]) -> Metrics:
    eps = 1e-7
    n = len(labels)
    ll = (
        -sum(
            y * math.log(max(p, eps)) + (1 - y) * math.log(max(1 - p, eps))
            for p, y in zip(probs, labels)
        )
        / n
    )
    acc = sum((p > 0.5) == bool(y) for p, y in zip(probs, labels)) / n
    brier = sum((p - y) ** 2 for p, y in zip(probs, labels)) / n
    return Metrics(name, n, ll, acc, brier, _auc(probs, labels))


def fmt_metrics(m: Metrics) -> str:
    return (
        f"{m.name:<22} n={m.n:<5} logloss={m.log_loss:.4f} "
        f"acc={m.accuracy:.3f} auc={m.auc:.3f} brier={m.brier:.4f}"
    )


# Ridge strength on the summed log-likelihood; the intercept is unpenalised. Same as
# scikit-learn's C=1.0. The corpus can't tell 0.5 from 4.
L2 = 1.0

# Half-life in days for down-weighting old training games, mirroring
# ``TrainConfig.recency_half_life_days``. Kept separate so the baseline stays a
# fixed reference point when the model's own default is swept.
RECENCY_HALF_LIFE_DAYS = 365.0


def two_teams(match: MatchInfo) -> tuple[list[str], list[str], int] | None:
    """`(team_a_names, team_b_names, label)` for a usable 2-team game."""
    # Team A is the lower team id, as in `ml.features.encode_match`.
    teams: dict[int, list[str]] = defaultdict(list)
    for p in match.roster().participants:
        teams[p.team].append(player_ids.resolve_player_name(p.name, p.color))
    if len(teams) != 2:
        return None
    a_id, b_id = sorted(teams)
    winner = int(match.winning_team)
    if winner not in (a_id, b_id) or not teams[a_id] or not teams[b_id]:
        return None
    return teams[a_id], teams[b_id], 1 if winner == a_id else 0


def base_rate_probs(
    train: list[MatchInfo], dev: list[MatchInfo]
) -> tuple[list[float], list[int]]:
    """Constant prediction: the training block's own team_a win rate."""
    labels_train = [g[2] for g in map(two_teams, train) if g is not None]
    p = sum(labels_train) / len(labels_train) if labels_train else 0.5
    labels = [g[2] for g in map(two_teams, dev) if g is not None]
    return [p] * len(labels), labels


def _design(
    matches: list[MatchInfo], index: dict[str, int]
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Signed player indicators, mean-pooled per team, with labels and dates."""
    # Summing instead would give a 4v4 four times a 1v1's spread.
    rows, labels, dates = [], [], []
    for m in matches:
        got = two_teams(m)
        if got is None:
            continue
        a_names, b_names, label = got
        x = np.zeros(len(index))
        for names, sign in ((a_names, 1.0), (b_names, -1.0)):
            for name in names:
                j = index.get(name)
                if j is not None:
                    x[j] += sign / len(names)
        rows.append(x)
        labels.append(label)
        dates.append(m.date.toordinal())
    if not rows:
        return np.zeros((0, len(index))), np.zeros(0), np.zeros(0)
    return np.array(rows), np.array(labels, float), np.array(dates, float)


def _recency_weights(dates: np.ndarray, half_life_days: float | None) -> np.ndarray:
    """``0.5 ** (age / half_life)``, anchored to the newest game and mean 1.0."""
    if half_life_days is None or len(dates) == 0:
        return np.ones(len(dates))
    w = 0.5 ** ((dates.max() - dates) / half_life_days)
    return w * (len(w) / w.sum())


def _fit_logistic(
    x: np.ndarray, y: np.ndarray, w: np.ndarray, l2: float, iters: int = 50
) -> np.ndarray:
    """Newton-Raphson on the ridge-penalised weighted log-likelihood."""
    # Returns beta for `[x, 1]`; the trailing intercept is unpenalised.
    xi = np.hstack([x, np.ones((len(x), 1))])
    penalty = np.full(xi.shape[1], l2)
    penalty[-1] = 0.0
    beta = np.zeros(xi.shape[1])
    for _ in range(iters):
        p = 1.0 / (1.0 + np.exp(-np.clip(xi @ beta, -30, 30)))
        grad = xi.T @ (w * (y - p)) - penalty * beta
        hess = (xi * (w * p * (1 - p))[:, None]).T @ xi + np.diag(penalty)
        step = np.linalg.solve(hess, grad)
        beta += step
        if np.abs(step).max() < 1e-9:
            break
    return beta


def bt_logistic_probs(
    train: list[MatchInfo],
    dev: list[MatchInfo],
    *,
    l2: float = L2,
    half_life_days: float | None = RECENCY_HALF_LIFE_DAYS,
) -> tuple[list[float], list[int]]:
    """P(team_a wins) from a recency-weighted, penalised Bradley-Terry fit."""
    # Players absent from `train` contribute nothing.
    names = sorted({n for m in train if (g := two_teams(m)) for n in (*g[0], *g[1])})
    index = {name: i for i, name in enumerate(names)}
    x, y, dates = _design(train, index)
    if len(x) == 0:
        return base_rate_probs(train, dev)
    beta = _fit_logistic(x, y, _recency_weights(dates, half_life_days), l2)
    x_dev, y_dev, _ = _design(dev, index)
    if len(x_dev) == 0:
        return [], []
    logit = np.hstack([x_dev, np.ones((len(x_dev), 1))]) @ beta
    return (1.0 / (1.0 + np.exp(-logit))).tolist(), [int(v) for v in y_dev]
