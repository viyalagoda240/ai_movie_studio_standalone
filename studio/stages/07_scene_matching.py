# Ported from the supplied notebook: 07_scene_matching_v3_auto_approve.ipynb
import os, json
from pathlib import Path
SETTINGS = json.loads((Path(os.environ["STUDIO_DATA"])/"Projects"/os.environ["STUDIO_PROJECT"]/"settings.json").read_text(encoding="utf-8"))
def discard_display(*args, **kwargs): pass

# Former notebook cell 2
PROJECT_ID = "proj_20261126_055557_7aba05"
DRIVE_ROOT_NAME = "AI_Movie_Studio"
TOP_K = 12
NEIGHBOR_RADIUS = 2
MAX_CLIP_SECONDS = 8.0  # editing preference, not a copyright rule
MIN_CLIP_SECONDS = 0.5
APPROVE_PARTS = []  # no manual approval prompts in automatic mode
AUTO_RECOVER = True
ALLOW_NEARBY_RECOVERY = True  # only related, non-dark candidates; always requires review

AUTO_ACCEPT_ALL = True  # user requested automatic acceptance, not personal review
ALLOW_REPEAT_FALLBACK = True  # repeat event-linked footage only when a duration gap remains

PROJECT_ID = os.environ["STUDIO_PROJECT"]
DRIVE_ROOT_NAME = Path(os.environ["STUDIO_DATA"]).name


# Former notebook cell 4
import json, hashlib, math, re, os, datetime, csv, subprocess, shutil, tempfile, zipfile
from pathlib import Path
from collections import Counter
from IPython.display import display, Image, Video

STAGE = "07_scene_matching"
class NotReady(RuntimeError): pass
def require(ok, message):
    if not ok: raise NotReady(message)
def canonical(x): return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
def digest(x): return hashlib.sha256(canonical(x).encode("utf-8")).hexdigest()
def read_json(p): return json.loads(Path(p).read_text(encoding="utf-8"))
def now(): return datetime.datetime.now(datetime.timezone.utc).isoformat()
def write_json(p, x):
    p=Path(p); p.parent.mkdir(parents=True, exist_ok=True)
    t=p.with_name(p.name+".tmp")
    t.write_text(json.dumps(x,ensure_ascii=False,indent=2),encoding="utf-8"); os.replace(t,p)
def project_path(rel):
    p=(PROJECT_DIR/rel).resolve()
    require(p.is_relative_to(PROJECT_DIR.resolve()),"Invalid project-relative path")
    return p
def relative(p): return str(Path(p).relative_to(PROJECT_DIR))

