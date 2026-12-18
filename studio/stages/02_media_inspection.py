# Ported from the supplied notebook: 02_media_inspection(1).ipynb
import os, json
from pathlib import Path
SETTINGS = json.loads((Path(os.environ["STUDIO_DATA"])/"Projects"/os.environ["STUDIO_PROJECT"]/"settings.json").read_text(encoding="utf-8"))
def discard_display(*args, **kwargs): pass

# Former notebook cell 2
PROJECT_ID = ""               # leave empty to use the current project (the last one made by notebook 01)
AUDIO_STREAM = None           # None = pick automatically. Or use a stream number from the audio list in Step 3.
EXTRACT_AUDIO = True          # make the 16 kHz mono WAV for speech recognition
SHOW_PREVIEW_FRAMES = True    # show 3 frames from the video (start, middle, end)
FULL_DECODE_CHECK = False     # True = decode the WHOLE video to find broken parts (slow for long movies)
FORCE_REDO = False            # True = do the audio extraction again even if it exists

DRIVE_ROOT_NAME = "AI_Movie_Studio"
print("Settings ready.")
PROJECT_ID = os.environ["STUDIO_PROJECT"]
DRIVE_ROOT_NAME = Path(os.environ["STUDIO_DATA"]).name


# Former notebook cell 4
import json, os, re, shutil, hashlib, datetime, subprocess, time
from pathlib import Path

RESULTS = {}
WARNINGS = []
CHUNK = 8 * 1024 * 1024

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

STATES = ("pending", "running", "completed", "failed", "cancelled", "needs_review")

def save_checkpoint(folder, stage, status, details=None):
    assert status in STATES, f"status must be one of {STATES}"
    return save_json_atomic(Path(folder) / f"checkpoint_{stage}.json", {
        "stage": stage, "status": status, "saved_at": utc_now(), "details": details or {},
    })

def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
    return h.hexdigest()

def copy_with_hash(src, dst):
    """Copy in chunks, return the SHA-256 of what was read. Uses a .part file first."""
    src, dst = Path(src), Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + ".part")
    total, done, h = src.stat().st_size, 0, hashlib.sha256()
    with open(src, "rb") as fin, open(part, "wb") as fout:
        while chunk := fin.read(CHUNK):
            h.update(chunk)
            fout.write(chunk)
            done += len(chunk)
            print(f"\r  copied {done / 1e6:,.0f} / {total / 1e6:,.0f} MB", end="")
        fout.flush()
        os.fsync(fout.fileno())
    print()
    part.replace(dst)
    return h.hexdigest()

def copy_file_safe(src, dst):
    """Copy a smaller file using a .part file, so a half-copied file never has the final name."""
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + ".part")
    shutil.copyfile(src, part)
    part.replace(dst)

def fmt_time(seconds):
    if seconds is None:
        return "unknown"
    s = int(round(seconds))
    return f"{s // 3600}:{(s % 3600) // 60:02d}:{s % 60:02d}"

def to_int(x):
    try:
        return int(x)
    except (TypeError, ValueError):
        return None

