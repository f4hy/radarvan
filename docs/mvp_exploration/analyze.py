"""MVP-of-the-night backtest: several candidate methods side by side, from cached API data."""

import json
import math
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, "/home/f4hy/mysource/radarvan")
from radarvan.player_ids import resolve_player_name  # noqa: E402

CACHE = Path(__file__).parent / "cache"
MIN_GAMES = 3
BASELINE_WINDOW = 60  # most recent prior games used as a player's "usual"
SHRINK_GAMES = 10  # pseudo-games of league-average (1.0) blended into a baseline
DMG_WEIGHT = 0.7  # contribution = 0.7 * damage fair-share + 0.3 * income fair-share
UPSET_LAMBDA = 2.0
SWING_WINDOW = 2.0
SETTLING = 2.0
MIN_SWING = 0.25


def load(key):
    f = CACHE / f"{key}.json"
    return json.loads(f.read_text()) if f.exists() else None


def is_candidate(m) -> bool:
    c = m.get("composition") or {}
    return (
        c.get("numTeams") == 2
        and not c.get("isCompStomp")
        and not m.get("has_ai")
        and not m.get("is_dev")
        and m.get("winning_team", 0) > 0
        and c.get("numHumans", 0) >= 2
        and c.get("isBalanced")
    )


@dataclass
class PlayerGame:
    match_id: int
    name: str
    team: int
    team_size: int
    won: bool
    p_win: float  # pre-game P(this player's team wins)
    dmg: float
    inc: float
    dmg_r: float  # fair-share ratio: 1.0 = exactly 1/team_size of team output
    inc_r: float
    clutch: float  # sum over the game's big swing of (dmg_share_in_swing*size - 1)*rise

    @property
    def contrib(self) -> float:
        return DMG_WEIGHT * self.dmg_r + (1 - DMG_WEIGHT) * self.inc_r


def biggest_swing(wp, winners_are_a: bool):
    if not wp or not wp.get("points"):
        return None
    pts = [(p["at_minute"], p["prob_team_a"] if winners_are_a else 1 - p["prob_team_a"]) for p in wp["points"]]
    pts = [p for p in pts if p[0] >= SETTLING][:-1]  # last bucket snaps to ~1
    best = None
    for i, (t0, p0) in enumerate(pts):
        for t1, p1 in pts[i + 1 :]:
            if t1 - t0 > SWING_WINDOW:
                break
            if best is None or p1 - p0 > best[2]:
                best = (t0, t1, p1 - p0)
    return best if best and best[2] >= MIN_SWING else None


def game_rows(m) -> list[PlayerGame]:
    d = load(f"details_{m['id']}")
    if not d or "error" in d or not d.get("player_summary"):
        return []
    roster = [p for p in m["players"] if p["team"] > 0 or True]
    canon = {p["name"]: resolve_player_name(p["name"], p["color"]) for p in roster}
    team_of = {p["name"]: p["team"] for p in roster}
    teams = sorted({p["team"] for p in roster})
    if len(teams) != 2:
        return []
    size = Counter(team_of.values())
    if len(set(size.values())) != 1:
        return []
    dmg = Counter()
    for k in d.get("killEvents", []):
        a, v = k.get("killerPlayer"), k.get("victimPlayer")
        if a in team_of and v in team_of and team_of[a] != team_of[v]:
            dmg[a] += k.get("value", 0)
    inc = {n: d.get("player_money_collected", {}).get(n, 0) for n in team_of}

    pred = load(f"predict_{m['id']}") or {}
    if "prob_team_a_wins" in pred:
        p_team = {pred["team_a"]: pred["prob_team_a_wins"], pred["team_b"]: 1 - pred["prob_team_a_wins"]}
    else:
        p_team = {t: 0.5 for t in teams}

    winners = {p["team"] for p in roster if p["won"]}
    wp = d.get("winProbOverTime")
    swing = None
    if wp and len(winners) == 1:
        a_names = {resolve_player_name(n) for n in wp["team_a_players"]}
        win_names = {canon[p["name"]] for p in roster if p["won"]}
        swing = biggest_swing(wp, winners_are_a=bool(a_names & win_names))
    swing_dmg = Counter()
    if swing:
        for k in d.get("killEvents", []):
            a, v = k.get("killerPlayer"), k.get("victimPlayer")
            if a in team_of and v in team_of and team_of[a] != team_of[v] and swing[0] <= k["atMinute"] <= swing[1]:
                swing_dmg[a] += k.get("value", 0)

    rows = []
    for p in roster:
        n, t = p["name"], p["team"]
        s = size[t]
        mates = [x for x in team_of if team_of[x] == t]
        # 1v1: share is vs the opponent (otherwise it is always 100%).
        pool = list(team_of) if s == 1 else mates
        scale = 2 if s == 1 else s
        tot_d = sum(dmg[x] for x in pool) or 1
        tot_i = sum(inc[x] for x in pool) or 1
        clutch = 0.0
        if swing and p["won"]:
            tot_s = sum(swing_dmg[x] for x in pool)
            if tot_s > 0:
                clutch = (swing_dmg[n] / tot_s * scale - 1) * swing[2]
        rows.append(PlayerGame(m["id"], canon[n], t, s, p["won"], p_team.get(t, 0.5),
                               dmg[n], inc[n], dmg[n] / tot_d * scale, inc[n] / tot_i * scale, clutch))
    return rows


