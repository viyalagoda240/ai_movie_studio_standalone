# Ported from the supplied notebook: 08_sinhala_english_tts_v2_model_fix.ipynb
import os, json
from pathlib import Path
SETTINGS = json.loads((Path(os.environ["STUDIO_DATA"])/"Projects"/os.environ["STUDIO_PROJECT"]/"settings.json").read_text(encoding="utf-8"))
def discard_display(*args, **kwargs): pass

# Former notebook cell 2
PROJECT_ID = "proj_20261126_055557_7aba05"
DRIVE_ROOT_NAME = "AI_Movie_Studio"
SECRET_NAME = "GEMINI_API_KEY"
TTS_MODEL = "auto"
TTS_PREFERENCE = ["gemini-3.8-flash-tts", "gemini-2.5-flash-preview-tts", "gemini-3.1-flash-tts-preview", "gemini-3.8-flash-lite-tts", "gemini-2.5-pro-preview-tts"]
VOICES = {"si-LK": "Charon", "en": "Charon"}
RUN_GENERATION = True
MAX_NEW_SEGMENTS = 0
REQUEST_INTERVAL_SECONDS = 3
SAMPLE_RATE = 24000
STAGE = "08_voice_generation"

PROJECT_ID = os.environ["STUDIO_PROJECT"]
DRIVE_ROOT_NAME = Path(os.environ["STUDIO_DATA"]).name
TTS_MODEL = SETTINGS["tts_model"]
VOICES = SETTINGS["voices"]


# Former notebook cell 4
import requests, io
print("REST client ready:", requests.__version__)

# Former notebook cell 6
import json, hashlib, os, re, math, datetime, wave, base64, array, sys, time
from pathlib import Path

from IPython.display import Audio, display
class NotReady(RuntimeError): pass
def require(ok, msg):
    if not ok: raise NotReady(msg)
def canonical(x): return json.dumps(x, ensure_ascii=False,sort_keys=True,separators=(",", ":"))
def digest(x): return hashlib.sha256(canonical(x).encode("utf-8")).hexdigest()
def file_hash(p):
    with open(p,"rb") as f: return hashlib.file_digest(f,"sha256").hexdigest()
def read_json(p): return json.loads(Path(p).read_text(encoding="utf-8"))
def now(): return datetime.datetime.now(datetime.timezone.utc).isoformat()
def write_json(p,x):
    p=Path(p); p.parent.mkdir(parents=True,exist_ok=True)
    t=p.with_name(p.name+".tmp"); t.write_text(json.dumps(x,ensure_ascii=False,indent=2),encoding="utf-8"); os.replace(t,p)
def project_path(rel):
    p=(PROJECT_DIR/rel).resolve(); require(p.is_relative_to(PROJECT_DIR.resolve()),"Unsafe path"); return p
