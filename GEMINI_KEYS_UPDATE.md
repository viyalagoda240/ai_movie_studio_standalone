# Gemini credential configuration update (v0.1.1)

For the original AI Movie Studio standalone v0.1 only. This patch replaces worker code and compose configuration, not your `.env` or `data/` directory. Back up customized source files first. Stop the worker when no job is actively processing; if interrupted, use Resume after restarting it.

1. Extract the patch into the existing project directory (the one containing compose.yaml), overwriting the listed source files.
2. Edit `.env` locally. Keep any existing settings. Add:

```dotenv
GEMINI_API_KEYS=your_primary_key,your_backup_key
GEMINI_QUOTA_FAILOVER=off
```

The list overrides the legacy `GEMINI_API_KEY` when nonempty. With `off`, only the first list entry is used. To change credentials manually, reorder the list and recreate the worker. Never share keys or paste them in the browser.

Automatic switching on HTTP 429 is available only where Google has expressly authorized the intended quota failover. In that case set `GEMINI_QUOTA_FAILOVER=authorized`. This setting is a local opt-in, not proof of permission. Never use it to evade free-tier, spend or other API limits. Keys in the same project share quota; paid keys can incur charges. See https://ai.google.dev/gemini-api/docs/rate-limits and https://developers.google.com/terms.

3. Run `docker compose up -d --build worker` from the project directory. Open the existing website and use Resume on interrupted/failed jobs. Keep the same model settings to reuse cached analysis and audio; TTS auto discovery depends on the first credential's available models.

The worker starts each processing stage with the first key, and on authorized HTTP 429 failover moves forward through the list. The selected key remains active for that stage. After the final key is exhausted, the existing bounded retry/stop behavior applies. There is no cycling through the list. HTTP 401, 403, 404, and 5xx do not trigger credential switching. Model discovery uses the primary key. Optional Gemini thumbnails still fall back to local generation on failure. All configured key values are redacted from worker logs. Credentials are not written to project metadata.

Tests: six mock credential-manager tests and five original application tests passed, including an FFmpeg media test. Live Gemini quota behavior and Docker rebuilding on your computer have not been tested. The analysis stage's usage metric counts successful responses, while TTS and script request counters include failover attempts.
