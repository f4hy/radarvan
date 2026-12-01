# MVP of the night — v1 implementation plan

Planned and implemented (v1) 2026-11-29: `radarvan/mvp.py`, `queries/mvp.py`, admin page `/night-mvp`. Background: [exploration](mvp_exploration/README.md) and [the other agent's recommendation](mvp_recommendation.md).

v1 is **admin-only**: it is computed on request and shown on an admin page, so the rule can be watched and tuned before anyone else sees it. Nothing is stored and no migration is needed.

## The rule

The MVP is the eligible player who contributed the most above what the expectation model predicted for them. **If nobody clearly stands out, the night has no MVP.**

1. **Games counted:** decided 2v2, 3v3 and 4v4 games from `cache.competitive_matches` (balanced, not a comp-stomp, at most one AI, every team has a known player). Games with 2+ AIs, 1v1s and FFAs are out.
   - Records and attendance come from match metadata, independent of whether a game has stats. They are labelled **team-game records**: the recap's W-L table also counts 1v1s, so the two can differ on mixed nights.
   - A game is **scored** only if every human on both teams has stats. If any counted game on the night is unscored, the MVP is withheld (`insufficient_data`) so a missing loss can never manufacture a winning record or shrink a share pool. The page shows counted vs scored games.
2. **Expected contribution:** a ridge regression predicting `log1p(per minute)` of damage value, income and value lost. Features:
   - the player
   - the general they were dealt
   - format, map and game version
   - `log(duration / 15)`
   - teammates and opponents, each averaged over the side

   An AI slot enters as the token `AI`, not by its slot name. Penalties: player 2, everything else 10, intercept 0.001 (from `tools/mvp_backtest.py`). **The model is trained only on games from earlier nights.**
3. **Per-game score:** contribution share minus expected share, where contribution is 65% share of team damage value, 25% share of team income and 10% "kept" share: `(1 − share of team value lost) / (pool − 1)`, so losing less than teammates earns credit and the shares still sum to 1. (v1 shipped 70/30 damage/income; value lost was added at 10% on 2026-11-29, moving 4 of 60 nights; weights then set to 65/25/10.) The weights are relative and normalized server-side.
   - Shares are split among the team's **human players** (an AI is never a candidate and isn't in the pool).
   - Expected share comes from normalizing each human's predicted rates within that same pool.
   - The difference is multiplied by `pool_size / 3 × 100`: percentage points on a 3v3-equivalent scale.
