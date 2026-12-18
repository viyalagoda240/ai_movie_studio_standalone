# Ported from the supplied notebook: 10_timeline_and_rendering.ipynb
import os, json
from pathlib import Path
SETTINGS = json.loads((Path(os.environ["STUDIO_DATA"])/"Projects"/os.environ["STUDIO_PROJECT"]/"settings.json").read_text(encoding="utf-8"))
def discard_display(*args, **kwargs): pass

# Former notebook cell 2
PROJECT_ID = "proj_20261126_055557_7aba05"
DRIVE_ROOT_NAME = "AI_Movie_Studio"
WIDTH, HEIGHT = 1920, 1080
FPS = 30
BURN_SUBTITLES = True
CRF = 21
PRESET = "veryfast"
MAX_NEW_SEGMENTS = 0  # 0 = all remaining; positive = test/resume in batches
PART_KEYS = []  # empty = all parts; or e.g. ["si-LK/part_001"]
REVISION = "v1"
STAGE = "10_timeline_and_rendering"
PROJECT_ID = os.environ["STUDIO_PROJECT"]
DRIVE_ROOT_NAME = Path(os.environ["STUDIO_DATA"]).name
WIDTH, HEIGHT = (1920,1080) if SETTINGS["resolution"]==1080 else (1280,720)
BURN_SUBTITLES = SETTINGS["burn_subtitles"]


# Former notebook cell 4
import json, hashlib, os, math, re, wave, array, sys, datetime, statistics
from pathlib import Path

from IPython.display import display, Video

def require(ok, msg):
    if not ok: raise RuntimeError(msg)
def canonical(x): return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(",",":"))
def digest(x): return hashlib.sha256(canonical(x).encode("utf-8")).hexdigest()
def file_hash(p):
    with open(p,"rb") as f: return hashlib.file_digest(f,"sha256").hexdigest()
def read_json(p): return json.loads(Path(p).read_text(encoding="utf-8"))
def now(): return datetime.datetime.now(datetime.timezone.utc).isoformat()
def write_text(p,s):
    p=Path(p); p.parent.mkdir(parents=True,exist_ok=True)
    t=p.with_name(p.name+".tmp"); t.write_text(s,encoding="utf-8"); os.replace(t,p)
def write_json(p,x): write_text(p,json.dumps(x,ensure_ascii=False,indent=2))
def project_path(rel):
    require(isinstance(rel,str) and not Path(rel).is_absolute(),"Expected project-relative path")
    p=(PROJECT_DIR/rel).resolve()
    require(p.is_relative_to(PROJECT_DIR.resolve()),"Unsafe path")
    return p
def relative(p): return str(Path(p).relative_to(PROJECT_DIR))


import shutil, subprocess, tempfile
from fractions import Fraction

def run(cmd, cwd=None):
    result=subprocess.run([str(x) for x in cmd],cwd=cwd,capture_output=True,text=True)
    if result.returncode:
        raise RuntimeError(f"{Path(cmd[0]).name} failed: {result.stderr[-4000:]}")
    return result.stdout

require(re.fullmatch(r"[A-Za-z0-9_-]+",PROJECT_ID) is not None,"Invalid project ID")
PROJECT_DIR=Path(os.environ["STUDIO_DATA"]).parent/DRIVE_ROOT_NAME/"Projects"/PROJECT_ID
P=PROJECT_DIR/"project.json"
project=read_json(P)
require(project["project_id"]==PROJECT_ID and project.get("rights",{}).get("confirmed") is True,"Project or rights confirmation invalid")
require(project.get("stages",{}).get("09_subtitle_alignment")=="completed","Complete Notebook 09 first")
require(WIDTH%2==HEIGHT%2==0 and WIDTH>0 and HEIGHT>0 and isinstance(FPS,int) and FPS>0 and 0<=CRF<=51,"Invalid render settings")
require(PRESET in ("ultrafast","superfast","veryfast","faster","fast","medium","slow"),"Invalid preset")
require(shutil.which("ffmpeg") and shutil.which("ffprobe"),"Install FFmpeg first")
if BURN_SUBTITLES:
    require(" subtitles " in run(["ffmpeg","-hide_banner","-filters"]),"FFmpeg lacks libass subtitles support")
    if not shutil.which("fc-list") or "Noto Sans Sinhala" not in run(["fc-list",":lang=si","family"]):
        raise RuntimeError("Noto Sans Sinhala/fontconfig missing; rebuild the Docker image.")
    require("Noto Sans Sinhala" in run(["fc-list",":lang=si","family"]),"Sinhala font unavailable")
