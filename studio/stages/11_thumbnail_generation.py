# Ported from the supplied notebook: 11_thumbnail_generation.ipynb
import os, json
from pathlib import Path
SETTINGS = json.loads((Path(os.environ["STUDIO_DATA"])/"Projects"/os.environ["STUDIO_PROJECT"]/"settings.json").read_text(encoding="utf-8"))
def discard_display(*args, **kwargs): pass

# Former notebook cell 2
PROJECT_ID = "proj_20261126_055557_7aba05"
DRIVE_ROOT_NAME = "AI_Movie_Studio"
THUMBNAIL_PROVIDER = "local"  # local or gemini
SECRET_NAME = "GEMINI_API_KEY"
GEMINI_IMAGE_MODEL = "gemini-3.1-flash-image"
THUMBNAIL_SIZE = (1280, 720)
CONCEPTS = 3
COPY_MEDIA_TO_EXPORT = False  # False saves space: manifest links existing MP4/SRT
MOVIE_TITLE_OVERRIDE = ""  # optional official title
REVISION = "v1"
STAGE = "11_thumbnail_generation"
PROJECT_ID = os.environ["STUDIO_PROJECT"]
DRIVE_ROOT_NAME = Path(os.environ["STUDIO_DATA"]).name


# Former notebook cell 4
import json, hashlib, os, re, math, datetime, shutil, subprocess, tempfile, io, base64, sys
from pathlib import Path
from collections import Counter
from PIL import Image, ImageOps, ImageDraw, ImageFont, ImageStat, features

from IPython.display import display

def require(ok,msg):
    if not ok: raise RuntimeError(msg)
