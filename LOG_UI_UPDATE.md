# AI Movie Studio v0.1.5 — Processing Log controls

Compatible with the original v0.1 frontend/API plus the v0.1.1–v0.1.4 worker/stage patches. This update replaces only `studio/api.py` and the three files under `studio/static/`; it does not modify the worker, Gemini configuration, processing stages, or project data. If you customized these UI/API files, back them up before replacing them.

## Install on Windows

From `D:\ai_movie_studio_standalone` in PowerShell, stop only the web service (`docker compose stop web`). Extract this ZIP into that project directory, merging the `studio` and `tests` folders. Then run `docker compose up -d --build --no-deps --force-recreate web`. The worker can continue processing because it is not restarted. Refresh the browser with Ctrl+F5, select your project, and expand Processing log.

## Controls

- **Copy log** copies the currently displayed text to the clipboard. If clipboard access is blocked, the text is selected and the page asks you to press Ctrl+C.
- **Clear log** hides entries through the last displayed snapshot, per project in the current browser tab. Newly appended entries continue to appear on the normal four-second polling cycle. The original `worker.log` remains on disk; no data is deleted.
- **Show earlier logs** restores the ordinary recent log view. Clearing survives refresh in the same tab through sessionStorage, when available.
- The existing 24,000-byte display limit remains. Copy and restore operate on the displayed recent window, not the entire on-disk history.

## Verification

Six API tests and a simulated JS UI test passed. The Python and JavaScript syntax checks passed. A live Chromium browser test was blocked by the execution environment's browser policy; actual clipboard access and visual layout still need verification on your computer. No Docker build or live Gemini requests were performed for this patch.

Optional tests from a Python environment with the project's requirements and Node installed:

```
python -m unittest discover -s tests -p test_log_view.py
node tests/test_log_ui.cjs
```
