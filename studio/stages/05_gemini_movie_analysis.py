# Ported from the supplied notebook: 05_gemini_movie_analysis_updated.ipynb
import os, json
from pathlib import Path
SETTINGS = json.loads((Path(os.environ["STUDIO_DATA"])/"Projects"/os.environ["STUDIO_PROJECT"]/"settings.json").read_text(encoding="utf-8"))
def discard_display(*args, **kwargs): pass

# Former notebook cell 2
PROJECT_ID = "proj_20261126_055557_7aba05"                # leave empty to use the current project (the last one made by notebook 01)

# Gemini
MODEL_ID = ""                  # empty = use gemini.text_model from Config/models.yaml (the model that answered in notebook 00)
SECRET_NAME = "GEMINI_API_KEY" # name of the secret in Colab Secrets
ANALYSIS_LANGUAGE = "English"  # the language of the analysis text (names and quotes keep their own script)

# How much to do in this run
MAX_BATCHES_THIS_RUN = 0       # 0 = no limit (the whole movie). -1 = analyse nothing new in this run (see CONSOLIDATE_PARTIAL). Start small, check, then set 0
PREVIEW_ONLY = False           # True = prepare everything and show the first batch, but do not call Gemini
CONSOLIDATE_PARTIAL = False    # True = also build characters / timeline / overview from a partly analysed movie (for a test: 3 small requests)

# What each request contains
SCENES_PER_BATCH = 25
MAX_IMAGES_PER_REQUEST = 45    # a batch is made smaller if it would need more pictures than this
FRAMES_PER_SCENE_SENT = 1      # pictures sent for every scene (1 = the middle frame)
LONG_SCENE_SECONDS = 20        # scenes longer than this get more pictures ...
MAX_FRAMES_LONG_SCENE = 3      # ... up to this many
USE_DIALOGUE = True            # send the dialogue text of each scene (from notebook 04)
MAX_DIALOGUE_CHARS = 1500      # longer dialogue of one scene is cut
KNOWN_CHARACTERS_IN_PROMPT = 40

# Requests and waiting
TEMPERATURE = None             # None = the model's own default
MAX_OUTPUT_TOKENS = 16000       # the longest answer of one request (the model's own thinking can count too; a cut answer is handled by splitting the batch)
REQUEST_DELAY_SECONDS = 4      # pause between requests (helps with the per-minute limits)
MAX_RETRIES = 5                # waits and tries again when Google says "try later"
REQUEST_TIMEOUT_SECONDS = 240
USE_RESPONSE_SCHEMA = True     # True = ask Gemini for strict JSON (the notebook falls back by itself if this is refused)

# Story timeline
TIMELINE_WINDOW_SCENES = 120   # the timeline is built from this many scenes at a time

# Checking
SPOT_CHECK_COUNT = 5           # how many scenes you can compare with their pictures in Step 8 (the risky ones come first)
DARK_LEVEL = 45                # a picture with an average brightness below this (0 = black, 255 = white) counts as very dark
RETRY_FAILED_BATCHES = True    # rebuild from earliest failed batch; later character state depends on it
FORCE_REDO = False             # True = analyse everything again
DRIVE_ROOT_NAME = "AI_Movie_Studio"
print("Settings ready.")
PROJECT_ID = os.environ["STUDIO_PROJECT"]
DRIVE_ROOT_NAME = Path(os.environ["STUDIO_DATA"]).name
MODEL_ID = SETTINGS["text_model"]


# Former notebook cell 4
import json, re, sys, shutil, hashlib, datetime, subprocess, time, random, zipfile
from pathlib import Path

RESULTS = {}
WARNINGS = []

class NotReady(Exception):
    """Raised when something must be fixed before we can continue."""

class QuotaStop(Exception):
    """Stop cleanly, preserving completed batches."""

class TransientBatchStop(QuotaStop):
    """A scene request exhausted bounded retries; smaller requests may help."""

TRANSIENT_SPLIT_DEPTH = 2
TRANSIENT_MIN_SCENES = 5
TRANSIENT_ATTEMPTS = 3

def record(name, ok, detail=""):
    RESULTS[name] = {"ok": bool(ok), "detail": str(detail)}
    print(("✅ " if ok else "❌ ") + name + (f" — {detail}" if detail else ""))

def warn(text):
    WARNINGS.append(text)
    print("⚠️  " + text)

def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")

def run(cmd):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True)
        return p.returncode, p.stdout, p.stderr
    except FileNotFoundError:
        return 127, "", f"command not found: {cmd[0]}"

def save_json_atomic(path, data):
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
    return path

def write_text_atomic(path, text):
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
    return path

STATES = ("pending", "running", "completed", "failed", "cancelled", "needs_review")

def save_checkpoint(folder, stage, status, details=None):
    assert status in STATES, f"status must be one of {STATES}"
    return save_json_atomic(Path(folder) / f"checkpoint_{stage}.json", {
        "stage": stage, "status": status, "saved_at": utc_now(), "details": details or {},
    })

def copy_file_safe(src, dst):
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + ".part")
    shutil.copyfile(src, part)
    part.replace(dst)

def tc(seconds):
    ms = int(round(seconds * 1000))
    h, rem = divmod(ms, 3600000)
    mi, rem = divmod(rem, 60000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{mi:02d}:{s:02d}.{ms:03d}"

def fmt_time(seconds):
    s = int(round(seconds))
    return f"{s // 3600}:{(s % 3600) // 60:02d}:{s % 60:02d}"

def sha(text, n=12):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:n]

def get_font(size):
    from PIL import ImageFont
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default()

LANGUAGE_NAMES = {"en": "English", "si": "Sinhala", "ta": "Tamil", "hi": "Hindi", "ml": "Malayalam", "te": "Telugu",
                  "kn": "Kannada", "bn": "Bengali", "ur": "Urdu", "ja": "Japanese", "ko": "Korean", "zh": "Chinese",
                  "fr": "French", "de": "German", "es": "Spanish"}

# ── The shapes Gemini must answer in (kept simple, so Gemini accepts them) ──
LEVEL = {"type": "string", "enum": ["low", "medium", "high"]}
BATCH_SCHEMA = {
    "type": "object",
    "properties": {
        "scenes": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "scene_id": {"type": "integer"},
                "visual_description": {"type": "string"},
                "location": {"type": "string"},
                "characters": {"type": "array", "items": {
                    "type": "object",
                    "properties": {"character_id": {"type": "string"}, "label": {"type": "string"},
                                   "role_in_scene": {"type": "string"}},
                    "required": ["character_id", "label", "role_in_scene"]}},
                "events": {"type": "array", "items": {"type": "string"}},
                "dialogue_summary": {"type": "string"},
                "mood": {"type": "string"},
                "story_significance": LEVEL,
                "confidence": LEVEL,
                "needs_review": {"type": "boolean"},
                "review_reason": {"type": "string"},
            },
            "required": ["scene_id", "visual_description", "location", "characters", "events", "dialogue_summary",
                         "mood", "story_significance", "confidence", "needs_review", "review_reason"]}},
        "new_characters": {"type": "array", "items": {
            "type": "object",
            "properties": {"temp_id": {"type": "string"}, "label": {"type": "string"},
                           "description": {"type": "string"}, "name_if_known": {"type": "string"}},
            "required": ["temp_id", "label", "description", "name_if_known"]}},
        "character_updates": {"type": "array", "items": {
            "type": "object",
            "properties": {"character_id": {"type": "string"}, "name": {"type": "string"},
                           "description_update": {"type": "string"}},
            "required": ["character_id", "name", "description_update"]}},
        "story_so_far": {"type": "string"},
    },
    "required": ["scenes", "new_characters", "character_updates", "story_so_far"],
}

TIMELINE_SCHEMA = {
    "type": "object",
    "properties": {
        "events": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "scene_ids": {"type": "array", "items": {"type": "integer"}},
                "description": {"type": "string"},
                "importance": {"type": "string", "enum": ["minor", "important", "turning_point"]},
                "characters": {"type": "array", "items": {"type": "string"}},
                "confidence": LEVEL,
                "needs_review": {"type": "boolean"},
            },
            "required": ["scene_ids", "description", "importance", "characters", "confidence", "needs_review"]}},
        "window_summary": {"type": "string"},
    },
    "required": ["events", "window_summary"],
}

CHARACTERS_SCHEMA = {
    "type": "object",
    "properties": {
        "merge_proposals": {"type": "array", "items": {
            "type": "object",
            "properties": {"keep_id": {"type": "string"}, "merge_ids": {"type": "array", "items": {"type": "string"}},
                           "reason": {"type": "string"}, "confidence": LEVEL},
            "required": ["keep_id", "merge_ids", "reason", "confidence"]}},
        "character_summaries": {"type": "array", "items": {
            "type": "object",
            "properties": {"character_id": {"type": "string"}, "summary": {"type": "string"},
                           "role": {"type": "string", "enum": ["main", "supporting", "minor"]}},
            "required": ["character_id", "summary", "role"]}},
    },
    "required": ["merge_proposals", "character_summaries"],
}

OVERVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "logline": {"type": "string"}, "synopsis": {"type": "string"}, "genre": {"type": "string"},
        "tone": {"type": "string"}, "themes": {"type": "array", "items": {"type": "string"}},
        "structure": {"type": "object", "properties": {
            "setup": {"type": "string"}, "main_conflict": {"type": "string"},
            "turning_points": {"type": "array", "items": {"type": "string"}},
            "climax": {"type": "string"}, "ending": {"type": "string"}},
            "required": ["setup", "main_conflict", "turning_points", "climax", "ending"]},
        "uncertainties": {"type": "array", "items": {"type": "string"}},
        "confidence": LEVEL,
    },
    "required": ["logline", "synopsis", "genre", "tone", "themes", "structure", "uncertainties", "confidence"],
}

def validate_schema(instance, schema, limit=4):
    """Return a short list of problems (empty = the answer has the right shape)."""
    from jsonschema import Draft7Validator
    errs = sorted(Draft7Validator(schema).iter_errors(instance), key=lambda e: list(e.absolute_path))
    return [f"{'/'.join(str(p) for p in e.absolute_path) or '(top)'}: {e.message[:120]}" for e in errs[:limit]]

