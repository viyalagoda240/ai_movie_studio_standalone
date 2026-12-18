# Ported from the supplied notebook: 09_subtitle_alignment.ipynb
import os, json
from pathlib import Path
SETTINGS = json.loads((Path(os.environ["STUDIO_DATA"])/"Projects"/os.environ["STUDIO_PROJECT"]/"settings.json").read_text(encoding="utf-8"))
def discard_display(*args, **kwargs): pass

# Former notebook cell 2
PROJECT_ID = "proj_20261126_055557_7aba05"
DRIVE_ROOT_NAME = "AI_Movie_Studio"
MAX_LINE_CHARS = 42          # Unicode code points; not physical glyph width
MAX_LINES = 2
TARGET_CUE_SECONDS = 4.5
MIN_CUE_SECONDS = 0.8
PAUSE_SNAP_SECONDS = 0.40
REVISION = "v1"             # change if deliberately creating a new output version
STAGE = "09_subtitle_alignment"
PROJECT_ID = os.environ["STUDIO_PROJECT"]
DRIVE_ROOT_NAME = Path(os.environ["STUDIO_DATA"]).name


# Former notebook cell 4
import json, hashlib, os, math, re, wave, array, sys, datetime, statistics
from pathlib import Path

from IPython.display import display, Audio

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

require(bool(re.fullmatch(r"[A-Za-z0-9_-]+",PROJECT_ID)),"Invalid project ID")
PROJECT_DIR=Path(os.environ["STUDIO_DATA"]).parent/DRIVE_ROOT_NAME/"Projects"/PROJECT_ID
P=PROJECT_DIR/"project.json"
project=read_json(P)
require(project["project_id"]==PROJECT_ID and project.get("rights",{}).get("confirmed") is True,"Project or rights confirmation invalid")
require(project.get("stages",{}).get("08_voice_generation")=="completed","Complete Notebook 08 first")
INPUTS={"voice":PROJECT_DIR/"audio/voice_manifest.json","script":PROJECT_DIR/"scripts/script_manifest.json","match":PROJECT_DIR/"scene_matches/scene_match_manifest.json"}
voice,script,match=(read_json(INPUTS[k]) for k in ("voice","script","match"))
require(all(x["project_id"]==PROJECT_ID for x in (voice,script,match)) and voice["status"]==match["status"]=="completed" and all(e.get("approved") for e in script["parts"]),"Incomplete or mismatched upstream manifests")
require(voice["script_run_id"]==match["script_run_id"]==script["run_id"] and voice["scene_match_run_id"]==match["run_id"] and voice["source_hash"]==match["source_hash"]==script["source_hash"],"Upstream run IDs changed")
INPUT_HASHES={k:file_hash(p) for k,p in INPUTS.items()}
SAMPLE_RATE=voice["config"]["sample_rate"]
require(SAMPLE_RATE==24000,"Expected 24 kHz source audio")
require(MAX_LINE_CHARS>=15 and 1<=MAX_LINES<=3 and TARGET_CUE_SECONDS>=MIN_CUE_SECONDS>0 and PAUSE_SNAP_SECONDS>=0,"Invalid caption settings")
SM={e["key"]:e for e in script["parts"]}; MM={e["key"]:e for e in match["parts"]}; VM={e["key"]:e for e in voice["parts"]}
require(set(SM)==set(MM)==set(VM) and len(SM)==len(script["parts"])==len(match["parts"])==len(voice["parts"]) and SM,"Parts missing or duplicated")
CONFIG={"algorithm":"measured_segment_pause_estimate_v1","max_line_chars":MAX_LINE_CHARS,"max_lines":MAX_LINES,"target_cue_seconds":TARGET_CUE_SECONDS,"min_cue_seconds":MIN_CUE_SECONDS,"pause_snap_seconds":PAUSE_SNAP_SECONDS,"revision":REVISION,"input_hashes":INPUT_HASHES}
RUN_ID="sub_"+digest(CONFIG)[:16]
OUT=PROJECT_DIR/"subtitles"/RUN_ID
print("Subtitle run:",RUN_ID,"|",len(VM),"video parts")

