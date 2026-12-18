# Rendering fix v0.1.2

Stop worker, back up studio/stages/10_timeline_and_rendering.py, extract over project root, rebuild only worker, then resume job. This patch changes assembly timing and diagnostic messages, not cached segment IDs or API configuration. It retains strict video and audio checks. No live project test has been performed.
