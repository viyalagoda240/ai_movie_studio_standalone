"""Local Gemini accounting. No raw credentials, prompts, or response bodies stored."""
import datetime as dt
import hashlib
import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from zoneinfo import ZoneInfo

UTC = dt.timezone.utc
PACIFIC = ZoneInfo('America/Los_Angeles')

@contextmanager
def db():
    path = Path(os.getenv('STUDIO_DATA', './data')) / 'gemini_usage.sqlite3'
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript('''
        CREATE TABLE IF NOT EXISTS credentials(id TEXT PRIMARY KEY, label TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 0, checked REAL, check_status TEXT);
        CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, credential TEXT NOT NULL, label TEXT NOT NULL, at REAL NOT NULL, model TEXT NOT NULL, kind TEXT NOT NULL, outcome TEXT NOT NULL, input INTEGER, output INTEGER, thinking INTEGER, total INTEGER);
        CREATE INDEX IF NOT EXISTS events_at ON events(at,credential);
        CREATE TABLE IF NOT EXISTS monitor(id INTEGER PRIMARY KEY CHECK(id=1), heartbeat REAL, requested REAL, started REAL, finished REAL, state TEXT NOT NULL DEFAULT 'idle');
        INSERT OR IGNORE INTO monitor(id) VALUES(1);
        ''')
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def identity(key):
    return hashlib.sha256(('studio-usage-v1:'+key).encode()).hexdigest()


def register(entries, restart=False):
    with db() as c:
        c.execute('UPDATE credentials SET active=0')
        for label,key in entries:
            c.execute('INSERT INTO credentials(id,label,active) VALUES(?,?,1) ON CONFLICT(id) DO UPDATE SET label=excluded.label,active=1',(identity(key),label))
        c.execute('UPDATE monitor SET heartbeat=? WHERE id=1',(time.time(),))
        if restart:
            c.execute("UPDATE monitor SET state='interrupted',finished=? WHERE id=1 AND state='running'",(time.time(),))


def get(obj,*names):
    for name in names:
        v = obj.get(name) if isinstance(obj,dict) else getattr(obj,name,None)
        if v is not None: return v
    return None


def number(v):
    return v if isinstance(v,int) and not isinstance(v,bool) and v>=0 else None


def tokens(result):
    # SDK generateContent, REST generateContent and Interactions API.
    if callable(getattr(result,'json',None)):
        try: result=result.json()
        except Exception: return (None,)*4
    u=get(result,'usage_metadata','usageMetadata','usage')
    if u is None: return (None,)*4
    a=number(get(u,'prompt_token_count','promptTokenCount','total_input_tokens'))
    b=number(get(u,'response_token_count','candidates_token_count','candidatesTokenCount','total_output_tokens'))
    t=number(get(u,'thoughts_token_count','thoughtsTokenCount','total_thought_tokens','total_thinking_tokens'))
    total=number(get(u,'total_token_count','totalTokenCount','total_tokens'))
    # Do not invent a total when metadata is incomplete.
    return a,b,t,total


def record(label,key,model,kind,outcome,result=None):
    vals=tokens(result) if outcome=='success' and kind=='generation' else (None,)*4
    with db() as c:
        ident=identity(key)
        c.execute('INSERT OR IGNORE INTO credentials(id,label) VALUES(?,?)',(ident,label))
        c.execute('INSERT INTO events(credential,label,at,model,kind,outcome,input,output,thinking,total) VALUES(?,?,?,?,?,?,?,?,?,?)',(ident,label,time.time(),model,kind,outcome,*vals))


def queue_check():
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        row=c.execute('SELECT * FROM monitor WHERE id=1').fetchone()
        n=time.time()
        if not row['heartbeat'] or n-row['heartbeat']>60: return 'worker offline'
        if row['state'] in ('queued','running'): return row['state']
        if row['requested'] and n-row['requested']<30: return 'cooldown'
        c.execute("UPDATE monitor SET requested=?,started=NULL,finished=NULL,state='queued' WHERE id=1",(n,))
        return 'queued'


def claim_check():
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        n=time.time()
        c.execute('UPDATE monitor SET heartbeat=? WHERE id=1',(n,))
        return c.execute("UPDATE monitor SET state='running',started=? WHERE id=1 AND state='queued'",(n,)).rowcount==1


