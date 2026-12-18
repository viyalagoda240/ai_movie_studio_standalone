# Ported from the supplied notebook: 03_scene_detection(1).ipynb
import os, json
from pathlib import Path
SETTINGS = json.loads((Path(os.environ["STUDIO_DATA"])/"Projects"/os.environ["STUDIO_PROJECT"]/"settings.json").read_text(encoding="utf-8"))
def discard_display(*args, **kwargs): pass

# Former notebook cell 2
PROJECT_ID = ""                # leave empty to use the current project (the last one made by notebook 01)

# How to find the cuts
DETECTOR = "content"           # "content" (good for most movies) or "adaptive" (better with a lot of camera movement)
THRESHOLD = 27.0               # for "content": lower = more cuts, higher = fewer cuts
ADAPTIVE_THRESHOLD = 3.0       # for "adaptive" only
MIN_SCENE_SECONDS = 1.0        # cuts closer together than this are ignored

# Frames saved for each scene
FRAMES_PER_SCENE = 3
EXTRA_FRAME_EVERY_SECONDS = 30 # long scenes get one extra frame for every 30 seconds
MAX_FRAMES_PER_SCENE = 8
FRAME_WIDTH = 640              # saved frame width in pixels

# Pictures for checking
SHEET_COLUMNS = 6
SHEET_ROWS = 5                 # one contact sheet shows columns x rows scenes
BOUNDARY_SAMPLES = 6           # how many cuts to show "before / after"

FORCE_REDO = False             # True = do everything again
DRIVE_ROOT_NAME = "AI_Movie_Studio"
print("Settings ready.")
PROJECT_ID = os.environ["STUDIO_PROJECT"]
DRIVE_ROOT_NAME = Path(os.environ["STUDIO_DATA"]).name


# Former notebook cell 4
import json, os, re, sys, csv, shutil, hashlib, datetime, subprocess, time, random, statistics, zipfile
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

def tc_frames(t):
    return t.frame_num if hasattr(t, "frame_num") else t.get_frames()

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

def save_project():
    project["updated_at"] = utc_now()
    save_json_atomic(PROJECT_DIR / "project.json", project)

print("This notebook will process:")
print("  Project :", pid)
print("  Name    :", project.get("project_name"))
print("  Movie   :", project.get("movie_title"))
print("  File    :", info["original_name"])
print("  SHA-256 :", info["sha256"][:16] + "...")
print("  Rights  :", project["rights"]["basis"])
print("\nIf this is NOT the video you want, stop here and run notebook 01 for the right one.\n")
record("Project loaded", True, pid)

# Former notebook cell 8
PKG = "scenedetect>=0.6.4,<0.8"
code_, out, err = 0, "", ""
if code_ != 0:
    print((out + err)[-1500:])

try:
    import cv2
except ImportError:
    pass  # installed at build time
    import cv2

import scenedetect
from scenedetect import open_video, SceneManager
from scenedetect.detectors import ContentDetector, AdaptiveDetector
from PIL import Image, ImageDraw, ImageFont
record("Scene detection tools ready", True, f"scenedetect {scenedetect.__version__}, OpenCV {cv2.__version__}")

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

scenes_dir = PROJECT_DIR / "scenes"
scenes_dir.mkdir(exist_ok=True)
work_scenes = Path(os.environ["STUDIO_DATA"])/"work" / pid / "scenes"
work_scenes.mkdir(parents=True, exist_ok=True)

# Former notebook cell 10
params = {
    "detector": DETECTOR,
    "threshold": ADAPTIVE_THRESHOLD if DETECTOR == "adaptive" else THRESHOLD,
    "min_scene_seconds": MIN_SCENE_SECONDS,
    "source_sha256": info["sha256"],
}
if DETECTOR not in ("content", "adaptive"):
    raise NotReady('DETECTOR must be "content" or "adaptive".')

raw_path = scenes_dir / "scene_list_raw.json"
raw = None
if raw_path.exists() and not FORCE_REDO:
    try:
        cand = json.loads(raw_path.read_text(encoding="utf-8"))
        if cand.get("params") == params:
            raw = cand
    except json.JSONDecodeError:
        raw = None