def relative(p): return str(Path(p).relative_to(PROJECT_DIR))
require(bool(re.fullmatch(r"[A-Za-z0-9_-]+",PROJECT_ID)),"Invalid project ID")
PROJECT_DIR=Path(os.environ["STUDIO_DATA"]).parent/DRIVE_ROOT_NAME/"Projects"/PROJECT_ID
project=read_json(PROJECT_DIR/"project.json")
require(project["project_id"]==PROJECT_ID and project.get("rights",{}).get("confirmed") is True,"Project or rights confirmation invalid")
require(project.get("stages",{}).get("07_scene_matching")=="completed","Complete notebook 07 first")
MATCH_PATH=PROJECT_DIR/"scene_matches/scene_match_manifest.json"
SCRIPT_PATH=PROJECT_DIR/"scripts/script_manifest.json"
match=read_json(MATCH_PATH); script=read_json(SCRIPT_PATH)
require(match["project_id"]==script["project_id"]==PROJECT_ID and match["status"]=="completed" and match["script_run_id"]==script["run_id"] and match["source_hash"]==script["source_hash"],"Manifest mismatch")
SE={e["key"]:e for e in script["parts"]}
require(len(SE)==len(script["parts"])==len(match["parts"]) and set(SE)=={e["key"] for e in match["parts"]},"Parts mismatch")
PARTS={}
for e in match["parts"]:
    key=e["key"]; s=SE[key]
    require(e.get("approved") and s.get("approved") and e["script_hash"]==s["draft_hash"],f"Unapproved or changed script: {key}")
    require(bool(re.fullmatch(r"(si-LK|en)/part_[0-9]{3}",key)),"Invalid part key")
    raw=read_json(project_path(s["approved_script"]))
    d={k:v for k,v in raw.items() if k not in ("status","approved_at","draft_hash","quality_report")}
    require(raw["status"]=="approved" and digest(d)==raw["draft_hash"]==s["draft_hash"],f"Script hash mismatch: {key}")
    live=read_json(project_path(s["draft"]))
    fields=("segment_id","sequence","text","event_orders","source_chapter","source_segment_id")
    def editable(r): return [r.get(k).strip() if k=="text" else list(dict.fromkeys(r.get(k,[]))) if k=="event_orders" else r.get(k) for k in fields]
    require(live["title"]==d["title"] and [editable(r) for r in live["segments"]]==[editable(r) for r in d["segments"]],f"Draft changed: {key}")
    a=read_json(project_path(e["approved_matches"])); m=a["matches"]
    require(a["status"]=="approved" and a["match_hash"]==e["match_hash"]==digest(m) and read_json(project_path(e["matches"]))==m,f"Match changed: {key}")
    require(m["script_hash"]==digest(d) and len(m["segments"])==len(d["segments"]) and len(d["segments"])>0,"Match/script mismatch")
    for i,(r,t) in enumerate(zip(m["segments"],d["segments"]),1):
        require(all(r[k]==t[k] for k in ("segment_id","sequence","text","event_orders","estimated_duration_seconds")) and t["sequence"]==i and t["text"].strip(),"Segment mismatch")
        require(math.isfinite(t["estimated_duration_seconds"]) and t["estimated_duration_seconds"]>0,"Invalid estimate")
    require(d["language"] in VOICES and key==f"{d['language']}/part_{d['part_number']:03d}","Language mismatch")
    PARTS[key]=d
require(PARTS,"No approved parts")
require(SAMPLE_RATE==24000 and MAX_NEW_SEGMENTS>=0 and REQUEST_INTERVAL_SECONDS>=0,"Invalid settings")
# Resolve the model before computing the cache/run fingerprint.
API_BASE = "https://generativelanguage.googleapis.com/v1beta"
from studio.gemini_keys import KeyPool, redact
POOL = KeyPool() if RUN_GENERATION else None

def api_headers(key=None):
    return {"x-goog-api-key": key if key is not None else POOL.active, "Content-Type": "application/json"}

def error_message(response):
    # Never display request headers or the key.
    try:
        msg = str(response.json().get("error", {}).get("message", ""))
    except ValueError:
        msg = "Non-JSON API response"
    msg = redact(msg)
    return f"HTTP {response.status_code}: {msg[:500]}"

def list_tts_models():
    models = []
    token = None
    seen = set()
    while True:
        params = {"pageSize": 100}
        if token: params["pageToken"] = token
        try:
            r = POOL.call(lambda credential: requests.get(API_BASE + "/models", headers=api_headers(credential), params=params, timeout=30), model="model-list", kind="metadata")
        except requests.RequestException:
            raise NotReady("Model discovery network error. Retry the notebook.") from None
        require(r.ok, "Model discovery failed: " + error_message(r) if not r.ok else "")
        page = r.json()
        for m in page.get("models", []):
            name = m.get("name", "").removeprefix("models/")
            if "tts" in name.lower() and "generateContent" in m.get("supportedGenerationMethods", []):
                models.append(name)
        token = page.get("nextPageToken")
        if not token: break
        require(token not in seen, "Model list pagination repeated")
        seen.add(token)
    return sorted(set(models))

def resolve_model(requested, available):
    if requested == "auto":
        chosen = next((m for m in TTS_PREFERENCE if m in available), None)
        require(chosen is not None, "No known compatible TTS model listed. Check AI Studio model access and set TTS_MODEL explicitly to a supported listed model.")
        return chosen
    requested = requested.removeprefix("models/")
    require(requested in available, f"Requested model {requested} is not listed for generateContent with this key.")
    return requested

if RUN_GENERATION:
    available = list_tts_models()
    print("Listed TTS models:", ", ".join(available) or "None")
    TTS_MODEL = resolve_model(TTS_MODEL, available)
