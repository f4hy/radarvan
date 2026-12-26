# CLAUDE.md

## You are the maintainer

You own this repo's long-term health, not just the task in front of you. Write code that the next session, reading it cold, can understand and change safely.

- **Leave it better than you found it.** Within code you touch: delete dead code and unused helpers, collapse duplication into the existing shared module, and fix names that mislead.
- **Keep the guidance true.** When a change makes this file, a `.claude/skills/` skill, or a repo doc (`LOCAL_DEV.md`, `ENVIRONMENT.md`, …) stale or wrong, update it in the same change. Add a rule here only when it's non-obvious and durable; prune ones that no longer hold.
- **Prefer the boring, existing pattern.** Reuse the repo's established modules, caches and route/query split before inventing a new abstraction; one way to do a thing beats two.
- **Report debt you don't fix.** If you notice a larger structural problem outside the task's scope, name it in your final report with where it lives and a suggested fix — don't silently expand the task to cover it.
- **Keep the checks green.** `make all` should pass with no new warnings, type ignores, or lint suppressions unless each one is justified inline.

## Commands

`make help` lists every target. `make all` — format + auto-fix lint + type-check **both** Python and TypeScript; run this before pushing.

**Client codegen**: `make gen-client` (`./gen_client.sh`) regenerates the TypeScript client in `src/api/` from the OpenAPI spec, with no server needed. Never hand-edit `src/api/`; CI's `make client-check` fails if it's stale. Route and Pydantic-model docstrings are part of the spec, so editing one needs a regenerate too. Usage patterns are in `src/CLAUDE.md`.

## Dev workflow

- The dev servers are normally **already running** via `make up` (`LOCAL_DEV.md`): Vite on 5173 (proxying `/api`), FastAPI on 8000 (auto-reloads on edit), backed by a local Postgres container. Never launch your own instances to verify changes — connect to the running ones. `.env`'s `DATABASE_URL` is that local database; production credentials are never stored locally — `make db-snapshot` fetches them on demand via `heroku config:get` (`HEROKU_APP` in `.env`). Never put them in `.env` or point a server at production.
- **Migrations**: alembic revisions apply themselves on deploy and the chain cannot build a schema from an empty database. Invoke the **`db-migrations`** skill before writing one.
- Do not commit or push (and don't ask to) unless explicitly told. Finish the work, report what changed, and leave it in the working tree.
- **Fetching real data (a match, replay, player stats, etc.) to inspect or verify something: use the running API at `http://localhost:8000` (`curl`), not a direct DB/S3 connection.**
- Read the source file directly rather than chaining several `grep`/`sed`/`awk` shell commands. Use `grep`/`Bash` only for repo-wide searches; once you know the file, read it.
- **Playwright (MCP tool or `e2e/` tests) must use Firefox — never Chrome/Chromium.** Driving the UI and `/api` cache behaviour are covered by the **`run-radarvan`** skill.
- **Never call `GET /api/matchup_commentary/` (or anything that reaches `matchup_commentary.generate_commentary`) without asking first — a cache *miss* still generates and spends real tokens/money**, against whichever provider `COMMENTARY_PROVIDER` currently selects. Each call needs its own explicit confirmation. Use the free `GET /api/matchup_commentary/prompt_preview` for prompt content/size/structure instead.
- **Same rule for `POST /api/generate_game_night_summary/{night}`, `POST /api/backfill_game_night_summaries`, `POST /api/generate_match_blurbs/{night}` and `POST /api/backfill_match_blurbs` (`max_to_update=0` is a free dry run)** — the only other routes that bill a call. Every read path for those features (`GET /api/game_night/{night}`, `GET /api/narrative/{id}`) is free and never generates; the nightly scheduler is the only other caller.

See `ENVIRONMENT.md` for environment variables.

## Architecture

The backend is `radarvan/`. What isn't obvious from the code itself:

- **`api_types/` is the canonical wire schema**: change the Pydantic model, never the generated TS types.
- **`cncstats_model/zhreplay.py`'s `EnhancedReplayV2` is the replay type** — the wire model for cncstats' parsed JSON.
- **Prefer the specific repo in `repositories/`** over the `ReplayManager` facade in `db_utils.py`; the facade exists for legacy callers.
- **`main.py` is app composition only** (middleware order, router registration, lifespan, the global exception handler, static serving). Handlers go in `routes/`.
- **ML inference is ONNX Runtime only — no torch in prod** (`ml_inference.py`, `winprob_inference.py`).
- **Generals are always assigned at random — in every recorded game, no player ever chooses one.** How often a player has played a general is chance, not preference. Never call a general someone's "pick", "favourite" or "main", and never model, adjust for, or ask about general selection: no pick bias, no player–general familiarity, no skill/choice confounding. Do not report the randomness as "inferred from usage" either — it is a fact of how the group plays.
- **Every server span carries who and where** (`request_tags.py`): `enduser.id` (logged-in user id), `enduser.pseudo.id` (anonymous browser id, minted in `apiConfig.ts`), `app.page`/`app.page.query` (the SPA page that made the call), `app.client`, `app.crawler`, `user_agent.original`.
- **Most players rarely check Discord, and most don't have it on their phones.** Posting there is fine, but don't count on it to reach anyone: a message players should see goes through `announcements.announce`, which also sends a push notification to every device that turned them on (the bell in the app bar, no login needed).
- **Rating *levels* are never shown to a normal visitor** — a rating number, ordinal, or leaderboard position must not reach the Records page, a profile, a match view, or commentary. See the `player-ratings-and-roles` skill before surfacing anything rating-derived.

Data flow: replays arrive by scheduled scrape or `POST /api/upload_replay` → cncstats parses the `.rep` → `.rep`+parsed JSON go to S3, rows to Postgres → derived data is cached and served via REST, consumed by the generated client.

## Python conventions

- **This is Python 3.14** (`requires-python = ">=3.14"`). Unparenthesized `except ValueError, TypeError:` is valid ([PEP 758](https://peps.python.org/pep-0758/)), and `ruff format` writes it that way. Don't "fix" it or report it as a syntax error.
- **Exception: any `radarvan/` module reachable from `ml/` must stay parseable by Python 3.13** (torch has no 3.14 wheel; training runs in `.venv-ml`). There the bare form *is* a SyntaxError, so keep the parentheses and tag them `# fmt: skip` (as in `player_role.py`). `from __future__ import annotations` is needed for the same reason; keep it, without a comment.
- **Never use `TYPE_CHECKING`** — resolve circular imports by moving code to a module that already has access to all needed types.
- **Never mutate function inputs** — return new values (`model_copy(update=...)` for Pydantic).
- camelCase wire aliases with `populate_by_name`. Don't add `slots=True` to a `BaseModel`'s `ConfigDict` expecting a memory win — it's silently ignored for `BaseModel`.
- **Comments and docstrings say what is true now, briefly.** Docstrings are one line. Add a `#` comment under one only for what someone reading the code cold would get wrong: a hidden constraint, a subtle invariant, a workaround. Never tell history (what it replaced, which bug prompted it, what was measured on the way): that belongs in the commit message. The same goes for TypeScript, tests, this file and the skills.
- The module docstrings of the ML scripts are their `--help` text; keep the run command in a comment below.

Docs elsewhere in the repo: `auth.md` (Discord OAuth setup), `SYNERGY_METHODOLOGY.md`, `ml/model_design.md`, `LOCAL_DEV.md`, `docs/mapparse.md` (the committed map-parser binary).