require(bool(re.fullmatch(r"[A-Za-z0-9_-]+",PROJECT_ID)), "Invalid project ID")
PROJECT_DIR=Path(os.environ["STUDIO_DATA"]).parent/DRIVE_ROOT_NAME/"Projects"/PROJECT_ID
project=read_json(PROJECT_DIR/"project.json")
require(project["project_id"]==PROJECT_ID and project.get("rights",{}).get("confirmed") is True,"Project or rights confirmation invalid")
require(project.get("stages",{}).get("05_gemini_movie_analysis")=="completed","Finish notebook 05")
require(project.get("stages",{}).get("06_story_and_script_generation")=="completed","Approve all scripts in notebook 06")
MANIFEST_PATH=PROJECT_DIR/"scripts/script_manifest.json"
manifest=read_json(MANIFEST_PATH)
require(manifest["project_id"]==PROJECT_ID and bool(manifest["parts"]),"Script manifest missing or mismatched")
paths={"scene_index":"scenes/scene_index.json","scene_data":"analysis/scene_analysis.json","chars":"analysis/characters.json","timeline":"analysis/story_timeline.json","movie":"analysis/movie_analysis.json"}
sources={k:read_json(PROJECT_DIR/v) for k,v in paths.items()}
SOURCE_HASH=digest(sources)
require(manifest["source_hash"]==SOURCE_HASH,"Analysis changed after script approval; review notebook 06 again")
SCRIPT_RUN=manifest["run_id"]
SCENES={s["scene_id"]:s for s in sources["scene_index"]["scenes"]}
ANALYSIS={s["scene_id"]:s for s in sources["scene_data"]["scenes"]}
EVENTS={e["event_order"]:e for e in sources["timeline"]["events"]}
CHARS={c["id"]:c for c in sources["chars"]["characters"]}
require(len(SCENES)==len(ANALYSIS)==len(sources["scene_data"]["scenes"]) and set(SCENES)==set(ANALYSIS) and bool(EVENTS),"Invalid scene coverage")
require(all(not a.get("analysis_failed") for a in ANALYSIS.values()),"Failed scene analysis")
require(all(0<=s["start_seconds"]<s["end_seconds"]<=sources["scene_index"]["video"]["duration_seconds"]+.01 for s in SCENES.values()),"Invalid scene timestamps")
require(all(e["scene_ids"] and set(e["scene_ids"])<=set(SCENES) for e in EVENTS.values()),"Invalid event references")
require(sources["scene_index"]["detection"]["source_sha256"]==project["source"]["sha256"],"Source fingerprint mismatch")
SCRIPTS={}
for entry in manifest["parts"]:
    key=entry["key"]
    require(entry.get("approved") is True and entry.get("approved_script"),f"Unapproved script: {key}")
    saved=read_json(project_path(entry["approved_script"]))
    d={k:v for k,v in saved.items() if k not in ("status","approved_at","draft_hash","quality_report")}
    require(saved["status"]=="approved" and digest(d)==saved["draft_hash"]==entry["draft_hash"],f"Approval hash mismatch: {key}")
    require(d["run_id"]==SCRIPT_RUN and d["source_hash"]==SOURCE_HASH and d["project_id"]==PROJECT_ID and d["language"]==entry["language"] and d["part_number"]==entry["part_number"],f"Script metadata mismatch: {key}")
    plan=read_json(project_path(entry["language_plan"]))
    require(d["plan_hash"]==digest(plan),f"Language plan mismatch: {key}")
    raw=read_json(project_path(entry["draft"]))
    # The editable draft may have stale derived fields; compare the editable content.
    fields=("segment_id","sequence","text","event_orders","source_chapter","source_segment_id")
    def editable(s):
        return [s.get(k).strip() if k=="text" else list(dict.fromkeys(s.get(k,[]))) if k=="event_orders" else s.get(k) for k in fields]
    require(raw["title"]==d["title"] and [editable(s) for s in raw["segments"]]==[editable(s) for s in d["segments"]],f"Draft edited after approval: {key}")
    allowed=set(plan["parts"][d["part_number"]-1]["event_orders"])
    require(key not in SCRIPTS and d["segments"],"Duplicate or empty script")
    require([s["sequence"] for s in d["segments"]]==list(range(1,len(d["segments"])+1)),"Segment order invalid")
    for s in d["segments"]:
        require(s["text"].strip() and s["event_orders"] and set(s["event_orders"])<=allowed and set(s["event_orders"])<=set(EVENTS) and math.isfinite(s["estimated_duration_seconds"]) and s["estimated_duration_seconds"]>0,"Invalid narration segment")
        require(set(s["candidate_scene_ids"])=={sid for e in s["event_orders"] for sid in EVENTS[e]["scene_ids"]},"Candidate references changed")
    SCRIPTS[key]=d
require(len({s["segment_id"] for d in SCRIPTS.values() for s in d["segments"]})==sum(len(d["segments"]) for d in SCRIPTS.values()),"Duplicate segment ID")
require(1<=TOP_K<=50 and 0<=NEIGHBOR_RADIUS<=10 and 0<MIN_CLIP_SECONDS<=MAX_CLIP_SECONDS,"Invalid ranking settings")
CONFIG={"script_run":SCRIPT_RUN,"source_hash":SOURCE_HASH,"scripts":{k:digest(d) for k,d in SCRIPTS.items()},"top_k":TOP_K,"neighbor_radius":NEIGHBOR_RADIUS,"max_clip_seconds":MAX_CLIP_SECONDS,"min_clip_seconds":MIN_CLIP_SECONDS,"method":"event_rank_v1"}
RUN_ID="matches_"+digest(CONFIG)[:16]
OUT=PROJECT_DIR/"scene_matches"/RUN_ID
write_json(OUT/"run_config.json",CONFIG)
print(f"{len(SCRIPTS)} approved scripts; {sum(len(d['segments']) for d in SCRIPTS.values())} narration segments; {len(SCENES)} scenes; {len(EVENTS)} events")
print("Matching run:",RUN_ID)

# Former notebook cell 6
STOP=set("a an the to of and in on at for is was were be been it he she they his her their this that with as by from then into while are or".split())
def tokens(text):
    return {w for w in re.findall(r"[a-z0-9]+",str(text).lower()) if w not in STOP and len(w)>1}
def overlap(a,b):
    return len(a&b)/max(1,len(a))
