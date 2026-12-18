# AI Movie Studio v0.1.9 — Stage 06 script recovery

Requires the existing standalone app with v0.1.6 or newer. This patch replaces only `studio/stages/06_drafts.py`, adds `studio/script_recovery.py`, and supplies a regression test. No Dockerfile, requirements.txt, .env, Compose, or data directory changes.

## What changes

- Stage 06 logs request labels, prompt size in UTF-8 bytes (not token count), active credential label and HTTP status when known. Provider bodies and secret values are not logged.
- Transient failures use bounded backoff. A transport failure no longer appends an instruction to repair a nonexistent JSON response. Only malformed or invalid responses request repair.
- Large script/quality prompts may start with sampled scene notes (above 180,000 bytes); after a transient failure, smaller prompts may also use sampled scene notes. All events, character records, event-to-scene references and overview uncertainties stay in the request, with per-event uncertainty counts for sampled notes. No source file changes. Sampling may omit visual/dialogue details; accuracy still needs review.
- Daily quota exhaustion stops the stage. A temporary 429 uses bounded backoff respecting an advertised retry delay when recognized. Provider-requested waits beyond the bound stop safely. Existing credential policies are unchanged. Do not use multiple credentials to circumvent provider limits.
- Existing run ID, plan, draft paths, schema, downstream processing and checkpoint formats remain unchanged. Earlier validated drafts are reused. This patch does not enforce target duration or fix service outages.

## Install (PowerShell)

1. Ensure no job is actively running. From `D:\ai_movie_studio_standalone`, run `docker compose stop worker`.
2. Back up the old stage: `Copy-Item studio/stages/06_drafts.py studio/stages/06_drafts.py.bak`.
3. Extract this ZIP into the existing project root, replacing the old stage file. Keep `.env`, `data`, and all other project files.
4. `docker compose up -d --build --no-deps worker`
5. `docker compose ps`
6. Resume the existing project in the UI when provider quota and service are available.

No dependency change, so Docker should reuse the cached pip layer if available. The web service need not be rebuilt.

## Verification

Ten isolated Python tests pass with simulated provider results, plus Python compilation. Run `python -m unittest discover -s tests -p test_script_recovery.py` from the project root in an environment with the existing dependencies. No live Gemini requests or full pipeline execution were performed. The actual size and failure cause of the user's Part 02 payload have not been measured.