# Former notebook cell 6
def pcm_frames(path):
    with wave.open(str(path),"rb") as w:
        require((w.getnchannels(),w.getsampwidth(),w.getframerate(),w.getcomptype())==(1,2,SAMPLE_RATE,"NONE"),f"Invalid WAV format: {path.name}")
        n=w.getnframes()
        require(n>0,"Empty WAV")
        require(len(w.readframes(n))==n*2,"Truncated WAV")
        return n

PARTS={}
for key,e in VM.items():
    require(re.fullmatch(r"(si-LK|en)/part_[0-9]{3}",key) is not None,"Invalid part key")
    s=SM[key]; m=MM[key]
    require(e["status"]=="completed" and s.get("approved") and m.get("approved"),f"Incomplete part: {key}")
    require(e["script_hash"]==s["draft_hash"]==m["script_hash"],f"Script mismatch: {key}")
    raw=read_json(project_path(s["approved_script"]))
    d={k:v for k,v in raw.items() if k not in ("status","approved_at","draft_hash","quality_report")}
    require(raw["status"]=="approved" and digest(d)==raw["draft_hash"]==e["script_hash"],f"Changed approved script: {key}")
    live=read_json(project_path(s["draft"]))
    fields=("segment_id","sequence","text","event_orders","source_chapter","source_segment_id")
    def editable(r): return [r.get(k).strip() if k=="text" else list(dict.fromkeys(r.get(k,[]))) if k=="event_orders" else r.get(k) for k in fields]
    require(live["title"]==d["title"] and [editable(r) for r in live["segments"]]==[editable(r) for r in d["segments"]],f"Draft changed: {key}")
    t=read_json(project_path(e["timing"]))
    require(t["part_key"]==key and t["run_id"]==voice["run_id"] and t["script_hash"]==e["script_hash"] and t["narration_wav"]==e["narration_wav"],f"Timing mismatch: {key}")
    require(t["timing_basis"]=="measured_pcm_frames", "Unexpected timing source")
    require(len(t["segments"])==len(d["segments"])==e["segments_generated"]==e["segments_total"]>0,"Segment count mismatch")
    combined=project_path(t["narration_wav"])
    require(file_hash(combined)==t["wav_sha256"],f"Combined audio changed: {key}")
    cursor=0
    for i,(r,seg) in enumerate(zip(t["segments"],d["segments"]),1):
        require(r["sequence"]==seg["sequence"]==i and r["segment_id"]==seg["segment_id"] and r["text"]==seg["text"] and r["event_orders"]==seg["event_orders"] and bool(r["text"].strip()),f"Text/sequence mismatch: {key} #{i}")
        p=project_path(r["wav"])
        require(file_hash(p)==r["wav_sha256"],f"Audio changed: {key} #{i}")
        n=pcm_frames(p)
        require(n==r["frames"] and abs(r["start_seconds"]-cursor/SAMPLE_RATE)<1e-6 and abs(r["duration_seconds"]-n/SAMPLE_RATE)<1e-6,"Invalid segment timing")
        cursor+=n
        require(abs(r["end_seconds"]-cursor/SAMPLE_RATE)<1e-6,"Invalid segment end")
    require(pcm_frames(combined)==cursor and abs(t["duration_seconds"]-cursor/SAMPLE_RATE)<1e-6 and abs(e["duration_seconds"]-cursor/SAMPLE_RATE)<1e-6,"Combined duration mismatch")
    PARTS[key]=t
    print(key,"|",len(t["segments"]),"segments |",round(cursor/SAMPLE_RATE/60,2),"min")
print("Validated",sum(len(t["segments"]) for t in PARTS.values()),"segments")

# Former notebook cell 8
def wrap_words(words):
    lines=[]; line=""
    for w in words:
        if line and len(line)+1+len(w)>MAX_LINE_CHARS:
            lines.append(line); line=w
        else: line=(line+" "+w).strip()
    if line: lines.append(line)
    return lines

def chunks(text,duration):
    words=text.split()
    require(words,"Empty subtitle text")
    target=max(1,math.ceil(duration/TARGET_CUE_SECONDS))
    budget=max(1,math.ceil(sum(len(w)+1 for w in words)/target))
    budget=min(budget,MAX_LINE_CHARS*MAX_LINES)
    groups=[]; cur=[]
    for w in words:
        trial=cur+[w]
        if cur and (len(wrap_words(trial))>MAX_LINES or len(" ".join(trial))>budget):
            groups.append(cur); cur=[]
        cur.append(w)
        if w.endswith((".","!","?","…","෴")) and len(" ".join(cur))>=budget*.55:
            groups.append(cur); cur=[]
    if cur: groups.append(cur)
    require([w for g in groups for w in g]==words,"Chunking lost text")
    return groups