if raw:
    fps, total_frames = raw["fps"], raw["total_frames"]
    pairs = [tuple(p) for p in raw["scenes"]]
    record("Scene cuts found", True, f"{len(pairs)} scenes (loaded from the saved list)")
else:
    video = open_video(str(local_src))
    fps = float(video.frame_rate)
    min_len = max(1, int(round(fps * MIN_SCENE_SECONDS)))
    sm = SceneManager()
    if DETECTOR == "adaptive":
        sm.add_detector(AdaptiveDetector(adaptive_threshold=ADAPTIVE_THRESHOLD, min_scene_len=min_len))
    else:
        sm.add_detector(ContentDetector(threshold=THRESHOLD, min_scene_len=min_len))

    print(f"Detecting scenes ({DETECTOR}) ... this can take a while for a long movie.")
    t0 = time.time()
    sm.detect_scenes(video, show_progress=True)
    scene_list = sm.get_scene_list()
    total_frames = tc_frames(video.duration)
    pairs = [(tc_frames(a), tc_frames(b)) for a, b in scene_list]

    if not pairs:
        pairs = [(0, total_frames)]
        warn("No cuts were found, so the whole video is one scene. Try a lower THRESHOLD (for example 20).")

    save_json_atomic(raw_path, {"params": params, "fps": fps, "total_frames": total_frames,
                                "scenes": pairs, "created_at": utc_now()})
    record("Scene cuts found", True, f"{len(pairs)} scenes in {time.time() - t0:.0f} s")

# Build the scene list
scenes = []
for i, (a, b) in enumerate(pairs, 1):
    scenes.append({
        "scene_id": i, "start_frame": int(a), "end_frame": int(b),
        "start_seconds": round(a / fps, 3), "end_seconds": round(b / fps, 3),
        "duration_seconds": round((b - a) / fps, 3),
        "start_timecode": tc(a / fps), "end_timecode": tc(b / fps),
    })

durs = [s["duration_seconds"] for s in scenes]
total_seconds = total_frames / fps
per_minute = len(scenes) / (total_seconds / 60) if total_seconds else 0
stats = {
    "count": len(scenes), "scenes_per_minute": round(per_minute, 2),
    "mean_seconds": round(statistics.mean(durs), 2), "median_seconds": round(statistics.median(durs), 2),
    "shortest_seconds": min(durs), "longest_seconds": max(durs),
    "scenes_over_2_minutes": sum(1 for d in durs if d > 120),
}
print(f"\nScenes: {stats['count']}   per minute: {stats['scenes_per_minute']}   mean: {stats['mean_seconds']} s   "
      f"median: {stats['median_seconds']} s   shortest: {stats['shortest_seconds']} s   longest: {stats['longest_seconds']} s")

if len(scenes) > 5 and per_minute > 20:
    warn(f"Very many scenes ({per_minute:.0f} per minute). Some cuts may be false. Try a higher THRESHOLD (for example 35).")
if total_seconds > 300 and per_minute < 0.5:
    warn(f"Very few scenes ({per_minute:.2f} per minute). Some cuts may be missed. Try a lower THRESHOLD (for example 20).")
if stats["scenes_over_2_minutes"]:
    print(f"Note: {stats['scenes_over_2_minutes']} scene(s) are longer than 2 minutes. They get extra frames in the next step.")

mf = (manifest.get("video") or {}).get("fps")
if mf and abs(mf - fps) > 0.5:
    warn(f"Frame rate here ({fps:.3f}) is different from the manifest ({mf}). Times may be slightly off.")

# Former notebook cell 12
import hashlib as _hl

def plan_frames(scene):
    n = scene["end_frame"] - scene["start_frame"]
    count = max(FRAMES_PER_SCENE, int(round(scene["duration_seconds"] / EXTRA_FRAME_EVERY_SECONDS)))
    count = max(1, min(count, MAX_FRAMES_PER_SCENE, n))
    idx = []
    for k in range(count):
        f = min(scene["start_frame"] + int((k + 0.5) / count * n), scene["end_frame"] - 1)
        if f not in idx:
            idx.append(f)
    return idx

