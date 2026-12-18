# Ported from the supplied notebook: 06_story_and_script_generation_v3_final_assembly.ipynb
import os, json
from pathlib import Path
SETTINGS = json.loads((Path(os.environ["STUDIO_DATA"])/"Projects"/os.environ["STUDIO_PROJECT"]/"settings.json").read_text(encoding="utf-8"))
def discard_display(*args, **kwargs): pass

# Former notebook cell 2
PROJECT_ID = "proj_20261126_055557_7aba05"
DRIVE_ROOT_NAME = "AI_Movie_Studio"
PARENT_RUN_ID = "recap_v2_fa41a1e4aacf"
LANGS = ["si-LK", "en"]
WORDS_PER_MINUTE = {"si-LK":130,"en":145}
MIN_MINUTES = 10
TARGET = 12
# Use whole chapter boundaries. Final part may be shorter.
APPROVE_PARTS = [] # e.g. ["si-LK/part_001", "si-LK/part_002", "en/part_001", "en/part_002"]
ALLOW_REPLACE_OTHER_APPROVED_MANIFEST = False
print("Settings ready. No API credentials required.")
PROJECT_ID = os.environ["STUDIO_PROJECT"]
DRIVE_ROOT_NAME = Path(os.environ["STUDIO_DATA"]).name
_project_dir = Path(os.environ["STUDIO_DATA"])/"Projects"/PROJECT_ID
PARENT_RUN_ID = json.loads((_project_dir/"scripts/script_manifest.json").read_text(encoding="utf-8"))["run_id"]
if "_assembled_v3_" in PARENT_RUN_ID:
    PARENT_RUN_ID = json.loads((_project_dir/"story"/PARENT_RUN_ID/"run_config.json").read_text(encoding="utf-8"))["parent_run_id"]
LANGS = SETTINGS["languages"]
TARGET = SETTINGS["target_minutes"]
MIN_MINUTES = min(10,TARGET)


# Former notebook cell 4
import json, os, re, sys, time, hashlib, datetime, subprocess, math
from pathlib import Path
from collections import Counter

STAGE = "06_story_and_script_generation"
class NotReady(RuntimeError): pass

def now(): return datetime.datetime.now(datetime.timezone.utc).isoformat()
def read_json(path): return json.loads(Path(path).read_text(encoding="utf-8"))
def canonical(obj): return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
def digest(obj): return hashlib.sha256(canonical(obj).encode("utf-8")).hexdigest()
def write_text(path, text):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8"); os.replace(tmp, path)
def write_json(path, obj): write_text(path, json.dumps(obj, ensure_ascii=False, indent=2))
def relative(path): return str(Path(path).relative_to(PROJECT_DIR))
def checkpoint(status, **details):
    # Reload metadata to preserve other notebooks' fields.
    p = read_json(PROJECT_DIR / "project.json")
    p.setdefault("stages", {})[STAGE] = status
    p["updated_at"] = now()
    p["script_generation"] = {"status": status, "run_id": RUN_ID, **details}
    write_json(PROJECT_DIR / "project.json", p)
    write_json(PROJECT_DIR / "checkpoints" / f"checkpoint_{STAGE}.json", {"stage": STAGE, "status": status, "saved_at": now(), "details": {"run_id": RUN_ID, **details}})
def word_count(text): return len(text.split())
def seconds(text, lang): return round(60 * word_count(text) / WORDS_PER_MINUTE[lang], 2)

def require(condition, message):
    if not condition: raise NotReady(message)