@dataclass
class Night:
    date: str
    rows: list[PlayerGame] = field(default_factory=list)


def main(n_report: int):
    dates = list(load("dates"))
    nights = []
    for dt in reversed(dates):  # oldest first
        nm = load(f"night_{dt}")
        if nm is None:
            continue
        ms = sorted((m for m in nm["matches"] if is_candidate(m)), key=lambda m: m["timestamp"])
        night = Night(dt, [r for m in ms for r in game_rows(m)])
        if night.rows:
            nights.append(night)

    # Rating going *into* each night: today's ordinal minus every later night's change.
    current = {r["name"]: r["ordinal"] for r in load("ratings")["player_rating"]}
    pre_night: dict[str, dict[str, float]] = {}
    running = dict(current)
    for night in reversed(nights):
        for ch in load(f"rchg_{night.date}") or []:
            running[ch["name"]] = running.get(ch["name"], 0.0) - ch["delta"]
        pre_night[night.date] = dict(running)

    def expected_ratios(rows: list[PlayerGame], ords: dict[str, float], beta: float) -> dict[tuple[int, str], float]:
        # Softmax over the pool (teammates, or both players in a 1v1), scaled so 1.0 = fair share.
        fallback = statistics.median(ords.values())
        out = {}
        by_match = defaultdict(list)
        for r in rows:
            by_match[r.match_id].append(r)
        for mid, rs in by_match.items():
            for r in rs:
                pool = rs if r.team_size == 1 else [x for x in rs if x.team == r.team]
                scale = 2 if r.team_size == 1 else r.team_size
                w = {x.name: math.exp(beta * ords.get(x.name, fallback)) for x in pool}
                out[(mid, r.name)] = w[r.name] / sum(w.values()) * scale
        return out

    def fit_error(beta: float) -> float:
        err = 0.0
        for night in nights:
            e = expected_ratios(night.rows, pre_night[night.date], beta)
            err += sum((r.contrib - e[(r.match_id, r.name)]) ** 2 for r in night.rows)
        return err

    beta = min((b / 1000 for b in range(0, 151, 5)), key=fit_error)
    resid = [r.contrib - expected_ratios(n.rows, pre_night[n.date], beta)[(r.match_id, r.name)]
             for n in nights for r in n.rows]
    resid_sd = statistics.pstdev(resid)
    print(f"fitted beta={beta:.3f} per ordinal point; residual sd={resid_sd:.3f}; "
          f"baseline sd (beta=0)={statistics.pstdev([r.contrib - 1 for n in nights for r in n.rows]):.3f}")
    history: dict[str, list[float]] = defaultdict(list)
    all_contribs: list[float] = []
    results = []
    for night in nights:
        by_player = defaultdict(list)
        for r in night.rows:
            by_player[r.name].append(r)
        global_sd = statistics.pstdev(all_contribs) if len(all_contribs) > 30 else 0.5
        ratings = pre_night[night.date]
        exp_r = expected_ratios(night.rows, ratings, beta)
        lines = []
        for name, games in by_player.items():
            prior = history[name][-BASELINE_WINDOW:]
            n = len(prior)
            base = (sum(prior) + SHRINK_GAMES * 1.0) / (n + SHRINK_GAMES)
            sd = statistics.pstdev(prior) if n >= 5 else global_sd
            sd = (n * sd + SHRINK_GAMES * global_sd) / (n + SHRINK_GAMES)
            c = [g.contrib for g in games]
            z = statistics.mean((x - base) / sd for x in c)
            wae = sum(g.won - g.p_win for g in games)
            expect = statistics.mean(exp_r[(g.match_id, g.name)] for g in games)
            g_z = statistics.mean((g.contrib - exp_r[(g.match_id, g.name)]) / resid_sd for g in games)
            lines.append(dict(
                name=name, games=len(games), wins=sum(g.won for g in games),
                dmg=sum(g.dmg for g in games), contrib=statistics.mean(c), base=base, prior_n=n,
                z=z, wae=wae, upset_z=z + UPSET_LAMBDA * wae / len(games),
                clutch=sum(g.clutch for g in games), rating=ratings.get(name),
                expect=expect, g_z=g_z, g_upset=g_z + UPSET_LAMBDA * wae / len(games),
            ))
        for r in night.rows:
            history[r.name].append(r.contrib)
            all_contribs.append(r.contrib)
        eligible = [l for l in lines if l["games"] >= MIN_GAMES]
        if len(eligible) < 2:
            continue
        ranked = sorted((l for l in lines if l["rating"] is not None), key=lambda l: -l["rating"])
        for i, l in enumerate(ranked):
            l["rank"] = i + 1
        for l in lines:
            l.setdefault("rank", None)
        winners = {
            "A record": max(eligible, key=lambda l: (l["wins"] / l["games"], l["games"], l["dmg"])),
            "B raw damage": max(eligible, key=lambda l: l["dmg"]),
            "C fair share": max(eligible, key=lambda l: l["contrib"]),
            "D vs own usual": max(eligible, key=lambda l: l["z"]),
            "E D + upsets": max(eligible, key=lambda l: l["upset_z"]),
            "F clutch": max(eligible, key=lambda l: l["clutch"]),
            "G vs rating": max(eligible, key=lambda l: l["g_z"]),
            "H G + upsets": max(eligible, key=lambda l: l["g_upset"]),
        }
        results.append((night, lines, winners))

    report = results[-n_report:]
    out = []
    for night, lines, winners in reversed(report):
        n_games = len({r.match_id for r in night.rows})
        out.append(f"\n=== {night.date}  ({n_games} games, {len(lines)} players) ===")
        out.append(f"{'player':<13}{'W-L':>6}{'rk':>4}{'dmg':>9}{'share':>7}{'usual':>7}{'n':>4}{'z':>7}{'WAE':>7}{'E':>7}{'clutch':>8}{'r-exp':>7}{'G':>7}{'H':>7}")
        for l in sorted(lines, key=lambda l: -l["g_upset"]):
            flag = "" if l["games"] >= MIN_GAMES else "  (too few games)"
            out.append(
                f"{l['name']:<13}{l['wins']:>3}-{l['games'] - l['wins']:<2}{l['rank'] or '-':>4}{l['dmg'] / 1000:>8.0f}k"
                f"{l['contrib']:>7.2f}{l['base']:>7.2f}{l['prior_n']:>4}{l['z']:>7.2f}{l['wae']:>+7.2f}{l['upset_z']:>7.2f}{l['clutch']:>8.2f}{l['expect']:>7.2f}{l['g_z']:>7.2f}{l['g_upset']:>7.2f}{flag}"
            )
        out.append("  MVP: " + " | ".join(f"{k}: {v['name']}" for k, v in winners.items()))

    out.append(f"\n\n=== Summary over last {len(report)} nights ===")
    for method in report[0][2]:
        picks = Counter(w[method]["name"] for _, _, w in report)
        pct = []
        for _, lines, w in report:
            rated = [l for l in lines if l["rank"]]
            if w[method]["rank"] and len(rated) > 1:
                pct.append((w[method]["rank"] - 1) / (len(rated) - 1))
        out.append(
            f"{method:<16} distinct={len(picks):>2}  top-rated-that-night={sum(p == 0 for p in pct):>2}/{len(pct)}  "
            f"mean rating pct={statistics.mean(pct):.2f} (0=top,1=bottom)  {picks.most_common()}"
        )
    print("\n".join(out))


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 30)