INPUTS={k:PROJECT_DIR/v for k,v in {
    "voice":"audio/voice_manifest.json","script":"scripts/script_manifest.json",
    "match":"scene_matches/scene_match_manifest.json","subtitle":"subtitles/subtitle_manifest.json",
    "scene_index":"scenes/scene_index.json"}.items()}
voice,script,match,sub,idx=(read_json(INPUTS[k]) for k in ("voice","script","match","subtitle","scene_index"))
require(all(x["project_id"]==PROJECT_ID for x in (voice,script,match,sub)),"Manifest project mismatch")
require(all(x["status"]=="completed" for x in (voice,match,sub)),"Incomplete upstream stage")
require(sub["script_run_id"]==voice["script_run_id"]==match["script_run_id"]==script["run_id"] and sub["voice_run_id"]==voice["run_id"] and sub["scene_match_run_id"]==voice["scene_match_run_id"]==match["run_id"],"Run mismatch")
require(sub["source_hash"]==voice["source_hash"]==match["source_hash"]==script["source_hash"],"Analysis mismatch")
SM,MM,VM,UM=({e["key"]:e for e in m["parts"]} for m in (script,match,voice,sub))
require(set(SM)==set(MM)==set(VM)==set(UM) and UM,"Part mismatch")
KEYS=PART_KEYS or list(UM)
require(len(set(KEYS))==len(KEYS) and set(KEYS)<=set(UM),"Invalid selected parts")
INPUT_HASHES={k:file_hash(v) for k,v in INPUTS.items()}
CONFIG={"algorithm":"frame_exact_retime_v1","inputs":INPUT_HASHES,"width":WIDTH,"height":HEIGHT,"fps":FPS,"burn_subtitles":BURN_SUBTITLES,"crf":CRF,"preset":PRESET,"revision":REVISION,"ffmpeg":run(["ffmpeg","-version"]).splitlines()[0]}
RUN_ID="render_"+digest(CONFIG)[:16]
OUT=PROJECT_DIR/"renders"/RUN_ID
WORK=Path(os.environ["STUDIO_DATA"])/"work"/"renders"/PROJECT_ID/RUN_ID
WORK.mkdir(parents=True,exist_ok=True)
OUT.mkdir(parents=True,exist_ok=True)
write_json(OUT/"run_config.json",CONFIG)
print("Rendering run:",RUN_ID,"|",len(KEYS),"selected parts")

# Former notebook cell 6
source=project_path(project["source"]["project_path"])
require(source.is_file() and source.stat().st_size==project["source"]["size_bytes"],"Source missing or changed")
SOURCE=WORK/"source_movie"
if not SOURCE.exists() or file_hash(SOURCE)!=project["source"]["sha256"]:
    require(shutil.disk_usage(WORK).free>source.stat().st_size+2*1024**3,"Insufficient local disk")
    tmp=SOURCE.with_suffix(".tmp")
    shutil.copyfile(source,tmp)
    require(file_hash(tmp)==project["source"]["sha256"],"Source hash mismatch")
    os.replace(tmp,SOURCE)
require(idx["detection"]["source_sha256"]==project["source"]["sha256"],"Scene source mismatch")
SCENES={s["scene_id"]:s for s in idx["scenes"]}
def allocate_frames(lengths,total):
    require(lengths and all(math.isfinite(x) and x>0 for x in lengths) and total>=len(lengths),"Invalid frame allocation")
    # Reserve one frame per clip, distribute remaining frames proportionally.
    remaining=total-len(lengths)
    boundaries=[0]
    cumulative=0
    for length in lengths:
        cumulative+=length
        boundaries.append(round(remaining*cumulative/sum(lengths)))
    boundaries[-1]=remaining
    return [1+b-a for a,b in zip(boundaries,boundaries[1:])]