def to_float(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None

def parse_fraction(s):
    try:
        a, b = str(s).split("/")
        return float(a) / float(b) if float(b) else None
    except (ValueError, ZeroDivisionError):
        return to_float(s)

def aspect_label(w, h):
    if not w or not h:
        return "unknown"
    r = w / h
    for label, val in (("16:9", 16 / 9), ("9:16", 9 / 16), ("4:3", 4 / 3), ("1:1", 1.0), ("21:9", 21 / 9)):
        if abs(r - val) < 0.03 * val:
            return label
    return f"{r:.2f}:1"

def summarize_probe(probe):
    """Turn the raw FFprobe JSON into a small, clean dictionary."""
    fmt = probe.get("format", {})
    streams = probe.get("streams", [])
    vids = [s for s in streams if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")]
    auds = [s for s in streams if s.get("codec_type") == "audio"]
    subs = [s for s in streams if s.get("codec_type") == "subtitle"]

    video = None
    if vids:
        v = vids[0]
        rot = 0
        for sd in v.get("side_data_list", []) or []:
            if "rotation" in sd:
                rot = int(round(float(sd["rotation"]))) % 360
        if not rot and v.get("tags", {}).get("rotate"):
            rot = to_int(v["tags"]["rotate"]) or 0
        w, h = to_int(v.get("width")), to_int(v.get("height"))
        dw, dh = (h, w) if rot in (90, 270) else (w, h)
        fps_avg, fps_r = parse_fraction(v.get("avg_frame_rate")), parse_fraction(v.get("r_frame_rate"))
        video = {
            "stream_index": v.get("index"), "codec": v.get("codec_name"), "profile": v.get("profile"),
            "width": w, "height": h, "rotation": rot, "display_width": dw, "display_height": dh,
            "aspect_ratio": aspect_label(dw, dh), "pix_fmt": v.get("pix_fmt"),
            "fps": round(fps_avg, 3) if fps_avg else None,
            "fps_nominal": round(fps_r, 3) if fps_r else None,
            "bit_rate": to_int(v.get("bit_rate")), "field_order": v.get("field_order"),
        }

    audio = [{
        "stream_index": s.get("index"), "codec": s.get("codec_name"), "channels": s.get("channels"),
        "channel_layout": s.get("channel_layout"), "sample_rate": to_int(s.get("sample_rate")),
        "language": (s.get("tags") or {}).get("language"), "title": (s.get("tags") or {}).get("title"),
        "default": bool((s.get("disposition") or {}).get("default")),
    } for s in auds]

    subtitles = [{
        "stream_index": s.get("index"), "codec": s.get("codec_name"),
        "language": (s.get("tags") or {}).get("language"), "title": (s.get("tags") or {}).get("title"),
    } for s in subs]

    duration = to_float(fmt.get("duration"))
    if duration is None and vids:
        duration = to_float(vids[0].get("duration"))

    return {
        "container": fmt.get("format_name"), "container_long": fmt.get("format_long_name"),
        "duration_seconds": duration, "size_bytes": to_int(fmt.get("size")),
        "bit_rate": to_int(fmt.get("bit_rate")), "chapters": len(probe.get("chapters", [])),
        "video": video, "audio_streams": audio, "subtitle_streams": subtitles,
    }

print("Helpers ready.")

# Former notebook cell 6


DRIVE_BASE = Path(os.environ["STUDIO_DATA"]).parent
ROOT = DRIVE_BASE / DRIVE_ROOT_NAME
PROJECTS_DIR = ROOT / "Projects"
CURRENT = ROOT / "Config" / "current_project.json"

pid = PROJECT_ID.strip()
if not pid:
    if not CURRENT.exists():
        raise NotReady("No current project found. Run 01_drive_and_upload first.")
    pid = json.loads(CURRENT.read_text(encoding="utf-8")).get("project_id", "")

PROJECT_DIR = PROJECTS_DIR / pid
if not pid or not (PROJECT_DIR / "project.json").exists():
    raise NotReady(f"Project '{pid}' was not found. Run 01_drive_and_upload first.")

project = json.loads((PROJECT_DIR / "project.json").read_text(encoding="utf-8"))
info = project["source"]

if project.get("stages", {}).get("01_drive_and_upload") != "completed" or not info.get("verified"):
    raise NotReady("Notebook 01 did not finish for this project. Run 01_drive_and_upload again.")

def save_project():
    project["updated_at"] = utc_now()
    save_json_atomic(PROJECT_DIR / "project.json", project)

print("This notebook will inspect:")
print("  Project :", pid)
print("  Name    :", project.get("project_name"))
print("  Movie   :", project.get("movie_title"))
print("  File    :", info["original_name"])
print("  Rights  :", project["rights"]["basis"])
print("\nIf this is NOT the video you want, stop here and run notebook 01 for the right one.\n")
record("Project loaded", True, pid)

# Former notebook cell 8
if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
    raise NotReady("Install FFmpeg and FFprobe before processing (included in Docker image).")
record("FFmpeg and FFprobe ready", shutil.which("ffmpeg") and shutil.which("ffprobe"))

drive_src = PROJECT_DIR / "source" / Path(info["project_path"]).name
local_src = Path(os.environ["STUDIO_DATA"])/"work" / pid / "source" / drive_src.name

if not drive_src.exists():
    raise NotReady("The project copy of the movie is missing in Drive. Run notebook 01 again with NEW_PROJECT = True.")

if local_src.exists() and local_src.stat().st_size == info["size_bytes"]:
    record("Movie on the Colab disk", True, "already there")
else:
    free = shutil.disk_usage(os.environ["STUDIO_DATA"]).free
    if free < info["size_bytes"] * 1.1:
        raise NotReady(f"Not enough free Colab disk: {free / 1e9:.1f} GB free, need about {info['size_bytes'] * 1.1 / 1e9:.1f} GB.")
    print("Copying the movie to the Colab disk ...")
    sha = copy_with_hash(drive_src, local_src)
    ok = sha == info["sha256"]
    if not ok:
        local_src.unlink(missing_ok=True)
    record("Movie on the Colab disk", ok, "checksum matches" if ok else "checksum does NOT match, deleted")
    if not ok:
        raise NotReady("The copy does not match the saved checksum. Run this cell again.")

# Former notebook cell 10
code_, out, err = run(["ffprobe", "-v", "error", "-print_format", "json",
                       "-show_format", "-show_streams", "-show_chapters", str(local_src)])
probe = None
if code_ == 0:
    try:
        probe = json.loads(out)
    except json.JSONDecodeError:
        probe = None

record("FFprobe can read the file", probe is not None, "" if probe else err.strip()[:200])
if probe is None:
    save_checkpoint(PROJECT_DIR / "checkpoints", "02_media_inspection", "failed", {"error": "ffprobe could not read the file"})
    raise NotReady("FFprobe could not read this file. It may be broken or not a video. Try another file.")

m = summarize_probe(probe)

print(f"\nContainer : {m['container']}")
print(f"Duration  : {fmt_time(m['duration_seconds'])}  ({m['duration_seconds']:.1f} s)" if m["duration_seconds"] else "Duration  : unknown")
print(f"Size      : {(m['size_bytes'] or 0) / 1e6:,.1f} MB    Bit rate: {(m['bit_rate'] or 0) / 1000:,.0f} kb/s")
v = m["video"]
if v:
    rot = f", rotated {v['rotation']}°" if v["rotation"] else ""
    print(f"Video     : {v['codec']}  {v['display_width']}x{v['display_height']} ({v['aspect_ratio']})  {v['fps']} fps{rot}")
else:
    print("Video     : none found")
print(f"Audio     : {len(m['audio_streams'])} stream(s)")
for a in m["audio_streams"]:
    print(f"   stream {a['stream_index']}: {a['codec']}, {a['channels']} ch, {a['sample_rate']} Hz, language={a['language'] or '?'}"
          + (f", title={a['title']}" if a["title"] else "") + (" (default)" if a["default"] else ""))
print(f"Subtitles : {len(m['subtitle_streams'])} stream(s)")
for s in m["subtitle_streams"]:
    print(f"   stream {s['stream_index']}: {s['codec']}, language={s['language'] or '?'}" + (f", title={s['title']}" if s["title"] else ""))
print(f"Chapters  : {m['chapters']}")

# Former notebook cell 12
errors = []
v = m["video"]

if not v:
    errors.append("No video stream found.")
if not m["duration_seconds"] or m["duration_seconds"] <= 0:
    errors.append("The duration is missing or zero.")
if m["size_bytes"] and m["size_bytes"] != info["size_bytes"]:
    errors.append(f"The file size ({m['size_bytes']}) is different from the size saved in the project ({info['size_bytes']}).")

if v:
    if (v["display_height"] or 0) < 480:
        warn(f"Low resolution ({v['display_width']}x{v['display_height']}). Frames will look soft in a 1080p video.")
    if (v["display_width"] or 0) > 3840:
        warn("Very high resolution. Processing will be slower. A smaller proxy copy may help later.")
    if v["fps"] and not (10 <= v["fps"] <= 60):
        warn(f"Unusual frame rate: {v['fps']} fps.")
    if v["fps"] and v["fps_nominal"] and abs(v["fps"] - v["fps_nominal"]) / v["fps_nominal"] > 0.01:
        warn("The frame rate is not constant (variable frame rate). Scene times may need extra care.")
    if v["field_order"] not in (None, "progressive", "unknown"):
        warn(f"The video may be interlaced ({v['field_order']}).")
    if v["aspect_ratio"] != "16:9":
        warn(f"Aspect ratio is {v['aspect_ratio']}, but the final video is 16:9. Black bars or cropping may be needed.")

dur = m["duration_seconds"] or 0
if 0 < dur < 10:
    warn("The video is shorter than 10 seconds.")
if dur > 3 * 3600:
    warn("The video is longer than 3 hours. Start with a shorter test first.")

if not m["audio_streams"]:
    warn("No audio track. Speech recognition is not possible for this video.")
elif len(m["audio_streams"]) > 1:
    warn(f"{len(m['audio_streams'])} audio tracks found. Check the list above and set AUDIO_STREAM if the automatic choice is wrong.")

if errors:
    for e in errors:
        print("❌ " + e)
    record("File validation", False, f"{len(errors)} error(s)")
    save_checkpoint(PROJECT_DIR / "checkpoints", "02_media_inspection", "failed", {"errors": errors})
    raise NotReady("The file has errors. See the list above.")

record("File validation", True, f"{len(WARNINGS)} warning(s)")

# Former notebook cell 14
def decode_test(start, length=5):
    c, o, e = run(["ffmpeg", "-v", "error", "-nostats", "-ss", f"{start:.2f}", "-t", str(length),
                   "-i", str(local_src), "-map", "0:v:0", "-map", "0:a:0?", "-f", "null", "-"])
    return c == 0 and not e.strip(), e.strip()[:200]

dur = m["duration_seconds"]
points = [0.0] if dur < 30 else [0.0, dur / 2, max(dur - 5, 0)]   # the last point covers the final 5 seconds
bad = []
for t in points:
    ok, msg = decode_test(t)
    if not ok:
        bad.append(f"{fmt_time(t)}: {msg or 'decode failed'}")
record("Quick decode test (start, middle, end)", not bad, "; ".join(bad) if bad else f"{len(points)} spot(s) OK")

if FULL_DECODE_CHECK:
    print("Decoding the whole video ... this can take a long time.")
    t0 = time.time()
    c, o, e = run(["ffmpeg", "-v", "error", "-nostats", "-i", str(local_src), "-map", "0:v:0", "-f", "null", "-"])
    record("Full decode test", c == 0 and not e.strip(), f"{time.time() - t0:.0f} s" + (f" — {e.strip()[:200]}" if e.strip() else ""))

preview_strip = None
if SHOW_PREVIEW_FRAMES:
    work = Path(os.environ["STUDIO_DATA"])/"work" / pid
    frames = []
    for i, frac in enumerate((0.10, 0.50, 0.90)):
        p = work / f"preview_{i}.jpg"
        p.unlink(missing_ok=True)
        run(["ffmpeg", "-y", "-v", "error", "-ss", f"{dur * frac:.2f}", "-i", str(local_src),
             "-frames:v", "1", "-vf", "scale=480:-2", str(p)])
        if p.exists():
            frames.append(p)
    if frames:
        from IPython.display import Image as IPImage, display
        try:
            from PIL import Image as PILImage
            imgs = [PILImage.open(p) for p in frames]
            strip = PILImage.new("RGB", (sum(i.width for i in imgs), max(i.height for i in imgs)))
            x = 0
            for i in imgs:
                strip.paste(i, (x, 0))
                x += i.width
            preview_strip = work / "preview_strip.jpg"
            strip.save(preview_strip, quality=85)
            discard_display(IPImage(str(preview_strip)))
        except ImportError:
            for p in frames:
                discard_display(IPImage(str(p)))
        print("Check the pictures: is this the video you expect?")
    else:
        warn("Could not make preview frames.")

# Former notebook cell 16
analysis_dir = PROJECT_DIR / "analysis"
analysis_dir.mkdir(exist_ok=True)
audio_drive = analysis_dir / "audio_16k_mono.wav"
audio_local = Path(os.environ["STUDIO_DATA"])/"work" / pid / "analysis" / "audio_16k_mono.wav"
audio_local.parent.mkdir(parents=True, exist_ok=True)

selected = None
audio_info = None

if not EXTRACT_AUDIO:
    print("Skipped (EXTRACT_AUDIO is False).")
elif not m["audio_streams"]:
    print("Skipped: this video has no audio track.")
else:
    # Choose the audio stream
    by_index = {a["stream_index"]: a for a in m["audio_streams"]}
    if AUDIO_STREAM is not None:
        if AUDIO_STREAM not in by_index:
            raise NotReady(f"AUDIO_STREAM {AUDIO_STREAM} does not exist. Choose one of: {sorted(by_index)}")
        selected = by_index[AUDIO_STREAM]
    else:
        selected = next((a for a in m["audio_streams"] if a["default"]), m["audio_streams"][0])
    print(f"Using audio stream {selected['stream_index']} ({selected['codec']}, language={selected['language'] or '?'})")

    already = (audio_drive.exists() and not FORCE_REDO
               and project.get("analysis", {}).get("audio_stream_index") == selected["stream_index"])
    if already:
        if not audio_local.exists():
            copy_file_safe(audio_drive, audio_local)
        record("Audio extracted (16 kHz mono WAV)", True, "already done, skipped")
    else:
        t0 = time.time()
        tmp_wav = audio_local.with_name("audio_16k_mono.tmp.wav")
        tmp_wav.unlink(missing_ok=True)
        c, o, e = run(["ffmpeg", "-y", "-v", "error", "-nostats", "-i", str(local_src),
                       "-map", f"0:{selected['stream_index']}", "-vn", "-ac", "1", "-ar", "16000",
                       "-c:a", "pcm_s16le", str(tmp_wav)])
        if c != 0 or not tmp_wav.exists() or tmp_wav.stat().st_size < 1000:
            record("Audio extracted (16 kHz mono WAV)", False, e.strip()[:200] or "output file is empty")
            raise NotReady("Audio extraction failed. See the message above.")
        tmp_wav.replace(audio_local)
        copy_file_safe(audio_local, audio_drive)
        record("Audio extracted (16 kHz mono WAV)", True, f"{audio_local.stat().st_size / 1e6:,.1f} MB in {time.time() - t0:.0f} s")

    # Check the extracted audio
    c, o, e = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(audio_local)])
    a_dur = to_float((json.loads(o).get("format", {}) if c == 0 and o.strip() else {}).get("duration"))
    c, o, e = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(audio_local), "-af", "volumedetect", "-vn", "-f", "null", "-"])
    mm = re.search(r"mean_volume:\s*(-?[\d.]+) dB", e)
    mx = re.search(r"max_volume:\s*(-?[\d.]+) dB", e)
    mean_db, max_db = (float(mm.group(1)) if mm else None), (float(mx.group(1)) if mx else None)

    audio_info = {
        "path": "analysis/audio_16k_mono.wav", "sample_rate": 16000, "channels": 1, "format": "pcm_s16le",
        "duration_seconds": a_dur, "size_bytes": audio_drive.stat().st_size,
        "mean_volume_db": mean_db, "max_volume_db": max_db,
    }
    print(f"Audio length: {fmt_time(a_dur)}   mean volume: {mean_db} dB   max volume: {max_db} dB")

    if mean_db is None or mean_db < -50:
        warn("The audio is almost silent. Speech recognition will not find much. Check the audio track.")
    if a_dur and m["duration_seconds"] and abs(a_dur - m["duration_seconds"]) > 3:
        warn(f"Audio length ({fmt_time(a_dur)}) differs from video length ({fmt_time(m['duration_seconds'])}) by more than 3 seconds.")