def read_json(p): return json.loads(Path(p).read_text(encoding="utf-8"))
def canonical(x): return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(",",":"))
def digest(x): return hashlib.sha256(canonical(x).encode("utf-8")).hexdigest()
def file_hash(p):
    h=hashlib.sha256()
    with open(p,"rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""): h.update(b)
    return h.hexdigest()
def now(): return datetime.datetime.now(datetime.timezone.utc).isoformat()
def write_bytes(p,b):
    p=Path(p); p.parent.mkdir(parents=True,exist_ok=True); tmp=p.with_name(p.name+".tmp"); tmp.write_bytes(b); os.replace(tmp,p)
def write_json(p,x): write_bytes(p,json.dumps(x,ensure_ascii=False,indent=2).encode("utf-8"))
def write_text(p,x): write_bytes(p,x.encode("utf-8"))
def run(cmd):
    p=subprocess.run([str(x) for x in cmd],capture_output=True,text=True)
    if p.returncode: raise RuntimeError(f"{Path(cmd[0]).name}: {p.stderr[-800:]}")
    return p.stdout
def safe_path(rel):
    require(isinstance(rel,str) and not Path(rel).is_absolute(),"Invalid relative path")
    p=(PROJECT_DIR/rel).resolve(); require(p.is_relative_to(PROJECT_DIR.resolve()),"Unsafe path"); return p
def relative(p): return str(Path(p).relative_to(PROJECT_DIR))
def verified(path,sha):
    require(path.is_file() and file_hash(path)==sha,f"Missing or changed: {path.name}")
    return path
require(re.fullmatch(r"[A-Za-z0-9_-]+",PROJECT_ID),"Invalid project ID")
PROJECT_DIR=Path(os.environ["STUDIO_DATA"]).parent/DRIVE_ROOT_NAME/"Projects"/PROJECT_ID
project=read_json(PROJECT_DIR/"project.json")
require(project["project_id"]==PROJECT_ID and project.get("rights",{}).get("confirmed") is True,"Project/rights confirmation missing")
require(project.get("stages",{}).get("10_timeline_and_rendering")=="completed","Complete Notebook 10 first")
require(THUMBNAIL_PROVIDER in ("local","gemini") and 1<=CONCEPTS<=5 and THUMBNAIL_SIZE==(1280,720),"Invalid settings")
require(shutil.which("ffmpeg") and shutil.which("fc-match"),"FFmpeg/fontconfig required")
if "Noto Sans Sinhala" not in run(["fc-list",":lang=si","family"]):
    raise RuntimeError("Noto Sans Sinhala missing; rebuild the Docker image.")
require(features.check("raqm"),"Pillow RAQM unavailable; Sinhala text shaping required")
FONTS={l:run(["fc-match","-f","%{file}",name]).strip() for l,name in {"si-LK":"Noto Sans Sinhala:style=Bold","en":"Noto Sans:style=Bold"}.items()}
require("Sinhala" in FONTS["si-LK"] and all(Path(f).is_file() for f in FONTS.values()),"Required font unavailable")
INPUTS={k:PROJECT_DIR/v for k,v in {"render":"renders/render_manifest.json","script":"scripts/script_manifest.json"}.items()}
render,script=(read_json(INPUTS[k]) for k in ("render","script"))
require(render["status"]=="completed" and render["project_id"]==script["project_id"]==PROJECT_ID,"Invalid render manifest")
require(render["script_run_id"]==script["run_id"] and render["source_hash"]==script["source_hash"],"Script/render mismatch")
SM={e["key"]:e for e in script["parts"]}; RM={e["key"]:e for e in render["parts"]}
require(set(SM)==set(RM) and bool(RM),"Parts mismatch")
TITLE=" ".join((MOVIE_TITLE_OVERRIDE or project["movie_title"]).split())
require(bool(TITLE),"Set MOVIE_TITLE_OVERRIDE to the official movie title")
MODE=script["mode"]; require(MODE in ("recap","review"),"Unknown content mode")
INPUT_HASHES={k:file_hash(v) for k,v in INPUTS.items()}
CONFIG={"algorithm":"thumbnail_metadata_v1","inputs":INPUT_HASHES,"provider":THUMBNAIL_PROVIDER,"model":GEMINI_IMAGE_MODEL,"size":list(THUMBNAIL_SIZE),"concepts":CONCEPTS,"title":TITLE,"copy_media":COPY_MEDIA_TO_EXPORT,"revision":REVISION}
RUN_ID="publish_"+digest(CONFIG)[:16]
OUT=PROJECT_DIR/"exports"/RUN_ID; OUT.mkdir(parents=True,exist_ok=True)
write_json(OUT/"run_config.json",CONFIG)
PARTS={}
for key,e in RM.items():
    require(re.fullmatch(r"(si-LK|en)/part_[0-9]{3}",key) and e["status"]=="completed" and SM[key]["approved"],"Invalid part")
    video=verified(safe_path(e["video"]),e["video_sha256"]); srt=verified(safe_path(e["srt"]),e["srt_sha256"])
    timeline=read_json(safe_path(e["timeline"])); require(digest(timeline)==e["timeline_hash"] and timeline["key"]==key and timeline["run_id"]==render["run_id"],"Timeline changed")
    raw=read_json(safe_path(SM[key]["approved_script"])); draft={k:v for k,v in raw.items() if k not in ("status","approved_at","draft_hash","quality_report")}
    require(raw["status"]=="approved" and digest(draft)==SM[key]["draft_hash"]==timeline["script_hash"],"Script changed")
    require(len(timeline["segments"])==len(draft["segments"])>0,"Segment count mismatch")
    PARTS[key]={"render":e,"video":video,"srt":srt,"timeline":timeline,"script":draft}
print("Export run:",RUN_ID,"|",len(PARTS),"verified rendered parts")

# Former notebook cell 6
SOURCE=verified(safe_path(project["source"]["project_path"]),project["source"]["sha256"])
W,H=THUMBNAIL_SIZE

def extract_frame(source,t):
    p=subprocess.run(["ffmpeg","-v","error","-ss",f"{t:.3f}","-i",str(source),"-frames:v","1","-vf","scale=1280:-2","-f","image2pipe","-vcodec","mjpeg","pipe:1"],capture_output=True,timeout=60)
    if p.returncode or not p.stdout: raise RuntimeError("Frame extraction failed")
    with Image.open(io.BytesIO(p.stdout)) as im: return im.convert("RGB")
def frame_score(im):
    g=im.convert("L").resize((160,90)); st=ImageStat.Stat(g); mean=st.mean[0]; contrast=st.stddev[0]
    if mean<35 or mean>230 or contrast<12: return -1
    return contrast-abs(mean-120)*.25

def candidates(part):
    clips=[c for row in part["timeline"]["segments"] for c in row["clips"]]
    times=sorted(set(round((c["source_in"]+c["source_out"])/2,3) for c in clips))
    if len(times)>18: times=[times[round(i*(len(times)-1)/17)] for i in range(18)]
    results=[]
    for t in times:
        try:
            im=extract_frame(SOURCE,t); score=frame_score(im)
            if score>=0: results.append((score,t,im))
        except Exception: continue
    return sorted(results,key=lambda x:x[0],reverse=True)

def font(lang,size): return ImageFont.truetype(FONTS[lang],size,layout_engine=ImageFont.Layout.RAQM)
def fit_text(draw,text,lang,width,start=76,minsize=24):
    for size in range(start,minsize-1,-2):
        f=font(lang,size)
        if draw.textlength(text,font=f)<=width: return text,f
    f=font(lang,minsize)
    # Never split a Sinhala word or combining cluster; fall back to an ellipsis.
    words=text.split(); out=""
    for word in words:
        nxt=(out+" "+word).strip()
        if draw.textlength(nxt+"…",font=f)>width: break
        out=nxt
    return (out+"…" if out else "…"),f

def make_thumb(background,key,variant=0):
    lang=key.split("/")[0]; n=int(key.split("_")[-1]); si=lang=="si-LK"
    img=ImageOps.fit(background.convert("RGB"),(W,H),method=Image.Resampling.LANCZOS)
    overlay=Image.new("RGBA",(W,H)); d=ImageDraw.Draw(overlay)
    for y in range(H):
        alpha=int(225*max(0,(y-260)/(H-260))**.8)
        d.line((0,y,W,y),fill=(7,12,23,alpha))
    img=Image.alpha_composite(img.convert("RGBA"),overlay).convert("RGB"); d=ImageDraw.Draw(img)
    accent=["#FFD35A","#68DAE3","#F9A4A4"][variant%3]
    label=("කතාව කෙටියෙන්" if MODE=="recap" else "චිත්‍රපට විචාරය") if si else ("MOVIE RECAP" if MODE=="recap" else "MOVIE REVIEW")
    d.rounded_rectangle((52,46,395,115),radius=12,fill="#101828"); l,lf=fit_text(d,label,lang,313,38,24); d.text((68,58),l,font=lf,fill=accent)
    title,tf=fit_text(d,TITLE,"en" if TITLE.isascii() else lang,W-120,84,30)
    d.text((55,490),title,font=tf,fill="white",stroke_width=2,stroke_fill="#101828")
    subtitle=(f"{n} කොටස" if si else f"PART {n}")
    d.rectangle((55,615,65,678),fill=accent); d.text((88,620),subtitle,font=font(lang,42),fill=accent)
    return img

def save_jpeg(im,path):
    for quality in (92,86,78,65,50):
        b=io.BytesIO(); im.save(b,format="JPEG",quality=quality,optimize=True)
        if b.tell()<2_000_000: write_bytes(path,b.getvalue()); return
    raise RuntimeError("Thumbnail exceeds 2 MB")

# Former notebook cell 8
CLIENT=None; API_ATTEMPTS=0; API_DISABLED=False
if THUMBNAIL_PROVIDER=="gemini":
    try:
        pass  # installed at build time
        from google import genai

        from studio.gemini_keys import KeyPool, GeminiClients
        CLIENT=GeminiClients(KeyPool(), lambda key: genai.Client(api_key=key))
    except Exception as e:
        print("Gemini initialization failed; using local fallback:",type(e).__name__)
        API_DISABLED=True

def gemini_background(im):
    global API_ATTEMPTS,API_DISABLED
    if CLIENT is None or API_DISABLED: return None
    try:
        b=io.BytesIO(); im.save(b,format="JPEG",quality=88)
        def request(client):
            global API_ATTEMPTS
            API_ATTEMPTS+=1
            return client.interactions.create(model=GEMINI_IMAGE_MODEL,input=[{"type":"text","text":"Create one cinematic 16:9 thumbnail background based on the supplied authorized film frame. Preserve the visible setting and people; do not add new people, plot events, blood, violence, logos or text. Improve contrast and composition, leave lower third clear for title overlay. No words."},{"type":"image","mime_type":"image/jpeg","data":base64.b64encode(b.getvalue()).decode("ascii")}])
        response=CLIENT.call(request, model=GEMINI_IMAGE_MODEL)
        item=response.output_image
        require(item is not None,"No image returned")
        with Image.open(io.BytesIO(base64.b64decode(item.data))) as result: return result.convert("RGB")
    except Exception as e:
        API_DISABLED=True; print("Gemini request unavailable; using local fallback:",type(e).__name__)
        return None

# Former notebook cell 10
def stamp(t):
    t=int(t); h,r=divmod(t,3600); m,s=divmod(r,60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"
def chapter_starts(timeline):
    dur=timeline["duration_seconds"]; fps=timeline["frames"]/dur
    # Use actual rendered frame rate from the render report when supplied.
    fps=timeline.get("fps",fps)
    starts=sorted(set([0]+[int(r["start_frame"]/fps) for r in timeline["segments"]]))
    target=max(35,min(100,dur/4)); out=[0]
    for t in starts:
        if t-out[-1]>=target and dur-t>=10: out.append(t)
    if len(out)<3 and dur>=30:
        out=[0,int(dur/3),int(2*dur/3)]
    if len(out)<3 or any(b-a<10 for a,b in zip(out,out[1:])) or dur-out[-1]<10: return []
    return out

def metadata(key,part):
    lang=key.split("/")[0]; si=lang=="si-LK"; n=int(key.split("_")[-1]); total=sum(k.startswith(lang+"/") for k in PARTS)
    mode=("චිත්‍රපට කතාව" if MODE=="recap" else "චිත්‍රපට විචාරය") if si else ("Movie Recap" if MODE=="recap" else "Movie Review")
    suffix=f" | {mode} | {n}/{total}"
    title=(TITLE[:max(1,100-len(suffix))].rstrip()+suffix)
    intro=(f"{TITLE} චිත්‍රපටයේ {n} වන කොටස ({total} න්)." if si else f"{TITLE} — {mode.lower()}, part {n} of {total}.")
    excerpt=" ".join(part["script"]["segments"][0]["text"].split()); excerpt=" ".join(excerpt.split()[:55])
    t={**part["timeline"],"fps":part["render"]["fps"]}
    chapters=[{"seconds":x,"label":(f"කතා කොටස {i}" if si else f"Story section {i}")} for i,x in enumerate(chapter_starts(t),1)]
    lines="\n".join(f"{stamp(c['seconds'])} {c['label']}" for c in chapters)
    note="කතාවේ වැදගත් සිදුවීම් හෙළි විය හැක." if si else "May contain plot spoilers."
    tags=list(dict.fromkeys([TITLE[:100],mode,"Sinhala movie recap" if si and MODE=="recap" else "Sinhala movie review" if si else mode,"film discussion","චිත්‍රපට" if si else "movie story"]))
    desc="\n\n".join(x for x in (intro,excerpt,note,lines) if x)
    return {"key":key,"language":lang,"title":title,"description":desc,"tags":tags,"chapters":chapters,"duration_seconds":t["duration_seconds"],"pinned_comment_draft":"ඔබේ අදහස පහළින් ලියන්න." if si else "What did you think of the film? Share your thoughts below.","status":"draft","metadata_method":"template_and_approved_narration_excerpt"}

# Former notebook cell 12
def copy_verified(src,dst,sha):
    if not dst.exists() or file_hash(dst)!=sha:
        tmp=dst.with_name(dst.name+".tmp"); shutil.copyfile(src,tmp); verified(tmp,sha); os.replace(tmp,dst)
    return dst

def cached_report(path,key):
    if not path.is_file(): return None
    try:
        r=read_json(path)
        require(r["run_id"]==RUN_ID and r["key"]==key and r["status"]=="completed","Stale report")
        for a in r["assets"].values(): verified(safe_path(a["path"]),a["sha256"])
        return r
    except Exception: return None

def export_part(key,part):
    folder=OUT/key; folder.mkdir(parents=True,exist_ok=True); report=folder/"export_report.json"
    old=cached_report(report,key)
    if old: print(key,"REUSED"); return old
    ranked=candidates(part); fallback=Image.new("RGB",(W,H),"#24364E")
    best=ranked[0][2] if ranked else fallback
    generated=gemini_background(best) if THUMBNAIL_PROVIDER=="gemini" and ranked else None
    concepts=[]; assets={}
    def asset(name,p): assets[name]={"path":relative(p),"sha256":file_hash(p)}
    for i in range(CONCEPTS):
        chosen=ranked[i%len(ranked)] if ranked else None
        provider="source_frame" if chosen else "plain_graphic"
        im=chosen[2] if chosen else fallback
        if i==0 and generated is not None: im=generated; provider="gemini"
        p=folder/f"thumbnail_{i+1:02d}.jpg"; save_jpeg(make_thumb(im,key,i),p); asset(f"concept_{i+1}",p)
        concepts.append({"path":relative(p),"provider":provider,"source_seconds":chosen[1] if chosen else None})
    selected=folder/"thumbnail.jpg"; write_bytes(selected,(folder/"thumbnail_01.jpg").read_bytes()); asset("thumbnail",selected)
    m=metadata(key,part); p=folder/"youtube_metadata.json"; write_json(p,m); asset("metadata",p)
    p=folder/"youtube_metadata.txt"; write_text(p,m["title"]+"\n\n"+m["description"]+"\n\nTags: "+", ".join(m["tags"])+"\n\nPinned comment: "+m["pinned_comment_draft"]+"\n"); asset("metadata_text",p)
    for name,src,sha,filename in [("video",part["video"],part["render"]["video_sha256"],"video.mp4"),("srt",part["srt"],part["render"]["srt_sha256"],"narration.srt")]:
        p=copy_verified(src,folder/filename,sha) if COPY_MEDIA_TO_EXPORT else src; asset(name,p)
    r={"run_id":RUN_ID,"key":key,"status":"completed","assets":assets,"thumbnail_concepts":concepts,"selected_concept":1,"visual_review":"not_performed","publication_status":"not_published","render_run_id":render["run_id"],"speed_warnings":part["render"]["speed_warnings"],"warnings":["Thumbnail relevance and suitability not verified", "Metadata draft; check before public upload"]+(["Gemini unavailable; local fallback used"] if THUMBNAIL_PROVIDER=="gemini" and generated is None else [])}
    write_json(report,r); print(key,"COMPLETE |",len(concepts),"concepts |",concepts[0]["provider"]); return r

entries=[]
for key,part in PARTS.items(): entries.append(export_part(key,part))

# Former notebook cell 14
require(all(file_hash(p)==INPUT_HASHES[k] for k,p in INPUTS.items()),"Upstream manifest changed during export")
require({e["key"] for e in entries}==set(PARTS),"Incomplete export")
for e in entries:
    for a in e["assets"].values(): verified(safe_path(a["path"]),a["sha256"])
manifest={"schema_version":1,"project_id":PROJECT_ID,"run_id":RUN_ID,"render_run_id":render["run_id"],"script_run_id":script["run_id"],"source_hash":render["source_hash"],"status":"completed","parts":entries,"config":CONFIG,"api_attempts_this_execution":API_ATTEMPTS,"created_at":now()}
write_json(OUT/"export_manifest.json",manifest)
active=PROJECT_DIR/"exports/export_manifest.json"; write_json(active,manifest)
p=read_json(PROJECT_DIR/"project.json"); p.setdefault("stages",{})[STAGE]="completed"; p["updated_at"]=now(); p["thumbnail_generation"]={"status":"completed","run_id":RUN_ID,"manifest":relative(active)}; write_json(PROJECT_DIR/"project.json",p)
write_json(PROJECT_DIR/"checkpoints"/f"checkpoint_{STAGE}.json",{"stage":STAGE,"status":"completed","run_id":RUN_ID,"manifest":relative(active),"saved_at":now()})
print("Status: completed |",len(entries),"of",len(PARTS),"video packages")
print("Gemini API attempts this execution:",API_ATTEMPTS)
print("Export folder:",OUT)
print("Next: web application development")
for e in entries:
    m=read_json(safe_path(e["assets"]["metadata"]["path"])); print("\n",e["key"],m["title"])
    with Image.open(safe_path(e["assets"]["thumbnail"]["path"])) as im: discard_display(im.resize((640,360)))
