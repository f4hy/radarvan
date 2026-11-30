# MVP of the night — exploration notes (parked 2026-11-29)

> **Superseded (2026-11-29):** v1 is implemented as an admin-only page (`/night-mvp`), `radarvan/mvp.py`; see [mvp_v1_plan.md](../mvp_v1_plan.md).

Status: **parked, no method chosen.** Eight candidate methods were backtested over ~30 recent game nights; none felt right. These notes record what was tried, what each one got wrong, and what hasn't been tried yet, so the next attempt doesn't start from zero. Nothing here is wired into the app.

## The goal

One player per game night gets "MVP of the night". Requirements:

- **One player**, even when the same 3v3 teams play all night (so all teammates share a W-L).
- **"Punched above their weight."** A lower-rated player having a great night should be able to win. It shouldn't just go to the top-rated players every week.
- Upset wins (winning when your team was predicted to lose) should matter.
- It has to be automatic.

Repo constraints that apply:
- **Rating levels are never shown to visitors** (CLAUDE.md). Using rating internally is fine, but the card's explanation can't cite a rating or rank.
- **Generals are random.** Normalizing for the general a player was dealt is allowed as luck adjustment. Never treat the general as anything chosen.

## Data and filters

All from free local API endpoints (`/api/dates/`, `/api/matches/by_date/`, `/api/details/`, `/api/predict/match/`, `/api/player_ratings/`, `/api/player_ratings/daily_changes/`).

- **Counted games:** decided, exactly 2 teams, even teams (`isBalanced`), all human (no AI slot), not a comp-stomp, not a dev build. Includes 1v1s.
  - This drops 4v4s where a Tactical AI fills a slot. On 11-28 that was 3 of 9 games, and it changes the records (OneThree111 4-0 → 6-1). **Open question: should AI-filled games count?**
- **Damage:** sum of `killEvents[].value` where the killer and victim are on opposing teams (team kills excluded).
- **Income:** `player_money_collected`.
- **Share ("fair-share ratio"):** player's value / team total × team size, so 1.0 = exactly an even split. In 1v1, share is against the opponent (otherwise it is always 100%). Contribution = 0.7 × damage share + 0.3 × income share; the 0.7/0.3 split was arbitrary.
- **Pre-game win probability:** `/api/predict/match/{id}` (ML ensemble). Caveat: the ensemble was trained on these same games, so the upset sizes are probably understated.
- **Rating going into each night:** today's ordinal minus the sum of every later night's change.
- **Eligibility:** at least 3 counted games that night.

## Methods tried