targets = {}      # frame number -> file name
for s in scenes:
    s["frame_numbers"] = plan_frames(s)
    s["frames"] = []
    for k, f in enumerate(s["frame_numbers"], 1):
        name = f"scene_{s['scene_id']:04d}_{k}.jpg"
        targets[f] = name
        s["frames"].append(name)

frames_key = _hl.sha1(json.dumps([[s["start_frame"], s["end_frame"]] for s in scenes]
                                 + [FRAMES_PER_SCENE, EXTRA_FRAME_EVERY_SECONDS, MAX_FRAMES_PER_SCENE, FRAME_WIDTH]).encode()).hexdigest()[:16]

frames_dir = work_scenes / "frames"
zip_drive = scenes_dir / "frames.zip"
expected = sorted(set(targets.values()))

def local_frames_ok():
    marker = frames_dir / "frames_key.txt"
    return (marker.exists() and marker.read_text().strip() == frames_key
            and all((frames_dir / n).exists() for n in expected))

def zip_key(path):
    try:
        with zipfile.ZipFile(path) as z:
            return z.read("frames_key.txt").decode().strip()
    except (OSError, KeyError, zipfile.BadZipFile):
        return None

if local_frames_ok() and not FORCE_REDO:
    record("Frames saved", True, f"{len(expected)} frames, already on the Colab disk")
elif zip_drive.exists() and zip_key(zip_drive) == frames_key and not FORCE_REDO:
    shutil.rmtree(frames_dir, ignore_errors=True)
    frames_dir.mkdir(parents=True)
    with zipfile.ZipFile(zip_drive) as z:
        z.extractall(frames_dir)
    record("Frames saved", local_frames_ok(), f"{len(expected)} frames, restored from frames.zip")
else:
    shutil.rmtree(frames_dir, ignore_errors=True)
    frames_dir.mkdir(parents=True)
    cap = cv2.VideoCapture(str(local_src))
    if not cap.isOpened():
        raise NotReady("OpenCV could not open the movie.")
    wanted = sorted(targets)
    print(f"Saving {len(wanted)} frames from {len(scenes)} scenes ...")
    t0, i, wi, saved = time.time(), 0, 0, 0
    last = wanted[-1]
    while wi < len(wanted) and i <= last:
        if not cap.grab():
            break
        if i == wanted[wi]:
            ok, frame = cap.retrieve()
            if ok:
                h, w = frame.shape[:2]
                if w > FRAME_WIDTH:
                    frame = cv2.resize(frame, (FRAME_WIDTH, max(1, int(h * FRAME_WIDTH / w))), interpolation=cv2.INTER_AREA)
                if cv2.imwrite(str(frames_dir / targets[i]), frame, [cv2.IMWRITE_JPEG_QUALITY, 82]):
                    saved += 1
            wi += 1
        i += 1
        if i % 3000 == 0:
            print(f"\r  frame {i:,} / {total_frames:,}   saved {saved:,}", end="")
    cap.release()
    print()

    missing = [n for n in expected if not (frames_dir / n).exists()]
    (frames_dir / "frames_key.txt").write_text(frames_key)
    if missing:
        warn(f"{len(missing)} frame(s) could not be read (the end of the video may be damaged).")

    # One zip file in Drive (JPEG is already compressed, so we only store)
    zip_local = work_scenes / "frames.zip"
    with zipfile.ZipFile(zip_local, "w", zipfile.ZIP_STORED) as z:
        for p in sorted(frames_dir.iterdir()):
            z.write(p, p.name)
    copy_file_safe(zip_local, zip_drive)
    zip_local.unlink()
    record("Frames saved", not missing, f"{saved} frames in {time.time() - t0:.0f} s; zip saved to Drive ({zip_drive.stat().st_size / 1e6:,.1f} MB)")

# Former notebook cell 14
def get_font(size):
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default()

THUMB_W, LABEL_H = 320, 24
font = get_font(15)