4. **Night score:** the average of the per-game scores × `games / (games + 3)`.
5. **Eligible** if all of these hold:
   - at least `MIN_GAMES = 3` games, and at least half of the night's counted games
   - no record requirement: a player who carried a losing team can be MVP. (v1 first required wins > losses; dropped after 2026-11-21, when fixed 4v4 teams split 2–2 and Modus's clear standout was blocked.)
   - at least `MIN_PRIOR_GAMES = 10` counted games **and** `MIN_PRIOR_NIGHTS = 3` nights before this night
6. **Standout gates:** the top eligible player is MVP only if:
   - their score ≥ `MIN_SCORE = 3.0`, and
   - they remain the pick in ≥ `minDropOneAgreement = 0.70` (was 0.75 until 2026-11-29; agreement moves in k-of-n steps, so this admits 5 of 7 and 7 of 10 but not 2 of 3 or 4 of 6) of reruns with one game removed. Eligibility is held fixed and the expectations aren't recomputed.

   - Exactly tied top scores are `tie`, never broken alphabetically.

   Otherwise the result is "no MVP" with a reason: `insufficient_data`, `no_eligible_player`, `tie`, `below_threshold` or `unstable`. Drop-one agreement measures **ranking** stability only; the page shows it next to the score-threshold result rather than folding them into one number.

**No ratings are used**, so no rating level can reach the page.

On the other agent's backtest data, similar gates gave an MVP on ~12 of 40 nights. That was a different population (no AI-filled games, a higher history bar), so it is only preliminary; the admin page's list view shows the real award rate for this rule. The thresholds are starting values to tune from there.

Damage value is the build cost of **enemy** units and buildings destroyed, summed from `kill_events` with killer and victim on opposing teams. The `player_summary` destruction totals aren't usable: `match_details.py` credits any known killer without checking teams.

## Tuning

Every number in the rule is a field of `api_types.MvpSettings`, and both MVP endpoints accept them as query parameters (camelCase, validated ranges). The defaults are the live rule. The admin page has a slider for each, which re-queries with that override for that page only; nothing is saved.

- `mvp.fit_nights` (the chronological ridge sweep, ~2s on the full corpus) depends only on `playerPenalty` and `contextPenalty`. It is cached per penalty pair (`queries/mvp.fitted_nights`, `maxsize=3`).
- `mvp.judge` applies everything else (gates, damage weight, shrinkage, drop-one) to a fitted night in milliseconds, so those sliders answer immediately.
- To change the live rule, change a default in `MvpSettings`.

## Backend

- **`radarvan/mvp.py`** — pure logic, no I/O:
  - `PlayerGame` (NamedTuple): match, night, player, general, team, won, format, map, version, minutes, destroyed, income, lost, teammates, opponents, is_ai
  - feature extraction, the ridge fit, share and expected share, night aggregation, the gates and the drop-one check
  - `score_nights(rows, nights)` sweeps nights in order, keeping the regression's running totals (XᵀX, Xᵀy) over a fixed whole-corpus vocabulary. A feature not seen yet has no data and solves to exactly 0 under the penalty, so this matches fitting on earlier nights only. Scoring N nights is N small solves, not N refits.
  - The tunables above are fields of `api_types.MvpSettings`; its defaults are the live rule (see Tuning).
- **`radarvan/repositories/details.py`** — `get_cached_contribution_rows(match_ids, version)`: one query projecting only `kill_events` and `player_money_collected`, like `get_cached_powers_rows`.
  - Called in chunks, and each match is reduced to per-player enemy destroyed/lost/income right away; the kill events aren't kept (512 MB dyno).
  - It never falls back to S3; a match without a cached row is reported as unscored, never silently dropped.
- **`radarvan/queries/mvp.py`**:
  - corpus selection: `competitive_matches`, narrowed to 2v2/3v3/4v4 games with a winner
  - loading the reduced rows, held in a `@derived(on=CORPUS, maxsize=1)` cache keyed also on `count_cached_details(DETAILS_VERSION)`, as `queries/powers.py` does, so a details cache warm invalidates it
  - `night_mvp(night)` and `recent_mvps(n)`, run through `asyncio.to_thread`
- **`radarvan/api_types/mvp.py`**:
  - `NightMvp`: night, games, `mvp: str | None`, `no_mvp_reason`, `candidates: list[MvpCandidate]`, and the thresholds used
  - `MvpCandidate`: name, games, wins, losses, prior games, actual vs expected share, score, eligible, ineligible reason, drop-one agreement, and per-game rows (match id, won, actual share, expected share, excess)
  - `NightMvpSummary`: one row for the list view
- **`radarvan/routes/mvp.py`** — a `session_router` with `dependencies=ADMIN_LOGIN`, following `/api/admin/match/{id}/netstats`:
  - `GET /api/admin/mvp/{night}`
  - `GET /api/admin/mvp?nights=30`

  Registered in `main.py` without `PROTECTED`.

## Frontend

- `make gen-client`.
- **`src/features/admin/NightMvp.tsx`**, an admin-gated route in `src/routes.tsx`.
  - It lists recent nights: MVP or "no MVP" with the reason, the top candidate, score and drop-one agreement.
  - Expanding a night shows the candidate table and per-game rows linking to each match.
- Follow the existing admin pages (`MatchNetstats`) for cookie auth and layout.

## Tests (`tests/test_mvp.py`)

- A later night's data can't change an earlier night's result.
- Adding an observer changes nothing (extend `tests/test_observer_invariance.py`).
- An AI is never a candidate; AI-filled 4v4s count; games with 2+ AIs and 1v1s are excluded.
- A standout with a losing record can be MVP; a player under the minimum earlier games or nights is ineligible.
- A counted game without stats gives `insufficient_data` and doesn't change records.
- Tied top scores give `tie`.
- Actual and expected shares each sum to 1 per team pool.
- Each `no_mvp_reason` fires when it should.
- Team kills don't count toward damage.
- `test_auth_tiers.py` covers the new admin gate automatically.

## Docs and cleanup

- Point `docs/mvp_exploration/README.md` and `docs/mvp_recommendation.md` at this plan and `radarvan/mvp.py` as the current approach.
- Delete `tools/mvp_backtest.py` and `tests/test_mvp_backtest.py` (unstaged 2026-11-29, still on disk), porting their meaningful tests. `score_nights` stays pure, so a saved-input offline backtest can call it later if reproducible comparisons are needed (deferred).
- `make all` must pass.

## Game Night page (added 2026-11-29)

`GET /api/game_night_mvp/{night}` (public, normal tier) feeds a banner under the night's summary line (`src/components/GameNightMvp.tsx`). Decisions:

- Always the default rule; the admin sliders never reach it.
- Name, team-game record and a "Best game" link only: no shares, scores or other candidates.
- Hidden (null) until local midnight after the night (`game_night.night_revealed`), so it never changes live during play.
- Hidden when any counted game lacks stats (`insufficient_data`); every other no-MVP reason shows "No MVP tonight" with a short reason.
- Not locked in: it's recomputed on request, so changing a default or reparsing a game can change a past night. Accepted for now.
- Not fed to the AI night write-up or Discord.

## Later (not v1)

- Tune the thresholds from watching the admin page.
- Player profile and Records page: not an MVP count, more like "night of their last MVP".
- Possibly a small score penalty, or a higher `MIN_SCORE`, for a losing record: after the record gate was dropped, 17 of 30 MVPs over 60 nights had losing records.
- Possibly: recency-weighted training and credit for FFA wins (which is probably why Syn was suggested for 11/28).