def validate_source(project, scene_index, scene_data, chars, timeline, movie):
    require(project.get("rights", {}).get("confirmed") is True, "Rights confirmation is required in notebook 01.")
    require(project.get("stages", {}).get("05_gemini_movie_analysis") == "completed", "Notebook 05 is not completed. Finish its remaining batches and consolidation first.")
    expected = {s["scene_id"] for s in scene_index["scenes"]}
    records = scene_data["scenes"]
    require(bool(expected) and len(records) == len(expected) and {s["scene_id"] for s in records} == expected, "Scene coverage is incomplete or mismatched.")
    cov = scene_data["coverage"]
    require(cov.get("complete") is True and cov.get("scenes_analysed") == cov.get("scenes_total") == len(expected), "Partial analysis is not accepted.")
    require(cov.get("batches_done") == cov.get("batches_total") and bool(cov.get("batches_total")), "Batch coverage is incomplete.")
    require(bool(chars.get("characters")), "Character analysis is missing.")
    for obj in (chars, timeline, movie):
        require(obj.get("coverage") == cov, "Consolidated files have different coverage; rerun notebook 05.")
    require(scene_data.get("project_id") == project["project_id"] == movie.get("project_id"), "Project mismatch in analysis files.")
    require(not movie.get("failures") and bool(movie.get("overview")), "Overview failed or is missing.")
    require(not any(s.get("analysis_failed") for s in records), "Failed scene analysis records exist.")
    events = timeline.get("events", [])
    require(bool(events) and bool(timeline.get("windows")) and all(w.get("ok") for w in timeline.get("windows", [])), "Story timeline is empty or incomplete.")
    require([e["event_order"] for e in events] == list(range(1,len(events)+1)), "Story event order is invalid.")
    require(all(e.get("scene_ids") and set(e["scene_ids"]) <= expected and e.get("description", "").strip() for e in events), "Invalid source references in story timeline.")
    require(all(a["timestamp_seconds"] <= b["timestamp_seconds"] for a,b in zip(events,events[1:])), "Story events are not chronological.")
    return events

ROOT = Path(os.environ["STUDIO_DATA"]).parent / DRIVE_ROOT_NAME
pid = PROJECT_ID
require(bool(re.fullmatch(r"[A-Za-z0-9_-]+",pid)),"Invalid project ID")
PROJECT_DIR = ROOT / "Projects" / pid
project=read_json(PROJECT_DIR / "project.json")
require(project["project_id"]==pid,"Project mismatch")
paths = {"scene_index":"scenes/scene_index.json","scene_data":"analysis/scene_analysis.json","chars":"analysis/characters.json","timeline":"analysis/story_timeline.json","movie":"analysis/movie_analysis.json"}
sources={k:read_json(PROJECT_DIR/p) for k,p in paths.items()}
EVENTS=validate_source(project,**sources)
BY_EVENT={e["event_order"]:e for e in EVENTS}
SOURCE_HASH=digest(sources)
require(0<MIN_MINUTES<=TARGET and all(80<=WORDS_PER_MINUTE[l]<=220 for l in LANGS),"Invalid duration settings")
print(f"{len(sources['scene_data']['scenes'])} scenes; {len(EVENTS)} events; complete source analysis.")

# Former notebook cell 6
PARENT_DIR=PROJECT_DIR/"story"/PARENT_RUN_ID
parent_plan=read_json(PARENT_DIR/"story_plan.json")
parent_config=read_json(PARENT_DIR/"run_config.json")
MODE=parent_config["mode"]
require(parent_plan["run_id"]==PARENT_RUN_ID and parent_plan["source_hash"]==SOURCE_HASH and parent_config["source_hash"]==SOURCE_HASH,"Source changed; use the original generation notebook to rebuild drafts.")
chapters=parent_plan["parts"]
require([e for c in chapters for e in c["event_orders"]]==list(BY_EVENT),"Invalid chapter coverage")

def validate_segments(segs,allowed,lang):
    require(bool(segs),"Empty narration")
    for s in segs:
        require(isinstance(s["text"],str) and s["text"].strip() and s["event_orders"] and set(s["event_orders"])<=set(allowed),"Invalid narration/event references")
        if lang=="si-LK": require(bool(re.search(r"[\u0D80-\u0DFF]",s["text"])),"Missing Sinhala text")

def load_parent(lang,n,chapter):
    p=PROJECT_DIR/"scripts"/lang/PARENT_RUN_ID/f"part_{n:03d}.json"
    require(p.is_file(),f"Missing {p}; complete original notebook 06 first.")
    d=read_json(p)
    require(all(d.get(k)==v for k,v in {"project_id":pid,"run_id":PARENT_RUN_ID,"source_hash":SOURCE_HASH,"plan_hash":digest(parent_plan),"language":lang,"mode":MODE,"part_number":n}.items()),f"Invalid parent draft: {p}")
    validate_segments(d["segments"],chapter["event_orders"],lang)
    qpath=p.with_name(f"part_{n:03d}_quality.json")
    q=read_json(qpath) if qpath.exists() else {}
    trusted=q.get("draft_hash")==digest(d) and q.get("ai_checked") is True
    return {"draft":d,"quality":q,"audit_matches":trusted,"words":sum(word_count(s["text"]) for s in d["segments"]),"path":relative(p)}