report_path=PROJECT_DIR/"analysis/review_report.json"
report=read_json(report_path) if report_path.exists() else {}
DARK=set(report.get("calibration",{}).get("very_dark_scenes",[]))
IDS=sorted(SCENES)
POS={sid:i for i,sid in enumerate(IDS)}
def character_ids(a): return {c["character_id"] for c in a.get("characters",[])}
def scene_words(a):
    names=[str(CHARS.get(c,{}).get("name") or CHARS.get(c,{}).get("label") or "") for c in character_ids(a)]
    return tokens(" ".join([a.get("visual_description",""),a.get("location","")," ".join(a.get("events",[])),a.get("dialogue_summary","")," ".join(names)]))
WORDS={sid:scene_words(a) for sid,a in ANALYSIS.items()}
def rank(segment,language):
    es=[EVENTS[e] for e in segment["event_orders"]]
    direct={sid for e in es for sid in e["scene_ids"]}
    pool=set(direct)
    for sid in direct:
        i=POS[sid]; pool.update(IDS[max(0,i-NEIGHBOR_RADIUS):i+NEIGHBOR_RADIUS+1])
    event_words=tokens(" ".join(e["description"] for e in es))
    narration_words=tokens(segment["text"]) if language=="en" else set()
    chars={c for e in es for c in e.get("characters",[])}
    rows=[]
    for sid in pool:
        s=SCENES[sid]; a=ANALYSIS[sid]; duration=s["end_seconds"]-s["start_seconds"]
        if duration<MIN_CLIP_SECONDS: continue
        distance=min(abs(POS[sid]-POS[x]) for x in direct)
        ev=overlap(event_words,WORDS[sid]); nar=overlap(narration_words,WORDS[sid]); ch=overlap(chars,character_ids(a))
        flags=[]
        if sid in DARK: flags.append("very_dark_frame")
        if a.get("dialogue_uncertain"): flags.append("uncertain_dialogue")
        if a.get("needs_review"): flags.append("analysis_needs_review")
        if a.get("confidence")=="low": flags.append("low_analysis_confidence")
        if sid not in direct: flags.append("neighbor_only")
        if any(e.get("needs_review") or e.get("confidence")=="low" for e in es): flags.append("event_needs_review")
        if any(e.get("confidence")=="medium" for e in es): flags.append("event_inferred")
        score=(.48 if sid in direct else .16/(1+distance))+.20*ev+.10*ch+(.15*nar if narration_words else 0)+.04*min(duration/MAX_CLIP_SECONDS,1)
        score-=.18*(sid in DARK)+.07*bool(a.get("dialogue_uncertain"))+.10*bool(a.get("needs_review"))+.10*(a.get("confidence")=="low")
        rows.append({"scene_id":sid,"source_in":s["start_seconds"],"source_out":s["end_seconds"],"duration_seconds":round(duration,3),"ranking_score":round(max(0,min(1,score)),4),"direct_event_reference":sid in direct,"event_orders":[e["event_order"] for e in es if sid in e["scene_ids"]],"flags":flags,"description":a["visual_description"],"explanation":f"{'Event reference' if sid in direct else 'Nearby alternative'}; event keyword overlap {ev:.2f}; character overlap {ch:.2f}"+(f"; English narration overlap {nar:.2f}" if narration_words else "")})
    rows.sort(key=lambda r:(-r["ranking_score"],r["scene_id"]))
    return rows
def propose(segment,ranked,used):
    need=segment["estimated_duration_seconds"]; selected=[]
    # Only automatically suggest directly referenced footage; neighbors remain manual options.
    viable=[r for r in ranked if r["direct_event_reference"]]
    viable.sort(key=lambda r:(-(r["ranking_score"]-.10*used[r["scene_id"]]),r["scene_id"]))
    for r in viable:
        if need<MIN_CLIP_SECONDS: break
        length=min(need,MAX_CLIP_SECONDS,r["duration_seconds"])
        if length<MIN_CLIP_SECONDS: continue
        start=r["source_in"]+max(0,(r["duration_seconds"]-length)/2)
        start=round(start,3); end=round(min(r["source_out"],start+length),3)
        if end-start+1e-6<MIN_CLIP_SECONDS: continue
        selected.append({"kind":"source_clip","scene_id":r["scene_id"],"source_in":start,"source_out":end})
        used[r["scene_id"]]+=1; need-=end-start
    selected.sort(key=lambda c:c["source_in"])
    return selected
def part_path(key):
    return OUT/key/"matches.json"