def quiet_windows(path):
    # 20 ms non-overlapping RMS blocks; relative quiet threshold.
    with wave.open(str(path),"rb") as w:
        block=max(1,int(SAMPLE_RATE*.02)); rms=[]; positions=[]; start=0
        while True:
            b=w.readframes(block)
            if not b: break
            vals=array.array("h"); vals.frombytes(b)
            if sys.byteorder!="little": vals.byteswap()
            rms.append(math.sqrt(sum(v*v for v in vals)/len(vals)))
            positions.append((start+len(vals)/2)/SAMPLE_RATE); start+=len(vals)
    if not rms: return []
    sorted_rms=sorted(rms); level=max(25,sorted_rms[int(.80*(len(rms)-1))]*.10)
    # Require at least ~60ms of quiet, use centers of contiguous runs.
    runs=[]; start=None
    for i,val in enumerate(rms+[float("inf")]):
        if val<=level and start is None: start=i
        elif val>level and start is not None:
            if i-start>=3: runs.append((positions[start]+positions[i-1])/2)
            start=None
    return runs

def time_groups(groups,duration,pauses):
    n=len(groups); weights=[max(1,len(" ".join(g))) for g in groups]; total=sum(weights)
    min_step=min(MIN_CUE_SECONDS,duration/(2*n))
    bounds=[0.0]; used=0; snapped=[]
    for i,w in enumerate(weights[:-1],1):
        used+=w; ideal=duration*used/total
        lo=bounds[-1]+min_step; hi=duration-(n-i)*min_step
        base=max(lo,min(hi,ideal))
        choices=[p for p in pauses if lo<=p<=hi and abs(p-base)<=PAUSE_SNAP_SECONDS]
        chosen=min(choices,key=lambda p:abs(p-base)) if choices else base
        bounds.append(chosen); snapped.append(bool(choices))
    bounds.append(duration)
    return bounds,snapped

def build_cues(t):
    cues=[]; warnings=[]; snapped_count=0
    for r in t["segments"]:
        seq=r["sequence"]; start=r["start_seconds"]; end=r["end_seconds"]; duration=end-start
        groups=chunks(r["text"],duration)
        bounds,snapped=time_groups(groups,duration,quiet_windows(project_path(r["wav"])))
        snapped_count+=sum(snapped)
        # Round absolute boundaries once. Adjacent cues share the same integer boundary.
        ms=[round((start+b)*1000) for b in bounds]; ms[-1]=round(end*1000)
        require(all(b>a for a,b in zip(ms,ms[1:])),f"Sub-millisecond cue in segment {seq}")
        for j,g in enumerate(groups):
            lines=wrap_words(g); text="\n".join(lines)
            seconds=(ms[j+1]-ms[j])/1000
            flags=[]
            if max(map(len,lines))>MAX_LINE_CHARS or len(lines)>MAX_LINES: flags.append("line_length")
            if seconds<MIN_CUE_SECONDS: flags.append("short_cue")
            if seconds>6: flags.append("long_cue")
            if len(" ".join(g))/seconds>22: flags.append("high_reading_speed")
            if r.get("duration_warning"): flags.append("upstream_duration_warning")
            c={"index":len(cues)+1,"segment_id":r["segment_id"],"sequence":seq,"start_ms":ms[j],"end_ms":ms[j+1],"text":text,"timing_basis":"segment_measured_interior_estimated","warnings":flags}
            cues.append(c)
            if flags: warnings.append({"cue":c["index"],"sequence":seq,"flags":flags})
    require(cues and all(c["end_ms"]>c["start_ms"]>=0 for c in cues),"Invalid cue range")
    require(cues[0]["start_ms"]==0 and cues[-1]["end_ms"]==round(t["duration_seconds"]*1000) and all(a["end_ms"]==b["start_ms"] for a,b in zip(cues,cues[1:])),"Cue timeline has gaps/overlaps")
    require(" ".join(c["text"] for c in cues).split()==" ".join(r["text"] for r in t["segments"]).split(),"Subtitle text changed")
    return cues,warnings,snapped_count

