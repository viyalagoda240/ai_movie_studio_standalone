# AI Movie Studio v0.1.10 — quality-review recovery

Requires v0.1.9 or later, and its existing `studio/script_recovery.py` and Gemini credential manager. This update does not change dependencies, Docker configuration, source evidence, drafts, prompts on disk, or the run-ID configuration.

## Changes
- Explicit one-based original narration segment indices are included in the quality-review request. Returned indices must match the exact review scope, and issue descriptions must be nonempty. No automatic index shifting or dropping findings.
- Validation diagnostics distinguish out-of-range indices and blank issue descriptions. Logs contain safe constructed diagnostics, not raw rejected response bodies.
- After exhausted validation retries only, the stage attempts two smaller review groups (for eight segments: 1–4 and 5–8). Each keeps all event and character context, with detailed scene evidence limited to the selected passages and other narration retained as context. Both responses must validate before the full review is saved. If a subgroup fails, the stage stops safely. Successful subgroups are not independently cached.
- Existing draft hashes, plan, run ID, full successful quality reports and checkpoints are preserved. Reviews 1 and 2 should be reused if their hashes still match. Quota and server error retry rules remain unchanged. This is not a quota bypass.

## Install
From `D:\ai_movie_studio_standalone`, after active processing has stopped:
1. `docker compose stop worker`
2. `Copy-Item studio/stages/06_drafts.py studio/stages/06_drafts.py.v019.bak`
3. Extract this archive to the project root, replacing matching files. Do not delete `.env` or `data`.
4. `docker compose up -d --build --no-deps worker`
5. `docker compose ps`
6. Resume your existing project in Processing & exports. No new movie upload or new revision is needed.

## Tests and limitations
20 simulated tests pass (10 existing script-recovery tests and 10 quality-recovery tests), plus Python compilation. Run `python -m unittest discover -s tests -p 'test_*recovery.py'` in a compatible environment, or run the two included test files individually with `python -m unittest discover -s tests -p test_script_recovery.py` and `python -m unittest discover -s tests -p test_quality_recovery.py`. No live Gemini calls or end-to-end rendering were performed. The exact rejected response was not available. A persistent invalid review still stops processing. The patch does not rewrite existing narration, correct factual findings, or enforce the 15-minute target. Sampled or narrowed scene notes can omit details; validated review output does not guarantee factual accuracy.
