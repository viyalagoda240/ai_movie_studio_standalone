import os, re, uuid, shutil, hashlib, json
from pathlib import Path
from fastapi import FastAPI, UploadFile, File, Form, HTTPException, Request, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from studio.common import DATA,PROJECTS,now,read,write,project_dir,lock,status,safe_path

app=FastAPI(title='AI Movie Studio', docs_url=None, redoc_url=None)
STATIC=Path(__file__).parent/'static'
MAX_BYTES=int(os.getenv('MAX_UPLOAD_BYTES',str(12*1024**3)))
EXTS={'.mp4','.mkv','.mov','.avi','.webm','.m4v'}
MODEL=re.compile(r'[a-zA-Z0-9._-]{1,100}')
@app.middleware('http')
async def local_only(request: Request,call_next):
    # Same-origin local personal app; block DNS rebinding and cross-site writes.
    host=request.headers.get('host','').split(':')[0].lower()
    if host not in {'localhost','127.0.0.1','testserver'}:return JSONResponse({'detail':'Local access only'},status_code=403)
    if request.method not in ('GET','HEAD','OPTIONS'):
        origin=request.headers.get('origin')
        if origin and origin not in {'http://'+request.headers.get('host',''),'https://'+request.headers.get('host','')}:return JSONResponse({'detail':'Cross-origin write denied'},status_code=403)
    r=await call_next(request); r.headers['X-Content-Type-Options']='nosniff'; r.headers['X-Frame-Options']='DENY'; return r

def get_dir(pid):
    try:return project_dir(pid)
    except (ValueError,FileNotFoundError):raise HTTPException(404,'Project not found')

@app.get('/')
@app.get('/projects')
@app.get('/gemini')
@app.get('/processing')
def index():return FileResponse(STATIC/'index.html')
@app.get('/api/projects')
def projects():
    PROJECTS.mkdir(parents=True,exist_ok=True)
    out=[]
    for p in sorted(PROJECTS.iterdir(),reverse=True):
        if (p/'project.json').is_file() and (p/'job.json').is_file():
            try:out.append(status(p))
            except (OSError,ValueError,KeyError):continue
    return sorted(out,key=lambda x:x['created_at'],reverse=True)
@app.get('/api/projects/{pid}')
def one(pid:str):return status(get_dir(pid))
@app.post('/api/projects',status_code=201)
def create(movie:UploadFile=File(...),title:str=Form(...),mode:str=Form('recap'),language:str=Form('both'),target_minutes:int=Form(12),resolution:int=Form(1080),text_model:str=Form(...),tts_model:str=Form('auto'),whisper_model:str=Form('small'),rights_confirmed:bool=Form(False),rights_basis:str=Form(''),burn_subtitles:bool=Form(True)):
    title=title.strip(); rights_basis=rights_basis.strip(); ext=Path(movie.filename or '').suffix.lower()
    if not title or len(title)>180 or not rights_confirmed or not rights_basis or len(rights_basis)>500:raise HTTPException(400,'Title and lawful-use confirmation required')
    if ext not in EXTS or mode not in ('recap','review') or language not in ('both','si-LK','en') or not 1<=target_minutes<=20 or resolution not in (720,1080) or not MODEL.fullmatch(text_model) or not MODEL.fullmatch(tts_model) or whisper_model not in ('tiny','base','small','medium','large-v3','large-v3-turbo'):raise HTTPException(400,'Invalid settings or unsupported movie format')
    pid='proj_'+uuid.uuid4().hex; p=PROJECTS/pid; src=p/'source'/('movie'+ext); src.parent.mkdir(parents=True)
    n=0; h=hashlib.sha256()
    try:
        with src.open('wb') as f:
            while chunk:=movie.file.read(1024*1024):
                n+=len(chunk)
                if n>MAX_BYTES:raise HTTPException(413,'Movie exceeds configured upload limit')
                f.write(chunk); h.update(chunk)
        if not n:raise HTTPException(400,'Empty movie')
        settings={'mode':mode,'languages':['si-LK','en'] if language=='both' else [language],'target_minutes':target_minutes,'resolution':resolution,'text_model':text_model,'tts_model':tts_model,'whisper_model':whisper_model,'burn_subtitles':burn_subtitles,'voices':{'si-LK':'Charon','en':'Charon'}}
        for d in ['analysis','scenes','transcripts','story','scripts','audio','subtitles','timeline','renders','thumbnails','exports','checkpoints']:(p/d).mkdir()
        pr={'project_id':pid,'project_name':title,'movie_title':title,'created_at':now(),'updated_at':now(),'status':'source_ready','rights':{'confirmed':True,'basis':rights_basis,'confirmed_at':now()},'source':{'original_name':Path(movie.filename or src.name).name,'project_path':str(src.relative_to(p)),'verified':True,'size_bytes':n,'sha256':h.hexdigest(),'copied_at':now()},'content_mode':mode,'languages':settings['languages'],'target_duration_minutes':target_minutes,'stages':{'01_drive_and_upload':'completed'}}
        write(p/'settings.json',settings); write(p/'project.json',pr); write(p/'job.json',{'state':'queued','stage':None,'queued_at':now(),'error':None})
    except BaseException:
        shutil.rmtree(p,ignore_errors=True); raise
    finally:movie.file.close()
    return status(p)