PARTS={}
for key in UM:
    require(re.fullmatch(r"(si-LK|en)/part_[0-9]{3}",key) is not None,"Invalid part key")
    s,m,v,u=SM[key],MM[key],VM[key],UM[key]
    require(s["approved"] and m["approved"] and v["status"]==u["status"]=="completed","Incomplete part")
    require(s["draft_hash"]==m["script_hash"]==v["script_hash"]==u["script_hash"],"Script mismatch")
    raw=read_json(project_path(s["approved_script"]))
    d={k:x for k,x in raw.items() if k not in ("status","approved_at","draft_hash","quality_report")}
    require(raw["status"]=="approved" and digest(d)==s["draft_hash"],"Approved script changed")
    a=read_json(project_path(m["approved_matches"]))
    matches=a["matches"]
    require(a["status"]=="approved" and a["match_hash"]==m["match_hash"]==digest(matches) and read_json(project_path(m["matches"]))==matches,"Matches changed")
    t=read_json(project_path(u["timing"]))
    wav=project_path(u["narration_wav"]); srt=project_path(u["srt"])
    require(v["timing"]==u["timing"] and t["run_id"]==voice["run_id"] and t["part_key"]==key and t["script_hash"]==u["script_hash"] and t["narration_wav"]==u["narration_wav"],"Timing mismatch")
    require(file_hash(wav)==u["wav_sha256"]==t["wav_sha256"] and file_hash(srt)==u["srt_sha256"],"Audio or subtitle changed")
    with wave.open(str(wav),"rb") as w:
        dur=w.getnframes()/w.getframerate()
    require(abs(dur-t["duration_seconds"])<1e-6 and abs(dur-u["duration_seconds"])<1e-6,"Audio duration mismatch")
    require(len(t["segments"])==len(matches["segments"])==len(d["segments"])>0,"Segment count mismatch")
    rows=[]; cursor=0; last=0.0
    for n,(r,ms,ss) in enumerate(zip(t["segments"],matches["segments"],d["segments"]),1):
        require(all(r[k]==ms[k]==ss[k] for k in ("segment_id","sequence","text","event_orders")) and r["sequence"]==n,"Narration mismatch")
        require(abs(r["start_seconds"]-last)<1e-6 and abs(r["end_seconds"]-r["start_seconds"]-r["duration_seconds"])<1e-6,"Noncontinuous timing")
        end=round(r["end_seconds"]*FPS); total=end-cursor
        clips=ms["selection"]
        require(clips and all(c["kind"]=="source_clip" for c in clips),f"{key} segment {n}: alternative visual requires a real asset")
        lengths=[]
        for c in clips:
            sc=SCENES[c["scene_id"]]; x,y=c["source_in"],c["source_out"]
            require(math.isfinite(x) and math.isfinite(y) and sc["start_seconds"]-.001<=x<y<=sc["end_seconds"]+.001,"Clip out of bounds")
            lengths.append(y-x)
        frames=allocate_frames(lengths,total)
        planned=[]
        for c,ln,f in zip(clips,lengths,frames):
            speed=ln/(f/FPS)
            planned.append({"scene_id":c["scene_id"],"source_in":c["source_in"],"source_out":c["source_out"],"frames":f,"playback_speed":speed,"speed_warning":not .67<=speed<=1.5})
        rows.append({"sequence":n,"segment_id":r["segment_id"],"start_frame":cursor,"end_frame":end,"frames":total,"clips":planned})
        cursor=end; last=r["end_seconds"]
    require(abs(last-dur)<1e-6,"Final segment end mismatch")
    timeline={"key":key,"run_id":RUN_ID,"script_hash":s["draft_hash"],"match_hash":m["match_hash"],"audio_sha256":u["wav_sha256"],"srt_sha256":u["srt_sha256"],"duration_seconds":dur,"frames":cursor,"segments":rows}
    folder=OUT/key; write_json(folder/"timeline.json",timeline)
    PARTS[key]={"timeline":timeline,"wav":wav,"srt":srt,"folder":folder}
    print(key, "|",len(rows),"segments |",round(dur/60,2),"min | speed warnings:",sum(c["speed_warning"] for r in rows for c in r["clips"]))