def middle_frame(s):
    return s["frames"][len(s["frames"]) // 2]

first = Image.open(frames_dir / middle_frame(scenes[0]))
THUMB_H = max(1, int(first.height * THUMB_W / first.width))
per_sheet = SHEET_COLUMNS * SHEET_ROWS

sheets_local = work_scenes / "contact_sheets"
sheets_drive = scenes_dir / "contact_sheets"
shutil.rmtree(sheets_local, ignore_errors=True)
sheets_local.mkdir(parents=True)
sheets_drive.mkdir(exist_ok=True)
for old in sheets_drive.glob("sheet_*.jpg"):
    old.unlink()

sheet_files = []
for n, start in enumerate(range(0, len(scenes), per_sheet), 1):
    chunk = scenes[start:start + per_sheet]
    rows = (len(chunk) + SHEET_COLUMNS - 1) // SHEET_COLUMNS
    sheet = Image.new("RGB", (SHEET_COLUMNS * THUMB_W, rows * (THUMB_H + LABEL_H)), (20, 20, 20))
    draw = ImageDraw.Draw(sheet)
    for k, s in enumerate(chunk):
        x, y = (k % SHEET_COLUMNS) * THUMB_W, (k // SHEET_COLUMNS) * (THUMB_H + LABEL_H)
        with Image.open(frames_dir / middle_frame(s)) as im:
            sheet.paste(im.convert("RGB").resize((THUMB_W, THUMB_H)), (x, y))
        draw.text((x + 6, y + THUMB_H + 4), f"#{s['scene_id']}  {s['start_timecode'][:8]}  ({s['duration_seconds']:.0f}s)", fill=(235, 235, 235), font=font)
    path = sheets_local / f"sheet_{n:03d}.jpg"
    sheet.save(path, quality=82)
    copy_file_safe(path, sheets_drive / path.name)
    sheet_files.append(path.name)

record("Contact sheets saved", len(sheet_files) > 0, f"{len(sheet_files)} sheet(s) in scenes/contact_sheets")

from IPython.display import Image as IPImage, display
print("First contact sheet:")
discard_display(IPImage(str(sheets_local / sheet_files[0])))
if len(sheet_files) > 1:
    print(f"The other {len(sheet_files) - 1} sheet(s) are in Drive: AI_Movie_Studio/Projects/{pid}/scenes/contact_sheets/")

# Former notebook cell 16
def small_gray(img):
    return cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (64, 36))

def to_pil(img_bgr, width=420):
    rgb = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)
    im = Image.fromarray(rgb)
    return im.resize((width, max(1, int(im.height * width / im.width))))

boundary_path_local = work_scenes / "boundary_check.jpg"
if len(scenes) < 2:
    print("Only one scene, so there are no cuts to check.")
    record("Cut sample check", True, "no cuts to check")
else:
    rng = random.Random(42)
    cand = list(range(1, len(scenes)))
    picks = sorted(rng.sample(cand, min(BOUNDARY_SAMPLES, len(cand))))
    cap = cv2.VideoCapture(str(local_src))
    rows, weak = [], []
    for si in picks:
        s = scenes[si]
        cap.set(cv2.CAP_PROP_POS_FRAMES, s["start_frame"] - 1)
        ok1, before = cap.read()
        ok2, after = cap.read()
        if not (ok1 and ok2):
            continue
        change = float(cv2.absdiff(small_gray(before), small_gray(after)).mean())
        if change < 10:
            weak.append((s["scene_id"], change))
        rows.append((s, to_pil(before), to_pil(after), change))
    cap.release()

    if rows:
        pw, ph = rows[0][1].size
        pad = 26
        board = Image.new("RGB", (pw * 2 + 30, len(rows) * (ph + pad)), (20, 20, 20))
        d = ImageDraw.Draw(board)
        for r, (s, b, a, change) in enumerate(rows):
            y = r * (ph + pad)
            d.text((6, y + 4), f"Cut before scene #{s['scene_id']} at {s['start_timecode'][:8]}   change: {change:.1f}", fill=(235, 235, 235), font=font)
            board.paste(b, (0, y + pad))
            board.paste(a, (pw + 30, y + pad))
        board.save(boundary_path_local, quality=85)
        copy_file_safe(boundary_path_local, scenes_dir / "boundary_check.jpg")
        discard_display(IPImage(str(boundary_path_local)))
        for sid, ch in weak:
            warn(f"The cut before scene #{sid} looks weak (change {ch:.1f}). It may be a false cut.")
        print("Left = last frame before the cut. Right = first frame after the cut.")
    record("Cut sample check", len(rows) > 0, f"{len(rows)} cut(s) shown, {len(weak)} weak")

