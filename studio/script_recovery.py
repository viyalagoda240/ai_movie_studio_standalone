"""Bounded Stage 06 recovery; no credentials or provider response bodies in logs."""
import json
import re


def compact_request(prompt):
    """Retain every event and character; sample redundant scene-level notes.

    The canonical JSON payload is the final line of the Stage 06 prompt.
    Never edit the saved source evidence, event IDs or plan.
    """
    prefix, sep, tail = prompt.rpartition('\n')
    if not sep:
        return None
    try:
        payload = json.loads(tail)
    except (ValueError, TypeError):
        return None
    if not isinstance(payload, dict):
        return None
    evidence = payload.get('evidence')
    if not isinstance(evidence, dict):
        return None
    scenes, events = evidence.get('scenes'), evidence.get('events')
    if not isinstance(scenes, list) or not isinstance(events, list) or not scenes or not events:
        return None
    if not all(isinstance(s, dict) and 'scene_id' in s for s in scenes):
        return None
    if not all(isinstance(e, dict) and isinstance(e.get('scene_ids'), list) for e in events):
        return None
    records = {s['scene_id']: s for s in scenes}
    if len(records) != len(scenes):
        return None
    keep, referenced, summary = set(), set(), []
    def risk(s):
        return bool(s.get('very_dark_frame') or s.get('dialogue_uncertain') or s.get('needs_review') or s.get('confidence') == 'low')
    for e in events:
        ids = list(dict.fromkeys(s for s in e['scene_ids'] if s in records))
        referenced.update(ids)
        if len(ids) <= 3:
            keep.update(ids)
            continue
        # Preserve boundaries and one comparatively reliable middle note.
        interior = ids[1:-1]
        middle = min(interior, key=lambda s: (risk(records[s]), abs(ids.index(s) - (len(ids)-1)/2)))
        chosen = {ids[0], middle, ids[-1]}
        keep.update(chosen)
        summary.append({'event_order': e.get('event_order'), 'scene_notes_total': len(ids),
                        'uncertain_or_dark_notes': sum(risk(records[s]) for s in ids)})
    # Never discard scene notes not linked to an event.
    keep.update(set(records)-referenced)
    if len(keep) >= len(scenes):
        return None
    evidence['scenes'] = [s for s in scenes if s['scene_id'] in keep]
    evidence['scene_note_sampling'] = {'original_count': len(scenes), 'included_count': len(keep),
        'event_risk_counts': summary,
        'instruction': 'All story events and their original scene references are retained. Scene notes are sampled; omitted notes are not evidence of absence. Treat uncertain events and scenes cautiously; do not invent details.'}
    result = prefix + sep + json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return result if len(result.encode('utf-8')) < len(prompt.encode('utf-8')) else None


def daily_quota(exc):
    msg = str(exc).lower()
    return any(s in msg for s in ('perday', 'per_day', 'per day', 'daily', 'per-day'))


def retry_delay(exc):
    # Inspect only locally. Never return the provider body.
    msg = str(exc)
    m = (re.search(r"retryDelay['\"]?\s*:\s*['\"]?(\d+(?:\.\d+)?)s", msg)
         or re.search(r'retry in (\d+(?:\.\d+)?)\s*s', msg, re.I))
    return float(m.group(1)) if m else None