# Former notebook cell 8
def probe(path):
    return json.loads(run(["ffprobe","-v","error","-show_streams","-show_format","-of","json",path]))
def verify_video(path,frames,audio=False,duration=None):
    q=probe(path); vs=[s for s in q["streams"] if s["codec_type"]=="video"]; au=[s for s in q["streams"] if s["codec_type"]=="audio"]
    require(len(vs)==1 and len(au)==int(audio),"Unexpected media streams")
    v=vs[0]
    require(v["codec_name"]=="h264" and v["width"]==WIDTH and v["height"]==HEIGHT and v["pix_fmt"]=="yuv420p",
            f"Unexpected video format in {path}: codec={v.get('codec_name')}, size={v.get('width')}x{v.get('height')}, pixel format={v.get('pix_fmt')}; expected h264 {WIDTH}x{HEIGHT} yuv420p")
    require(Fraction(v["avg_frame_rate"])==FPS,
            f"Unexpected frame rate in {path}: avg={v.get('avg_frame_rate')}, nominal={v.get('r_frame_rate')}; expected {FPS}")
    require(int(v.get("nb_frames",0))==frames,"Frame count mismatch")
    if audio:
        require(au[0]["codec_name"]=="aac" and abs(float(au[0]["duration"])-duration)<.15,"Audio duration mismatch")
        require(abs(float(q["format"]["duration"])-duration)<.15,"Output duration mismatch")
    return q

def encode_segment(row,path):
    cmd=["ffmpeg","-hide_banner","-loglevel","error","-y","-filter_complex_threads","2"]
    filters=[]
    for i,c in enumerate(row["clips"]):
        length=c["source_out"]-c["source_in"]; target=c["frames"]/FPS
        cmd += ["-threads","1","-ss",f'{c["source_in"]:.9f}',"-t",f"{length:.9f}","-i",str(SOURCE)]
        filters.append(f"[{i}:v:0]setpts=(PTS-STARTPTS)*{target/length:.12f},scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease:force_divisible_by=2,pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={FPS},format=yuv420p,tpad=stop_mode=clone:stop_duration={target:.9f},trim=end_frame={c['frames']},setpts=N/({FPS}*TB)[v{i}]")
    labels="".join(f"[v{i}]" for i in range(len(row["clips"])))
    if len(row["clips"])==1: filters.append(labels+"null[out]")
    else: filters.append(labels+f"concat=n={len(row['clips'])}:v=1:a=0[out]")
    cmd += ["-filter_complex",";".join(filters),"-map","[out]","-an","-c:v","libx264","-threads","2","-preset",PRESET,"-crf",str(CRF),"-pix_fmt","yuv420p","-r",str(FPS),"-frames:v",str(row["frames"]),"-video_track_timescale",str(FPS*1000),str(path)]
    run(cmd)
    verify_video(path,row["frames"])

def checkpoint_path(part,row):
    return part["folder"]/"segments"/f"seg_{row['sequence']:03d}.mp4"
def valid_segment(part,row):
    p=checkpoint_path(part,row); meta=p.with_suffix(".json")
    if not p.exists() or not meta.exists(): return False
    try:
        x=read_json(meta)
        return x["row_hash"]==digest(row) and x["sha256"]==file_hash(p) and x["run_id"]==RUN_ID
    except (OSError,ValueError,KeyError): return False

def copy_atomic(src,dst):
    dst.parent.mkdir(parents=True,exist_ok=True)
    tmp=dst.with_name(dst.name+".tmp")
    shutil.copyfile(src,tmp); os.replace(tmp,dst)