def set_check(label,key,outcome):
    with db() as c:
        c.execute('UPDATE credentials SET checked=?,check_status=? WHERE id=?',(time.time(),outcome,identity(key)))
        c.execute('UPDATE monitor SET heartbeat=? WHERE id=1',(time.time(),))


def finish_check(state='finished'):
    with db() as c:
        c.execute('UPDATE monitor SET state=?,finished=?,heartbeat=? WHERE id=1',(state,time.time(),time.time()))


def check_credentials(entries, request=None):
    import requests
    from studio.gemini_keys import is_invalid_credential
    request = request or requests.get
    for label,key in entries:
        try:
            r=request('https://generativelanguage.googleapis.com/v1beta/models',headers={'x-goog-api-key':key},params={'pageSize':1},timeout=(5,15),allow_redirects=False)
            if is_invalid_credential(r): status='invalid credential'
            elif r.status_code==200: status='metadata access OK'
            elif r.status_code==429: status='HTTP 429'
            else: status=f'HTTP {r.status_code}'
        except requests.RequestException: status='network error'
        set_check(label,key,status)


def monitor_loop():
    """Only worker sees keys. Checks are user-triggered metadata GETs, not generation."""
    from studio.gemini_keys import _entries
    initialized=False
    while True:
        try:
            entries=_entries(os.environ)
            if not initialized:
                register(entries,restart=True); initialized=True
            if claim_check():
                try:
                    check_credentials(entries)
                    finish_check()
                except Exception:
                    finish_check('error')
        except Exception:
            print('[Gemini usage] Monitor unavailable; processing unaffected.',flush=True)
        time.sleep(3)


def periods(now=None):
    p=(now or dt.datetime.now(UTC)).astimezone(PACIFIC)
    midnight=p.replace(hour=0,minute=0,second=0,microsecond=0)
    return midnight,midnight.replace(day=1),midnight+dt.timedelta(days=1)


def dashboard():
    day,month,reset=periods()
    metrics="COUNT(*) attempts, SUM(outcome='success') successful, SUM(outcome='HTTP 429') rate_errors, SUM(CASE WHEN outcome='success' AND total IS NULL THEN 1 ELSE 0 END) missing_tokens, COALESCE(SUM(input),0) input, COALESCE(SUM(output),0) output, COALESCE(SUM(thinking),0) thinking, COALESCE(SUM(total),0) total"
    with db() as c:
        monitor=dict(c.execute('SELECT heartbeat,requested,started,finished,state FROM monitor WHERE id=1').fetchone())
        monitor['online']=bool(monitor['heartbeat'] and time.time()-monitor['heartbeat']<=60)
        keys=[]
        for row in c.execute('SELECT id,label,checked,check_status FROM credentials WHERE active=1 ORDER BY length(label),label').fetchall():
            ident=row['id']; k={n:row[n] for n in ('label','checked','check_status')}
            for name,start in [('today',day),('month',month)]:
                k[name]=dict(c.execute(f"SELECT {metrics} FROM events WHERE credential=? AND kind='generation' AND at>=?",(ident,start.timestamp())).fetchone())
                for field,value in k[name].items():
                    if value is None:k[name][field]=0
            k['models']=[dict(x) for x in c.execute(f"SELECT model,{metrics} FROM events WHERE credential=? AND kind='generation' AND at>=? GROUP BY model ORDER BY model",(ident,month.timestamp()))]
            k['last_generation']=next((dict(x) for x in c.execute("SELECT at,model,outcome FROM events WHERE credential=? AND kind='generation' ORDER BY id DESC LIMIT 1",(ident,))),None)
            k['last_quota']=next((dict(x) for x in c.execute("SELECT at,model FROM events WHERE credential=? AND outcome='HTTP 429' AND kind='generation' ORDER BY id DESC LIMIT 1",(ident,))),None)
            keys.append(k)
        # History across all credentials, including ones since removed. No fingerprints returned.
        history=[]
        for i in reversed(range(30)):
            start=day-dt.timedelta(days=i); end=start+dt.timedelta(days=1)
            r=dict(c.execute(f"SELECT {metrics} FROM events WHERE kind='generation' AND at>=? AND at<?",(start.timestamp(),end.timestamp())).fetchone())
            history.append({'day':start.date().isoformat(),**{k:(v or 0) for k,v in r.items()}})
    return {'keys':keys,'monitor':monitor,'history':history,'day':day.date().isoformat(),'month':month.date().isoformat(),'reset_at':reset.astimezone(UTC).isoformat(),'remaining_quota':None}