PARENTS={l:[load_parent(l,n,c) for n,c in enumerate(chapters,1)] for l in LANGS}
for l,rows in PARENTS.items():
    print(l,[(r["words"],r["audit_matches"]) for r in rows],"total words:",sum(r["words"] for r in rows))

# Former notebook cell 8
from functools import lru_cache

def group_chapters(counts,wpm,minimum,target):
    limit=target*wpm; floor=minimum*wpm
    require(all(0<w<=limit for w in counts),"A chapter exceeds the duration limit; shorten it or split at a narration boundary in the source draft first.")
    @lru_cache(None)
    def solve(i):
        if i==len(counts): return ((0,0,0),[])
        options=[]; total=0
        for j in range(i+1,len(counts)+1):
            total+=counts[j-1]
            if total>limit: break
            score,rest=solve(j)
            short=max(0,floor-total) if j<len(counts) else 0
            cost=(score[0]+1,score[1]+short,score[2]+(limit-total if j<len(counts) else 0))
            options.append((cost,[(i,j)]+rest))
        return min(options,key=lambda x:x[0])
    return solve(0)[1]

GROUPS={l:group_chapters([r["words"] for r in rows],WORDS_PER_MINUTE[l],MIN_MINUTES,TARGET) for l,rows in PARENTS.items()}
CONFIG={"parent_run_id":PARENT_RUN_ID,"source_hash":SOURCE_HASH,"parent_plan_hash":digest(parent_plan),"parent_draft_hashes":{l:[digest(r["draft"]) for r in rows] for l,rows in PARENTS.items()},"wpm":WORDS_PER_MINUTE,"minimum_minutes":MIN_MINUTES,"target_minutes":TARGET,"method":"whole_chapters_v1","languages":LANGS}
RUN_ID=f"{MODE}_assembled_v3_{digest(CONFIG)[:12]}"
STORY_DIR=PROJECT_DIR/"story"/RUN_ID
PLAN_PATH=STORY_DIR/"story_plan.json"
SCRIPT_DIRS={l:PROJECT_DIR/"scripts"/l/RUN_ID for l in LANGS}
# A shared plan keeps the original chronological chapter/event structure;
# language plans specify final video boundaries.
shared={"run_id":RUN_ID,"source_hash":SOURCE_HASH,"parent_run_id":PARENT_RUN_ID,"parts":chapters,"parts_are_chapters":True,"language_plans":{l:relative(STORY_DIR/f"plan_{l}.json") for l in LANGS}}
write_json(PLAN_PATH,shared)
write_json(STORY_DIR/"run_config.json",CONFIG)
PLANS={}
for l,groups in GROUPS.items():
    parts=[]
    for i,j in groups:
        parts.append({"title":f"{project['movie_title']} — Part {len(parts)+1}","focus":" / ".join(c["title"] for c in chapters[i:j]),"target_minutes":TARGET,"event_orders":[e for c in chapters[i:j] for e in c["event_orders"]],"source_chapters":list(range(i+1,j+1))})
    require([e for c in parts for e in c["event_orders"]]==list(BY_EVENT),"Final plan lost events")
    PLANS[l]={"run_id":RUN_ID,"source_hash":SOURCE_HASH,"language":l,"parts":parts}
    write_json(STORY_DIR/f"plan_{l}.json",PLANS[l])
    for n,((i,j),part) in enumerate(zip(groups,parts),1):
        words=sum(r["words"] for r in PARENTS[l][i:j]); print(f"{l} video {n}: chapters {i+1}–{j}; {words} words; {words/WORDS_PER_MINUTE[l]:.2f} min")
print("New run:",RUN_ID)