def build_part(key,d):
    used=Counter(); rows=[]
    for s in d["segments"]:
        ranked=rank(s,d["language"])
        proposal=propose(s,ranked,used)
        keep={c["scene_id"] for c in proposal}
        candidates=[r for i,r in enumerate(ranked) if i<TOP_K or r["scene_id"] in keep]
        gap=max(0,s["estimated_duration_seconds"]-sum(c["source_out"]-c["source_in"] for c in proposal))
        rows.append({"segment_id":s["segment_id"],"sequence":s["sequence"],"text":s["text"],"event_orders":s["event_orders"],"estimated_duration_seconds":s["estimated_duration_seconds"],"candidates":candidates,"selection":proposal,"initial_gap_seconds":round(gap,3),"review":None})
    return {"schema_version":1,"project_id":PROJECT_ID,"run_id":RUN_ID,"script_run_id":SCRIPT_RUN,"script_hash":digest(d),"part_key":key,"segments":rows}

# Former notebook cell 8
def selection_duration(clips):
    return sum(c["source_out"]-c["source_in"] if c["kind"]=="source_clip" else c["duration_seconds"] for c in clips)
def validate_selection(clips):
    require(isinstance(clips,list),"Selection must be a list")
    for c in clips:
        if c["kind"]=="source_clip":
            require(c["scene_id"] in SCENES,"Unknown scene")
            sc=SCENES[c["scene_id"]]; a,b=c["source_in"],c["source_out"]
            require(math.isfinite(a) and math.isfinite(b) and sc["start_seconds"]<=a<b<=sc["end_seconds"] and b-a>=MIN_CLIP_SECONDS-.001,"Clip outside source scene or too short")
        elif c["kind"]=="alternative_visual":
            require(math.isfinite(c["duration_seconds"]) and c["duration_seconds"]>0 and str(c.get("description","")).strip(),"Specify the alternative visual")
        else: raise NotReady("Unknown visual kind")
def review_hash(row):
    return digest({k:row[k] for k in ("segment_id","text","event_orders","estimated_duration_seconds","selection")})
def reviewed(row):
    r=row.get("review") or {}
    return r.get("hash")==review_hash(row) and r.get("rights_checked") is True and r.get("visual_relevance_checked") is True and bool(str(r.get("notes","")).strip())
def load_part(key):
    d=read_json(part_path(key)); script=SCRIPTS[key]
    require(d["run_id"]==RUN_ID and d["part_key"]==key and d["script_hash"]==digest(script) and d["project_id"]==PROJECT_ID,"Match file metadata mismatch")
    require(len(d["segments"])==len(script["segments"]),"Segment count changed")
    for r,s in zip(d["segments"],script["segments"]):
        require(all(r[k]==s[k] for k in ("segment_id","sequence","text","event_orders","estimated_duration_seconds")),"Match file narration changed")
        validate_selection(r["selection"])
    return d
def summary(d):
    rows=d["segments"]
    return {"segments":len(rows),"reviewed":sum(reviewed(r) for r in rows),"segments_with_gap":sum(selection_duration(r["selection"])+.05<r["estimated_duration_seconds"] for r in rows),"segments_with_alternative":sum(any(c["kind"]=="alternative_visual" for c in r["selection"]) for r in rows)}
for key,d in SCRIPTS.items():
    p=part_path(key)
    if not p.exists(): write_json(p,build_part(key,d))
    else: print("Reusing existing matches:",key)
    print(key,summary(load_part(key)))
print("Saved in:",OUT)

# Former notebook cell 10
def export_review(key):
    data=load_part(key); p=part_path(key).with_name("review.csv")
    with p.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.writer(f); w.writerow(["segment","narration","event_orders","estimated_seconds","selected_scenes","selected_seconds","gap_seconds","candidate_scenes","flags","reviewed"])
        for r in data["segments"]:
            dur=selection_duration(r["selection"])
            w.writerow([r["sequence"],r["text"],r["event_orders"],r["estimated_duration_seconds"],[c.get("scene_id",c["kind"]) for c in r["selection"]],round(dur,2),round(max(0,r["estimated_duration_seconds"]-dur),2),[c["scene_id"] for c in r["candidates"]],sorted({f for c in r["candidates"] if any(x.get("scene_id")==c["scene_id"] for x in r["selection"]) for f in c["flags"]}),reviewed(r)])
    return p
for key in SCRIPTS: print(export_review(key))

# Former notebook cell 12
def get_row(key,number):
    d=load_part(key)
    require(isinstance(number,int) and 1<=number<=len(d["segments"]),"Invalid narration segment number")
    return d,d["segments"][number-1]
