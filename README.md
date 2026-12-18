# AI Movie Studio — Standalone v0.1

A local personal web application. No Google Drive, no Google Colab, no notebook runtime. Upload a source video, select review or recap, Sinhala/English/both, target duration and resolution, then queue the processing job. The separate Python worker uses the converted algorithms and manifest formats from the project's existing notebooks. The web server does not process video in a request. The browser can be closed while the worker runs, provided the host remains on.

## 1. Windows setup (recommended: Docker Desktop)

1. Install Docker Desktop with the WSL 2 Linux container backend. Open Docker Desktop and make sure it is running. You need enough free disk space for Docker images, model weights, source video, checkpoints, working copies and renders. Allow several times the source file size; storage can grow substantially.
2. Extract this ZIP into a normal local folder, e.g. `C:\AI-Movie-Studio`.
3. Open PowerShell in that folder. Run `Copy-Item .env.example .env` (only for the first setup). Open `.env` in Notepad, paste your authorized Gemini API key after `GEMINI_API_KEY=`, and save. Keep this file private. The key is supplied only to the worker, not the browser or web container.
4. Run `docker compose up --build -d`. The initial build downloads dependencies and Linux packages. Docker needs internet access. You can also use `start.bat` after configuring `.env`.
5. Open **http://localhost:8000**. Upload a short, lawful-use test clip that contains speech and identifiable story events. Do not start your first standalone test with a two-hour movie.
6. Enter the movie's actual title, select settings, and confirm lawful use and that selected data will be sent to Gemini. Click **Generate video**. Under Projects, select your project to see stage progress and processing logs. No manual script or scene approvals are requested. Automatically accepted content is not personally reviewed.
7. When the worker finishes, the page exposes video previews, thumbnail images and downloads (video, SRT, metadata and thumbnail assets). Nothing is automatically published to YouTube.

### Key and model settings

The default text model `gemini-3.6-flash` is copied from the model used in your uploaded, successful Notebook 05. It is not a guarantee of present access. Edit the model in the advanced form to an available model before creating a job. `auto` TTS uses the model discovery logic from Notebook 08 V2; the configured voices are Charon for both languages. Gemini access, pricing, quota and billing depend on your project. There is no key rotation or quota bypass. If the key is absent, the worker stops before processing. If you change the key in `.env`, run `docker compose up -d --force-recreate worker`, then resume the failed job. Keep model settings stable to reuse matching caches. Model settings are fixed per job in this first version; create another job for different settings.

The default Whisper model is `small` for CPU. The first transcription downloads model weights from Hugging Face. A CPU can be slow, especially with long movies. Docker CPU execution is the supported initial configuration; GPU container configuration and a cloud-hosted deployment are not included. Review mode is implemented using the original prompts but has not been validated with a full movie in this standalone version.

## 2. Daily operation and recovery

```powershell
docker compose ps
docker compose logs -f worker
docker compose down
```

`docker compose down` stops processing and keeps the `data` folder. Restart with `docker compose up -d`. A job left in `running` becomes `interrupted` at worker startup. Click **Resume job** after correcting the problem. The runner skips completed stages and the converted modules reuse their internal checkpoints. A technical validation failure still stops the job; automatic approval never fabricates a successful stage. Some errors (e.g., an oversized chapter, missing audio track, or no usable scene) need a new job or a source/configuration correction. Stop the worker before manually editing any persisted project files. No cancel, delete or edit controls are included yet.

The web app is deliberately exposed only on `127.0.0.1:8000`. It has no multi-user authentication. Do not publish the port to the internet. For remote deployment, add authentication, HTTPS, storage limits, authorization and job isolation before deployment. Only the worker has Gemini credentials, and processing logs redact the configured key. Movie frames, dialogue and generated narration text may be transmitted to Gemini. The source and completed videos otherwise remain local.

## 3. Project files

```text
ai_movie_studio_standalone/
  compose.yaml            # independent web and processing services
  Dockerfile              # FFmpeg, Sinhala fonts and Python dependencies
  .env.example            # secret template; copy to .env
  studio/
    api.py                # FastAPI upload, project list, retry, logs, downloads
    common.py             # filesystem storage, atomic JSON and locking
    worker.py             # persistent sequential job executor
    static/               # browser frontend (HTML/CSS/JS)
    stages/               # Python modules ported from notebooks 02–11
  tests/test_studio.py
  data/                   # created on first run; back up this folder
    Projects/<project_id>/
      project.json, settings.json, job.json, worker.log
      source/, analysis/, scenes/, transcripts/, story/, scripts/
      scene_matches/, audio/, subtitles/, renders/, exports/, checkpoints/
    work/                 # persistent scratch space for resumable processing
    models/               # local model cache
    Config/               # generated prompt versions
```

The internal legacy stage identifiers and some log wording (e.g., "Drive copy", "Notebook 05") are retained for compatibility with the original manifests; no Google Drive or Colab packages are used. This version starts new local projects. Existing project data in your Drive is not automatically imported and is not included in the ZIP.

## 4. Pipeline and defaults

- Upload: local copy with SHA-256, file size limit (12 GiB default), rights basis and project settings.
- Inspection: FFprobe validation, audio extraction and sample decode checks.
- Scene detection: PySceneDetect plus frame extraction and contact sheets.
- Speech: faster-whisper, CPU by default, uncertain detected language accepted automatically and warnings retained.
- Gemini analysis: saved batch checkpoints, structured character and story timeline.
- Scripts: original generation notebook plus final-assembly notebook. Whole chapters are grouped by estimated duration; automatic acceptance is recorded in quality reports, not claimed as human review. A chapter that exceeds the target by itself stops assembly; automatic within-chapter splitting is not implemented.
- Scene matching: offline event-linked ranking, gap recovery and repeated footage fallback from Notebook 07 V3.
- Voice: Gemini TTS (existing model discovery and resumable segment WAV cache). Billing may be required. No Edge/Azure provider implementation in this release.
- Subtitles: actual segment boundaries and approximate cue timing, not word-level forced alignment.
- Render: FFmpeg H.264/AAC, 1080p or 720p, original audio muted, optional burned subtitles, actual narration duration and proportional clip retiming. Existing speed warnings are preserved; final duration is not guaranteed to be <= target.
- Export: local source-frame thumbnails and templated metadata. The optional original Gemini image-generation code is included but the web UI uses local generation only.

## 5. Validation performed

All Python files compile. Five automated tests passed in the authoring environment: upload/retry; rights and origin protection; allowlisted downloads and HTTP byte ranges; simulated stage sequencing and checkpoint skipping; actual local FFmpeg media inspection and WAV extraction using an eight-second synthetic video. Docker itself, the full frontend in a browser, PySceneDetect and Whisper runtime, live Gemini requests, full bilingual rendering and end-to-end movie production have not been tested here. Start with the short test above and inspect any errors in the processing log. The supplied notebook algorithms have been ported, not independently revalidated as a complete standalone pipeline.

A future release can add a React/Next.js frontend, optional editing, alternate voice providers, better scene retiming, configurable GPU support, a safe deployment/authentication layer and stronger end-to-end tests. The lightweight same-origin frontend is an implementation choice for this version to simplify Windows setup (no Node.js installation required).
