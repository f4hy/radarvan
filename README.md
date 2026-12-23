# Radarvan

Stats for a group that plays **Command & Conquer: Generals – Zero Hour** together,
live at **[radarvan.com](https://www.radarvan.com/)**.

After each game the replay is uploaded or scraped, parsed, and turned into
something worth arguing about.

![The Game Night page: an evening's results, highlights and standings](docs/screenshots/readme.png)

## What's on it

- **Game nights and matches:** every game, night by night, with a recap, the
  win odds as each match unfolded, build orders, spending, kills, and a playback
  on the map.
- **Players:** records, profiles, head-to-heads, best teammates, rating trends,
  and a yearly Wrapped.
- **Generals and maps:** how each general does, alone and against the others, and
  which maps favour whom.
- **Records:** fastest wins, longest streaks, biggest upsets.
- **Tonight:** choose who is playing, then get balanced teams, a map and win odds.
- **Tournaments:** a 1v1 double-elimination bracket with schedules and predictions.

## How it works

```
replay (.rep) ──► cncstats ──► S3 (replays, parsed JSON) ──► FastAPI ──► React
uploaded or       parses it     Postgres (matches, players)    stats,      the site
scraped                                                        models
```

- **Backend** (`radarvan/`): Python 3.14, FastAPI, SQLAlchemy and Postgres.
- **Frontend** (`src/`): React, TypeScript, Vite and Material UI. Its API client,
  `src/api/`, is generated from the backend's OpenAPI spec.
- **Replay parsing**: [cncstats](https://github.com/bill-rich/cncstats), a separate
  service by [@bill-rich](https://github.com/bill-rich).
- **Predictions** (`ml/`, `ml_win_prediction_over_time/`): models trained offline
  on our own games and served with ONNX Runtime. Skill ratings use OpenSkill.
- **Written recaps**: an LLM writes them once, from the computed stats.

## Running it locally

You need Docker, and a `.env` with your own keys: AWS for the replays, cncstats for
parsing, and Discord for login.

```bash
cp .env.example .env
make up                              # site on :5173, API on :8000/docs
make db-snapshot && make db-restore  # optional: copy production data (needs Heroku access)
```

Everything reloads as you edit, and the database is local, so you can break it
safely. [LOCAL_DEV.md](LOCAL_DEV.md) has the details, and
[ENVIRONMENT.md](ENVIRONMENT.md) lists every setting.

## Making changes

```bash
make install      # Python and Node dependencies on the host, for the commands below
make all          # format, lint and type-check both languages
make test         # backend tests
npm test -- --run && npm run test:e2e   # frontend unit and browser tests
make gen-client   # after changing a route or a response model
```

`make help` lists the rest. CI runs the same checks on every pull request.

## Deployment

The site runs on Heroku. A deploy applies database migrations first, then starts one
FastAPI process that serves both the API and the built frontend. Heroku Scheduler runs
the recurring jobs, such as scraping and nightly stats, with
`python -m radarvan.jobs <job>`.

The app reads a few files from the repo at runtime: the models in `ml_ensemble/` and
`ml_winprob_bundle/`, and `mapparse`, a [map parser binary](docs/mapparse.md).

## More to read

- [How the synergy stats work](SYNERGY_METHODOLOGY.md)
- [How the prediction model works](ml/model_design.md), and [how to train it](ml/README.md)
- [The win-odds-over-time model](ml_win_prediction_over_time/README.md)
- [CLAUDE.md](CLAUDE.md): conventions for coding agents, useful to people too