# Former notebook cell 18
index = {
    "index_version": 1,
    "created_at": utc_now(),
    "project_id": pid,
    "video": {"fps": fps, "total_frames": total_frames, "duration_seconds": round(total_seconds, 3)},
    "detection": {**params, "scenedetect_version": scenedetect.__version__},
    "frames": {"archive": "scenes/frames.zip", "local_folder": "scenes/frames", "width": FRAME_WIDTH, "key": frames_key},
    "contact_sheets": [f"scenes/contact_sheets/{n}" for n in sheet_files],
    "stats": stats,
    "scenes": [{k: v for k, v in s.items() if k != "frame_numbers"} | {
        "frame_numbers": s["frame_numbers"], "representative_frame": middle_frame(s)} for s in scenes],
}
index_path = save_json_atomic(scenes_dir / "scene_index.json", index)

csv_part = scenes_dir / "scene_index.csv.part"
with open(csv_part, "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["scene_id", "start_timecode", "end_timecode", "start_seconds", "end_seconds",
                "duration_seconds", "start_frame", "end_frame", "frame_count"])
    for s in scenes:
        w.writerow([s["scene_id"], s["start_timecode"], s["end_timecode"], s["start_seconds"], s["end_seconds"],
                    s["duration_seconds"], s["start_frame"], s["end_frame"], s["end_frame"] - s["start_frame"]])
csv_part.replace(scenes_dir / "scene_index.csv")

back = json.loads(index_path.read_text(encoding="utf-8"))
record("Scene index saved", back["project_id"] == pid and len(back["scenes"]) == len(scenes), "scenes/scene_index.json + .csv")

# Former notebook cell 20
all_ok = all(r["ok"] for r in RESULTS.values())
status = "completed" if all_ok else "needs_review"

project["scenes"] = {"scene_index": "scenes/scene_index.json", "scene_count": len(scenes),
                     "detector": DETECTOR, "threshold": params["threshold"]}
project["stages"]["03_scene_detection"] = status
save_project()

cp = save_checkpoint(PROJECT_DIR / "checkpoints", "03_scene_detection", status, {
    "scene_count": len(scenes), "params": params, "warnings": WARNINGS, "checks": RESULTS,
})
back = json.loads(cp.read_text(encoding="utf-8"))
record("Checkpoint write/read", back["status"] == status, cp.name)

print("\n" + "=" * 50)
print("SCENE SUMMARY")
print("=" * 50)
print(f"Project   : {pid}")
print(f"Movie     : {project['movie_title']}   ({fmt_time(total_seconds)})")
print(f"File      : {info['original_name']}   SHA-256: {info['sha256'][:16]}...")
print(f"Detector  : {DETECTOR}, threshold {params['threshold']}, min scene {MIN_SCENE_SECONDS} s")
print(f"Scenes    : {stats['count']}  ({stats['scenes_per_minute']} per minute, median {stats['median_seconds']} s, longest {stats['longest_seconds']} s)")
print(f"Frames    : {len(expected)} saved  |  Contact sheets: {len(sheet_files)}")
print("Files     : scenes/scene_index.json, scene_index.csv, frames.zip, contact_sheets/, boundary_check.jpg")
print()
for name, r in RESULTS.items():
    print(("✅ " if r["ok"] else "❌ ") + name)
if WARNINGS:
    print("\nWarnings:")
    for w_ in WARNINGS:
        print("  ⚠️  " + w_)

if all(r["ok"] for r in RESULTS.values()):
    print("\nAll checks passed.")
    print("Next: 04_speech_recognition.ipynb")
else:
    print("\nSome checks failed. Fix the ❌ items above, then run the notebook again.")