# ── The prompts (written to Config/prompts the first time; edit them there) ──
PROMPT_FILES = {
    "scene_analysis": "scene_analysis_v1.md",
    "characters": "characters_v1.md",
    "story_timeline": "story_timeline_v1.md",
    "overview": "movie_overview_v1.md",
}
DEFAULT_PROMPTS = {
"scene_analysis": """# Scene analysis (version 1)

You are a careful film analyst. You help to prepare an original recap or review of a movie, so every fact you write must be true to the movie.

You receive a batch of consecutive scenes from ONE movie. For every scene you get its number, its start and end time, one or more frames (still pictures from the scene), and the dialogue that a speech-recognition program heard in that scene. The dialogue can contain mistakes, especially in languages that the program finds hard. A line marked (?) is uncertain.

Rules
1. Use only what you can see in the frames or read in the dialogue. Never invent scenes, events, dialogue, places, names or facts.
2. A frame is a single moment. When you describe movement or an action from one frame, say "appears to".
3. Do not guess the names of actors. Do not name a character unless the name is said in the dialogue, is shown as text on screen, or is already in "Known characters". Otherwise describe the character (for example "young woman in a red saree").
4. If a person is the same as a character in "Known characters", use that character's id (for example C03). If the person is new, use a temporary id "NEW_1", "NEW_2" and so on, and add the person to new_characters. Use the same temporary id for the same new person in every scene of this batch. If you are not sure that two people are the same person, keep them separate and set needs_review to true for that scene.
5. Use the dialogue only as a hint. If it is unclear or looks wrong, say so in dialogue_summary and lower the confidence. Do not translate it word by word: summarise what is said and why it matters.
6. Write every description in {analysis_language}. Keep names and quoted words in their original script.
7. confidence: "high" only when the frames and the dialogue agree and nothing is guessed. "medium" when a part is inferred. "low" when you are mostly guessing.
8. needs_review: set it to true, and explain in review_reason, when you cannot tell who a character is, when the dialogue and the pictures disagree, when the frames are too dark or too unclear, or when you are guessing something that matters to the story. Otherwise leave review_reason empty.
9. story_significance: "high" for events that change the story (a decision, a reveal, a death, a conflict, an arrival or a departure that matters), "medium" for scenes that move the story forward, "low" for transitions, background, or scenes with no clear story value.
10. character_updates: use it only when this batch tells you a name or an important new fact about a character that is already known.
11. story_so_far: at most 120 words. Start from the previous "Story so far" (if there is one), add what happened in this batch, and keep it factual. Add nothing that the scenes do not support.
12. Return one entry in "scenes" for every scene in the batch, in the same order, with the given scene numbers. Return JSON only, in the requested format.
""",
"characters": """# Character review (version 1)

You review a list of characters that were found scene by scene in one movie. The list can contain the same person more than once, because the person was described in different ways in different scenes.

Rules
1. Propose a merge only when two or more entries are clearly the same person (same description, same place in the story, and never two different people in the same scene). If you are not sure, you may still propose it, but with confidence "low".
2. For each of the most important characters (the ones in the most scenes), write a short summary (at most 60 words, in {analysis_language}) of who they are and what they do in the story, using only the given notes. Give a role: "main", "supporting" or "minor".
3. Never invent names, relationships or backstory. Return JSON only, in the requested format.
""",
"story_timeline": """# Story timeline (version 1)

You build the story timeline of a movie from scene notes that were written earlier. Each line is one scene: the scene number, the time, the significance, the characters, what happens, and a dialogue summary. You do not see the pictures.

Rules
1. Use only the scene notes. Never invent events, motives or facts. If the notes are unclear, say so and set needs_review to true.
2. Choose the key events of this part of the movie, usually 5 to 15. Skip filler. Join several scenes into one event when they are one continuous action. Keep the events in the order in which they happen.
3. Each event has: scene_ids (the scenes that show it, in order), one clear sentence in {analysis_language} (two if needed), importance ("minor", "important" or "turning_point"), the character ids that take part, confidence, and needs_review.
4. "turning_point" means the story changes direction because of this event.
5. window_summary: at most 100 words about this part of the movie.
6. Use the character ids exactly as given (for example C03). Return JSON only, in the requested format.
""",
"overview": """# Movie overview (version 1)

You write a structured overview of a movie from its list of key events and character summaries. You do not see the pictures.

Rules
1. Use only the given events and characters. Never add scenes, names or facts that are not in the notes.
2. synopsis: at most 350 words, in {analysis_language}, in the order of the events.
3. If the notes cover only a part of the movie, say so in "uncertainties" and write only about that part.
4. Put everything that is unclear, contradictory or guessed in "uncertainties".
5. confidence: "high", "medium" or "low" for the whole overview. Return JSON only, in the requested format.
""",
}

# ── Batches ──
def choose_frames(scene, per_scene, long_seconds, max_long):
    """Which of the saved frames of a scene are sent. One in the middle for a normal scene, more for a long scene."""
    frames = scene.get("frames") or []
    if not frames:
        return []
    want = per_scene
    if scene.get("duration_seconds", 0) > long_seconds:
        want = max(per_scene, max_long)
    want = max(1, min(want, len(frames)))
    if want >= len(frames):
        return list(frames)
    idx = sorted({min(len(frames) - 1, int((k + 0.5) / want * len(frames))) for k in range(want)})
    return [frames[i] for i in idx]

def plan_batches(scene_ids, images_per_scene, per_batch, max_images):
    """Cut the list of scene numbers into batches. images_per_scene: dict scene_id -> number of pictures."""
    batches, cur, imgs = [], [], 0
    for sid in scene_ids:
        n = images_per_scene.get(sid, 0)
        if cur and (len(cur) >= per_batch or imgs + n > max_images):
            batches.append(cur)
            cur, imgs = [], 0
        cur.append(sid)
        imgs += n
    if cur:
        batches.append(cur)
    return batches

def known_characters_text(registry, cap):
    """The characters found so far, for the prompt. The most recent and most frequent come first."""
    if not registry:
        return "(none yet: every person you see is new)"
    items = sorted(registry.values(), key=lambda e: (-(e["last_scene"] or 0), -e["scene_count"]))[:cap]
    lines = []
    for e in sorted(items, key=lambda e: e["id"]):
        name = f" (name: {e['name']})" if e.get("name") else ""
        lines.append(f"{e['id']} — {e['label']}{name} — {e['description'][:200]} — seen in {e['scene_count']} scene(s), last in scene {e['last_scene']}")
    return "\n".join(lines)

def scene_block_text(scene, dialogue, n_images, use_dialogue, max_chars):
    head = (f"SCENE {scene['scene_id']} | {scene['start_timecode'][:8]} – {scene['end_timecode'][:8]} "
            f"({scene['duration_seconds']:.1f} s) | pictures: {n_images}")
    if not use_dialogue:
        return head
    if dialogue and dialogue.get("has_dialogue") and dialogue.get("text", "").strip():
        text = dialogue["text"].strip()
        if len(text) > max_chars:
            text = text[:max_chars].rstrip() + " …(cut)"
        mark = " (some lines are uncertain)" if dialogue.get("uncertain") else ""
        return head + f"\nDialogue{mark}: {text}"
    return head + "\nDialogue: (none heard)"

def parse_json_text(text):
    """Gemini sometimes wraps JSON in a code fence. Returns the parsed object or None."""
    if text is None:
        return None
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*", "", t)
    t = re.sub(r"\s*```$", "", t)
    try:
        return json.loads(t)
    except (json.JSONDecodeError, ValueError):
        return None

def check_batch(data, ids):
    """Problems with the content of a batch answer (the shape was already checked)."""
    problems = []
    got = [s["scene_id"] for s in data["scenes"]]
    missing = [i for i in ids if i not in got]
    if missing:
        problems.append(f"missing scenes: {missing[:8]}")
    for s in data["scenes"]:
        if s["scene_id"] in ids and not s["visual_description"].strip():
            problems.append(f"scene {s['scene_id']} has an empty description")
        for c in s["characters"]:
            if not c["character_id"].strip():
                problems.append(f"scene {s['scene_id']} has a character without an id")
    return problems

def new_character_entry(cid, label, description, name, batch_id):
    return {"id": cid, "label": label.strip() or cid, "name": (name or "").strip() or None, "description": description.strip(),
            "first_scene": None, "last_scene": None, "scene_count": 0, "created_in_batch": batch_id,
            "needs_review": False, "notes": []}