def render_segments():
    count=0
    for key in KEYS:
        part=PARTS[key]; rows=part["timeline"]["segments"]
        for row in rows:
            if valid_segment(part,row): continue
            if MAX_NEW_SEGMENTS and count>=MAX_NEW_SEGMENTS: return count
            local=WORK/"segment.tmp.mp4"
            try:
                encode_segment(row,local)
                p=checkpoint_path(part,row)
                copy_atomic(local,p)
                write_json(p.with_suffix(".json"),{"run_id":RUN_ID,"row_hash":digest(row),"sha256":file_hash(p)})
                count+=1
                print(key,"segment",row["sequence"],"/",len(rows),"saved",flush=True)
            finally:
                local.unlink(missing_ok=True)
    return count

# Former notebook cell 10
def checkpoint(status,details):
    write_json(PROJECT_DIR/"checkpoints"/f"checkpoint_{STAGE}.json",{"stage":STAGE,"status":status,"run_id":RUN_ID,"saved_at":now(),"details":details})
def set_stage(status,details):
    p=read_json(P); p.setdefault("stages",{})[STAGE]=status
    p["rendering"]={"status":status,"run_id":RUN_ID,**details}; p["updated_at"]=now(); write_json(P,p)
    checkpoint(status,details)
set_stage("running",{})
try:
    new=render_segments()
    print("New segments:",new)
except Exception as e:
    set_stage("failed",{"error":str(e)[:1000]})
    raise

# Former notebook cell 12
def assemble(key,part):
    t=part["timeline"]; folder=part["folder"]; final=folder/"video.mp4"; caption=folder/"narration.srt"; report=folder/"render_report.json"
    if final.exists() and report.exists() and caption.exists():
        r=read_json(report)
        if r.get("timeline_hash")==digest(t) and r.get("video_sha256")==file_hash(final) and r.get("srt_sha256")==file_hash(caption)==t["srt_sha256"]:
            verify_video(final,t["frames"],True,t["duration_seconds"])
            return r
    if not all(valid_segment(part,row) for row in t["segments"]): return None
    with tempfile.TemporaryDirectory(dir=WORK) as temp:
        tmp=Path(temp)
        # Use safe local names and a concat list. Read each verified checkpoint once.
        concat_lines=[]
        cumulative_frames=0
        for row in t["segments"]:
            name=f"seg_{row['sequence']:03d}.mp4"
            shutil.copyfile(checkpoint_path(part,row),tmp/name)
            # FFmpeg concat duration directives use microsecond resolution.
            # Round cumulative boundaries, rather than individual durations.
            begin_us=round(Fraction(cumulative_frames*1000000,FPS))
            cumulative_frames+=row["frames"]
            end_us=round(Fraction(cumulative_frames*1000000,FPS))
            concat_lines.append(f"file '{name}'\nduration {(end_us-begin_us)/1000000:.6f}\n")
        (tmp/"concat.txt").write_text("".join(concat_lines),encoding="utf-8")
        run(["ffmpeg","-hide_banner","-loglevel","error","-y","-f","concat","-safe","1","-i","concat.txt","-c","copy","-video_track_timescale",str(FPS*1000),"silent.mp4"],cwd=tmp)
        stream=next(s for s in probe(tmp/"silent.mp4")["streams"] if s["codec_type"]=="video")
        print(f"Joined video: {stream.get('codec_name')} {stream.get('width')}x{stream.get('height')} {stream.get('pix_fmt')}; avg FPS={stream.get('avg_frame_rate')}; frames={stream.get('nb_frames')}",flush=True)
        # If the muxer still introduces timestamp drift, reset timestamps from
        # decoded frame order. Keep the exact frame count and all validation.
        if (stream.get("codec_name")=="h264" and stream.get("width")==WIDTH and stream.get("height")==HEIGHT
                and stream.get("pix_fmt")=="yuv420p" and int(stream.get("nb_frames",0))==t["frames"]
                and Fraction(stream["avg_frame_rate"])!=FPS):
            print("Normalizing joined video timestamps to exact FPS",flush=True)
            run(["ffmpeg","-hide_banner","-loglevel","error","-y","-i","silent.mp4","-map","0:v:0","-an",
                 "-vf",f"settb=1/{FPS*1000},setpts=N*1000","-r",str(FPS),"-fps_mode","cfr","-c:v","libx264",
                 "-threads","2","-preset",PRESET,"-crf",str(CRF),"-pix_fmt","yuv420p",
                 "-video_track_timescale",str(FPS*1000),"normalized.mp4"],cwd=tmp)
            verify_video(tmp/"normalized.mp4",t["frames"])
            os.replace(tmp/"normalized.mp4",tmp/"silent.mp4")
        verify_video(tmp/"silent.mp4",t["frames"])
        shutil.copyfile(part["wav"],tmp/"narration.wav")
        shutil.copyfile(part["srt"],tmp/"narration.srt")
        cmd=["ffmpeg","-hide_banner","-loglevel","error","-y","-i","silent.mp4","-i","narration.wav","-map","0:v:0","-map","1:a:0"]
        if BURN_SUBTITLES:
            font="Noto Sans Sinhala" if key.startswith("si-LK/") else "Noto Sans"
            style=f"FontName={font},FontSize=22,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BorderStyle=1,Outline=2,Shadow=1,Alignment=2,MarginV=24"
            cmd += ["-vf",f"subtitles=narration.srt:force_style='{style}'","-c:v","libx264","-threads","2","-preset",PRESET,"-crf",str(CRF),"-pix_fmt","yuv420p","-r",str(FPS),"-fps_mode","cfr"]
        else: cmd += ["-c:v","copy"]
        cmd += ["-c:a","aac","-b:a","160k","-ar","48000","-video_track_timescale",str(FPS*1000),"-movflags","+faststart","video.mp4"]
        run(cmd,cwd=tmp)
        verify_video(tmp/"video.mp4",t["frames"],True,t["duration_seconds"])
        # Decode the final media end-to-end to detect damaged streams.
        run(["ffmpeg","-hide_banner","-v","error","-xerror","-i",tmp/"video.mp4","-f","null","-"])
        copy_atomic(tmp/"video.mp4",final); copy_atomic(tmp/"narration.srt",caption)
    r={"key":key,"status":"completed","timeline":relative(folder/"timeline.json"),"timeline_hash":digest(t),"video":relative(final),"video_sha256":file_hash(final),"srt":relative(caption),"srt_sha256":file_hash(caption),"duration_seconds":t["duration_seconds"],"frames":t["frames"],"width":WIDTH,"height":HEIGHT,"fps":FPS,"burned_subtitles":BURN_SUBTITLES,"speed_warnings":sum(c["speed_warning"] for row in t["segments"] for c in row["clips"]),"visual_review":"not_performed","speech_verification":"not_performed"}
    write_json(report,r)
    return r

