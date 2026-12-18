# V0.1.3 — Gemini credential logging

Apply on top of V0.1.1 (and optionally V0.1.2 rendering fix). Stop worker, back up files to be replaced, extract into existing project folder, preserve `.env` and `data/`, then update `.env` and rebuild worker. No changes to rendering module or frontend. The worker writes these events to the existing project processing log; browser currently displays the last 24 KB of that log.

Example `.env` (replace placeholders privately):

```dotenv
GEMINI_API_KEY_01=your_first_key
GEMINI_API_KEY_02=your_second_key
GEMINI_API_KEY_03=your_third_key
GEMINI_INVALID_KEY_FAILOVER=on
GEMINI_QUOTA_FAILOVER=off
```

Remove old key entries or leave them blank. Numbered credentials take precedence over legacy keys; numeric ordering, empty entries skipped and duplicate values ignored. Compose passes `.env` to worker only via env_file. Keep secrets out of the browser and source control. The example permits authentication-only fallback (401 or explicitly invalid API key 400); `off` disables it. Never switch automatically on 403 or network failures. HTTP 429 is logged and returned to the stage unless provider-authorized quota failover was explicitly configured; do not rotate keys to evade limits. Quotas can be shared by keys in a project.

Run `docker compose config --quiet` then `docker compose up -d --build --force-recreate worker`. Check `docker compose ps`. Check key count without printing secrets: `docker compose exec worker python -c "from studio.gemini_keys import configured_keys; print('Configured credentials:', len(configured_keys()))"`. Resume the existing failed/interrupted project. No need to delete any data. Credential selection is sticky within a stage but starts again at the first configured key on new stages/restarts. A success line confirms a successful API response, not the remaining quota or all model permissions. Events are emitted on actual requests, not a bulk preflight of all keys.

Updated model discovery uses the same pool as generation (analysis and TTS); drafts and Gemini thumbnails already used the pool. Local thumbnails do not use Gemini. No changes to existing script or audio cache fingerprints. Unit tests use simulated API responses; Python syntax checks only, not live Google or Docker testing.