def apply_result(data, ids, scene_by_id, dialogue_by_id, frames_sent, state, batch_id):
    """Put a checked answer into the scene records and the character list. Changes `state`. Returns {scene_id: record}."""
    reg = state["registry"]
    temp = {}
    for nc in data["new_characters"]:
        cid = f"C{state['next_char']:02d}"
        state["next_char"] += 1
        temp[nc["temp_id"].strip()] = cid
        reg[cid] = new_character_entry(cid, nc["label"], nc["description"], nc["name_if_known"], batch_id)
    records = {}
    for s in data["scenes"]:
        sid = s["scene_id"]
        if sid not in ids or sid in records:
            continue                                   # an extra or repeated scene: ignore it
        sc = scene_by_id[sid]
        refs, seen = [], set()
        review_reason = s["review_reason"].strip()
        needs_review = bool(s["needs_review"])
        for ref in s["characters"]:
            cid = ref["character_id"].strip()
            if cid in temp:
                cid = temp[cid]
            elif cid not in reg:                       # an id that does not exist: make a new character, and ask for a review
                new = f"C{state['next_char']:02d}"
                state["next_char"] += 1
                reg[new] = new_character_entry(new, ref["label"] or cid, "", None, batch_id)
                reg[new]["needs_review"] = True
                reg[new]["notes"].append(f"made from the unknown id '{cid}' in scene {sid}")
                temp[cid] = new
                cid = new
                needs_review = True
                review_reason = (review_reason + " " if review_reason else "") + "A character id was not known."
            if cid in seen:
                continue
            seen.add(cid)
            e = reg[cid]
            e["scene_count"] += 1
            e["first_scene"] = sid if e["first_scene"] is None else min(e["first_scene"], sid)
            e["last_scene"] = sid if e["last_scene"] is None else max(e["last_scene"], sid)
            refs.append({"character_id": cid, "label": ref["label"], "role_in_scene": ref["role_in_scene"]})
        dlg = dialogue_by_id.get(sid) or {}
        records[sid] = {
            "scene_id": sid, "start_seconds": sc["start_seconds"], "end_seconds": sc["end_seconds"],
            "start_timecode": sc["start_timecode"], "duration_seconds": sc["duration_seconds"],
            "visual_description": s["visual_description"].strip(), "location": s["location"].strip(),
            "characters": refs, "events": [e.strip() for e in s["events"] if e.strip()],
            "dialogue_summary": s["dialogue_summary"].strip(), "mood": s["mood"].strip(),
            "story_significance": s["story_significance"], "confidence": s["confidence"],
            "needs_review": needs_review, "review_reason": review_reason,
            "dialogue_heard": bool(dlg.get("has_dialogue")), "dialogue_uncertain": bool(dlg.get("uncertain")),
            "frames_sent": frames_sent.get(sid, []), "analysis_failed": False,
        }
    for u in data["character_updates"]:
        cid = temp.get(u["character_id"].strip(), u["character_id"].strip())
        e = reg.get(cid)
        if not e:
            continue
        if u["name"].strip() and not e["name"]:
            e["name"] = u["name"].strip()
            e["notes"].append(f"name found in batch {batch_id}")
        if u["description_update"].strip():
            e["notes"].append(u["description_update"].strip()[:300])
    state["story_so_far"] = data["story_so_far"].strip()[:1500]
    return records

def placeholder_record(sid, scene, why, frames_sent, dialogue):
    """A record for a scene that Gemini could not analyse (blocked, empty or invalid answer). It is clearly marked."""
    dlg = dialogue or {}
    return {
        "scene_id": sid, "start_seconds": scene["start_seconds"], "end_seconds": scene["end_seconds"],
        "start_timecode": scene["start_timecode"], "duration_seconds": scene["duration_seconds"],
        "visual_description": "", "location": "", "characters": [], "events": [], "dialogue_summary": "", "mood": "",
        "story_significance": "low", "confidence": "low", "needs_review": True,
        "review_reason": f"Gemini could not analyse this scene ({why}).",
        "dialogue_heard": bool(dlg.get("has_dialogue")), "dialogue_uncertain": bool(dlg.get("uncertain")),
        "frames_sent": frames_sent, "analysis_failed": True,
    }

def parse_retry_delay(e):
    """Seconds that Google asks us to wait (found in the error text), or None."""
    txt = str(getattr(e, "details", "")) + " " + str(getattr(e, "message", "")) + " " + str(e)
    m = (re.search(r"retryDelay['\"]?\s*:\s*['\"]?(\d+(?:\.\d+)?)s", txt)
         or re.search(r"retry in (\d+(?:\.\d+)?)\s*s", txt, re.I))
    return float(m.group(1)) if m else None

def is_daily_quota(e):
    t = (str(getattr(e, "details", "")) + " " + str(getattr(e, "message", "")) + " " + str(e)).lower()
    return "perday" in t or "per day" in t or "daily" in t

def pick_samples(recs, n, bright, rng):
    """Scenes for the human check. The risky ones come first (darkest picture, uncertain dialogue, most people in one scene,
    longest scene), then random ones. Returns [(why, record)] in movie order."""
    picks, used = [], set()
    def add(why, r):
        if r is not None and r["scene_id"] not in used and len(picks) < n:
            picks.append((why, r))
            used.add(r["scene_id"])
    with_b = [r for r in recs if bright.get(r["scene_id"]) is not None]
    add("the darkest picture", min(with_b, key=lambda r: bright[r["scene_id"]]) if with_b else None)
    unsure = [r for r in recs if r["dialogue_uncertain"] and r["characters"]]
    add("the dialogue was uncertain", rng.choice(unsure) if unsure else None)
    add("the most characters in one scene", max(recs, key=lambda r: len(r["characters"])) if recs else None)
    add("the longest scene (more pictures)", max(recs, key=lambda r: r["duration_seconds"]) if recs else None)
    rest = [r for r in recs if r["scene_id"] not in used]
    rng.shuffle(rest)
    for r in rest:
        add("random", r)
    return sorted(picks, key=lambda x: x[1]["scene_id"])

def name_in_dialogue(name, texts):
    """True if the first word of the name is found in one of the dialogue texts (only useful when the dialogue is in Latin letters)."""
    token = name.strip().split()[0].lower() if name.strip() else ""
    return bool(token) and any(token in (t or "").lower() for t in texts)

def scene_note_line(r):
    """One compact line per scene for the timeline step."""
    chars = ",".join(c["character_id"] for c in r["characters"]) or "-"
    ev = "; ".join(r["events"])[:260] or r["visual_description"][:200]
    dlg = r["dialogue_summary"][:160]
    head = f"Scene {r['scene_id']} [{r['start_timecode'][:8]}] significance={r['story_significance']} confidence={r['confidence']}"
    return f"{head} | characters: {chars} | what happens: {ev}" + (f" | dialogue: {dlg}" if dlg else "")

print("Helpers ready.")

# Former notebook cell 6


DRIVE_BASE = Path(os.environ["STUDIO_DATA"]).parent
ROOT = DRIVE_BASE / DRIVE_ROOT_NAME
PROJECTS_DIR = ROOT / "Projects"
CURRENT = ROOT / "Config" / "current_project.json"

pid = PROJECT_ID.strip()
if not pid:
    if not CURRENT.exists():
        raise NotReady("No current project found. Run notebooks 01 to 04 first.")
    pid = json.loads(CURRENT.read_text(encoding="utf-8")).get("project_id", "")

PROJECT_DIR = PROJECTS_DIR / pid
if not pid or not (PROJECT_DIR / "project.json").exists():
    raise NotReady(f"Project '{pid}' was not found. Run 01_drive_and_upload first.")

project = json.loads((PROJECT_DIR / "project.json").read_text(encoding="utf-8"))
info = project["source"]

def save_project():
    project["updated_at"] = utc_now()
    save_json_atomic(PROJECT_DIR / "project.json", project)

# Notebook 03 (scenes and frames) is required
st03 = project.get("stages", {}).get("03_scene_detection")
scene_index_path = PROJECT_DIR / "scenes" / "scene_index.json"
if st03 not in ("completed", "needs_review") or not scene_index_path.exists():
    raise NotReady("Notebook 03 (scene detection) did not finish for this project. Run 03_scene_detection first.")
scene_index = json.loads(scene_index_path.read_text(encoding="utf-8"))
scenes = scene_index["scenes"]
frames_zip = PROJECT_DIR / "scenes" / "frames.zip"

print("This notebook will analyse:")
print("  Project :", pid)
print("  Name    :", project.get("project_name"))
print("  Movie   :", project.get("movie_title"), f"  ({fmt_time(scene_index['video']['duration_seconds'])})")
print("  Scenes  :", len(scenes))
print("  Rights  :", project["rights"]["basis"])
print("\nThe frames and dialogue of this movie will be sent to Google's Gemini API.")
print("If this is NOT the movie you want, stop here and run notebook 01 for the right one.\n")
record("Project loaded", True, pid)
record("Scene index found", True, f"{len(scenes)} scenes (notebook 03: {st03})")

# The dialogue (notebook 04) is strongly recommended
dialogue_by_id, dialogue_language = {}, None
sd_path = PROJECT_DIR / "transcripts" / "scene_dialogue.json"
st04 = project.get("stages", {}).get("04_speech_recognition")
if USE_DIALOGUE and sd_path.exists():
    sd = json.loads(sd_path.read_text(encoding="utf-8"))
    dialogue_by_id = {d["scene_id"]: d for d in sd["scenes"]}
    dialogue_language = sd.get("language")
    record("Dialogue found", True, f"{sd['scenes_with_dialogue']} of {sd['scene_count']} scenes have dialogue "
                                   f"(notebook 04: {st04}, language: {dialogue_language})")
    if set(dialogue_by_id) != {s["scene_id"] for s in scenes}:
        warn("The dialogue file was made for a different scene index. Run notebook 04 again (it is quick), then this one.")
    if st04 != "completed":
        warn(f"Notebook 04 finished with the status '{st04}'. The dialogue may be wrong. Gemini is told that it is only a hint.")
elif USE_DIALOGUE:
    warn("No dialogue file found (notebook 04). The scenes will be analysed from the pictures only.")
use_dialogue = USE_DIALOGUE and bool(dialogue_by_id)     # never tell Gemini "no dialogue" when we simply have no transcript

# Former notebook cell 8
code_, out, err = 0, "", ""
if code_ != 0:
    print((out + err)[-1500:])

from google import genai
from google.genai import types

import yaml

from studio.gemini_keys import KeyPool, GeminiClients, is_invalid_credential
POOL = KeyPool()

MODEL = MODEL_ID.strip().removeprefix("models/")
if not MODEL:
    models_yaml = ROOT / "Config" / "models.yaml"
    if models_yaml.exists():
        MODEL = (((yaml.safe_load(models_yaml.read_text(encoding="utf-8")) or {}).get("gemini") or {}).get("text_model") or "").strip()
if not MODEL:
    raise NotReady("No Gemini model name. Run 00_environment_setup (it saves one in Config/models.yaml), or set MODEL_ID in Settings.")

CLIENTS = GeminiClients(POOL, lambda key: genai.Client(api_key=key, http_options=types.HttpOptions(timeout=REQUEST_TIMEOUT_SECONDS * 1000)))
try:
    CLIENTS.call(lambda client: client.models.get(model=MODEL), model=MODEL, kind="metadata")       # does not use your generation quota
    record("Gemini ready", True, MODEL)