entries=[]
try:
    for key,part in PARTS.items():
        if key not in KEYS and not (part["folder"]/"render_report.json").exists(): continue
        r=assemble(key,part)
        if r:
            entries.append(r)
            print(key,"COMPLETE |",round(r["duration_seconds"]/60,2),"min |",r["video"])
        else: print(key,"INCOMPLETE — rerun segment rendering")
except Exception as e:
    set_stage("failed",{"error":str(e)[:1000]})
    raise

# Former notebook cell 14
require(all(file_hash(p)==INPUT_HASHES[k] for k,p in INPUTS.items()),"Upstream files changed during rendering")
status="completed" if {e["key"] for e in entries}==set(PARTS) else "pending"
manifest={"schema_version":1,"project_id":PROJECT_ID,"run_id":RUN_ID,"script_run_id":script["run_id"],"scene_match_run_id":match["run_id"],"voice_run_id":voice["run_id"],"subtitle_run_id":sub["run_id"],"source_hash":sub["source_hash"],"status":status,"parts":entries,"config":CONFIG,"created_at":now()}
write_json(OUT/"render_manifest.json",manifest)
if status=="completed":
    active=PROJECT_DIR/"renders/render_manifest.json"
    write_json(active,manifest)
    set_stage(status,{"manifest":relative(active)})
else: set_stage(status,{"manifest":relative(OUT/"render_manifest.json")})
print("Status:",status,"|",len(entries),"of",len(PARTS),"videos")
print("Gemini requests: 0")
print("Next: 11_thumbnail_generation.ipynb" if status=="completed" else "Rerun with the same settings to finish all videos.")
