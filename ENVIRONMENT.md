# Environment variables

| Var | Purpose |
|---|---|
| `DATABASE_URL` | Postgres (required; `postgres://` auto-rewritten to `postgresql://`) |
| `DEV` | Set = dev mode: ops routes visible in OpenAPI |
| `API_KEY_NORMAL` / `API_KEY_ADMIN` | Comma-separated keys for `X-API-Key`, by privilege tier (admin implies normal); `ENFORCE_AUTH` set = actually reject. The old `API_KEY_READ`/`API_KEY_WRITE` names still work as a fallback |
| `SITE_URL` | Canonical origin for `<link rel=canonical>`, `og:url` and the sitemap (`seo.py`); default `https://www.radarvan.com` |
| `SESSION_SECRET` | Signs the session cookie (random per-process fallback in dev). Unless `VAPID_PRIVATE_KEY` is set, changing it also cuts off every device subscribed to push notifications |
| `DISCORD_CLIENT_ID/SECRET`, `DISCORD_REDIRECT_URI` | Discord OAuth login (see `auth.md`) |
| `DISCORD_BOT_TOKEN`, `DISCORD_GUILD_ID`, `DISCORD_VOICE_CHANNEL_ID` | Bot creds for syncing bracket match schedules to Discord Guild Scheduled Events (`discord_events.py`); all three required or it's a no-op |
| `NOTIFY_WEB_HOOK` | Discord webhook for `notify()`: job results, errors and other messages for whoever runs the site |
| `ANNOUNCE_WEB_HOOK` | Discord webhook for `announce()`: messages for the players (map-vote reminders, teams announced from Tonight). Falls back to `NOTIFY_WEB_HOOK` |
| `VAPID_PRIVATE_KEY` | Optional. Signs the push notifications `announce()` also sends (`push.py`); by default the key is derived from `SESSION_SECRET`, and with neither set push is off. Make one with `uv run python scripts/new_vapid_key.py`. **Changing the key in use silently cuts off every subscribed device** |
| `CNCSTATS_APIKEY` | Bearer token for cncstats **replay parsing** (`POST /replay`) |
| `CNCSTATS_API_KEY` | X-API-Key for the cncstats **map registry** (`/add_map`) — distinct from the above, do not conflate |
| `POTATO_*` / `CONNECTION_*` (`_MIN_MS`, `_MIN_MS_PER_MIN`, `_MIN_SHARE`, `_MIN_LEAD`) | Thresholds for the match-card 🥔 (short stalls) and poor-connection (long freezes) flags; defaults in `lag_flags.POTATO_DEFAULTS` / `CONNECTION_DEFAULTS`. Read at startup |
| `ML_ENSEMBLE_DIR`, `WINPROB_MODEL_PATH`/`WINPROB_STATS_PATH` | ONNX model files; endpoints 503 when absent. `ML_ENSEMBLE_DIR` (default `ml_ensemble`) holds an N-model win-prediction ensemble (`model-*.onnx` + shared `vocab.json`) - every prediction runs all N and reports mean + std (`ml.bootstrap_matrix`) |
| `RATE_LIMIT_PER_MINUTE` | Per-client sliding window on `/api` (0 disables) |
| `CLAUDE_API_KEY` / `GEMINI_API_KEY` | Matchup commentary LLM providers (`commentary/anthropic_client.py` / `commentary/gemini_client.py`); `commentary_available()` 503s when the active one's key is absent |
| `COMMENTARY_PROVIDER` | `"anthropic"` or `"gemini"` — which provider generates commentary; defaults to `"gemini"` (see `matchup_commentary.py`) |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | OTLP HTTP collector URL; tracing (`tracing.py`) is a no-op unless set |
| `OTEL_EXPORTER_OTLP_HEADERS` / `OTEL_SERVICE_NAME` | Optional auth headers for the OTLP backend / span service name (default `radarvan`) |