except Exception as e:
    if is_invalid_credential(e):
        raise NotReady("Gemini credential rejected. Check .env and recreate the worker.") from None
    record("Gemini ready", True, f"{MODEL} (could not check the model name: {type(e).__name__})")
    warn(f"Could not look up the model '{MODEL}' ({type(e).__name__}). If the first request fails, check text_model in Config/models.yaml.")

prompts_dir = ROOT / "Config" / "prompts"
prompts_dir.mkdir(parents=True, exist_ok=True)
PROMPTS, PROMPT_HASH = {}, {}
for key, fname in PROMPT_FILES.items():
    p = prompts_dir / fname
    if not p.exists():
        write_text_atomic(p, DEFAULT_PROMPTS[key])
        print(f"Created prompt: {fname}")
    text = p.read_text(encoding="utf-8").replace("{analysis_language}", ANALYSIS_LANGUAGE)
    PROMPTS[key], PROMPT_HASH[key] = text, sha(text)
record("Prompts loaded", True, ", ".join(f"{PROMPT_FILES[k]} [{PROMPT_HASH[k]}]" for k in PROMPTS))

# Former notebook cell 10
import copy

frames_dir = Path(os.environ["STUDIO_DATA"])/"work" / pid / "scenes" / "frames"
frames_key = str(scene_index.get("frames", {}).get("key"))

def local_frames_ok():
    marker = frames_dir / "frames_key.txt"
    return marker.exists() and marker.read_text().strip() == frames_key

if local_frames_ok():
    print("Frames are already on the Colab disk.")
else:
    if not frames_zip.exists():
        raise NotReady("scenes/frames.zip is missing. Run 03_scene_detection again (FORCE_REDO = True).")
    shutil.rmtree(frames_dir, ignore_errors=True)
    frames_dir.mkdir(parents=True)
    with zipfile.ZipFile(frames_zip) as z:
        z.extractall(frames_dir)
    print(f"Frames restored from frames.zip ({len(list(frames_dir.glob('*.jpg')))} files).")

scene_by_id = {s["scene_id"]: s for s in scenes}
scene_ids = sorted(scene_by_id)
frames_sent = {}
missing_frames = 0
for sid in scene_ids:
    chosen = choose_frames(scene_by_id[sid], FRAMES_PER_SCENE_SENT, LONG_SCENE_SECONDS, MAX_FRAMES_LONG_SCENE)
    ok_names = [n for n in chosen if (frames_dir / n).exists()]
    missing_frames += len(chosen) - len(ok_names)
    frames_sent[sid] = ok_names
if missing_frames:
    warn(f"{missing_frames} frame file(s) are missing. Those scenes are analysed with fewer pictures. Run notebook 03 again if this is many.")
no_pic = [sid for sid in scene_ids if not frames_sent[sid]]
if no_pic:
    warn(f"{len(no_pic)} scene(s) have no picture at all (for example scene {no_pic[0]}). Gemini only gets their text.")

batches = plan_batches(scene_ids, {sid: len(frames_sent[sid]) for sid in scene_ids}, SCENES_PER_BATCH, MAX_IMAGES_PER_REQUEST)
n_images = sum(len(v) for v in frames_sent.values())
n_dialogue_scenes = sum(1 for sid in scene_ids if (dialogue_by_id.get(sid) or {}).get("has_dialogue")) if use_dialogue else 0
n_dialogue_words = sum(len((dialogue_by_id.get(sid) or {}).get("text", "").split()) for sid in scene_ids) if use_dialogue else 0

def batch_key(ids):
    dlg = "|".join(f"{i}:{sha((dialogue_by_id.get(i) or {}).get('text', '') if use_dialogue else '', 8)}" for i in ids)
    return sha(json.dumps([PROMPT_HASH["scene_analysis"], MODEL, FRAMES_PER_SCENE_SENT, LONG_SCENE_SECONDS, MAX_FRAMES_LONG_SCENE,
                           use_dialogue, MAX_DIALOGUE_CHARS, ANALYSIS_LANGUAGE, ids, dlg]), 16)

gem_dir = PROJECT_DIR / "analysis" / "gemini"
gem_dir.mkdir(parents=True, exist_ok=True)

def batch_path(i):
    return gem_dir / f"batch_{i:03d}.json"

def load_batch(i, ids):
    p = batch_path(i)
    if FORCE_REDO or not p.exists():
        return None
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    if d.get("key") != batch_key(ids):
        print(f"Batch {i}: settings or source changed; rebuilding from here.")
        return None
    records = d.get("records", [])
    if [r.get("scene_id") for r in records] != ids or not isinstance(d.get("state_after"), dict):
        print(f"Batch {i}: invalid checkpoint; rebuilding from here.")
        return None
    if RETRY_FAILED_BATCHES and any(r.get("analysis_failed") for r in records):
        print(f"Batch {i}: contains failed scenes; rebuilding from here.")
        return None
    return d

if FORCE_REDO:
    warn("FORCE_REDO is True: finished batches are ignored. Set it back to False after this run, or every run starts again.")

done_prefix, last_good = 0, None
for i, ids in enumerate(batches, 1):
    d = load_batch(i, ids)
    if d is None:
        break
    done_prefix, last_good = i, d

if last_good:
    state = copy.deepcopy(last_good["state_after"])
else:
    state = {"registry": {}, "next_char": 1, "story_so_far": ""}

record("Batches planned", True, f"{len(batches)} batch(es) for {len(scenes)} scenes; {done_prefix} already done")
print(f"\nScenes: {len(scenes)}   pictures to send: {n_images}   scenes with dialogue: {n_dialogue_scenes} ({n_dialogue_words} words)")
print(f"Requests: {len(batches) - done_prefix} batch request(s) still to do, plus a few text requests at the end.")
lang_name = LANGUAGE_NAMES.get(dialogue_language, dialogue_language or "unknown")

# Former notebook cell 12
from IPython.display import Image as IPImage, display
from PIL import Image, ImageDraw

def build_parts(ids, state, with_images=True):
    """The content of one request: text and pictures, scene by scene."""
    intro = (
        f"Movie: {project.get('movie_title')}\n"
        f"This batch: scenes {ids[0]} to {ids[-1]} ({len(ids)} scenes). The whole movie has {len(scenes)} scenes.\n"
        + (f"Language of the dialogue (found automatically, it can be wrong): {lang_name}\n" if use_dialogue
           else "No dialogue text is given for this movie. Judge from the pictures only, and say so when it matters.\n") +
        f"\nKnown characters:\n{known_characters_text(state['registry'], KNOWN_CHARACTERS_IN_PROMPT)}\n"
        f"\nStory so far:\n{state['story_so_far'] or '(this is the start of the movie)'}\n"
        "\nThe scenes follow. The pictures of a scene come right after its description.\n")
    parts = [intro]
    for sid in ids:
        names = frames_sent[sid]
        parts.append(scene_block_text(scene_by_id[sid], dialogue_by_id.get(sid), len(names), use_dialogue, MAX_DIALOGUE_CHARS))
        if with_images:
            for n in names:
                parts.append(types.Part.from_bytes(data=(frames_dir / n).read_bytes(), mime_type="image/jpeg"))
    parts.append("\nNow return the JSON for every scene of this batch.")
    return parts

todo_batches = list(range(done_prefix + 1, len(batches) + 1))
if not todo_batches:
    print("All batches are already analysed. Nothing to preview.")
    record("Batch preview", True, "nothing left to analyse")