def show_segment(key,number):
    _,r=get_row(key,number)
    print(key,"segment",number,"—",r["text"])
    print("Events:",[(e,EVENTS[e]["description"]) for e in r["event_orders"]])
    print("Estimated seconds:",r["estimated_duration_seconds"],"Selected seconds:",round(selection_duration(r["selection"]),3),"Reviewed:",reviewed(r))
    print("Current selection:",json.dumps(r["selection"],ensure_ascii=False,indent=2))
    for c in r["candidates"]:
        print(f"Scene {c['scene_id']} | {c['source_in']:.2f}–{c['source_out']:.2f}s | score {c['ranking_score']:.2f} | {', '.join(c['flags']) or 'no recorded flags'}")
        print(" ",c["description"],"—",c["explanation"])
def show_frame(scene_id):
    require(scene_id in SCENES,"Unknown scene")
    archive=project_path(sources["scene_index"]["frames"]["archive"])
    with zipfile.ZipFile(archive) as z:
        names=sorted(n for n in z.namelist() if Path(n).name.startswith(f"scene_{scene_id:04d}_") and n.lower().endswith(".jpg"))
        require(bool(names),"No saved frame; use preview_clip")
        discard_display(Image(data=z.read(names[len(names)//2]),width=480))
def source_clip(scene_id,start=None,end=None):
    s=SCENES[scene_id]; a=s["start_seconds"] if start is None else float(start)
    b=min(s["end_seconds"],a+MAX_CLIP_SECONDS) if end is None else float(end)
    c={"kind":"source_clip","scene_id":scene_id,"source_in":a,"source_out":b}
    validate_selection([c]); return c
def alternative_visual(seconds,description):
    c={"kind":"alternative_visual","duration_seconds":float(seconds),"description":str(description)}
    validate_selection([c]); return c
def preview_clip(scene_id,start=None,end=None):
    clip=source_clip(scene_id,start,end)
    require(shutil.which("ffmpeg") is not None,"FFmpeg is missing; install it in Colab")
    source=PROJECT_DIR/"source"/Path(project["source"]["project_path"]).name
    require(source.is_file() and source.stat().st_size==project["source"]["size_bytes"],"Source missing or size mismatch")
    # Verify the source once per runtime before making previews.
    global PREVIEW_SOURCE_VERIFIED
    if not globals().get("PREVIEW_SOURCE_VERIFIED",False):
        h=hashlib.sha256()
        with source.open("rb") as f:
            for block in iter(lambda:f.read(8*1024*1024),b""): h.update(block)
        require(h.hexdigest()==project["source"]["sha256"],"Source checksum mismatch")
        PREVIEW_SOURCE_VERIFIED=True
    folder=Path(tempfile.mkdtemp(prefix="movie_match_")); out=folder/"preview.mp4"
    try:
        cmd=["ffmpeg","-hide_banner","-loglevel","error","-y","-ss",str(clip["source_in"]),"-i",str(source),"-t",str(clip["source_out"]-clip["source_in"]),"-an","-vf","scale=640:-2","-c:v","libx264","-pix_fmt","yuv420p","-movflags","+faststart",str(out)]
        result=subprocess.run(cmd,capture_output=True,text=True)
        require(result.returncode==0,result.stderr[-1500:])
        discard_display(Video(str(out),embed=True))
    finally: shutil.rmtree(folder,ignore_errors=True)
def invalidate_active(key):
    active=PROJECT_DIR/"scene_matches/scene_match_manifest.json"
    if active.exists():
        m=read_json(active)
        if m.get("run_id")==RUN_ID:
            for e in m["parts"]:
                if e["key"]==key:
                    e["approved"]=False; e["approved_matches"]=None
            m["status"]="needs_review"; m["created_at"]=now()
            write_json(active,m)
    p=read_json(PROJECT_DIR/"project.json")
    if p.get("scene_matching",{}).get("run_id")==RUN_ID:
        p.setdefault("stages",{})[STAGE]="needs_review"
        p["scene_matching"]["status"]="needs_review"; p["updated_at"]=now()
        write_json(PROJECT_DIR/"project.json",p)
        write_json(PROJECT_DIR/"checkpoints"/f"checkpoint_{STAGE}.json",{"stage":STAGE,"status":"needs_review","saved_at":now(),"details":p["scene_matching"]})
def set_selection(key,number,clips):
    validate_selection(clips)
    d,r=get_row(key,number); r["selection"]=clips; r["review"]=None
    invalidate_active(key); write_json(part_path(key),d); export_review(key)
    print("Saved edit; review required:",key,number)
def pending(key):
    d=load_part(key)
    print("Pending review:",[r["sequence"] for r in d["segments"] if not reviewed(r)])
def approve_segment(key,number,notes):
    d,r=get_row(key,number); validate_selection(r["selection"])
    require(r["selection"] and selection_duration(r["selection"])+.05>=r["estimated_duration_seconds"],"Insufficient selected duration; add relevant footage or a planned alternative visual")
    require(str(notes).strip(),"Record review notes")
    h=review_hash(r)
    print("Confirm you checked the clips, visual relevance, rights and any planned alternatives.")
    print("Selection:",r["selection"])
    phrase=f"REVIEW {key} {number} {h[:8]}"
    if input(f"Type {phrase}: ").strip()!=phrase:
        print("Not approved"); return
    r["review"]={"hash":h,"rights_checked":True,"visual_relevance_checked":True,"notes":str(notes),"reviewed_at":now()}
    invalidate_active(key); write_json(part_path(key),d); export_review(key); print("Segment reviewed:",key,number)
print("Review tools ready.")

# Former notebook cell 14
# Recovery uses the original ranking settings so RUN_ID stays compatible.
import copy
GAP_TOLERANCE = .05

def recover_selection(row, language, allow_nearby=True):
    clips=copy.deepcopy(row["selection"])
    ranked=rank(row,language)
    by_id={c["scene_id"]:c for c in ranked}
    direct={sid for e in row["event_orders"] for sid in EVENTS[e]["scene_ids"]}
    def gap(): return max(0,row["estimated_duration_seconds"]-selection_duration(clips))
    def safe_candidate(c):
        return not set(c["flags"]) & {"very_dark_frame","low_analysis_confidence","analysis_needs_review"}
    changes=[]
    # 1. Extend already selected, directly referenced clips without overlap or exceeding the preference cap.
    for c in clips:
        if gap()<=GAP_TOLERANCE: break
        if c["kind"]!="source_clip" or c["scene_id"] not in direct: continue
        sid=c["scene_id"]
        if sid not in by_id or not safe_candidate(by_id[sid]): continue
        s=SCENES[sid]; a,b=c["source_in"],c["source_out"]
        others=[x for x in clips if x is not c and x.get("scene_id")==sid]
        if any(x["source_in"]<b and x["source_out"]>a for x in others): continue
        lo=max([s["start_seconds"]]+[x["source_out"] for x in others if x["source_out"]<=a])
        hi=min([s["end_seconds"]]+[x["source_in"] for x in others if x["source_in"]>=b])
        add=min(gap(),max(0,MAX_CLIP_SECONDS-(b-a)))
        right=min(add,max(0,hi-b)); left=min(add-right,max(0,a-lo))
        if right+left>1e-6:
            c["source_in"]=a-left; c["source_out"]=b+right
            changes.append(f"Extended scene {sid} by {left+right:.2f}s")
    # 2. Add unused event-linked scenes. 3. Add nearby alternatives only with positive keyword or character evidence.
    event_words=tokens(" ".join(EVENTS[e]["description"] for e in row["event_orders"]))
    chars={ch for e in row["event_orders"] for ch in EVENTS[e].get("characters",[])}
    def related(c):
        sid=c["scene_id"]
        return bool((event_words & WORDS[sid]) or (chars & character_ids(ANALYSIS[sid])))
    for direct_only in (True,False):
        if not direct_only and not allow_nearby: break
        for candidate in ranked:
            if gap()<=GAP_TOLERANCE: break
            sid=candidate["scene_id"]
            if candidate["direct_event_reference"]!=direct_only or not safe_candidate(candidate): continue
            if not direct_only and not related(candidate): continue
            if any(c.get("scene_id")==sid for c in clips): continue
            s=SCENES[sid]; length=min(max(gap(),MIN_CLIP_SECONDS),MAX_CLIP_SECONDS,s["end_seconds"]-s["start_seconds"])
            if length<MIN_CLIP_SECONDS: continue
            a=s["start_seconds"]+(s["end_seconds"]-s["start_seconds"]-length)/2
            new=source_clip(sid,a,min(s["end_seconds"],a+length))
            # Insert by source chronology among source clips, retaining relative order of existing clips.
            idx=next((i for i,x in enumerate(clips) if x["kind"]=="source_clip" and x["source_in"]>a),len(clips))
            clips.insert(idx,new)
            changes.append(f"Added {'event-linked' if direct_only else 'nearby (verify relevance)'} scene {sid}: {length:.2f}s")
    validate_selection(clips)
    return clips,changes,ranked

def recover_part(key, automatic=True):
    d=load_part(key); baseline=build_part(key,SCRIPTS[key]) if automatic else None
    before=summary(d); changed=[]
    for i,r in enumerate(d["segments"]):
        if reviewed(r) or selection_duration(r["selection"])+GAP_TOLERANCE>=r["estimated_duration_seconds"]: continue
        if automatic and (r.get("recovery_v2") or r["selection"]!=baseline["segments"][i]["selection"]): continue
        clips,actions,ranked=recover_selection(r,SCRIPTS[key]["language"],ALLOW_NEARBY_RECOVERY)
        if not actions: continue
        r["selection"]=clips; r["review"]=None
        known={c["scene_id"] for c in r["candidates"]}
        selected={c.get("scene_id") for c in clips}
        r["candidates"].extend(c for c in ranked if c["scene_id"] in selected-known)
        r["recovery_v2"]={"actions":actions,"saved_at":now()}
        changed.append(r["sequence"])
    if changed:
        backup=part_path(key).with_name("before_recovery_"+digest(load_part(key))[:16]+".json")
        if not backup.exists(): write_json(backup,load_part(key))
        invalidate_active(key); write_json(part_path(key),d); export_review(key)
    after=summary(d)
    print(f"{key}: gaps {before['segments_with_gap']} → {after['segments_with_gap']}; changed segments {changed}")
    return before,after

if AUTO_RECOVER:
    for key in SCRIPTS: recover_part(key)
else: print("Automatic recovery disabled.")
print("Recovery complete. Any remaining gaps require relevant footage or an explicitly planned alternative.")


# Former notebook cell 16
def auto_accepted(row):
    a=row.get("automatic_acceptance") or {}
    return (a.get("hash")==review_hash(row) and a.get("mode")=="automatic_user_authorized"
            and a.get("project_rights_confirmed") is True
            and a.get("personal_visual_review") is False
            and bool(row["selection"])
            and selection_duration(row["selection"])+GAP_TOLERANCE>=row["estimated_duration_seconds"])

def accepted(row):
    return reviewed(row) or auto_accepted(row)

def acceptance_summary(d):
    counts=summary(d)
    counts["automatically_accepted"]=sum(auto_accepted(r) and not reviewed(r) for r in d["segments"])
    counts["accepted_segments"]=sum(accepted(r) for r in d["segments"])
    counts["repeat_fallback_segments"]=sum(bool(r.get("automatic_gap_fill",{}).get("actions")) for r in d["segments"])
    return counts

def fill_with_event_footage(row, language):
    clips=copy.deepcopy(row["selection"])
    changes=[]
    ranked=rank(row,language)
    direct=[c for c in ranked if c["direct_event_reference"]]
    # Prefer unflagged scenes, then higher-scoring event-linked scenes.
    risk={"very_dark_frame","low_analysis_confidence","analysis_needs_review"}
    direct.sort(key=lambda c:(bool(set(c["flags"])&risk),-c["ranking_score"],c["scene_id"]))
    def gap(): return max(0,row["estimated_duration_seconds"]-selection_duration(clips))
    if not direct or not ALLOW_REPEAT_FALLBACK: return clips,changes,ranked
    # Use an existing relevant source scene when possible, without unrelated footage.
    used={c.get("scene_id") for c in clips if c["kind"]=="source_clip"}
    direct.sort(key=lambda c:(bool(set(c["flags"])&risk),c["scene_id"] not in used,-c["ranking_score"],c["scene_id"]))
    limit=math.ceil(gap()/MIN_CLIP_SECONDS)+1
    for i in range(limit):
        if gap()<=GAP_TOLERANCE: break
        c=direct[i%len(direct)]; sid=c["scene_id"]; s=SCENES[sid]
        length=min(max(gap(),MIN_CLIP_SECONDS),MAX_CLIP_SECONDS,s["end_seconds"]-s["start_seconds"])
        if length<MIN_CLIP_SECONDS: continue
        a=s["start_seconds"]+(s["end_seconds"]-s["start_seconds"]-length)/2
        b=min(s["end_seconds"],a+length)
        clip=source_clip(sid,a,b)
        repeated=sid in used
        clips.append(clip); used.add(sid)
        changes.append({"scene_id":sid,"seconds":round(b-a,3),"repeated_scene":repeated,"flags":c["flags"]})
    validate_selection(clips)
    return clips,changes,ranked

def auto_accept_part(key):
    original=load_part(key); d=copy.deepcopy(original)
    if not AUTO_ACCEPT_ALL: return acceptance_summary(d)
    require(project.get("rights",{}).get("confirmed") is True,"Project rights confirmation required")
    for r in d["segments"]:
        if reviewed(r) or auto_accepted(r): continue
        if selection_duration(r["selection"])+GAP_TOLERANCE<r["estimated_duration_seconds"]:
            clips,actions,ranked=fill_with_event_footage(r,SCRIPTS[key]["language"])
            if actions:
                r["selection"]=clips; r["review"]=None
                known={c["scene_id"] for c in r["candidates"]}
                chosen={c.get("scene_id") for c in clips}
                r["candidates"].extend(c for c in ranked if c["scene_id"] in chosen-known)
                r["automatic_gap_fill"]={"actions":actions,"saved_at":now()}
        validate_selection(r["selection"])
        if not r["selection"] or selection_duration(r["selection"])+GAP_TOLERANCE<r["estimated_duration_seconds"]:
            print("UNRESOLVED GAP:",key,r["sequence"]); continue
        selected={c.get("scene_id") for c in r["selection"]}
        flags=sorted({f for c in r["candidates"] if c["scene_id"] in selected for f in c["flags"]})
        r["automatic_acceptance"]={"hash":review_hash(r),"mode":"automatic_user_authorized",
            "project_rights_confirmed":True,"personal_visual_review":False,
            "clip_specific_rights_verified":False,"flags":flags,"accepted_at":now()}
    if d!=original:
        backup=part_path(key).with_name("before_auto_accept_"+digest(original)[:16]+".json")
        if not backup.exists(): write_json(backup,original)
        invalidate_active(key); write_json(part_path(key),d); export_review(key)
    counts=acceptance_summary(d)
    print(key,counts)
    return counts

for key in SCRIPTS: auto_accept_part(key)
print("Automatic acceptance finished. No personal clip review is claimed.")

# Former notebook cell 18
def part_hash(d):
    return digest(d)
def finalize():
    current=read_json(MANIFEST_PATH)
    require(current["run_id"]==SCRIPT_RUN and {e["key"]:e["draft_hash"] for e in current["parts"]}==CONFIG["scripts"] and all(e.get("approved") for e in current["parts"]),"Script manifest changed; rerun from step 2")
    require(set(APPROVE_PARTS)<=set(SCRIPTS),"Unknown part approval key")
    entries=[]
    for key in SCRIPTS:
        d=load_part(key); h=part_hash(d); counts=acceptance_summary(d)
        ok=counts["accepted_segments"]==counts["segments"] and counts["segments_with_gap"]==0
        ap=part_path(key).with_name("approved_"+h[:16]+".json")
        if ok and not ap.exists():
            write_json(ap,{"match_hash":h,"status":"approved","approved_at":now(),"matches":d,
                           "approval_mode":"automatic_or_manual_as_recorded", "manual_reviewed_segments":counts["reviewed"],
                           "automatically_accepted_segments":counts["automatically_accepted"]})
        approved=False
        if ok and ap.exists():
            a=read_json(ap); approved=a.get("status")=="approved" and a.get("match_hash")==h and a.get("matches")==d
        entries.append({"key":key,"language":SCRIPTS[key]["language"],"part_number":SCRIPTS[key]["part_number"],"script_hash":digest(SCRIPTS[key]),"matches":relative(part_path(key)),"match_hash":h,"approved":approved,"approved_matches":relative(ap) if approved else None,**counts})
        print(key,"APPROVED" if approved else "NEEDS REVIEW",counts)
    status="completed" if all(e["approved"] for e in entries) else "needs_review"
    output={"schema_version":1,"project_id":PROJECT_ID,"run_id":RUN_ID,"script_run_id":SCRIPT_RUN,"source_hash":SOURCE_HASH,"status":status,"parts":entries,"duration_basis":"estimated_narration","requires_audio_retiming":True,"approval_mode":"automatic_or_manual_as_recorded","visual_review_required_by_user":False,"created_at":now()}
    active=PROJECT_DIR/"scene_matches/scene_match_manifest.json"
    if active.exists():
        old=read_json(active)
        require(old.get("run_id")==RUN_ID or not any(e.get("approved") for e in old.get("parts",[])),"Another matching run has approvals; archive its active manifest explicitly before replacing")
    write_json(OUT/"scene_match_manifest.json",output); write_json(active,output)
    p=read_json(PROJECT_DIR/"project.json")
    p.setdefault("stages",{})[STAGE]=status
    p["updated_at"]=now(); p["scene_matching"]={"status":status,"run_id":RUN_ID,"manifest":relative(active),"script_run_id":SCRIPT_RUN}
    write_json(PROJECT_DIR/"project.json",p)
    write_json(PROJECT_DIR/"checkpoints"/f"checkpoint_{STAGE}.json",{"stage":STAGE,"status":status,"saved_at":now(),"details":p["scene_matching"]})
    print("Status:",status,"|",sum(e["approved"] for e in entries),"of",len(entries),"parts approved")
    print("Gemini requests: 0")
    print("Next: 08_sinhala_english_tts_tests.ipynb" if status=="completed" else "Unresolved gaps or invalid selections remain; inspect the summary.")
finalize()
