"""Single durable local worker. Run one instance only; lock prevents concurrent execution."""
import os, sys, time, subprocess, re, signal, threading
from pathlib import Path
from studio.common import DATA,PROJECTS,STAGES,read,write,now,lock
from studio.gemini_keys import configured_keys, all_secret_keys, redact

CODE=Path(__file__).parent/'stages'
def set_job(p,**kw):
    with lock(p/'job.lock'):
        j=read(p/'job.json'); j.update(kw); j['updated_at']=now(); write(p/'job.json',j)
def run_stage(p,name):
    env=os.environ.copy(); env.update(STUDIO_DATA=str(DATA),STUDIO_PROJECT=p.name,PYTHONUNBUFFERED='1')
    env['PYTHONPATH'] = str(CODE.parent.parent) + os.pathsep + env.get('PYTHONPATH', '')
    # Stream output; never include API credentials in the browser logs.
    with (p/'worker.log').open('a',encoding='utf-8') as log:
        log.write(f'\n--- {name} | {now()} ---\n'); log.flush()
        proc=subprocess.Popen([sys.executable,'-u',str(CODE/(name+'.py'))],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,text=True,encoding='utf-8',errors='replace')
        try:
            for line in proc.stdout:
                line=redact(line, all_secret_keys(env))
                log.write(line); log.flush()
            if proc.wait()!=0:raise RuntimeError(f'{name} failed. See processing log.')
        finally:
            if proc.poll() is None:proc.terminate(); proc.wait()
            if proc.stdout:proc.stdout.close()
def run_project(p):
    try:
        if not configured_keys():raise RuntimeError('Configure numbered Gemini keys or GEMINI_API_KEYS in .env and recreate the worker.')
        for name,_ in STAGES[1:]:
            if read(p/'project.json').get('stages',{}).get(name)=='completed':continue
            set_job(p,state='running',stage=name,error=None)
            if name=='06_story_and_script_generation':
                # Parent draft run is intentionally unapproved. Assembly owns final approval.
                active=p/'scripts/script_manifest.json'
                if not active.is_file() or '_assembled_v3_' not in read(active).get('run_id',''):
                    run_stage(p,'06_drafts')
            run_stage(p,name)
            if read(p/'project.json').get('stages',{}).get(name)!='completed':raise RuntimeError(f'{name} stopped before completion. Check the log for quota, validation or other errors; saved work is retained.')
        set_job(p,state='completed',stage=None,error=None,completed_at=now())
    except Exception as e:set_job(p,state='failed',error=redact(str(e)))
def main():
    PROJECTS.mkdir(parents=True,exist_ok=True)
    # The flock is held for the process lifetime; a second worker waits.
    with lock(DATA/'worker.lock'):
        from studio.gemini_usage import monitor_loop
        threading.Thread(target=monitor_loop,daemon=True,name='gemini-monitor').start()
        for p in PROJECTS.iterdir():
            if (p/'job.json').is_file() and read(p/'job.json')['state']=='running':set_job(p,state='interrupted',error='Worker stopped. Resume to reuse saved checkpoints.')
        while True:
            jobs=[]
            for p in PROJECTS.iterdir():
                if not (p/'job.json').is_file():continue
                j=read(p/'job.json')
                if j['state']=='queued':jobs.append((j['queued_at'],p))
            if not jobs:time.sleep(2);continue
            p=min(jobs)[1];set_job(p,state='running',stage=None,error=None);run_project(p)
if __name__=='__main__':main()