# Former notebook cell 18
manifest = {
    "manifest_version": 1,
    "created_at": utc_now(),
    "project_id": pid,
    "source": {
        "file_name": info["original_name"], "project_path": info["project_path"],
        "size_bytes": info["size_bytes"], "sha256": info["sha256"],
        "container": m["container"], "duration_seconds": m["duration_seconds"],
        "bit_rate": m["bit_rate"], "chapters": m["chapters"],
    },
    "video": m["video"],
    "audio_streams": m["audio_streams"],
    "subtitle_streams": m["subtitle_streams"],
    "selected_audio_stream": selected["stream_index"] if selected else None,
    "selected_audio_language": selected["language"] if selected else None,
    "extracted_audio": audio_info,
    "preview_strip": "analysis/preview_strip.jpg" if preview_strip else None,
    "validation": {"errors": [], "warnings": WARNINGS},
}

if preview_strip:
    copy_file_safe(preview_strip, analysis_dir / "preview_strip.jpg")

manifest_path = save_json_atomic(analysis_dir / "media_manifest.json", manifest)
back = json.loads(manifest_path.read_text(encoding="utf-8"))
record("Media manifest saved", back["project_id"] == pid, "analysis/media_manifest.json")

# Former notebook cell 20
all_ok = all(r["ok"] for r in RESULTS.values())
status = "completed" if all_ok else "needs_review"

