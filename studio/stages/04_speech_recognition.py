# Ported from the supplied notebook: 04_speech_recognition(4)(2)(1).ipynb
import os, json
from pathlib import Path
SETTINGS = json.loads((Path(os.environ["STUDIO_DATA"])/"Projects"/os.environ["STUDIO_PROJECT"]/"settings.json").read_text(encoding="utf-8"))
def discard_display(*args, **kwargs): pass

# Former notebook cell 2
PROJECT_ID = ""                # leave empty to use the current project (the last one made by notebook 01)

# Speech recognition (Whisper, through the faster-whisper package)
MODEL_SIZE = "large-v3"        # best quality. Faster: "large-v3-turbo". For a quick test: "small"
SPOKEN_LANGUAGE = None         # None = find the language automatically. Or set it: "en", "si", "ta", "hi" ... (if you change it later, the movie is transcribed again)
LANGUAGE_CERTAINTY_NEEDED = 0.8  # if the automatic language check is less sure than this, the notebook stops and asks you
ACCEPT_UNSURE_LANGUAGE = False # True = continue with the best guess even when it is not certain
HOTWORDS = ""                  # optional: names that are often spelled wrong, e.g. "Kasun, Nuwara Eliya"
WORD_TIMESTAMPS = False        # True = keep the time of every word in transcript.json (bigger file). The notebook always uses word times to cut long lines at pauses
BEAM_SIZE = 5

# Finding the speech (VAD) and the pieces
USE_VAD = True                 # True = skip music and silence (this also stops most made-up text)
VAD_MIN_SILENCE_MS = 700       # a pause at least this long can separate two parts of speech
CHUNK_MINUTES = 10             # the movie is transcribed in pieces of about this length

# Checking the result
SPOT_CHECK_COUNT = 3           # how many random lines you can listen to in Step 7
SPOT_CHECK_SECONDS = 10        # length of each audio sample
CPU_FALLBACK_MODEL = "small"   # used only if the GPU cannot be used

FORCE_REDO = False             # True = transcribe everything again
DRIVE_ROOT_NAME = "AI_Movie_Studio"
print("Settings ready.")
PROJECT_ID = os.environ["STUDIO_PROJECT"]
DRIVE_ROOT_NAME = Path(os.environ["STUDIO_DATA"]).name
ACCEPT_UNSURE_LANGUAGE = True
MODEL_SIZE = SETTINGS["whisper_model"]
CPU_FALLBACK_MODEL = MODEL_SIZE


# Former notebook cell 4
import json, os, sys, shutil, hashlib, datetime, subprocess, time, random, statistics, bisect, wave, unicodedata
from pathlib import Path
import numpy as np

RESULTS = {}
WARNINGS = []
SR = 16000   # sample rate of the audio made by notebook 02

class NotReady(Exception):
    """Raised when something must be fixed before we can continue."""

def record(name, ok, detail=""):
    RESULTS[name] = {"ok": bool(ok), "detail": str(detail)}
    print(("✅ " if ok else "❌ ") + name + (f" — {detail}" if detail else ""))

def warn(text):
    WARNINGS.append(text)
    print("⚠️  " + text)

def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")

def run(cmd):
    """Run a command (a list, no shell). Returns (exit_code, stdout, stderr)."""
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
    """Copy a file using a .part file, so a half-copied file never has the final name."""
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + ".part")
    shutil.copyfile(src, part)
    part.replace(dst)

