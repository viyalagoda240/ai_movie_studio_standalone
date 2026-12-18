# AI Movie Studio v0.1.8 — optional subtitle overlay

Requires the existing v0.1.7 installation (including the v0.1.2 rendering fix and v0.1.6 usage manager). No new dependencies, Dockerfile or Compose changes. Only web files change; the existing renderer already reads `settings.json`'s `burn_subtitles` value and omits its FFmpeg subtitles filter when false.

## Install (Windows PowerShell)
1. Open `D:\ai_movie_studio_standalone`.
2. Back up `studio/api.py` and `studio/static/{index.html,app.js,style.css}` outside the project directory if desired.
3. Extract this ZIP into the project directory, replacing the four files above. Preserve `.env`, `data`, and `requirements.txt`.
4. Run `docker compose up -d --build --no-deps web` and `docker compose ps`. Existing dependency layers may be reused. Do not rebuild the worker for this patch.
5. Open http://localhost:8000/projects and hard refresh (Ctrl+F5).

## Choose clean video
- New projects: Projects > Create a movie project > Subtitles on final video > Off — clean video, separate SRT only. Default remains On for compatibility.
- Existing project: Processing & exports > select project > Subtitle overlay. When failed/interrupted, choose Off and click Save subtitle setting, then Resume job. A completed project offers Save & regenerate export; confirm to queue a new final render and export.
- Queued/running projects cannot be edited. Let them finish or stop the worker, restart it to let it mark interrupted jobs, then edit before resuming. Do not interrupt a job unless needed; unfinished work may repeat.

Both modes preserve narration and export the separate SRT. Off skips the subtitle drawing filter and does not add a subtitle stream. Text already embedded in the source footage is not removed. Re-rendering a previously completed project resets stages 10 and 11 only; old render/export files are retained on disk. Earlier analysis, scripts, matching, voice and subtitle checkpoints remain unchanged. A new render run may require local clip rendering again; export/thumbnail generation may make additional Gemini requests. The previous export is labelled as such in the UI until the new export is ready. Only the currently active export manifest is available for download in the UI after replacement.

## Verification
Nine API tests and two page route tests passed; simulated JS subtitle controls, log UI and page routing tests passed. No actual browser, full FFmpeg movie render or live Gemini requests were run for this patch. Existing renderer behaviour was inspected rather than modified.