| | Method | Score |
|---|---|---|
| A | Record | Win rate (today's "Best of the night" card) |
| B | Raw damage | Total value destroyed |
| C | Fair share | Mean contribution share |
| D | vs own usual | Mean z-score of tonight's contribution vs the player's last 60 counted games (blended toward 1.0 with 10 pseudo-games; spread from the same history) |
| E | D + upsets | D + 2 × (wins − expected wins) / games, where expected wins = sum of pre-game P(win) |
| F | Clutch | Winning games only: damage share inside the game's biggest 2-minute win-probability swing (rise ≥ 25 pts), weighted by the swing size |
| G | vs rating | Expected share = softmax of pre-night ratings within the team (fitted β = 0.015/ordinal point); score = (share − expected) / residual sd |
| H | G + upsets | G + the same upset term as E |

## Results (last 31 nights through 2026-11-28)

"Avg rating position" is where the winner ranked among that night's players: 0 = top-rated, 1 = lowest. A pick that ignored rating would average about 0.5.

| Method | Different winners | Top-rated player won | Avg rating position | Most frequent |
|---|---|---|---|---|
| A record | 9 | 10/31 | 0.32 | OneThree111 7, Modus 6 |
| B raw damage | 9 | 8/31 | 0.36 | WildCard 9 |
| C fair share | 11 | 12/31 | 0.32 | Modus 9 |
| D vs own usual | 11 | 7/31 | 0.47 | OneThree111 7, Modus 5 |
| E D + upsets | 11 | 11/31 | 0.38 | OneThree111 7, Modus 7 |
| F clutch | 8 | 11/31 | 0.35 | Modus 10 |
| G vs rating | 11 | 7/31 | 0.53 | Neo 6, Skip 5 |
| H G + upsets | 11 | 7/31 | 0.49 | Neo 8 |

Per-night tables (record, rating rank, damage, share, usual, z, wins above expected, clutch, rating-expected share, G, H) are in `backtest_report_2026-11-29.txt`.

### Worked example: 2026-11-28

| Method | MVP |
|---|---|
| A record | Neo (5-0) |
| B raw damage | WildCard (0-5, most damage) |
| C fair share | WildCard |
| D vs own usual | Pancake (0-5, biggest jump over their own average) |
| E D + upsets | OneThree111 (4-0, above their usual, won more than the odds expected) |
| F clutch | OneThree111 |
| G vs rating | Pancake |
| H G + upsets | Neo |

Six methods, four different winners. Neo went 5-0 but slightly below his usual share. WildCard and Pancake went 0-5 together while both beat their usual share.

## Why none of them felt right

- **Raw output (B, C) and record (A)** just reward whoever is already strong. The award goes to the top-rated players.
- **D (vs own usual)** does pull the award toward lower-rated players, but only modestly. It also happily awards a player on a 0-5 night.
- **Adding upsets (E, H)** fixes the losing-night problem but brings the strong winners back. Modus wins a lot of games he isn't predicted to win.
- **Clutch (F)** is too noisy. Many games have no qualifying swing, and one 2-minute window is a thin basis for an award. Maybe a side card, not the headline award.
- **Rating barely predicts share.** Rating explains only ~9% of variance in contribution share (residual sd 0.394 vs 0.413 with no rating), so G's expected shares are close to an even split.
- **G is biased by playing style.** Rating measures winning, not damage, so some players beat their rating-expected share every night. Mean G per night: Neo +0.31, Skip +0.17 … Modus −0.18, WildCard −0.26 (D averages ~0 for everyone by construction). That is why H gives Neo 8 of 31.
- **Underlying problem:** damage and income share measure *volume of action*, not *impact on winning*. Role matters too: support/eco play and the general a player was dealt both shift share without saying anything about how well they played. Every method above is a different weighting of the same two volume stats.

## Ideas not yet tried

- **Combine D and G:** D's personal baseline, but for players with little history, blend toward the rating-expected share instead of a flat 1.0.
- **Gate on winning:** among players with a winning (or ≥ .500) record that night, pick by D. Simple, explainable, avoids losing-night MVPs.
- **Per-game MVP, then count:** pick the top contributor on the winning team of each game, award the night to whoever collected the most, using D or G only as the tiebreak.
- **Efficiency instead of volume:** value destroyed / value lost (`UnitsLost`/`BuildingsLost` in `player_summary`), or damage per dollar spent.
- **Impact on win probability:** attribute every movement in the win-probability curve (not just the single biggest swing) to the players whose kills happened in that window. Closest to "impact", but the noisiest.
- **Normalize for the general dealt:** divide share by that general's corpus-average share, as luck adjustment only.
- **Separate by format:** 1v1 and team nights behave differently; maybe score only team games, or skip nights that were only two people playing 1v1s.
- **Human in the loop:** compute the top 2–3 candidates with their numbers and let the group vote, or let an admin pick. Sidesteps the "one formula" problem.
- **LLM pick:** give the night's per-player stats to the night-summary prompt and let it choose and explain. Costs tokens and needs the usual confirmation rules for billed routes (CLAUDE.md).

## Rerunning

The dev stack must be up (`make up`). From this directory:

```sh
python3 fetch.py 150                               # cache ~150 nights into ./cache (~3 min, free endpoints only)
../../.venv/bin/python analyze.py 31 > report.txt  # last 31 qualifying nights
```

`analyze.py` imports `radarvan.player_ids` for name resolution, so run it with the repo venv. Cached responses never refresh; delete `cache/dates.json` (and the latest `night_*.json`) to pick up new nights. Tunables are the constants at the top of `analyze.py` (`MIN_GAMES`, `BASELINE_WINDOW`, `SHRINK_GAMES`, `DMG_WEIGHT`, `UPSET_LAMBDA`, swing parameters).
