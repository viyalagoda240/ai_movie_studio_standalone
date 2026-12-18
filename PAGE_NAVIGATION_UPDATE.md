# AI Movie Studio V0.1.7 — Separate workspace pages

Apply over V0.1.6. Three real URLs use one shared frontend shell, with only the selected page visible. Projects contains the existing project list and new-project form. Gemini API manager contains the existing API dashboard. Processing & exports has a project picker, status, logs and downloads. Clicking a project or completing a new upload opens Processing & exports. The selected project and cleared-log offsets are retained in the browser tab; navigation does not stop the worker. Direct URLs and browser history are supported.

## Install on Windows

1. Open PowerShell in `D:\ai_movie_studio_standalone`.
2. Back up `studio/api.py` and `studio/static` if you have made custom changes.
3. Extract this ZIP into the project root, replacing the listed files. Keep `.env`, `compose.yaml`, `requirements.txt`, `Dockerfile`, and `data/` unchanged.
4. Run `docker compose up -d --build --no-deps web` (only web needs updating). The dependency layer should be cached if the previous build succeeded and its cache is available. Do not use `--no-cache` or prune Docker. The worker is untouched.
5. Run `docker compose ps`; open `http://localhost:8000/projects` and press Ctrl+F5.

## Routes

- `/projects` — saved projects and new project form
- `/gemini` — usage dashboard, credential checks and history
- `/processing` — project selector, processing progress, resume, copy/clear/restore logs and export downloads

## Verification

Server route tests (2), API usage tests (13), backend log tests (6), simulated navigation and log UI tests passed. JavaScript syntax checks passed. Real Chromium launched but local navigation was blocked by the test environment; full browser integration remains unverified. An optional `tests/browser_page_smoke.py` can run on a developer machine with Python Playwright and Chromium installed (`PYTHONPATH=. python tests/browser_page_smoke.py` on Linux; PowerShell `$env:PYTHONPATH='.'; python tests/browser_page_smoke.py`). No runtime dependencies are added. Live processing was not tested. Existing worker code, Gemini tracking, data and configuration are unchanged.