def srt_time(ms):
    h,rem=divmod(ms,3600000); m,rem=divmod(rem,60000); s,ms=divmod(rem,1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
def to_srt(cues):
    return "\n\n".join(f"{c['index']}\n{srt_time(c['start_ms'])} --> {srt_time(c['end_ms'])}\n{c['text']}" for c in cues)+"\n"

# Former notebook cell 10
def save_generated(path,text):
    # Avoid silently overwriting user-modified subtitle files on reruns.
    if path.exists():
        require(path.read_text(encoding="utf-8")==text,f"Existing generated file differs: {relative(path)}. Change REVISION in Settings to create a new version.")
    else: write_text(path,text)

entries=[]
for key,t in PARTS.items():
    cues,warnings,snaps=build_cues(t)
    folder=OUT/key; srt=folder/"narration.srt"; cj=folder/"cues.json"; report=folder/"quality_report.json"
    save_generated(srt,to_srt(cues))
    save_generated(cj,json.dumps({"key":key,"duration_seconds":t["duration_seconds"],"timing_basis":"measured_segment_pause_estimate_v1","cues":cues},ensure_ascii=False,indent=2))
    quality={"key":key,"cues":len(cues),"pause_snapped_boundaries":snaps,"warnings":warnings,"upstream_duration_warnings":sum(bool(r.get("duration_warning")) for r in t["segments"]),"speech_verification":"not_performed","word_alignment":"not_performed"}
    save_generated(report,json.dumps(quality,ensure_ascii=False,indent=2))
    entries.append({"key":key,"language":t["language"],"part_number":t["part_number"],"status":"completed","script_hash":t["script_hash"],"srt":relative(srt),"srt_sha256":file_hash(srt),"cues_json":relative(cj),"cues_sha256":file_hash(cj),"quality_report":relative(report),"narration_wav":t["narration_wav"],"wav_sha256":t["wav_sha256"],"timing":VM[key]["timing"],"duration_seconds":t["duration_seconds"],"cue_count":len(cues),"warning_count":len(warnings),"upstream_duration_warnings":quality["upstream_duration_warnings"]})
    print(key,"COMPLETE |",len(cues),"cues |",round(t["duration_seconds"]/60,2),"min |",len(warnings),"flagged cues")

# Former notebook cell 12
require(all(file_hash(p)==INPUT_HASHES[k] for k,p in INPUTS.items()),"Upstream manifest changed during processing")
require(len(entries)==len(VM) and all(e["status"]=="completed" for e in entries),"Not all parts are complete")
manifest={"schema_version":1,"project_id":PROJECT_ID,"run_id":RUN_ID,"script_run_id":script["run_id"],"scene_match_run_id":match["run_id"],"voice_run_id":voice["run_id"],"source_hash":voice["source_hash"],"status":"completed","parts":entries,"config":CONFIG,"timing_basis":"measured_segment_pause_estimate_v1","speech_verification":"not_performed","word_alignment":"not_performed","created_at":now()}
write_json(OUT/"run_config.json",CONFIG)
write_json(OUT/"subtitle_manifest.json",manifest)
active=PROJECT_DIR/"subtitles/subtitle_manifest.json"
write_json(active,manifest)
p=read_json(P); p.setdefault("stages",{})[STAGE]="completed"
p["subtitle_alignment"]={"status":"completed","run_id":RUN_ID,"manifest":relative(active)}; p["updated_at"]=now(); write_json(P,p)
write_json(PROJECT_DIR/"checkpoints"/f"checkpoint_{STAGE}.json",{"stage":STAGE,"status":"completed","run_id":RUN_ID,"manifest":relative(OUT/"subtitle_manifest.json"),"saved_at":now()})
print("Status: completed |",len(entries),"of",len(VM),"parts")
print("Total subtitle cues:",sum(e["cue_count"] for e in entries))
print("Gemini requests: 0")
print("Timing: measured narration segment boundaries; estimated internal cue timing")
print("Next: 10_timeline_and_rendering.ipynb")

# Former notebook cell 14
for e in entries:
    print("\n",e["key"],"—",e["srt"])
    print(project_path(e["srt"]).read_text(encoding="utf-8").split("\n\n")[0])
