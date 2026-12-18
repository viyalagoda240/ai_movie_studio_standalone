import os, json, re, hashlib, datetime, uuid
from pathlib import Path
from contextlib import contextmanager
import fcntl

DATA=Path(os.getenv('STUDIO_DATA','./data')).resolve()
PROJECTS=DATA/'Projects'
STAGES=[('01_drive_and_upload','Local movie upload'),('02_media_inspection','Media inspection'),('03_scene_detection','Scene detection'),('04_speech_recognition','Speech recognition'),('05_gemini_movie_analysis','Gemini movie analysis'),('06_story_and_script_generation','Story and scripts'),('07_scene_matching','Scene matching'),('08_voice_generation','Voice generation'),('09_subtitle_alignment','Subtitle alignment'),('10_timeline_and_rendering','Video rendering'),('11_thumbnail_generation','Thumbnails and metadata')]

def now(): return datetime.datetime.now(datetime.timezone.utc).isoformat()
def read(p): return json.loads(p.read_text(encoding='utf-8'))
def write(p,d):
    p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_name(p.name+'.'+uuid.uuid4().hex+'.tmp')
    tmp.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8'); os.replace(tmp,p)
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def project_dir(pid):
    if not re.fullmatch(r'proj_[a-f0-9]{32}',pid): raise ValueError('Invalid project ID')
    p=PROJECTS/pid
    if not (p/'project.json').is_file(): raise FileNotFoundError('Project not found')
    return p
@contextmanager
def lock(p):
    p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('a') as f:
        fcntl.flock(f,fcntl.LOCK_EX)
        try: yield
        finally: fcntl.flock(f,fcntl.LOCK_UN)
def safe_path(root,rel):
    p=(root/rel).resolve()
    if not p.is_relative_to(root.resolve()) or not p.is_file():raise ValueError('Invalid asset')
    return p

def status(p):
    pr=read(p/'project.json'); job=read(p/'job.json'); stages=pr.get('stages',{})
    result={'id':pr['project_id'],'title':pr['movie_title'],'created_at':pr['created_at'],'settings':read(p/'settings.json'),'job':job,'stages':[{'id':k,'name':n,'status':stages.get(k,'pending')} for k,n in STAGES],'progress':round(100*sum(stages.get(k)=='completed' for k,n in STAGES)/len(STAGES)), 'parts':[]}
    e=p/'exports/export_manifest.json'
    if e.is_file():
        m=read(e)
        if m.get('status')=='completed':
            for part in m['parts']:
                assets={k:{'path':v['path']} for k,v in part['assets'].items()}
                result['parts'].append({'key':part['key'],'assets':assets,'warnings':part.get('warnings',[]),'speed_warnings':part.get('speed_warnings',0),'publication_status':part.get('publication_status','not_published')})
    return result