def tc(seconds):
    """Seconds -> HH:MM:SS.mmm"""
    ms = int(round(seconds * 1000))
    h, rem = divmod(ms, 3600000)
    mi, rem = divmod(rem, 60000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{mi:02d}:{s:02d}.{ms:03d}"

def fmt_time(seconds):
    s = int(round(seconds))
    return f"{s // 3600}:{(s % 3600) // 60:02d}:{s % 60:02d}"

def srt_time(seconds):
    return tc(seconds).replace(".", ",")

def read_wav_float(path):
    """Read the 16 kHz mono WAV from notebook 02 as float numbers between -1 and 1."""
    with wave.open(str(path), "rb") as w:
        if w.getframerate() != SR or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise NotReady("The audio file is not 16 kHz mono 16-bit. Run notebook 02 again with FORCE_REDO = True.")
        raw = w.readframes(w.getnframes())
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0

def preload_cuda_libs():
    """On some Colab images the CUDA libraries that pip installed (cuBLAS, cuDNN) are not found by Whisper.
    This finds them, adds them to LD_LIBRARY_PATH, and loads them. Returns the files it loaded."""
    import ctypes, glob, site
    roots = list(site.getsitepackages())
    libdirs = sorted({d for r in roots for d in glob.glob(os.path.join(r, "nvidia", "*", "lib"))})
    if libdirs:
        os.environ["LD_LIBRARY_PATH"] = ":".join(libdirs) + ":" + os.environ.get("LD_LIBRARY_PATH", "")
    loaded = []
    for so_name in ("libcublas.so.12", "libcublasLt.so.12", "libcudnn.so.9"):
        for d in libdirs:
            matches = sorted(glob.glob(os.path.join(d, so_name + "*")))
            if matches:
                try:
                    ctypes.CDLL(matches[0], mode=ctypes.RTLD_GLOBAL)
                    loaded.append(matches[0])
                except OSError as e:
                    print(f"  could not load {matches[0]}: {e}")
                break
    return loaded

def pick_sample_windows(speech, n=6, seconds=45.0):
    """Choose up to n short windows, spread over the movie, that start where someone speaks."""
    if not speech:
        return []
    idxs = sorted({min(len(speech) - 1, int((k + 0.5) / n * len(speech))) for k in range(n)})
    return [[round(speech[i][0], 3), round(speech[i][0] + seconds, 3)] for i in idxs]

def get_font(size):
    from PIL import ImageFont
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default()

# ── Planning the pieces ──
def plan_chunks(speech, total, target, min_gap):
    """speech: list of (start, end) in seconds. Returns (pieces, forced).
    Cuts are placed in the middle of a long pause near every `target` seconds,
    so a sentence is not cut in half. `forced` counts cuts where no pause was found."""
    gaps = [(speech[i][1], speech[i + 1][0]) for i in range(len(speech) - 1)
            if speech[i + 1][0] - speech[i][1] >= min_gap]
    cuts, forced, last = [0.0], 0, 0.0
    while total - last > target * 1.4:
        lo, hi = last + target * 0.6, last + target * 1.3
        window = [g for g in gaps if lo <= (g[0] + g[1]) / 2 <= hi]
        if window:
            g = max(window, key=lambda g: g[1] - g[0])     # the longest pause in the window
            cut = (g[0] + g[1]) / 2
        else:
            cut, forced = last + target, forced + 1
        cuts.append(round(cut, 3))
        last = cut
    cuts.append(round(total, 3))
    return [(cuts[i], cuts[i + 1]) for i in range(len(cuts) - 1)], forced

def seg_to_dict(s, offset):
    """One Whisper segment -> a plain dictionary, with times counted from the start of the movie."""
    d = {
        "start": round(s.start + offset, 3), "end": round(s.end + offset, 3), "text": s.text.strip(),
        "avg_logprob": round(float(s.avg_logprob), 3), "no_speech_prob": round(float(s.no_speech_prob), 3),
        "compression_ratio": round(float(s.compression_ratio), 2),
    }
    if getattr(s, "words", None):
        d["words"] = [{"start": round(w.start + offset, 3), "end": round(w.end + offset, 3),
                       "word": w.word, "probability": round(float(w.probability), 3)} for w in s.words]
    return d

# ── Cleaning the text ──
def norm_text(t):
    """Lower-case text without punctuation, to compare lines. It keeps every letter and sign of Sinhala too."""
    chars = [" " if unicodedata.category(ch)[0] in "PSZC" else ch.lower() for ch in t]
    return " ".join("".join(chars).split())

# Lines Whisper often makes up when there is only music or silence
STOCK_PHRASES = {"thanks for watching", "thank you for watching", "please subscribe", "like and subscribe",
                 "subtitles by the amara org community", "thank you", "you", "bye"}
LOW_LOGPROB = -1.0       # below this, Whisper was not sure about the words
UNSURE_NO_SPEECH = 0.5   # above this, Whisper thinks it may not be speech
HIGH_COMPRESSION = 2.4   # above this, the text is probably a repeating loop
LONG_LINE_SECONDS = 25

def clean_segments(raw):
    """raw: lines sorted by time. Returns (kept, removed).
    A removed line is saved with the reason, so you can check it. A kept line may have flags (a '?' for a human)."""
    kept, removed = [], []
    run_text, run_len = None, 0
    for s in raw:
        s = {**s, "text": s["text"].strip()}
        nt = norm_text(s["text"])
        nsp, lp = s.get("no_speech_prob", 0.0), s.get("avg_logprob", 0.0)
        reason = None
        if not nt:
            reason = "empty"
        elif nt in STOCK_PHRASES and (nsp > UNSURE_NO_SPEECH or lp < -0.8):
            reason = "stock_phrase_without_speech"
        elif nsp > 0.8 and lp < LOW_LOGPROB:
            reason = "no_speech"
        if reason is None:
            if nt == run_text:
                run_len += 1
            else:
                run_text, run_len = nt, 1
            if run_len >= 4:
                reason = "repetition_loop"
        if reason:
            removed.append({**s, "removed_because": reason})
            continue
        flags = []
        if lp < LOW_LOGPROB:
            flags.append("low_confidence")
        if nsp > UNSURE_NO_SPEECH:
            flags.append("maybe_not_speech")
        if s.get("compression_ratio", 0.0) > HIGH_COMPRESSION:
            flags.append("repeating_text")
        if s["end"] - s["start"] > LONG_LINE_SECONDS:
            flags.append("very_long_line")
        kept.append({**s, "flags": flags})
    return kept, removed

SPLIT_GAP_SECONDS = 1.0   # a pause longer than this inside one Whisper line cuts the line in two

def split_segments(raw, gap=SPLIT_GAP_SECONDS):
    """Whisper can put words from two different parts of the movie into one line (the VAD cuts out the music and silence in
    between, so the line looks very long). Word times show where the real pauses are. This cuts such a line at every pause
    longer than `gap` and gives every part its own start and end time. A line without word times is left as it is."""
    out = []
    for s in raw:
        words = s.get("words") or []
        if len(words) < 2:
            out.append(s)
            continue
        groups, cur = [], [words[0]]
        for w in words[1:]:
            if w["start"] - cur[-1]["end"] > gap:
                groups.append(cur)
                cur = []
            cur.append(w)
        groups.append(cur)
        for g in groups:
            text = "".join(w["word"] for w in g).strip()
            out.append({**s, "start": g[0]["start"], "end": g[-1]["end"], "text": text or s["text"].strip(), "words": g})
    return out

# ── Scenes and output files ──
def assign_scenes(segments, scenes):
    """Add 'scene_id' (the scene with the most overlap) and 'scene_ids' (every scene the line touches) to each line."""
    starts = [sc["start_seconds"] for sc in scenes]
    for seg in segments:
        i = max(0, bisect.bisect_right(starts, seg["start"]) - 1)
        overlaps, j = [], i
        while j < len(scenes) and (j == i or scenes[j]["start_seconds"] < seg["end"]):
            sc = scenes[j]
            ov = min(seg["end"], sc["end_seconds"]) - max(seg["start"], sc["start_seconds"])
            overlaps.append((max(ov, 0.0), sc["scene_id"]))
            j += 1
        best = max(overlaps, key=lambda x: (x[0], -x[1]))      # most overlap; the earlier scene wins a tie
        seg["scene_id"] = best[1]
        seg["scene_ids"] = [sid for ov, sid in overlaps if ov > 0] or [best[1]]

def build_scene_dialogue(segments, scenes):
    by_scene = {sc["scene_id"]: [] for sc in scenes}
    for seg in segments:
        by_scene[seg["scene_id"]].append(seg)
    out = []
    for sc in scenes:
        segs = by_scene[sc["scene_id"]]
        text = " ".join(s["text"] for s in segs)
        speech = sum(max(0.0, min(s["end"], sc["end_seconds"]) - max(s["start"], sc["start_seconds"])) for s in segs)
        out.append({
            "scene_id": sc["scene_id"], "start_seconds": sc["start_seconds"], "end_seconds": sc["end_seconds"],
            "has_dialogue": bool(segs), "segment_ids": [s["id"] for s in segs], "word_count": len(text.split()),
            "speech_seconds": round(speech, 2), "uncertain": any(s["flags"] for s in segs), "text": text,
        })
    return out

def write_srt(path, segments):
    blocks = []
    for n, s in enumerate(segments, 1):
        end = max(s["end"], s["start"] + 0.2)
        blocks.append(f"{n}\n{srt_time(s['start'])} --> {srt_time(end)}\n{s['text']}\n")
    write_text_atomic(path, "\n".join(blocks))

print("Helpers ready.")

# Former notebook cell 6


DRIVE_BASE = Path(os.environ["STUDIO_DATA"]).parent
ROOT = DRIVE_BASE / DRIVE_ROOT_NAME
PROJECTS_DIR = ROOT / "Projects"
CURRENT = ROOT / "Config" / "current_project.json"

pid = PROJECT_ID.strip()
if not pid:
    if not CURRENT.exists():
        raise NotReady("No current project found. Run 01_drive_and_upload and 02_media_inspection first.")
    pid = json.loads(CURRENT.read_text(encoding="utf-8")).get("project_id", "")

PROJECT_DIR = PROJECTS_DIR / pid
if not pid or not (PROJECT_DIR / "project.json").exists():
    raise NotReady(f"Project '{pid}' was not found. Run 01_drive_and_upload first.")

project = json.loads((PROJECT_DIR / "project.json").read_text(encoding="utf-8"))
info = project["source"]

if project.get("stages", {}).get("02_media_inspection") != "completed":
    raise NotReady("Notebook 02 did not finish for this project. Run 02_media_inspection first.")

manifest_path = PROJECT_DIR / "analysis" / "media_manifest.json"
if not manifest_path.exists():
    raise NotReady("media_manifest.json is missing. Run 02_media_inspection again.")
manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

audio_info = manifest.get("extracted_audio")
if not audio_info:
    raise NotReady("The media manifest has no extracted audio. The video may have no audio track, "
                   "or EXTRACT_AUDIO was False in notebook 02.")
audio_drive = PROJECT_DIR / audio_info["path"]
if not audio_drive.exists():
    raise NotReady("The audio file is missing in Drive. Run 02_media_inspection again with FORCE_REDO = True.")

def save_project():
    project["updated_at"] = utc_now()
    save_json_atomic(PROJECT_DIR / "project.json", project)

print("This notebook will process:")
print("  Project :", pid)
print("  Name    :", project.get("project_name"))
print("  Movie   :", project.get("movie_title"))
print("  File    :", info["original_name"])
print("  Audio   :", f"{audio_info['path']}  ({fmt_time(audio_info['duration_seconds'] or 0)})")
print("  Rights  :", project["rights"]["basis"])
print("\nIf this is NOT the video you want, stop here and run notebook 01 for the right one.\n")
record("Project loaded", True, pid)

# The scene index (notebook 03) is optional here. Step 6 uses it.
scenes = None
scene_index_path = PROJECT_DIR / "scenes" / "scene_index.json"
st03 = project.get("stages", {}).get("03_scene_detection")
if scene_index_path.exists() and st03 in ("completed", "needs_review"):
    scenes = json.loads(scene_index_path.read_text(encoding="utf-8"))["scenes"]
    record("Scene index found", True, f"{len(scenes)} scenes (notebook 03: {st03})")
else:
    warn("No scene index yet (notebook 03). The transcript will still be made, but Step 6 (dialogue per scene) "
         "will be skipped. Run notebook 03, then run this notebook again. It will not transcribe again.")

# Former notebook cell 8
code_, out, err = 0, "", ""
if code_ != 0:
    print((out + err)[-1500:])

import faster_whisper
from faster_whisper.vad import get_speech_timestamps, VadOptions
record("Speech tools ready", True, f"faster-whisper {faster_whisper.__version__}")

HAS_GPU = run(["nvidia-smi", "-L"])[0] == 0
if HAS_GPU:
    gpu_name = run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"])[1].strip()
    cuda_loaded = preload_cuda_libs()
    record("GPU available", True, f"{gpu_name}; CUDA libraries loaded: {len(cuda_loaded)}")
else:
    warn("No GPU found. Speech recognition will be very slow. Use Runtime → Change runtime type → T4 GPU, "
         "then run this notebook again.")

audio_local = Path(os.environ["STUDIO_DATA"])/"work" / pid / "analysis" / "audio_16k_mono.wav"
if audio_local.exists() and audio_local.stat().st_size == audio_drive.stat().st_size:
    record("Audio on the Colab disk", True, "already there")
else:
    copy_file_safe(audio_drive, audio_local)
    ok = audio_local.stat().st_size == audio_drive.stat().st_size
    record("Audio on the Colab disk", ok, f"{audio_local.stat().st_size / 1e6:,.1f} MB" if ok else "copy is not complete")
    if not ok:
        raise NotReady("The audio copy is not complete. Run this cell again.")

# Former notebook cell 10
tdir = PROJECT_DIR / "transcripts"
chunks_dir = tdir / "chunks"
chunks_dir.mkdir(parents=True, exist_ok=True)

audio = read_wav_float(audio_local)
audio_seconds = len(audio) / SR
print(f"Audio: {fmt_time(audio_seconds)}  ({audio_seconds:.1f} s)")

params = {
    "model_size": MODEL_SIZE,
    "hotwords": HOTWORDS.strip(),
    "timing": "word-times-v2",    # pieces made by an older version of this notebook (no word times) are not reused
    "beam_size": BEAM_SIZE, "use_vad": USE_VAD,
    "vad_min_silence_ms": VAD_MIN_SILENCE_MS, "chunk_minutes": CHUNK_MINUTES,
    "source_sha256": info["sha256"], "audio_stream": manifest.get("selected_audio_stream"),
}
run_key = hashlib.sha1(json.dumps(params, sort_keys=True).encode()).hexdigest()[:16]
plan_path = tdir / "_plan.json"

def find_speech():
    found = get_speech_timestamps(audio, VadOptions(min_silence_duration_ms=VAD_MIN_SILENCE_MS, speech_pad_ms=100))
    return [(d["start"] / SR, d["end"] / SR) for d in found]

plan = None
if plan_path.exists() and not FORCE_REDO:
    try:
        cand = json.loads(plan_path.read_text(encoding="utf-8"))
        if cand.get("key") == run_key:
            plan = cand
    except json.JSONDecodeError:
        plan = None
    if plan and SPOKEN_LANGUAGE and plan.get("language") and plan["language"] != SPOKEN_LANGUAGE:
        print(f"SPOKEN_LANGUAGE is '{SPOKEN_LANGUAGE}', but the saved text is in '{plan['language']}'. It will be made again.")
        plan = None

if plan:
    changed = False
    if SPOKEN_LANGUAGE and plan.get("language_set_by") != "you":
        plan.update(language=SPOKEN_LANGUAGE, language_set_by="you", language_probability=None)
        changed = True
    if "sample_windows" not in plan:
        print("Preparing sample windows for the language check ...")
        plan["sample_windows"] = pick_sample_windows(find_speech())
        changed = True
    if changed:
        save_json_atomic(plan_path, plan)
    record("Speech plan ready", True, f"{len(plan['chunks'])} piece(s), loaded from the saved plan")
else:
    old_files = list(chunks_dir.glob("chunk_*.json")) + ([plan_path] if plan_path.exists() else [])
    if old_files:
        print(f"Settings changed, FORCE_REDO, or a new version of this notebook: removing {len(old_files)} old file(s).")
        for f in old_files:
            f.unlink(missing_ok=True)

    t0 = time.time()
    print("Looking for speech ...")
    speech = find_speech()

    if speech:
        pieces, forced = plan_chunks(speech, audio_seconds, CHUNK_MINUTES * 60, VAD_MIN_SILENCE_MS / 1000)
    else:
        pieces, forced = [(0.0, round(audio_seconds, 3))], 0
        warn("No speech was found in this audio (music only, or a silent film?). The transcript will be empty.")

    chunks = []
    for n, (a, b) in enumerate(pieces, 1):
        sp = sum(max(0.0, min(b, e) - max(a, s)) for s, e in speech)
        chunks.append({"chunk_id": n, "start": a, "end": b, "speech_seconds": round(sp, 1), "has_speech": sp > 0.5})

    plan = {
        "key": run_key, "params": params, "created_at": utc_now(), "audio_seconds": round(audio_seconds, 3),
        "speech_seconds_total": round(sum(e - s for s, e in speech), 1), "forced_cuts": forced,
        "language": SPOKEN_LANGUAGE, "language_set_by": "you" if SPOKEN_LANGUAGE else None,
        "language_probability": None, "language_top": None,
        "sample_windows": pick_sample_windows(speech), "chunks": chunks,
    }
    save_json_atomic(plan_path, plan)
    record("Speech plan ready", True,
           f"{len(chunks)} piece(s), speech about {fmt_time(plan['speech_seconds_total'])}, found in {time.time() - t0:.0f} s")
    if forced:
        warn(f"{forced} cut(s) were placed inside speech, because no pause was found nearby. "
             "A sentence at those cuts may be split in two.")

def chunk_path(n):
    return chunks_dir / f"chunk_{n:03d}.json"

def piece_state(c):
    """'done', 'weak' (made by a smaller model than MODEL_SIZE), or 'missing' (not made, damaged, or another language)."""
    p = chunk_path(c["chunk_id"])
    if not p.exists():
        return "missing"
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return "missing"
    if d.get("key") != run_key:
        return "missing"
    if plan.get("language") and d.get("language") not in (None, plan["language"]):
        return "missing"
    if d.get("model") and d["model"] != MODEL_SIZE:
        return "weak"
    return "done"

print()
labels = {"done": "done", "missing": "to do", "weak": "redo (made by a smaller model)"}
for c in plan["chunks"]:
    print(f"  piece {c['chunk_id']:>2}: {fmt_time(c['start'])} – {fmt_time(c['end'])}   speech {c['speech_seconds']:>6.1f} s   {labels[piece_state(c)]}")

# Former notebook cell 12
SMALL_MODELS = ("tiny", "tiny.en", "base", "base.en", "small", "small.en")

def load_model(size):
    """Load the model on the GPU. A tiny test run shows a missing GPU library now, not in the middle of the movie.
    With a GPU we never fall back to the CPU. Without a GPU we use the CPU with a small model."""
    from faster_whisper import WhisperModel
    cpu_name = size if size in SMALL_MODELS else CPU_FALLBACK_MODEL
    attempts = ([("cuda", "float16", size), ("cuda", "int8_float16", size)] if HAS_GPU else [("cpu", "int8", cpu_name)])
    for device, ctype, name in attempts:
        try:
            t0 = time.time()
            print(f"Loading {name} on {device} ({ctype}) ... the first time, this downloads the model.")
            m = WhisperModel(name, device=device, compute_type=ctype)
            list(m.transcribe(np.zeros(SR, dtype=np.float32), beam_size=1)[0])     # tiny test run
            return m, {"requested": size, "model": name, "device": device, "compute_type": ctype,
                       "load_seconds": round(time.time() - t0, 1)}
        except Exception as e:
            print(f"  ✖ {device}/{ctype}/{name}: {type(e).__name__}: {str(e)[:160]}")
    return None, None

VAD_PARAMS = {"min_silence_duration_ms": VAD_MIN_SILENCE_MS}

def check_language():
    """Ask Whisper for the language of every sample window. Returns the languages ranked by their average
    probability, and the top language of each window."""
    votes, total, used = [], {}, 0
    for a, b in plan.get("sample_windows") or []:
        piece = audio[int(a * SR):int(min(b, audio_seconds) * SR)]
        try:
            lg, pr, allp = whisper_model.detect_language(piece, vad_filter=True, vad_parameters=VAD_PARAMS,
                                                         language_detection_segments=1)
        except Exception:
            continue      # for example: no speech found in this window
        used += 1
        votes.append(lg)
        for l, p in allp:
            total[l] = total.get(l, 0.0) + float(p)
    ranked = sorted(((l, p / used) for l, p in total.items()), key=lambda x: -x[1]) if used else []
    return ranked, votes

def show_candidates(langs):
    """Transcribe the same 60 seconds in each candidate language, so you can see which one is right."""
    wins = plan.get("sample_windows") or []
    if not wins:
        return
    a = wins[len(wins) // 2][0]
    b = min(a + 60.0, audio_seconds)
    piece = audio[int(a * SR):int(b * SR)]
    print(f"\nWhat each language gives for the same {b - a:.0f} seconds of the movie (from {fmt_time(a)}):")
    for lg in langs:
        gen, _ = whisper_model.transcribe(piece, language=lg, beam_size=1, vad_filter=True, vad_parameters=VAD_PARAMS,
                                          condition_on_previous_text=False)
        texts = [s.text.strip() for s in gen][:5]
        print(f"\n  [{lg}]")
        for t in texts:
            print("    " + t)
        if not texts:
            print("    (nothing)")

def language_gate():
    """Decide the language before the long work. Stops when it is not certain."""
    if plan.get("language_set_by") == "you":
        print(f"Language: {plan['language']} (set by you)")
        return
    if plan.get("language"):                                   # found earlier
        prob = plan.get("language_probability") or 0.0
        if prob >= LANGUAGE_CERTAINTY_NEEDED or ACCEPT_UNSURE_LANGUAGE:
            print(f"Language: {plan['language']} (certainty {prob:.0%}, found earlier)")
            return
        guess, top = plan["language"], [l for l, p in (plan.get("language_top") or [])][:3] or [plan["language"]]
    else:
        if not plan.get("sample_windows"):
            return                                             # no samples: the first piece with speech decides
        ranked, votes = check_language()
        if not ranked:
            return
        guess, prob = ranked[0]
        top = [l for l, p in ranked[:3]]
        top_prob = [[l, round(p, 3)] for l, p in ranked[:3]]
        print(f"Language check on {len(votes)} sample(s): {top_prob}")
        print(f"Best language of each sample: {votes}")
        if prob >= LANGUAGE_CERTAINTY_NEEDED or ACCEPT_UNSURE_LANGUAGE:
            plan.update(language=guess, language_probability=round(prob, 3), language_top=top_prob,
                        language_set_by="automatic", language_votes=votes)
            save_json_atomic(plan_path, plan)
            print(f"Language: {guess} (certainty {prob:.0%})")
            return
        plan.update(language_top=top_prob, language_votes=votes)
        save_json_atomic(plan_path, plan)
    show_candidates(top)
    raise NotReady(
        f"The language is not certain (best guess: {guess}, {prob:.0%}). Read what each language gives above. "
        f"Then set SPOKEN_LANGUAGE in Settings (for example \"{top[0]}\") and run again. "
        "If you are happy with the best guess, set ACCEPT_UNSURE_LANGUAGE = True instead.")

failed = []
total_pieces = len(plan["chunks"])
todo = [c for c in plan["chunks"] if piece_state(c) != "done"]

if not todo:
    record("Speech transcribed", True, f"all {total_pieces} piece(s) already done, skipped")
else:
    redo = [c["chunk_id"] for c in todo if piece_state(c) == "weak"]
    if redo:
        print(f"Piece(s) {redo} were made by a smaller model earlier. They will be made again.")
    needs_model = any((not USE_VAD) or c["has_speech"] for c in todo)
    if not needs_model:
        whisper_model, whisper_info = None, {"requested": MODEL_SIZE, "model": None, "device": None}
        print("No speech in the remaining piece(s), so the Whisper model is not needed.")
    else:
        if globals().get("whisper_model") is not None and globals().get("whisper_info", {}).get("requested") == MODEL_SIZE:
            print("Whisper model is already loaded.")
        else:
            whisper_model, whisper_info = load_model(MODEL_SIZE)
            if whisper_model is None:
                raise NotReady("The Whisper model could not be loaded on the GPU. Read the ✖ lines above. "
                               "Try Runtime → Restart session, then Run all. If it still fails, send me the ✖ lines.")
            if whisper_info["device"] == "cpu":
                warn("No GPU found, so the CPU is used. This is very slow.")
            if whisper_info["model"] != MODEL_SIZE:
                warn(f"Using the smaller model '{whisper_info['model']}' instead of '{MODEL_SIZE}'. Quality will be lower. "
                     "Run this step again on a GPU runtime to make those pieces again.")
            record("Whisper model loaded", True,
                   f"{whisper_info['model']} on {whisper_info['device']} ({whisper_info['compute_type']}), {whisper_info['load_seconds']} s")
        if whisper_info["model"] != MODEL_SIZE:
            todo = [c for c in todo if piece_state(c) == "missing"]     # a smaller model must not replace better pieces
        language_gate()

    lang = plan.get("language")
    todo_audio = sum(c["end"] - c["start"] for c in todo)
    done_audio, t_loop = 0.0, time.time()
    print(f"\n{len(todo)} piece(s) to do ({fmt_time(todo_audio)} of audio).")

    for c in todo:
        n, a, b = c["chunk_id"], c["start"], c["end"]
        try:
            t0 = time.time()
            segs = []
            if USE_VAD and not c["has_speech"]:
                print(f"  piece {n}: no speech, skipped")
            else:
                piece = audio[int(a * SR):int(b * SR)]
                gen, tinfo = whisper_model.transcribe(
                    piece, language=lang, task="transcribe", beam_size=BEAM_SIZE,
                    vad_filter=USE_VAD, vad_parameters=VAD_PARAMS,
                    condition_on_previous_text=False,          # this stops most repeating loops
                    word_timestamps=True,                      # word times let Step 5 cut long lines at their pauses
                    hotwords=HOTWORDS.strip() or None, language_detection_segments=3,
                )
                for s in gen:
                    d = seg_to_dict(s, a)
                    d["start"], d["end"] = min(d["start"], round(b, 3)), min(d["end"], round(b, 3))
                    segs.append(d)
                    print(f"\r  piece {n}: {len(segs)} lines, now at {fmt_time(d['end'])} of {fmt_time(b)}", end="")
                print()
                if lang is None:       # only when there were no sample windows: the first piece with speech decides
                    lang = tinfo.language
                    plan["language"], plan["language_set_by"] = lang, "automatic"
                    plan["language_probability"] = round(float(tinfo.language_probability), 3)
                    try:
                        top = sorted(tinfo.all_language_probs or [], key=lambda x: -x[1])[:3]
                        plan["language_top"] = [[l, round(float(p), 3)] for l, p in top]
                    except Exception:
                        plan["language_top"] = None
                    save_json_atomic(plan_path, plan)
                    print(f"  Language found: {lang} (certainty {plan['language_probability']:.0%})")
            decode_s = time.time() - t0
            save_json_atomic(chunk_path(n), {
                "key": run_key, "chunk_id": n, "start": a, "end": b, "language": lang,
                "model": whisper_info["model"], "device": whisper_info["device"],
                "decode_seconds": round(decode_s, 1), "saved_at": utc_now(), "segments": segs,
            })
        except Exception as e:
            failed.append(n)
            print(f"\n  ✖ piece {n} failed: {type(e).__name__}: {str(e)[:200]}")
            continue
        done_audio += b - a
        speed = done_audio / max(time.time() - t_loop, 1e-6)
        eta = (todo_audio - done_audio) / speed
        print(f"✔ piece {n}/{total_pieces} ({fmt_time(a)}–{fmt_time(b)}): {len(segs)} lines in {decode_s:.0f} s   "
              f"speed {speed:.1f}x real time, about {fmt_time(eta)} left")

    if failed:
        record("Speech transcribed", False, f"piece(s) {failed} failed")
        raise NotReady(f"Piece(s) {failed} failed. Run this cell again to retry only those. "
                       "If it keeps failing, read the ✖ message above.")
    record("Speech transcribed", True, f"{len(todo)} piece(s) done in {fmt_time(time.time() - t_loop)}, language: {lang or 'none found'}")

if plan.get("language_probability") is not None and plan["language_probability"] < 0.7 and plan.get("language_set_by") != "you":
    warn(f"The language was found with low certainty ({plan['language_probability']:.0%}, top choices: {plan.get('language_top')}). "
         "If it is wrong, set SPOKEN_LANGUAGE in Settings and run again.")

# Former notebook cell 14
raw, models_used, missing = [], set(), []
for c in plan["chunks"]:
    if piece_state(c) == "missing":
        missing.append(c["chunk_id"])
        continue
    d = json.loads(chunk_path(c["chunk_id"]).read_text(encoding="utf-8"))
    raw.extend(d["segments"])
    if d.get("model"):
        models_used.add(f"{d['model']}/{d['device']}")
if missing:
    raise NotReady(f"Piece(s) {missing} are missing. Run Step 4 again.")

raw.sort(key=lambda s: (s["start"], s["end"]))
n_before = len(raw)
raw = split_segments(raw)
lines_cut = len(raw) - n_before
kept, removed = clean_segments(raw)
segments = [{"id": i, **s} for i, s in enumerate(kept, 1)]
if not WORD_TIMESTAMPS:
    for s in segments + removed:
        s.pop("words", None)       # the word times stay in the piece files; transcript.json is smaller without them

flagged = [s for s in segments if s["flags"]]
speech_sec = sum(max(0.0, s["end"] - s["start"]) for s in segments)
words = sum(len(s["text"].split()) for s in segments)
overlaps = sum(1 for p, q in zip(segments, segments[1:]) if q["start"] < p["end"] - 0.5)
stats = {
    "lines": len(segments), "removed_lines": len(removed), "flagged_lines": len(flagged), "lines_cut_at_pauses": lines_cut,
    "words": words, "speech_seconds": round(speech_sec, 1),
    "speech_percent_of_audio": round(100 * speech_sec / audio_seconds, 1) if audio_seconds else 0,
    "words_per_minute_of_speech": round(words / (speech_sec / 60), 1) if speech_sec else 0,
    "mean_confidence_logprob": round(statistics.mean(s["avg_logprob"] for s in segments), 3) if segments else None,
}
language = {"code": plan.get("language"), "probability": plan.get("language_probability"),
            "top_choices": plan.get("language_top"), "set_by": plan.get("language_set_by") or "automatic",
            "sample_votes": plan.get("language_votes")}
lang_note = (f"certainty {language['probability']:.0%}" if language["probability"] is not None
             else ("set by you" if language["set_by"] == "you" else "automatic"))

def save_transcript():
    """Save transcript.json and transcript.srt. Step 6 saves them again with the scene numbers added."""
    save_json_atomic(tdir / "transcript.json", {
        "transcript_version": 1, "created_at": utc_now(), "project_id": pid,
        "audio_seconds": round(audio_seconds, 3), "language": language,
        "models_used": sorted(models_used), "settings": {**params, "spoken_language": SPOKEN_LANGUAGE}, "stats": stats,
        "segments": segments, "removed_segments": removed,
    })
    write_srt(tdir / "transcript.srt", segments)

save_transcript()
back = json.loads((tdir / "transcript.json").read_text(encoding="utf-8"))
record("Transcript saved", len(back["segments"]) == len(segments), "transcripts/transcript.json + .srt")
print(f"\nLines kept: {stats['lines']}   removed: {stats['removed_lines']}   not sure (flagged): {stats['flagged_lines']}   "
      f"(long lines cut at pauses: {lines_cut})")
print(f"Words: {stats['words']}   speech: {fmt_time(stats['speech_seconds'])} ({stats['speech_percent_of_audio']}% of the audio)")

if not segments:
    warn("The transcript is empty. If you expect speech, check the audio (Step 7 of notebook 02) and the language setting.")
if segments and len(flagged) / len(segments) > 0.15:
    warn(f"{len(flagged)} of {len(segments)} lines are flagged as uncertain. Possible reasons: loud music, a language that "
         "Whisper finds hard, or a wrong SPOKEN_LANGUAGE. Listen to some lines in Step 7.")
if segments and len(removed) > max(5, 0.3 * len(segments)):
    warn(f"{len(removed)} lines were removed (many compared to {len(segments)} kept). Check the removed list in Step 7.")
if overlaps:
    warn(f"{overlaps} line(s) start more than 0.5 s before the previous line ends. Their times may be a little off.")
if len(models_used) > 1:
    warn(f"The pieces were made by different models ({', '.join(sorted(models_used))}), so the quality is uneven. "
         "Fix the GPU, then run Step 4 again: pieces made by a smaller model are made again.")
if speech_sec > 300 and 0 < stats["words_per_minute_of_speech"] < 70:
    warn(f"Only {stats['words_per_minute_of_speech']} words per minute of speech (normal talking is about 120–170). "
         "The speech finder may be counting singing or loud music as speech, or Whisper is missing many words.")

# Former notebook cell 16
scene_dialogue = None
if scenes:
    assign_scenes(segments, scenes)
    scene_dialogue = build_scene_dialogue(segments, scenes)
    with_dialogue = sum(1 for d in scene_dialogue if d["has_dialogue"])
    save_json_atomic(tdir / "scene_dialogue.json", {
        "version": 1, "created_at": utc_now(), "project_id": pid, "language": language["code"],
        "scene_count": len(scenes), "scenes_with_dialogue": with_dialogue, "scenes": scene_dialogue,
    })
    record("Dialogue connected to scenes", True, f"{with_dialogue} of {len(scenes)} scenes have dialogue → transcripts/scene_dialogue.json")
else:
    record("Dialogue connected to scenes", True, "skipped: no scene index yet (run notebook 03, then this notebook again)")

save_transcript()   # again, now with the scene numbers

# A text file that is easy to read
scene_by_id = {sc["scene_id"]: sc for sc in (scenes or [])}
lines, current = [], None
for s in segments:
    if scenes and s["scene_id"] != current:
        current = s["scene_id"]
        sc = scene_by_id[current]
        lines += ["", f"--- Scene #{current}   {sc['start_timecode'][:8]} – {sc['end_timecode'][:8]} ---"]
    lines.append(f"[{tc(s['start'])[:8]}] {s['text']}" + ("   (?)" if s["flags"] else ""))
header = [f"Transcript: {project['movie_title']}   (language: {language['code'] or 'unknown'})",
          "(?) = Whisper was not sure about this line"]
write_text_atomic(tdir / "transcript.txt", "\n".join(header + lines) + "\n")
record("Readable transcript saved", (tdir / "transcript.txt").exists(), "transcripts/transcript.txt")

# Former notebook cell 18
from IPython.display import Image as IPImage, Audio, display
from PIL import Image, ImageDraw

print(f"Language: {language['code'] or 'none found'}  ({lang_note})" + (f"   top choices: {language['top_choices']}" if language["top_choices"] else ""))
print(f"Model: {', '.join(sorted(models_used)) or 'none'}")
print(f"Lines kept: {stats['lines']}   removed: {stats['removed_lines']}   flagged: {stats['flagged_lines']}   "
      f"words per minute of speech: {stats['words_per_minute_of_speech']}")

print("\nFirst lines:")
for s in segments[:8]:
    print(f"  [{tc(s['start'])[:8]}] {s['text']}")
if flagged:
    print("\nLeast sure lines (check these first):")
    for s in sorted(flagged, key=lambda s: s["avg_logprob"])[:6]:
        print(f"  [{tc(s['start'])[:8]}] {s['text'][:90]}   {s['flags']}")
if removed:
    print("\nRemoved lines (first 6):")
    for r in removed[:6]:
        print(f"  [{tc(r['start'])[:8]}] {r['text'][:70]!r}  → {r['removed_because']}")

# ── Speech timeline picture ──
font = get_font(14)
row_sec = 600 if audio_seconds > 600 else max(10, int(np.ceil(audio_seconds / 10.0)) * 10)
W, ROW_H, PAD, LABEL_W, TOP = 1400, 34, 8, 80, 26
n_rows = max(1, int(np.ceil(audio_seconds / row_sec)))
img = Image.new("RGB", (LABEL_W + W + 12, TOP + n_rows * (ROW_H + PAD)), (20, 20, 20))
dr = ImageDraw.Draw(img)

def row_y(r):
    return TOP + r * (ROW_H + PAD)

def draw_span(t0, t1, color, y_off, h):
    first = min(int(t0 // row_sec), n_rows - 1)
    last = min(max(int(min(t1, audio_seconds - 1e-6) // row_sec), first), n_rows - 1)
    for r in range(first, last + 1):
        a = max(t0, r * row_sec) - r * row_sec
        b = min(t1, (r + 1) * row_sec) - r * row_sec
        x0 = LABEL_W + int(a / row_sec * W)
        x1 = max(LABEL_W + int(b / row_sec * W), x0 + 1)
        dr.rectangle([x0, row_y(r) + y_off, x1, row_y(r) + y_off + h], fill=color)

for r in range(n_rows):
    dr.rectangle([LABEL_W, row_y(r), LABEL_W + W, row_y(r) + ROW_H], fill=(45, 45, 45))
    dr.text((6, row_y(r) + 9), fmt_time(r * row_sec), fill=(220, 220, 220), font=font)
for sc in (scenes or []):
    draw_span(sc["start_seconds"], sc["start_seconds"] + 0.001, (110, 110, 110), 0, ROW_H)
for r_ in removed:
    draw_span(r_["start"], r_["end"], (220, 80, 80), ROW_H - 9, 8)
for s in segments:
    draw_span(s["start"], s["end"], (230, 190, 60) if s["flags"] else (70, 190, 110), 4, ROW_H - 16)
dr.text((LABEL_W, 4), "green = speech kept    yellow = not sure    red (bottom) = removed    grey line = scene cut", fill=(220, 220, 220), font=font)

work_tr = Path(os.environ["STUDIO_DATA"])/"work" / pid / "transcripts"
work_tr.mkdir(parents=True, exist_ok=True)
timeline_local = work_tr / "speech_timeline.jpg"
img.save(timeline_local, quality=88)
copy_file_safe(timeline_local, tdir / "speech_timeline.jpg")
record("Speech timeline picture saved", (tdir / "speech_timeline.jpg").exists(), "transcripts/speech_timeline.jpg")
discard_display(IPImage(str(timeline_local)))

# ── Listen to a few lines ──
pool = [s for s in segments if s["end"] - s["start"] >= 1.0]
if pool and SPOT_CHECK_COUNT > 0:
    rng = random.Random(7)
    picks = sorted(rng.sample(pool, min(SPOT_CHECK_COUNT, len(pool))), key=lambda s: s["start"])
    print("\nListen and compare. Does the text match what you hear?")
    for s in picks:
        a = max(0.0, s["start"] - 1.0)
        b = min(audio_seconds, a + min(30.0, max(SPOT_CHECK_SECONDS, s["end"] - s["start"] + 2.0)))
        print(f"\n[{tc(s['start'])[:8]}]  Whisper heard: {s['text']}")
        discard_display(Audio(audio[int(a * SR):int(b * SR)], rate=SR))
else:
    print("\nNo lines to listen to.")

# Former notebook cell 20
all_ok = all(r["ok"] for r in RESULTS.values())
status = "completed" if all_ok else "needs_review"

project["transcripts"] = {
    "transcript": "transcripts/transcript.json", "srt": "transcripts/transcript.srt",
    "readable": "transcripts/transcript.txt",
    "scene_dialogue": "transcripts/scene_dialogue.json" if scene_dialogue else None,
    "language": language["code"], "line_count": len(segments), "models": sorted(models_used),
}
project["stages"]["04_speech_recognition"] = status
save_project()

cp = save_checkpoint(PROJECT_DIR / "checkpoints", "04_speech_recognition", status, {
    "language": language, "stats": stats, "pieces": len(plan["chunks"]), "models": sorted(models_used),
    "warnings": WARNINGS, "checks": RESULTS,
})
back = json.loads(cp.read_text(encoding="utf-8"))
record("Checkpoint write/read", back["status"] == status, cp.name)

print("\n" + "=" * 50)
print("TRANSCRIPT SUMMARY")
print("=" * 50)
print(f"Project   : {pid}")
print(f"Movie     : {project['movie_title']}   ({fmt_time(audio_seconds)})")
print(f"Language  : {language['code'] or 'none found'}  ({lang_note})")
print(f"Model     : {', '.join(sorted(models_used)) or 'none'}")
print(f"Lines     : {stats['lines']} kept, {stats['removed_lines']} removed, {stats['flagged_lines']} flagged   |   words: {stats['words']}")
print(f"Speech    : {fmt_time(stats['speech_seconds'])} ({stats['speech_percent_of_audio']}% of the audio)")
if scene_dialogue:
    print(f"Scenes    : {sum(1 for d in scene_dialogue if d['has_dialogue'])} of {len(scene_dialogue)} have dialogue")
print("Files     : transcripts/transcript.json, transcript.srt, transcript.txt, scene_dialogue.json, speech_timeline.jpg")
print()
for name, r in RESULTS.items():
    print(("✅ " if r["ok"] else "❌ ") + name)
if WARNINGS:
    print("\nWarnings:")
    for w_ in WARNINGS:
        print("  ⚠️  " + w_)

if all(r["ok"] for r in RESULTS.values()):
    print("\nAll checks passed.")
    print("Before you continue: did the text match what you heard in Step 7? If not, fix that first.")
    print("Next: 05_gemini_movie_analysis.ipynb")
else:
    print("\nSome checks failed. Fix the ❌ items above, then run the notebook again.")