else:
    require(TTS_MODEL != "auto", "Offline inspection requires the exact model ID from the previous run.")
    TTS_MODEL = TTS_MODEL.removeprefix("models/")
require(bool(re.fullmatch(r"[A-Za-z0-9._-]+", TTS_MODEL)) and "tts" in TTS_MODEL.lower(), "Invalid TTS model")
print("Selected TTS model:", TTS_MODEL)
print("Keep this model ID when resuming to reuse the same audio cache.")
CONFIG={"model":TTS_MODEL,"voices":VOICES,"sample_rate":SAMPLE_RATE,"prompt_version":"narration_v1","endpoint":"generateContent_v1beta","script_hashes":{k:digest(v) for k,v in PARTS.items()}}
RUN_ID="tts_"+digest(CONFIG)[:16]
OUT=PROJECT_DIR/"audio"/RUN_ID
write_json(OUT/"run_config.json",CONFIG)
INPUT_HASH=digest({"script":script,"match":match})
print(len(PARTS),"approved parts;",sum(len(d["segments"]) for d in PARTS.values()),"segments")
print("Voice run:",RUN_ID)


# Former notebook cell 8
def audio_path(key, seq): return OUT/key/"segments"/f"segment_{seq:04d}.wav"
def wav_info(path):
    with wave.open(str(path),"rb") as w:
        require((w.getnchannels(),w.getsampwidth(),w.getframerate(),w.getcomptype())==(1,2,SAMPLE_RATE,"NONE"),"Unexpected WAV format")
        frames=w.getnframes(); pcm=w.readframes(frames)
    require(frames>0 and len(pcm)==frames*2,"Truncated WAV")
    vals=array.array("h"); vals.frombytes(pcm)
    if sys.byteorder!="little": vals.byteswap()
    peak=max(abs(v) for v in vals)
    rms=math.sqrt(sum(v*v for v in vals)/len(vals))
    require(frames/SAMPLE_RATE>=.15 and peak>=100 and rms>=10,"Audio is empty or nearly silent")
    return {"frames":frames,"duration_seconds":frames/SAMPLE_RATE,"peak":peak,"rms":rms}
def fingerprint(key,s): return digest({"config":CONFIG,"part":key,"segment":s})
def get_cached(key,s):
    p=audio_path(key,s["sequence"]); meta=p.with_suffix(".json")
    if not p.exists() or not meta.exists(): return None
    try:
        a=read_json(meta); info=wav_info(p)
        require(a["fingerprint"]==fingerprint(key,s) and a["wav_sha256"]==file_hash(p) and a["frames"]==info["frames"],"Cache mismatch")
        return a
    except (OSError,ValueError,KeyError,NotReady,EOFError,wave.Error): return None