@app.post('/api/projects/{pid}/subtitle-settings')
def subtitle_settings(pid:str,burn_subtitles:bool=Form(...)):
    p=get_dir(pid)
    with lock(p/'job.lock'):
        job=read(p/'job.json')
        if job['state'] not in ('failed','interrupted','completed'):
            raise HTTPException(409,'Subtitle settings can only be changed when this project is stopped or completed.')
        settings=read(p/'settings.json')
        if settings.get('burn_subtitles',True)!=burn_subtitles:
            pr=read(p/'project.json'); stages=pr.setdefault('stages',{})
            # Invalidate only the final video and export stages. Never remove saved assets.
            for name in ('10_timeline_and_rendering','11_thumbnail_generation'):
                if name in stages:stages[name]='pending'
            pr['updated_at']=now()
            # A completed project is explicitly requeued by the UI after confirmation.
            # An interrupted/failed project remains stopped until Resume is clicked.
            if job['state']=='completed':
                pr['status']='source_ready'
            # Invalidate before changing settings, so a partial write cannot leave an
            # apparently completed render paired with a new subtitle preference.
            write(p/'project.json',pr)
            write(p/'settings.json',{**settings,'burn_subtitles':burn_subtitles})
            if job['state']=='completed':
                write(p/'job.json',{'state':'queued','stage':None,'queued_at':now(),'error':None})
        elif job['state']=='completed' and read(p/'project.json').get('stages',{}).get('10_timeline_and_rendering')=='pending':
            # Recover if a previous request was interrupted between atomic file writes.
            write(p/'job.json',{'state':'queued','stage':None,'queued_at':now(),'error':None})
    return status(p)
@app.post('/api/projects/{pid}/resume')
def resume(pid:str):
    p=get_dir(pid)
    with lock(p/'job.lock'):
        j=read(p/'job.json')
        if j['state'] not in ('failed','interrupted'):raise HTTPException(409,'Only failed or interrupted jobs can be resumed')
        write(p/'job.json',{'state':'queued','stage':None,'queued_at':now(),'error':None})
    return status(p)
@app.get('/api/projects/{pid}/logs')
def logs(pid:str, after:int=Query(0,ge=0)):
    # Read-only byte cursor: the browser can hide history without touching the worker's file.
    p=get_dir(pid)/'worker.log'
    try:
        with p.open('rb') as f:
            end=f.seek(0,os.SEEK_END)
            reset=after>end
            start=max(0,end-24000,0 if reset else after)
            f.seek(start)
            raw=f.read(end-start)
    except FileNotFoundError:
        return {'text':'','cursor':0,'reset':after>0,'limited':False}
    return {'text':raw.decode('utf-8','replace'),'cursor':start+len(raw),
            'reset':reset,'limited':start>max(0,0 if reset else after)}
@app.get('/api/projects/{pid}/asset')
def asset(pid:str,path:str,download:bool=False):
    p=get_dir(pid); manifest=p/'exports/export_manifest.json'
    if not manifest.is_file():raise HTTPException(404,'No exports')
    allowed={a['path'] for part in read(manifest)['parts'] for a in part['assets'].values()}
    if path not in allowed:raise HTTPException(404,'Asset not found')
    try:target=safe_path(p,path)
    except ValueError:raise HTTPException(404,'Asset not found')
    return FileResponse(target,filename=target.name if download else None)
@app.get('/api/gemini/usage')
def gemini_usage():
    from studio.gemini_usage import dashboard
    return dashboard()
@app.post('/api/gemini/check')
def gemini_check():
    from studio.gemini_usage import queue_check
    return {'state':queue_check()}
app.mount('/static',StaticFiles(directory=STATIC),name='static')