# Former notebook cell 10
def draft_path(l,n): return SCRIPT_DIRS[l]/f"part_{n:03d}.json"
def make_draft(l,n,part,segs,title):
    validate_segments(segs,part["event_orders"],l)
    out=[]
    for j,s in enumerate(segs,1):
        refs=list(dict.fromkeys(s["event_orders"]))
        out.append({"segment_id":f"{l}_p{n:03d}_s{j:03d}","sequence":j,"text":s["text"].strip(),"event_orders":refs,"candidate_scene_ids":list(dict.fromkeys(sid for e in refs for sid in BY_EVENT[e]["scene_ids"])),"estimated_duration_seconds":seconds(s["text"],l),"source_chapter":s["source_chapter"],"source_segment_id":s["source_segment_id"]})
    wc=sum(word_count(s["text"]) for s in out)
    return {"run_id":RUN_ID,"source_hash":SOURCE_HASH,"plan_hash":digest(PLANS[l]),"project_id":pid,"mode":MODE,"language":l,"part_number":n,"title":title,"target_duration_seconds":TARGET*60,"segments":out,"estimated_duration_seconds":round(wc*60/WORDS_PER_MINUTE[l],2),"word_count":wc}

BASE={}
for l,lp in PLANS.items():
    for n,part in enumerate(lp["parts"],1):
        segs=[]; findings=[]; warnings=[]; audits=[]
        for c in part["source_chapters"]:
            r=PARENTS[l][c-1]; original=r["draft"]["segments"]; offset=len(segs)
            segs.extend({**s,"source_chapter":c,"source_segment_id":s["segment_id"]} for s in original)
            audits.append(r["audit_matches"])
            if r["audit_matches"]:
                findings.extend({**issue,"segment_index":offset+issue["segment_index"],"source_chapter":c} for issue in r["quality"].get("issues",[]))
                warnings.extend(f"Chapter {c}: {w}" for w in r["quality"].get("warnings",[]) if not w.startswith("Shorter than planned"))
            else: warnings.append(f"Chapter {c}: source AI audit missing or stale; manual factual review required.")
        d=make_draft(l,n,part,segs,part["title"])
        BASE[l,n]=(d,findings,warnings,all(audits))
        p=draft_path(l,n)
        if not p.exists(): write_json(p,d)
        else: print("Keeping existing editable draft:",relative(p))
    # Ensure grouping preserved every original segment and its order.
    require([s["source_segment_id"] for n in range(1,len(lp["parts"])+1) for s in BASE[l,n][0]["segments"]]==[s["segment_id"] for r in PARENTS[l] for s in r["draft"]["segments"]],"Narration segment lost during grouping")

def load_final(l,n,part):
    d=read_json(draft_path(l,n)); base=BASE[l,n][0]
    for k in ("run_id","source_hash","plan_hash","project_id","mode","language","part_number"):
        require(d.get(k)==base[k],f"Draft metadata mismatch: {k}")
    require([(s["source_chapter"],s["source_segment_id"]) for s in d["segments"]]==[(s["source_chapter"],s["source_segment_id"]) for s in base["segments"]],"Keep segment order and provenance; edit text or event references only.")
    require(d["title"].strip(),"Empty title")
    return make_draft(l,n,part,d["segments"],d["title"])

def export_text(d,p): write_text(p,d["title"]+"\n\n"+"\n\n".join(s["text"] for s in d["segments"])+"\n")

def audit(l,n,part,d):
    base,issues,warnings,checked=BASE[l,n]
    warnings=list(warnings); issues=list(issues)
    edited=digest(d)!=digest(base)
    if edited: warnings.append("Draft edited after cached AI audit; original findings may no longer apply. Review all edits manually.")
    covered={e for s in d["segments"] for e in s["event_orders"]}
    missing=[e for e in part["event_orders"] if e not in covered and BY_EVENT[e].get("importance") in ("turning_point","important","high")]
    if missing: warnings.append(f"Important events not referenced: {missing}; review against source.")
    if n<len(PLANS[l]["parts"]) and d["estimated_duration_seconds"]<MIN_MINUTES*60: warnings.append("Non-final video is below 10-minute target; inspect pacing; do not pad.")
    if d["estimated_duration_seconds"]>TARGET*60: warnings.append("Over duration cap; shorten before approval.")
    warnings.append("Cached AI findings are not proof of factual accuracy. Check transitions, names, pronunciation and scene evidence.")
    return {"draft_hash":digest(d),"ai_checked":checked and not edited,"audit_method":"reused chapter audits; no new API calls","issues":issues,"warnings":warnings,"estimated_duration_seconds":d["estimated_duration_seconds"],"actual_duration_seconds":None}