def save_pcm(key,s,pcm):
    require(len(pcm)>0 and len(pcm)%2==0,"Invalid PCM")
    p=audio_path(key,s["sequence"]); p.parent.mkdir(parents=True,exist_ok=True); tmp=p.with_suffix(".tmp.wav")
    try:
        with wave.open(str(tmp),"wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(SAMPLE_RATE); w.writeframes(pcm)
        info=wav_info(tmp); os.replace(tmp,p)
    finally:
        if tmp.exists(): tmp.unlink()
    ratio=info["duration_seconds"]/s["estimated_duration_seconds"]
    meta={"segment_id":s["segment_id"],"sequence":s["sequence"],"text":s["text"],"fingerprint":fingerprint(key,s),"wav":relative(p),"wav_sha256":file_hash(p),"estimated_duration_seconds":s["estimated_duration_seconds"],"duration_ratio":ratio,"duration_warning":not .50<=ratio<=2.0,"model":TTS_MODEL,"voice":VOICES[PARTS[key]["language"]],"saved_at":now(),**info}
    write_json(p.with_suffix(".json"),meta); return meta
REQUESTS_THIS_RUN = 0

def decode_audio(response):
    candidates = response.get("candidates", [])
    require(bool(candidates), "No audio candidate returned")
    candidate = candidates[0]
    reason = candidate.get("finishReason")
    require(reason in (None, "STOP"), f"Audio generation did not finish normally: {reason}")
    blobs = [p["inlineData"] for p in candidate.get("content", {}).get("parts", []) if isinstance(p.get("inlineData"), dict) and p["inlineData"].get("data") and p["inlineData"].get("mimeType", "").lower().startswith("audio/")]
    require(len(blobs) == 1, "Expected one audio payload")
    blob = blobs[0]; mime = blob["mimeType"].lower()
    try:
        data = base64.b64decode(blob["data"], validate=True)
    except (ValueError, TypeError):
        raise NotReady("Invalid audio base64") from None
    if data.startswith(b"RIFF") and data[8:12] == b"WAVE":
        try:
            with wave.open(io.BytesIO(data), "rb") as w:
                require((w.getnchannels(),w.getsampwidth(),w.getframerate(),w.getcomptype()) == (1,2,SAMPLE_RATE,"NONE"), "Unexpected WAV format; expected mono 24 kHz PCM16")
                frames = w.getnframes(); pcm = w.readframes(frames)
                require(len(pcm) == frames*2, "Truncated WAV response")
        except (wave.Error, EOFError) as exc:
            raise NotReady("Unreadable WAV response") from None
        return pcm
    require("l16" in mime or "pcm" in mime, f"Unsupported audio type: {mime}")
    if "rate=" in mime: require(re.search(r"rate=24000(?:\D|$)", mime) is not None, "Unexpected PCM sample rate")
    if "channels=" in mime: require(re.search(r"channels=1(?:\D|$)", mime) is not None, "Unexpected PCM channels")
    # Gemini's raw PCM is signed 16-bit little-endian, per its WAV examples.
    return data

def synthesize(key,s):
    global REQUESTS_THIS_RUN
    lang = PARTS[key]["language"]
    language = "natural Sri Lankan Sinhala" if lang == "si-LK" else "natural clear English"
    prompt = f"Read the transcript verbatim in {language}, as an engaging movie recap narrator. Clear pronunciation, consistent conversational pace and tone. No added words, sound effects, labels or music. Do not read the instructions.\n\nTRANSCRIPT:\n" + s["text"]
    payload = {"contents":[{"parts":[{"text":prompt}]}], "generationConfig":{"responseModalities":["AUDIO"], "speechConfig":{"voiceConfig":{"prebuiltVoiceConfig":{"voiceName":VOICES[lang]}}}}}
    url = API_BASE + "/models/" + TTS_MODEL + ":generateContent"
    for attempt in range(3):
        try:
            def request(credential):
                global REQUESTS_THIS_RUN
                REQUESTS_THIS_RUN += 1
                return requests.post(url, headers=api_headers(credential), json=payload, timeout=(15,180))
            r = POOL.call(request, model=TTS_MODEL)
        except requests.RequestException:
            # A timed-out POST may already have been billed. Do not retry blindly.
            raise NotReady("TTS network error or timeout. Saved audio retained; rerun after checking connection.") from None
        if r.ok:
            try: data = r.json()
            except ValueError: raise NotReady("TTS returned invalid JSON") from None
            return save_pcm(key,s,decode_audio(data))
        msg = error_message(r)
        if r.status_code == 404:
            raise NotReady(msg + " | The model or generateContent route is unavailable. Choose another listed TTS model in Settings; a different model uses a separate audio cache.")
        if r.status_code == 429:
            if any(x in msg.lower() for x in ("daily","perday","per_day","per day","per-day")):
                raise NotReady("Daily TTS quota exhausted. Saved audio retained. Resume when authorized quota is available.")
            if attempt < 2:
                time.sleep(30*(attempt+1)); continue
        if r.status_code in (500,502,503,504) and attempt < 2:
            time.sleep(10*(attempt+1)); continue
        raise NotReady(msg + " | Saved audio retained.")


# Former notebook cell 10
generated=0; blocked=None
ordered=[(k,d["segments"][i]) for i in range(max(len(d["segments"]) for d in PARTS.values())) for k,d in PARTS.items() if i<len(d["segments"])]
for key,s in ordered:
    if get_cached(key,s): continue
    if not RUN_GENERATION or (MAX_NEW_SEGMENTS and generated>=MAX_NEW_SEGMENTS): break
    try:
        a=synthesize(key,s); generated+=1
        print(f"{key} | segment {s['sequence']} | {a['duration_seconds']:.2f}s"+(" | duration warning" if a['duration_warning'] else ""))
        time.sleep(REQUEST_INTERVAL_SECONDS)
    except NotReady as exc:
        blocked=str(exc); print("Stopped:",blocked); break
print("New segments:",generated,"| API attempts:",REQUESTS_THIS_RUN)


# Former notebook cell 12
def assemble(key,d,assets):
    p=OUT/key/"narration.wav"; p.parent.mkdir(parents=True,exist_ok=True); tmp=p.with_suffix(".tmp.wav"); cursor=0; records=[]
    try:
        with wave.open(str(tmp),"wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(SAMPLE_RATE)
            for s,a in zip(d["segments"],assets):
                with wave.open(str(project_path(a["wav"])),"rb") as q: pcm=q.readframes(q.getnframes())
                require(len(pcm)==a["frames"]*2,"Audio changed while assembling")
                w.writeframes(pcm); start=cursor; cursor+=a["frames"]
                records.append({**a,"start_seconds":start/SAMPLE_RATE,"end_seconds":cursor/SAMPLE_RATE,"event_orders":s["event_orders"]})
        require(wav_info(tmp)["frames"]==cursor,"Combined audio invalid"); os.replace(tmp,p)
    finally:
        if tmp.exists(): tmp.unlink()
    result={"part_key":key,"language":d["language"],"part_number":d["part_number"],"script_hash":digest(d),"run_id":RUN_ID,"narration_wav":relative(p),"wav_sha256":file_hash(p),"duration_seconds":cursor/SAMPLE_RATE,"estimated_duration_seconds":sum(s["estimated_duration_seconds"] for s in d["segments"]),"segments":records,"timing_basis":"measured_pcm_frames","speech_verification":"not_performed"}
    write_json(p.with_name("timing.json"),result); return result
require(digest({"script":read_json(SCRIPT_PATH),"match":read_json(MATCH_PATH)})==INPUT_HASH,"Upstream manifests changed; rerun Step 3")
entries=[]
for key,d in PARTS.items():
    assets=[get_cached(key,s) for s in d["segments"]]; count=sum(a is not None for a in assets)
    e={"key":key,"language":d["language"],"part_number":d["part_number"],"script_hash":digest(d),"segments_total":len(assets),"segments_generated":count,"status":"pending"}
    if count==len(assets):
        a=assemble(key,d,assets); e.update(status="completed",timing=relative(OUT/key/"timing.json"),narration_wav=a["narration_wav"],duration_seconds=a["duration_seconds"],estimated_duration_seconds=a["estimated_duration_seconds"],duration_warnings=sum(x["duration_warning"] for x in assets),over_12_minutes=a["duration_seconds"]>720)
        print(key,"COMPLETE",f"{a['duration_seconds']/60:.2f} min", "| duration warnings:",e["duration_warnings"])
    else: print(key,f"{count}/{len(assets)} generated")
    entries.append(e)
status="completed" if all(e["status"]=="completed" for e in entries) else "pending"
manifest_out={"schema_version":1,"project_id":PROJECT_ID,"run_id":RUN_ID,"script_run_id":script["run_id"],"scene_match_run_id":match["run_id"],"source_hash":match["source_hash"],"status":status,"parts":entries,"config":CONFIG,"requires_audio_retiming":True,"speech_verification":"not_performed","created_at":now(),"stop_reason":blocked}
write_json(OUT/"voice_manifest.json",manifest_out)
active=PROJECT_DIR/"audio/voice_manifest.json"
# An incomplete new run must not replace a previously completed voice manifest.
if status=="completed" or not active.exists() or read_json(active).get("status")!="completed":
    write_json(active,manifest_out)
    p=read_json(PROJECT_DIR/"project.json"); p.setdefault("stages",{})[STAGE]=status
    p["voice_generation"]={"status":status,"run_id":RUN_ID,"manifest":relative(active)}; p["updated_at"]=now(); write_json(PROJECT_DIR/"project.json",p)
write_json(PROJECT_DIR/"checkpoints"/f"checkpoint_{STAGE}.json",{"stage":STAGE,"status":status,"run_id":RUN_ID,"manifest":relative(OUT/"voice_manifest.json"),"saved_at":now()})
print("Status:",status,"|",sum(e["segments_generated"] for e in entries),"of",sum(e["segments_total"] for e in entries),"segments")
print("Next: 09_subtitle_alignment.ipynb" if status=="completed" else "Resolve the stop reason above, then resume with the same selected model and settings.")

