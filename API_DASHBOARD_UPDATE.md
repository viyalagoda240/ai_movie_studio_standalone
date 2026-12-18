# AI Movie Studio — V0.1.6 API Usage Dashboard

This is an incremental update for the existing V0.1.5 standalone project, including the earlier V0.1.3 credential manager and V0.1.4 batch recovery code. It does not change your key failover policy or your existing movie checkpoints.

## Install (Windows PowerShell)

1. Finish the active job if possible. Updating requires rebuilding the worker; stopping it interrupts the current stage. Saved checkpoints remain on disk, but unfinished work may be repeated on resume.
2. In PowerShell, open the existing project: `cd D:\ai_movie_studio_standalone`.
3. Run `docker compose stop worker web`.
4. Back up the files listed in this ZIP, if you have local modifications. Extract the ZIP contents directly into the existing project folder, replacing files. Do not create another nested project folder.
5. Keep `.env`, `compose.yaml` and `data/` unchanged. V0.1.3 or later compose must load `.env` for the worker.
6. Run `docker compose config --quiet` and then `docker compose up -d --build --force-recreate web worker`.
7. Run `docker compose ps`. Open http://localhost:8000 and press Ctrl+F5. The Gemini API manager appears near the top of the page and in the navigation.
8. Click **Check all API keys**. The worker processes the check in the background of the running app, using one models-list metadata GET per configured credential, with no content generation. Checks are rate limited locally (30 seconds between requests). A successful check does not demonstrate generation quota or permission for a specific model. If a movie job was interrupted, resume it using the existing Resume job button after the worker starts.

## What the dashboard records

- Credential labels, not secret values; duplicates are still deduplicated by the existing key manager.
- Generation calls observed by the application, success, HTTP errors, token categories and totals where provided by Google; per-key and per-model accounting across analysis, drafts, TTS and thumbnail requests.
- Today and current month (Pacific time), 30-day aggregate history, last generation and last HTTP 429, metadata-check result and time, and the next daily request-quota reset countdown.
- SQLite database `data/gemini_usage.sqlite3` persists across restarts. Key replacement starts a new credential record; old usage remains in aggregate history. A SHA-256 fingerprint is stored internally to distinguish keys; neither the fingerprint nor key is served in the dashboard API. The web server does not need keys. Only the worker reads `.env` as before. No prompts, images, response bodies or raw provider error strings are stored in this database.
- A database/telemetry failure is logged and does not intentionally stop processing. The dashboard displays worker connectivity; a stale heartbeat indicates the worker is unavailable or the check is taking unusually long.

## Important limits

Tracking starts after installation. Existing logs are not imported. Token totals are the sum of provider-reported totals received by this app, not billing totals. Successful calls without total metadata are counted separately; SDK-internal retries, failed requests that may have been billed, other apps and external requests are not fully represented. A 429 is a historical observation, not proof of current or daily quota exhaustion. A successful metadata check can coexist with generation errors.

Google quotas are project/model scoped and not an independent allowance per key. There is no exact remaining quota or credit balance returned by a simple API-key request. The dashboard shows **Unknown** for that field and links to official AI Studio Usage and Rate Limits pages. The daily reset countdown is for daily request quotas, not every type of limit. Direct Google Cloud monitoring, manual budget configuration, billing cost estimates and old-log import are not part of V0.1.6. No changes have been made to quota switching policy.

## Tests

The combined source through V0.1.6 passed 47 Python tests (13 new dashboard tests), the existing simulated log UI test, Python compilation, and JavaScript syntax checks. The V0.1.4 recovery test stub was updated to accept the new optional model metadata argument, without changing recovery assertions. Tests used mocked Gemini results, not live credentials. Actual browser rendering, live API behavior and Docker Desktop volume behavior need verification on your computer.

## Troubleshooting

- If the worker is offline, check `docker compose ps` and `docker compose logs --tail 60 worker`. Do not share raw credentials or `.env`.
- If old UI appears, use Ctrl+F5 after rebuilding both services.
- If counts are zero immediately after installing, this is expected; new generation calls populate them.
- If actual quota remains Unknown, this is intentional. Check the correct project in Google AI Studio.