else:
    bi = todo_batches[0]
    ids = batches[bi - 1]
    text_parts = [p for p in build_parts(ids, state, with_images=False)]
    shown = "\n".join(text_parts)
    print(f"Batch {bi} of {len(batches)}: scenes {ids[0]}–{ids[-1]}, {sum(len(frames_sent[i]) for i in ids)} pictures\n")
    print(shown[:3500] + ("\n... (cut for the preview)" if len(shown) > 3500 else ""))

    # picture sheet of the frames of this batch
    thumbs = [(i, n) for i in ids for n in frames_sent[i]]
    cols, tw = 6, 240
    rows_n = max(1, -(-len(thumbs) // cols))
    font = get_font(14)
    sheet = Image.new("RGB", (cols * tw, rows_n * (int(tw * 9 / 16) + 22)), (20, 20, 20))
    dr = ImageDraw.Draw(sheet)
    for k, (sid, name) in enumerate(thumbs):
        im = Image.open(frames_dir / name).convert("RGB")
        im.thumbnail((tw, int(tw * 9 / 16)))
        x, y = (k % cols) * tw, (k // cols) * (int(tw * 9 / 16) + 22)
        sheet.paste(im, (x, y + 20))
        dr.text((x + 4, y + 2), f"scene {sid}  {scene_by_id[sid]['start_timecode'][:8]}", fill=(230, 230, 230), font=font)
    work_an = Path(os.environ["STUDIO_DATA"])/"work" / pid / "analysis"
    work_an.mkdir(parents=True, exist_ok=True)
    preview_path = work_an / "batch_preview.jpg"
    sheet.save(preview_path, quality=88)
    discard_display(IPImage(str(preview_path)))
    record("Batch preview", True, f"batch {bi}: {len(ids)} scenes, {len(thumbs)} pictures")

# Former notebook cell 14
USAGE = {"requests": 0, "prompt": 0, "output": 0, "thoughts": 0, "total": 0}
SCHEMA_MODES = ["json_schema", "schema", "none"]
schema_i = 0 if USE_RESPONSE_SCHEMA else 2
RETRY_CODES = (429, 500, 502, 503, 504)
BLOCK_FINISH = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "IMAGE_SAFETY", "IMAGE_PROHIBITED_CONTENT", "RECITATION"}

def pause():
    time.sleep(REQUEST_DELAY_SECONDS)

def make_config(system_text, schema):
    global schema_i
    while True:
        mode = SCHEMA_MODES[schema_i]
        kw = {"system_instruction": system_text, "max_output_tokens": MAX_OUTPUT_TOKENS}
        if TEMPERATURE is not None:
            kw["temperature"] = TEMPERATURE
        if mode != "none":
            kw["response_mime_type"] = "application/json"
            kw["response_json_schema" if mode == "json_schema" else "response_schema"] = schema
        else:
            kw["response_mime_type"] = "application/json"
        try:
            return types.GenerateContentConfig(**kw)
        except Exception:
            if schema_i >= len(SCHEMA_MODES) - 1:
                raise
            schema_i += 1       # this version of the library does not know this option: try the next way

def ask_gemini(parts, system_text, schema, label, scene_request=False):
    """One request with waiting and retrying. Returns a dict: text, finish, blocked, usage  (or: problem, detail)."""
    global schema_i
    for attempt in range(MAX_RETRIES + 1):
        try:
            resp = CLIENTS.call(lambda client: client.models.generate_content(model=MODEL, contents=parts, config=make_config(system_text, schema)), model=MODEL)
            break
        except Exception as e:
            code_ = getattr(e, "code", None)
            msg = str(e).replace("\n", " ")[:220]
            if code_ == 400 and re.search(r"schema|response_mime|json", msg, re.I) and schema_i < len(SCHEMA_MODES) - 1:
                schema_i += 1
                print(f"  Gemini did not accept the strict JSON shape. Trying again in a simpler way ({SCHEMA_MODES[schema_i]}).")
                continue
            if code_ in (401, 403) or is_invalid_credential(e):
                raise NotReady(f"Gemini refused the key or the request ({code_}). Check .env and your project access. {msg}")
            if code_ == 404:
                raise NotReady(f"The model '{MODEL}' was not found. Check text_model in Config/models.yaml. {msg}")
            if code_ == 429 and is_daily_quota(e):
                raise QuotaStop("The daily quota of this model is finished. Everything done so far is saved. Run the notebook again later.")
            if code_ in RETRY_CODES or code_ is None:          # None = a network problem
                split_candidate = scene_request and (code_ in (503, 504) or
                    (code_ is None and type(e).__name__ in ("ReadTimeout", "TimeoutException")))
                if split_candidate and attempt + 1 >= TRANSIENT_ATTEMPTS:
                    reason = code_ or type(e).__name__
                    raise TransientBatchStop(f"{reason} after {attempt + 1} attempts ({label}); smaller request may help.") from None
                if attempt >= MAX_RETRIES:
                    raise QuotaStop(f"Gemini kept answering with '{code_}' after {attempt + 1} tries ({label}). Everything done so far is saved. Try again later.")
                wait = parse_retry_delay(e) or min(60, 2 ** (attempt + 1))
                wait = min(wait, 120) + random.uniform(0, 1.5)
                print(f"  waiting {wait:.0f} s before trying again ({code_ or type(e).__name__}) ...")
                time.sleep(wait)
                continue
            return {"problem": "bad_request", "detail": f"{code_}: {msg}"}        # another 4xx: this request itself is the problem
    text = None
    try:
        text = resp.text
    except Exception:
        text = None
    cands = getattr(resp, "candidates", None) or []
    fr = getattr(cands[0], "finish_reason", None) if cands else None
    fr = getattr(fr, "name", fr)
    pf = getattr(resp, "prompt_feedback", None)
    blocked = bool(getattr(pf, "block_reason", None)) if pf else False
    um = getattr(resp, "usage_metadata", None)
    u = {"requests": 1, "prompt": getattr(um, "prompt_token_count", 0) or 0,
         "output": (getattr(um, "response_token_count", None) or getattr(um, "candidates_token_count", 0) or 0),
         "thoughts": getattr(um, "thoughts_token_count", 0) or 0, "total": getattr(um, "total_token_count", 0) or 0}
    for k, v in u.items():
        USAGE[k] += v
    return {"text": text, "finish": str(fr) if fr else None, "blocked": blocked, "usage": u}

def classify(r):
    """Turn a raw answer into (problem, detail). problem is None when we have usable text."""
    if r.get("problem"):
        return "bad_request", r["detail"]
    if r["blocked"] or r["finish"] in BLOCK_FINISH:
        return "blocked", r["finish"] or "blocked"
    if r["finish"] == "MAX_TOKENS":
        return "too_long", "the answer was cut"
    if not r["text"]:
        return "empty", r["finish"] or "no text"
    return None, ""

def try_scenes(ids, st):
    r = ask_gemini(build_parts(ids, st), PROMPTS["scene_analysis"], BATCH_SCHEMA, f"scenes {ids[0]}-{ids[-1]}", scene_request=True)
    kind, detail = classify(r)
    if kind:
        return None, kind, detail
    data = parse_json_text(r["text"])
    if data is None:
        return None, "invalid_json", r["text"][:80]
    errs = validate_schema(data, BATCH_SCHEMA)
    if errs:
        return None, "schema", "; ".join(errs)
    probs = check_batch(data, set(ids))
    if probs:
        return None, "content", "; ".join(probs)
    return data, None, ""

def run_batch(ids, st, batch_id, transient_depth=0):
    """Analyse these scenes. On trouble: try once more, then split in two. Returns (records, log)."""
    log = []
    kind = detail = ""
    for attempt in (1, 2):
        try:
            data, kind, detail = try_scenes(ids, st)
        except TransientBatchStop as exc:
            # Do not change the original batch plan or cache identity. The caller
            # commits only a fully assembled original batch and rolls back on stop.
            if transient_depth >= TRANSIENT_SPLIT_DEPTH or len(ids) <= TRANSIENT_MIN_SCENES:
                raise QuotaStop(f"Transient recovery stopped at scenes {ids[0]}-{ids[-1]}: {exc} All earlier complete batches retained; resume after service recovers.") from None
            mid = len(ids) // 2
            print(f"[Gemini recovery] {exc} Splitting batch {batch_id}: {len(ids)} scenes -> {mid} + {len(ids)-mid}; same credential and model.", flush=True)
            log.append({"scenes": [ids[0], ids[-1]], "ok": False, "problem": "transient_split", "detail": str(exc)})
            r1, l1 = run_batch(ids[:mid], st, batch_id, transient_depth + 1)
            r2, l2 = run_batch(ids[mid:], st, batch_id, transient_depth + 1)
            print(f"[Gemini recovery] Recombined scenes {ids[0]}-{ids[-1]} for original batch {batch_id}.", flush=True)
            return {**r1, **r2}, log + l1 + l2
        if data is not None:
            recs = apply_result(data, set(ids), scene_by_id, dialogue_by_id, frames_sent, st, batch_id)
            log.append({"scenes": [ids[0], ids[-1]], "ok": True})
            pause()
            return recs, log
        log.append({"scenes": [ids[0], ids[-1]], "ok": False, "problem": kind, "detail": detail[:200]})
        print(f"  ✖ scenes {ids[0]}–{ids[-1]}: {kind} ({detail[:90]})")
        pause()
        if kind in ("blocked", "too_long", "bad_request"):
            break                                   # the same request will fail again
    if len(ids) > 1:
        mid = len(ids) // 2
        print(f"  splitting scenes {ids[0]}–{ids[-1]} into two parts ...")
        r1, l1 = run_batch(ids[:mid], st, batch_id, transient_depth)
        r2, l2 = run_batch(ids[mid:], st, batch_id, transient_depth)
        return {**r1, **r2}, log + l1 + l2
    sid = ids[0]
    return {sid: placeholder_record(sid, scene_by_id[sid], kind, frames_sent.get(sid, []), dialogue_by_id.get(sid))}, log

n_done = done_prefix
run_error = None
stopped = None
todo_batches = list(range(done_prefix + 1, len(batches) + 1))

if PREVIEW_ONLY:
    record("Gemini analysis", True, "skipped (PREVIEW_ONLY = True)")
elif MAX_BATCHES_THIS_RUN < 0:
    record("Gemini analysis", True, f"no new batch in this run (MAX_BATCHES_THIS_RUN = -1); {n_done} of {len(batches)} batches are done")
elif not todo_batches:
    record("Gemini analysis", True, f"all {len(batches)} batch(es) already done, skipped")
else:
    stale = [p for p in gem_dir.glob("batch_*.json") if int(p.stem.split("_")[1]) > done_prefix]
    if stale:                                              # later batches depend on the ones we are going to make now: keep them safe in _old
        old_dir = gem_dir / "_old" / datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        old_dir.mkdir(parents=True, exist_ok=True)
        for p in stale:
            p.replace(old_dir / p.name)
        print(f"Moved {len(stale)} earlier batch file(s) to analysis/gemini/_old/{old_dir.name} (you can delete that folder when you no longer need it).")
    run_list = todo_batches[:MAX_BATCHES_THIS_RUN] if MAX_BATCHES_THIS_RUN else todo_batches
    print(f"{len(run_list)} batch(es) in this run (of {len(todo_batches)} still to do).\n")
    t_run = time.time()
    for k, bi in enumerate(run_list, 1):
        ids = batches[bi - 1]
        before, usage_before, state_before = len(state["registry"]), dict(USAGE), copy.deepcopy(state)
        t0 = time.time()
        print(f"Batch {bi}/{len(batches)}: scenes {ids[0]}–{ids[-1]}  ({sum(len(frames_sent[i]) for i in ids)} pictures)")
        try:
            recs, log = run_batch(ids, state, bi)
        except QuotaStop as e:
            state = state_before                          # drop what this unfinished batch changed
            stopped = str(e)
            print("\n⛔ " + stopped)
            break
        records_list = [recs[i] for i in ids]
        delta = {k2: USAGE[k2] - usage_before[k2] for k2 in USAGE}
        save_json_atomic(batch_path(bi), {
            "key": batch_key(ids), "batch_id": bi, "scene_ids": ids, "records": records_list,
            "state_after": copy.deepcopy(state), "usage": delta, "calls": log, "model": MODEL,
            "prompt": PROMPT_HASH["scene_analysis"], "saved_at": utc_now(), "seconds": round(time.time() - t0, 1)})
        n_done = bi
        failed_n = sum(1 for r in records_list if r["analysis_failed"])
        review_n = sum(1 for r in records_list if r["needs_review"])
        print(f"✔ batch {bi}: {len(records_list)} scenes, {failed_n} failed, {review_n} need review, "
              f"{len(state['registry']) - before} new character(s) (total {len(state['registry'])}), "
              f"{delta['requests']} request(s), {delta['total']:,} tokens, {time.time() - t0:.0f} s")
        if state["story_so_far"]:
            print("   story so far: " + state["story_so_far"][:240] + ("..." if len(state["story_so_far"]) > 240 else ""))
        left = len(todo_batches) - k
        if k == 1 and left > 0:
            print(f"   Estimate for the {left} batch(es) after this one (from this batch): about {fmt_time(left * (time.time() - t0))} "
                  f"and {left * delta['total']:,} tokens. Check your quota.")
    ran = n_done - done_prefix
    if stopped:
        record("Gemini analysis", False, f"stopped after {ran} batch(es) in this run: {stopped[:120]}")
    else:
        record("Gemini analysis", True, f"{ran} batch(es) analysed in this run; {n_done} of {len(batches)} done in total; "
                                        f"{USAGE['requests']} request(s), {USAGE['total']:,} tokens, {fmt_time(time.time() - t_run)}")

# Former notebook cell 16
analysis_dir = PROJECT_DIR / "analysis"

batch_files = []
for i in range(1, n_done + 1):
    d = json.loads(batch_path(i).read_text(encoding="utf-8"))
    batch_files.append(d)
scene_records = [r for d in batch_files for r in d["records"]]
registry = copy.deepcopy(batch_files[-1]["state_after"]["registry"]) if batch_files else {}
complete = bool(batch_files) and n_done == len(batches)
coverage = {"scenes_analysed": len(scene_records), "scenes_total": len(scenes), "batches_done": n_done,
            "batches_total": len(batches), "complete": complete}

prompt_info = {k: {"file": PROMPT_FILES[k], "hash": PROMPT_HASH[k]} for k in PROMPT_FILES}
if scene_records:
    save_json_atomic(analysis_dir / "scene_analysis.json", {
        "analysis_version": 1, "created_at": utc_now(), "project_id": pid, "model": MODEL, "analysis_language": ANALYSIS_LANGUAGE,
        "prompts": prompt_info, "coverage": coverage, "scenes": scene_records})
    record("Scene analysis saved", True, f"{len(scene_records)} scene(s) → analysis/scene_analysis.json" + ("" if complete else "  (partial)"))
else:
    record("Scene analysis saved", PREVIEW_ONLY, "no scene analysed yet" + (" (preview only)" if PREVIEW_ONLY else ""))

characters_out, timeline_out, overview_out = None, None, None
consolidated, consolidation_note = False, ""
out_chars, out_timeline, out_movie = analysis_dir / "characters.json", analysis_dir / "story_timeline.json", analysis_dir / "movie_analysis.json"

def ask_json(system_text, user_text, schema, label):
    """A text-only request that must return JSON in a given shape. Two tries."""
    cache_dir = gem_dir / "consolidation_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    request_key = hashlib.sha256(json.dumps([MODEL, system_text, user_text, schema, TEMPERATURE, MAX_OUTPUT_TOKENS], ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
    cache_file = cache_dir / (request_key + ".json")
    if not FORCE_REDO and cache_file.exists():
        try:
            cached_data = json.loads(cache_file.read_text(encoding="utf-8"))
            if not validate_schema(cached_data, schema):
                print(f"  Reusing saved {label} response.")
                return cached_data, None
        except (ValueError, OSError):
            pass
    problem = "no answer"
    for attempt in (1, 2):
        r = ask_gemini([user_text], system_text, schema, label)
        kind, detail = classify(r)
        if kind:
            problem = f"{kind} ({detail})"
            pause()
            if kind in ("blocked", "bad_request"):
                break
            continue
        data = parse_json_text(r["text"])
        errs = validate_schema(data, schema) if data is not None else ["not valid JSON"]
        pause()
        if not errs:
            save_json_atomic(cache_file, data)
            return data, None
        problem = "; ".join(errs)
    return None, problem

if not scene_records or PREVIEW_ONLY:
    consolidation_note = "nothing to build yet"
elif not complete and not CONSOLIDATE_PARTIAL:
    consolidation_note = (f"skipped: only {n_done} of {len(batches)} batches are analysed. Read the samples in Steps 7 and 8, "
                          "then set MAX_BATCHES_THIS_RUN = 0 and run again. (To test the characters, timeline and overview on this sample "
                          "first, set CONSOLIDATE_PARTIAL = True and MAX_BATCHES_THIS_RUN = -1.)")
    print(consolidation_note)
else:
    c_key = sha(json.dumps([[hashlib.sha256(json.dumps(d["records"], sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest() for d in batch_files], [PROMPT_HASH[k] for k in ("characters", "story_timeline", "overview")],
                            MODEL, TIMELINE_WINDOW_SCENES, ANALYSIS_LANGUAGE, complete]), 16)
    cached = False
    if not FORCE_REDO and all(p.exists() for p in (out_chars, out_timeline, out_movie)):
        try:
            saved_movie = json.loads(out_movie.read_text(encoding="utf-8"))
            saved_chars = json.loads(out_chars.read_text(encoding="utf-8"))
            saved_timeline = json.loads(out_timeline.read_text(encoding="utf-8"))
            cached = (saved_movie.get("consolidation_key") == c_key
                      and not saved_movie.get("failures") and bool(saved_movie.get("overview"))
                      and all(x.get("coverage") == coverage for x in (saved_movie, saved_chars, saved_timeline))
                      and bool(saved_timeline.get("events"))
                      and bool(saved_timeline.get("windows"))
                      and all(w.get("ok") for w in saved_timeline["windows"]))
        except json.JSONDecodeError:
            cached = False
    if cached:
        characters_out = json.loads(out_chars.read_text(encoding="utf-8"))
        timeline_out = json.loads(out_timeline.read_text(encoding="utf-8"))
        overview_out = json.loads(out_movie.read_text(encoding="utf-8"))
        consolidated, consolidation_note = True, "already built, skipped"
        print("Characters, timeline and overview are already built for these batches. Skipped.")
    else:
        failures = []
        try:
            # ── characters ──
            by_char_events = {}
            for r in scene_records:
                for c in r["characters"]:
                    by_char_events.setdefault(c["character_id"], [])
                    if len(by_char_events[c["character_id"]]) < 3 and r["events"]:
                        by_char_events[c["character_id"]].append(f"scene {r['scene_id']}: {r['events'][0][:120]}")
            top = sorted(registry.values(), key=lambda e: -e["scene_count"])[:60]
            lines = []
            for e in sorted(top, key=lambda e: e["id"]):
                lines.append(f"{e['id']} | {e['label']}" + (f" | name: {e['name']}" if e["name"] else "") +
                             f" | {e['description'][:220]} | scenes: {e['scene_count']} (first {e['first_scene']}, last {e['last_scene']})"
                             + (" | e.g. " + " / ".join(by_char_events.get(e["id"], [])) if by_char_events.get(e["id"]) else ""))
            print(f"Characters: {len(registry)} found; reviewing the {len(top)} most frequent ...")
            cdata, prob = ask_json(PROMPTS["characters"], "Characters found so far:\n" + "\n".join(lines), CHARACTERS_SCHEMA, "characters")
            if cdata is None:
                failures.append(f"character review: {prob}")
                cdata = {"merge_proposals": [], "character_summaries": []}
            proposals = [p for p in cdata["merge_proposals"] if p["keep_id"] in registry and any(m in registry for m in p["merge_ids"])]
            proposals = [{**p, "merge_ids": [m for m in p["merge_ids"] if m in registry and m != p["keep_id"]]} for p in proposals]
            summaries = {s["character_id"]: s for s in cdata["character_summaries"] if s["character_id"] in registry}
            chars_list = []
            for e in sorted(registry.values(), key=lambda e: -e["scene_count"]):
                s = summaries.get(e["id"])
                chars_list.append({**e, "summary": s["summary"] if s else None, "role": s["role"] if s else None})
            for p in proposals:
                for cid in [p["keep_id"]] + p["merge_ids"]:
                    registry[cid]["needs_review"] = registry[cid]["needs_review"] or p["confidence"] == "low"
            characters_out = {"version": 1, "created_at": utc_now(), "coverage": coverage, "merges_applied": False,
                              "merge_proposals": proposals, "characters": chars_list}
            save_json_atomic(out_chars, characters_out)

            # ── story timeline ──
            windows = [scene_records[i:i + TIMELINE_WINDOW_SCENES] for i in range(0, len(scene_records), TIMELINE_WINDOW_SCENES)]
            events, win_info, prev_summary = [], [], ""
            for wi, win in enumerate(windows, 1):
                ids_w = {r["scene_id"] for r in win}
                user_text = (f"Movie: {project.get('movie_title')}\nPart {wi} of {len(windows)} (scenes {win[0]['scene_id']} to {win[-1]['scene_id']}).\n"
                             f"Summary of the previous part: {prev_summary or '(this is the start of the movie)'}\n\nScene notes:\n"
                             + "\n".join(scene_note_line(r) for r in win))
                print(f"Timeline: part {wi}/{len(windows)} ...")
                tdata, prob = ask_json(PROMPTS["story_timeline"], user_text, TIMELINE_SCHEMA, f"timeline {wi}")
                if tdata is None:
                    failures.append(f"timeline part {wi}: {prob}")
                    win_info.append({"window": wi, "scene_range": [win[0]["scene_id"], win[-1]["scene_id"]], "ok": False, "summary": ""})
                    continue
                prev_summary = tdata["window_summary"].strip()
                win_info.append({"window": wi, "scene_range": [win[0]["scene_id"], win[-1]["scene_id"]], "ok": True, "summary": prev_summary})
                for ev in tdata["events"]:
                    sids = [s for s in ev["scene_ids"] if s in ids_w]
                    if not sids or not ev["description"].strip():
                        continue
                    first = scene_by_id[sids[0]]
                    events.append({"scene_ids": sids, "timestamp_seconds": first["start_seconds"], "timecode": first["start_timecode"],
                                   "description": ev["description"].strip(), "importance": ev["importance"],
                                   "characters": [c for c in ev["characters"] if c in registry], "confidence": ev["confidence"],
                                   "needs_review": ev["needs_review"], "window": wi})
            events.sort(key=lambda e: (e["timestamp_seconds"], e["scene_ids"][0]))
            for n, ev in enumerate(events, 1):
                ev["event_order"] = n
            timeline_out = {"version": 1, "created_at": utc_now(), "coverage": coverage, "windows": win_info, "events": events}
            save_json_atomic(out_timeline, timeline_out)

            # ── overview ──
            ev_lines = [f"{e['event_order']}. [{e['timecode'][:8]}] ({e['importance']}) {e['description']}" for e in events]
            ch_lines = [f"{c['id']} — {c['label']}" + (f" ({c['name']})" if c["name"] else "") + f" [{c['role'] or 'role unknown'}]: {c['summary'] or c['description'][:150]}"
                        for c in chars_list[:15]]
            cov_note = "" if complete else f"\nNote: only scenes {scene_records[0]['scene_id']} to {scene_records[-1]['scene_id']} of {len(scenes)} were analysed.\n"
            print("Overview ...")
            odata, prob = ask_json(PROMPTS["overview"], f"Movie: {project.get('movie_title')}{cov_note}\nKey events:\n" + "\n".join(ev_lines)
                                   + "\n\nMain characters:\n" + "\n".join(ch_lines), OVERVIEW_SCHEMA, "overview")
            if odata is None:
                failures.append(f"overview: {prob}")
            overview_out = {"analysis_version": 1, "created_at": utc_now(), "project_id": pid, "movie_title": project.get("movie_title"),
                            "model": MODEL, "analysis_language": ANALYSIS_LANGUAGE, "prompts": prompt_info, "coverage": coverage,
                            "consolidation_key": c_key, "overview": odata,
                            "counts": {"scenes": len(scene_records), "characters": len(registry), "key_events": len(events)},
                            "files": {"scene_analysis": "analysis/scene_analysis.json", "characters": "analysis/characters.json",
                                      "story_timeline": "analysis/story_timeline.json", "review_report": "analysis/review_report.md"},
                            "usage": dict(USAGE), "failures": failures}
            save_json_atomic(out_movie, overview_out)
            consolidated = not failures
            consolidation_note = "built" if not failures else f"built with {len(failures)} problem(s)"
        except QuotaStop as e:
            stopped = str(e)
            consolidation_note = "stopped: " + stopped
            print("\n⛔ " + stopped)
        for f in failures:
            warn("Could not build: " + f)

if consolidation_note.startswith("skipped"):
    record("Characters, timeline, overview", True, "skipped for now (partial run)")
elif not scene_records or PREVIEW_ONLY:
    record("Characters, timeline, overview", PREVIEW_ONLY, consolidation_note)
else:
    record("Characters, timeline, overview", consolidated,
           f"{consolidation_note}: {len(registry)} characters, {len((timeline_out or {}).get('events', []))} key events" if timeline_out else consolidation_note)

# Former notebook cell 18
by_scene = {}
dup = 0
for r in scene_records:
    if r["scene_id"] in by_scene:
        dup += 1
    by_scene[r["scene_id"]] = r

# structure checks
record("Every scene has one record", dup == 0 and set(by_scene) <= set(scene_ids) and (not complete or len(by_scene) == len(scene_ids)),
       f"{len(by_scene)} record(s), {dup} duplicate(s)")
ordered = sorted(scene_records, key=lambda r: r["start_seconds"])
overlap = sum(1 for a, b in zip(ordered, ordered[1:]) if b["start_seconds"] < a["end_seconds"] - 0.01)
record("Scene times are in order", ordered == scene_records and overlap == 0, f"{overlap} overlap(s)")
bad_ids = sorted({c["character_id"] for r in scene_records for c in r["characters"] if c["character_id"] not in registry})
record("Character ids are valid", not bad_ids, f"{len(bad_ids)} unknown id(s)" if bad_ids else f"{len(registry)} characters")
empty_desc = [r["scene_id"] for r in scene_records if not r["analysis_failed"] and not r["visual_description"].strip()]
record("Descriptions are filled in", not empty_desc, f"{len(empty_desc)} empty" if empty_desc else "")
failed_scenes = [r["scene_id"] for r in scene_records if r["analysis_failed"]]
record("No scene failed", not failed_scenes, f"{len(failed_scenes)} scene(s) could not be analysed: {failed_scenes[:10]}" if failed_scenes else "")
if timeline_out:
    ev_orders = [e["event_order"] for e in timeline_out["events"]]
    ev_times = [e["timestamp_seconds"] for e in timeline_out["events"]]
    ok_t = ev_orders == list(range(1, len(ev_orders) + 1)) and ev_times == sorted(ev_times) and all(s in by_scene for e in timeline_out["events"] for s in e["scene_ids"])
    record("Story timeline is in order", ok_t, f"{len(ev_orders)} key events")
    bad_win = [w["window"] for w in timeline_out["windows"] if not w["ok"]]
    record("Timeline parts all built", not bad_win, f"part(s) {bad_win} failed" if bad_win else "")

# checks that do not depend on what Gemini says about itself
from PIL import ImageStat
def mean_brightness(name):
    with Image.open(frames_dir / name) as im:
        return ImageStat.Stat(im.convert("L")).mean[0]
bright = {}
for r in scene_records:
    vals = [mean_brightness(n) for n in r["frames_sent"] if (frames_dir / n).exists()]
    bright[r["scene_id"]] = round(sum(vals) / len(vals), 1) if vals else None
ok_recs = [r for r in scene_records if not r["analysis_failed"]]
dark = [r for r in ok_recs if bright.get(r["scene_id"]) is not None and bright[r["scene_id"]] < DARK_LEVEL]
dark_sure = [r for r in dark if r["confidence"] == "high"]
unsure_dlg_recs = [r for r in ok_recs if r["dialogue_heard"] and r["dialogue_uncertain"]]
unsure_dlg_sure = [r for r in unsure_dlg_recs if r["confidence"] == "high"]
print(f"\nVery dark pictures (brightness below {DARK_LEVEL}): {len(dark)} scene(s); Gemini was 'high' confident about {len(dark_sure)} of them.")
print(f"Scenes whose dialogue Whisper was unsure about: {len(unsure_dlg_recs)}; Gemini was 'high' confident about {len(unsure_dlg_sure)} of them.")
if len(dark) >= 3 and len(dark_sure) / len(dark) >= 0.8:
    warn(f"Gemini was 'high' confident about {len(dark_sure)} of {len(dark)} very dark scenes (for example scene {dark_sure[0]['scene_id']}). "
         "In a very dark picture, details are probably guessed. Look at these scenes yourself.")
if len(unsure_dlg_recs) >= 10 and len(unsure_dlg_sure) / len(unsure_dlg_recs) >= 0.9:
    warn(f"Whisper was unsure about the dialogue of {len(unsure_dlg_recs)} scenes, but Gemini was 'high' confident about {len(unsure_dlg_sure)} of them. "
         "Names and dialogue details in these scenes may be wrong.")

# names: where do they come from?
name_audit = []
for c in sorted((c for c in registry.values() if c["name"]), key=lambda c: -c["scene_count"]):
    texts = [(dialogue_by_id.get(r["scene_id"]) or {}).get("text", "") for r in scene_records if any(x["character_id"] == c["id"] for x in r["characters"])]
    can_check = bool(use_dialogue and dialogue_language == "en")
    name_audit.append({"id": c["id"], "name": c["name"], "label": c["label"], "scenes": c["scene_count"], "first_scene": c["first_scene"],
                       "dialogue_at_first_scene": (dialogue_by_id.get(c["first_scene"]) or {}).get("text", "")[:160],
                       "name_found_in_dialogue": name_in_dialogue(c["name"], texts) if can_check else None})
if name_audit:
    print("\nCharacters with a name. A name must be spoken or shown in the movie. Please check these yourself:")
    for a in name_audit[:12]:
        print(f"  {a['id']} {a['name']} ({a['label']}): {a['scenes']} scene(s), first in scene {a['first_scene']}. Dialogue there: {a['dialogue_at_first_scene'] or '(none)'}"
              + ("   ⚠ the name is not in the dialogue text" if a["name_found_in_dialogue"] is False else ""))
    if any(a["name_found_in_dialogue"] is False for a in name_audit):
        warn("Some names are not found in the (English) dialogue text. Check where Gemini got them.")
    elif not (use_dialogue and dialogue_language == "en"):
        print(f"  (The dialogue language is '{dialogue_language}', so the notebook cannot check the names by itself. Listen for them in the movie.)")

# the review report
needs = [r for r in scene_records if r["needs_review"] and not r["analysis_failed"]]
low = [r for r in scene_records if r["confidence"] == "low" and not r["analysis_failed"]]
unsure_dlg = [r for r in scene_records if r["dialogue_uncertain"] and not r["analysis_failed"]]
char_review = [c for c in registry.values() if c["needs_review"]]
proposals = (characters_out or {}).get("merge_proposals", [])
ev_review = [e for e in (timeline_out or {}).get("events", []) if e["needs_review"]]
conf_counts = {k: sum(1 for r in ok_recs if r["confidence"] == k) for k in ("high", "medium", "low")}
sig_counts = {k: sum(1 for r in ok_recs if r["story_significance"] == k) for k in ("high", "medium", "low")}
if len(ok_recs) >= 40 and not needs and not low:
    warn(f"Gemini marked none of {len(ok_recs)} scenes as uncertain (no needs_review, no low confidence). For a whole movie with "
         "dark scenes or unclear dialogue this is unusual. Check Step 8 carefully. If it is too sure of itself, make rules 7 and 8 in "
         "Config/prompts/scene_analysis_v1.md stricter, set FORCE_REDO = True, and run a small sample again.")
report = {
    "created_at": utc_now(), "coverage": coverage, "model": MODEL, "confidence_counts": conf_counts, "significance_counts": sig_counts,
    "calibration": {"dark_level": DARK_LEVEL, "very_dark_scenes": [r["scene_id"] for r in dark], "very_dark_high_confidence": len(dark_sure),
                    "uncertain_dialogue_scenes": len(unsure_dlg_recs), "uncertain_dialogue_high_confidence": len(unsure_dlg_sure)},
    "name_audit": name_audit,
    "counts": {"needs_review": len(needs), "low_confidence": len(low), "failed": len(failed_scenes),
               "uncertain_dialogue": len(unsure_dlg), "characters_to_review": len(char_review),
               "merge_proposals": len(proposals), "events_to_review": len(ev_review)},
    "needs_review": [{"scene_id": r["scene_id"], "time": r["start_timecode"][:8], "confidence": r["confidence"], "reason": r["review_reason"]} for r in needs],
    "failed_scenes": failed_scenes, "uncertain_dialogue_scenes": [r["scene_id"] for r in unsure_dlg],
    "characters_to_review": [{"id": c["id"], "label": c["label"], "notes": c["notes"]} for c in char_review],
    "merge_proposals": proposals,
    "events_to_review": [{"event_order": e["event_order"], "time": e["timecode"][:8], "description": e["description"]} for e in ev_review],
    "checks": RESULTS,
}
save_json_atomic(analysis_dir / "review_report.json", report)

md_lines = [f"# Review report: {project.get('movie_title')}", "",
            f"Model: {MODEL}   |   created: {report['created_at']}",
            f"Coverage: {coverage['scenes_analysed']} of {coverage['scenes_total']} scenes ({coverage['batches_done']} of {coverage['batches_total']} batches)"
            + ("" if complete else "  **(PARTIAL: this is a sample)**"), "",
            "## Numbers", ""]
for k, v in report["counts"].items():
    md_lines.append(f"- {k.replace('_', ' ')}: {v}")
md_lines += ["", f"## Scenes that need review ({len(needs)})", ""]
md_lines += [f"- Scene {x['scene_id']} ({x['time']}, {x['confidence']}): {x['reason'] or '(no reason given)'}" for x in report["needs_review"][:80]]
if len(needs) > 80:
    md_lines.append(f"- ... and {len(needs) - 80} more (see review_report.json)")
md_lines += ["", f"## Scenes Gemini could not analyse ({len(failed_scenes)})", ""]
md_lines += [f"- Scene {s}" for s in failed_scenes[:80]] or ["- none"]
md_lines += ["", f"## Scenes analysed with uncertain dialogue ({len(unsure_dlg)})", "",
             "The dialogue text of these scenes had lines that Whisper was not sure about. Check their descriptions against the movie.", ""]
md_lines += [f"- Scene {r['scene_id']} ({r['start_timecode'][:8]})" for r in unsure_dlg[:60]] or ["- none"]
md_lines += ["", f"## Characters to review ({len(char_review)}) and merge proposals ({len(proposals)})", ""]
md_lines += [f"- {c['id']} {c['label']}: {'; '.join(c['notes']) or 'marked for review'}" for c in char_review[:40]]
md_lines += [f"- Possibly the same person ({p['confidence']}): {p['keep_id']} + {', '.join(p['merge_ids'])}: {p['reason']}" for p in proposals]
if not char_review and not proposals:
    md_lines.append("- none")
md_lines += ["", f"## Characters with a name ({len(name_audit)})", "",
             "A name must be spoken or shown in the movie. Check these.", ""]
md_lines += [f"- {a['id']} {a['name']} ({a['label']}): first in scene {a['first_scene']}; dialogue there: {a['dialogue_at_first_scene'] or '(none)'}" for a in name_audit] or ["- none"]
md_lines += ["", f"## Key events that need review ({len(ev_review)})", ""]
md_lines += [f"- Event {e['event_order']} ({e['time']}): {e['description']}" for e in report["events_to_review"][:40]] or ["- none"]
write_text_atomic(analysis_dir / "review_report.md", "\n".join(md_lines) + "\n")
record("Review report saved", True, "analysis/review_report.md + .json")

print(f"\nScenes analysed: {len(scene_records)}   need review: {len(needs)}   low confidence: {len(low)}   failed: {len(failed_scenes)}")
print(f"Confidence: high {conf_counts['high']}, medium {conf_counts['medium']}, low {conf_counts['low']}   |   "
      f"story significance: high {sig_counts['high']}, medium {sig_counts['medium']}, low {sig_counts['low']}")
print(f"Characters: {len(registry)}   merge proposals: {len(proposals)}   key events: {len((timeline_out or {}).get('events', []))}")
if overview_out and overview_out.get("overview"):
    ov = overview_out["overview"]
    print("\nLogline:", ov["logline"])
    print("Synopsis:", ov["synopsis"][:700] + ("..." if len(ov["synopsis"]) > 700 else ""))
    print("Uncertainties:", "; ".join(ov["uncertainties"][:5]) or "none")
if registry:
    print("\nMost frequent characters:")
    for c in sorted(registry.values(), key=lambda e: -e["scene_count"])[:8]:
        print(f"  {c['id']}  {c['label']}" + (f" ({c['name']})" if c["name"] else "") + f"  — {c['scene_count']} scene(s)")

# Former notebook cell 22
# Match the downstream Notebook 06 readiness requirements.
if complete and consolidated:
    events06 = (timeline_out or {}).get("events", [])
    record("Notebook 06: nonempty story timeline", bool(events06), f"{len(events06)} events")
    record("Notebook 06: consistent coverage", all((x or {}).get("coverage") == coverage for x in (characters_out, timeline_out, overview_out)), "all consolidated files must match")
    record("Notebook 06: valid overview", bool((overview_out or {}).get("overview")) and not (overview_out or {}).get("failures"), "overview must be present and successful")
    record("Notebook 06: event references", all(e.get("scene_ids") and set(e["scene_ids"]) <= set(scene_ids) and e.get("description", "").strip() for e in events06), "events must reference known scenes")
all_ok = all(r["ok"] for r in RESULTS.values())
fully_done = complete and bool(overview_out) and consolidated and not stopped
status = "completed" if (all_ok and fully_done) else "needs_review"

project["movie_analysis"] = {
    "overview": "analysis/movie_analysis.json" if overview_out else None,
    "scene_analysis": "analysis/scene_analysis.json" if scene_records else None,
    "characters": "analysis/characters.json" if characters_out else None,
    "story_timeline": "analysis/story_timeline.json" if timeline_out else None,
    "review_report": "analysis/review_report.md", "model": MODEL, "coverage": coverage,
}
project["stages"]["05_gemini_movie_analysis"] = status
save_project()

cp = save_checkpoint(PROJECT_DIR / "checkpoints", "05_gemini_movie_analysis", status, {
    "coverage": coverage, "model": MODEL, "prompts": prompt_info, "usage": dict(USAGE), "stopped": stopped,
    "warnings": WARNINGS, "checks": RESULTS})
back = json.loads(cp.read_text(encoding="utf-8"))
record("Checkpoint write/read", back["status"] == status, cp.name)

print("\n" + "=" * 50)
print("MOVIE ANALYSIS SUMMARY")
print("=" * 50)
print(f"Project    : {pid}")
print(f"Movie      : {project['movie_title']}")
print(f"Model      : {MODEL}   (prompts: " + ", ".join(f"{k} {PROMPT_HASH[k]}" for k in PROMPT_HASH) + ")")
print(f"Coverage   : {coverage['scenes_analysed']} of {coverage['scenes_total']} scenes   ({coverage['batches_done']} of {coverage['batches_total']} batches)"
      + ("" if complete else "   ← PARTIAL"))
print(f"Result     : {len(registry)} characters, {len((timeline_out or {}).get('events', []))} key events, "
      f"{len(needs)} scene(s) need review, {len(failed_scenes)} failed")
print(f"This run   : {USAGE['requests']} request(s), {USAGE['prompt']:,} input + {USAGE['output']:,} output"
      + (f" + {USAGE['thoughts']:,} thinking" if USAGE["thoughts"] else "") + f" tokens (total {USAGE['total']:,})")
if batch_files and n_done < len(batches):
    avg_tok = sum(b["usage"]["total"] for b in batch_files) / len(batch_files)
    avg_sec = sum(b["seconds"] for b in batch_files) / len(batch_files)
    left_n = len(batches) - n_done
    print(f"Projection : about {avg_tok:,.0f} tokens and {avg_sec:.0f} s per batch, so about {left_n * avg_tok:,.0f} tokens and "
          f"{fmt_time(left_n * (avg_sec + REQUEST_DELAY_SECONDS))} for the other {left_n} batch(es), plus a few small requests at the end.")
made = [n for n in ("scene_analysis.json", "characters.json", "story_timeline.json", "movie_analysis.json", "review_report.md") if (analysis_dir / n).exists()]
print("Files      : " + ", ".join("analysis/" + n for n in made))
print()
for name, r in RESULTS.items():
    print(("✅ " if r["ok"] else "❌ ") + name)
if WARNINGS:
    print("\nWarnings:")
    for w_ in WARNINGS:
        print("  ⚠️  " + w_)

if stopped:
    print("\n⛔ The run stopped early: " + stopped)
elif not all_ok or (complete and not fully_done):
    print("\nSome checks failed. Read the ❌ items above and the review report.")
elif not complete:
    print(f"\nThis was a partial run ({n_done} of {len(batches)} batches). Read the review report and the samples (Steps 7 and 8).")
    print("When the quality is good: set MAX_BATCHES_THIS_RUN = 0 and run again. It continues from the next batch.")
else:
    print("\nAll checks passed. Before you continue, read analysis/review_report.md: the script notebooks will trust this analysis.")
    print("Next: 06_story_and_script_generation.ipynb")
if FORCE_REDO:
    print("\nReminder: FORCE_REDO is True. Set it back to False.")
print("\nNotebook 06 readiness:", "READY — review the report first" if status == "completed" else "NOT READY — rerun after resolving the checks above")