for l,lp in PLANS.items():
    for n,part in enumerate(lp["parts"],1):
        d=load_final(l,n,part); p=draft_path(l,n); export_text(d,p.with_suffix(".txt")); q=audit(l,n,part,d); write_json(p.with_name(f"part_{n:03d}_quality.json"),q)
        print(f"{l}/part_{n:03d}: {d['word_count']} words, {d['estimated_duration_seconds']/60:.2f} min, {len(d['segments'])} segments, {len(q['issues'])} cached findings")
        for issue in q["issues"]: print("  Review:",issue)
        for w in q["warnings"]: print("  Warning:",w)
        print("  Edit:",p)

# Former notebook cell 14
entries=[]
valid={f"{l}/part_{n:03d}" for l,lp in PLANS.items() for n in range(1,len(lp["parts"])+1)}
APPROVE_PARTS = sorted(valid)
require(set(APPROVE_PARTS)<=valid,"Unknown approval key")
active=PROJECT_DIR/"scripts/script_manifest.json"
if active.exists():
    old=read_json(active)
    if old.get("run_id") not in (RUN_ID,PARENT_RUN_ID) or (old.get("run_id")==PARENT_RUN_ID and any(e.get("approved") for e in old.get("parts",[]))):
        require(ALLOW_REPLACE_OTHER_APPROVED_MANIFEST or not any(e.get("approved") for e in old.get("parts",[])),"Another run has approved scripts. Review before changing ALLOW_REPLACE_OTHER_APPROVED_MANIFEST.")
for l,lp in PLANS.items():
    for n,part in enumerate(lp["parts"],1):
        d=load_final(l,n,part); h=digest(d); key=f"{l}/part_{n:03d}"; p=draft_path(l,n)
        q=audit(l,n,part,d); q["acceptance_mode"]="automatic_not_human_reviewed"; export_text(d,p.with_suffix(".txt")); write_json(p.with_name(f"part_{n:03d}_quality.json"),q)
        a=p.with_name(f"part_{n:03d}_approved_{h[:16]}.json")
        within=d["estimated_duration_seconds"]<=TARGET*60
        if key in APPROVE_PARTS and not a.exists():
            require(within,f"{key} exceeds the duration cap; edit first.")
            print(key, f"{d['estimated_duration_seconds']/60:.2f} min", "Review all warnings/findings:",q["warnings"],q["issues"])
            phrase=f"APPROVE {key} {h[:8]}"
            if within:
                write_json(a,{**d,"status":"approved","approved_at":now(),"draft_hash":h,"quality_report":q})
        approved=False
        if a.exists() and within:
            saved=read_json(a); approved=saved.get("status")=="approved" and saved.get("draft_hash")==h and all(saved.get(k)==v for k,v in d.items())
        entries.append({"key":key,"language":l,"part_number":n,"draft":relative(p),"draft_hash":h,"approved":approved,"approved_script":relative(a) if approved else None,"estimated_duration_seconds":d["estimated_duration_seconds"],"language_plan":relative(STORY_DIR/f"plan_{l}.json")})
        print(key,"APPROVED" if approved else "NEEDS REVIEW")
manifest={"schema_version":1,"project_id":pid,"run_id":RUN_ID,"source_hash":SOURCE_HASH,"mode":MODE,"languages":LANGS,"plan":relative(PLAN_PATH),"language_plans":shared["language_plans"],"parts":entries,"created_at":now()}
write_json(STORY_DIR/"script_manifest.json",manifest); write_json(active,manifest)
status="completed" if all(e["approved"] for e in entries) else "needs_review"
checkpoint(status,phase="approval",manifest=relative(active),plan=relative(PLAN_PATH),usage={"requests":0},parent_run_id=PARENT_RUN_ID)
print("Status:",status,"|",sum(e["approved"] for e in entries),"of",len(entries),"approved")
print("Gemini requests: 0")
print("Next: 07_scene_matching.ipynb" if status=="completed" else "Review and approve final scripts before notebook 07.")