project.setdefault("analysis", {}).update({
    "media_manifest": "analysis/media_manifest.json",
    "audio_16k_mono": "analysis/audio_16k_mono.wav" if audio_info else None,
    "audio_stream_index": selected["stream_index"] if selected else None,
})
project["stages"]["02_media_inspection"] = status
save_project()

cp = save_checkpoint(PROJECT_DIR / "checkpoints", "02_media_inspection", status, {
    "warnings": WARNINGS, "checks": RESULTS,
})
back = json.loads(cp.read_text(encoding="utf-8"))
record("Checkpoint write/read", back["status"] == status, cp.name)

v = m["video"]
print("\n" + "=" * 50)
print("MEDIA SUMMARY")
print("=" * 50)
print(f"Project  : {pid}")
print(f"Movie    : {project['movie_title']}")
print(f"Duration : {fmt_time(m['duration_seconds'])}")
print(f"Video    : {v['codec']} {v['display_width']}x{v['display_height']} ({v['aspect_ratio']}) {v['fps']} fps")
if selected:
    print(f"Audio    : stream {selected['stream_index']}, language={selected['language'] or '?'} -> analysis/audio_16k_mono.wav")
else:
    print("Audio    : none extracted")
print(f"Manifest : analysis/media_manifest.json")
print()
for name, r in RESULTS.items():
    print(("✅ " if r["ok"] else "❌ ") + name)
if WARNINGS:
    print("\nWarnings:")
    for w_ in WARNINGS:
        print("  ⚠️  " + w_)

if all(r["ok"] for r in RESULTS.values()):
    print("\nAll checks passed.")
    print("Next: 03_scene_detection.ipynb")
else:
    print("\nSome checks failed. Fix the ❌ items above, then run the notebook again.")
