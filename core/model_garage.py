"""Coda persistente e criteri per il Garage. Solo il servizio host vede il NAS."""
from __future__ import annotations

import json
import os
import socket
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.request import Request
from uuid import uuid4
from zoneinfo import ZoneInfo

from core.infra.ollama_transport import get_ollama_base_url, urlopen

G=1024**3
STATE=Path(os.environ.get("CORA_GARAGE_STATE","/state/model-garage.json"))
SOCKET=os.environ.get("CORA_GARAGE_SOCKET","")
LOCK=threading.RLock()
STOP=threading.Event()
NEXT_SCAN=0
PERMANENT={'qwen4:35b-a3b','qwen3:30b','qwen3:8b','qwen3.5:4b','gemma4:26b','bge-m3:latest'}
def state():
    if STATE.exists():return json.loads(STATE.read_text())
    return dict(night=True,queue=[],history=[],today='',pinned=[],temporary={},rejected=['qwen3-coder-next:q4_K_M'],auto=True,last_search=0)
def save(s):
    tmp=STATE.with_suffix('.tmp')
    tmp.write_text(json.dumps(s,ensure_ascii=False))
    tmp.replace(STATE)
def rpc(op='status',name=''):
    with socket.socket(socket.AF_UNIX) as c:
        c.settimeout(4 if op=='status' else 14400)
        c.connect(SOCKET)
        c.sendall(json.dumps({'op':op,'model':name}).encode()+b'\n')
        data=json.loads(c.makefile('rb').readline())
        if data.get('error'):raise ValueError(data['error'])
        return data
def ollama(path,body=None,method=None):
    req=Request(get_ollama_base_url()+'/api/'+path,data=json.dumps(body).encode() if body else None,
                method=method,headers={'Content-Type':'application/json'})
    with urlopen(req,timeout=12) as res:return json.loads(res.read() or '{}')
def models():
    return {m['name']:m for m in ollama('tags')['models']}
def canonical(name):
    return name if ':' in name else name+':latest'
def protected(s):
    from core.agent_models import bindings
    from core.models import ROLE_MODEL_ENV, resolve_model
    names=PERMANENT|set(s['pinned'])
    for role in set(bindings())|set(ROLE_MODEL_ENV)|{'default','supervisor','shadow_router','update_diagnostics'}:
        r=resolve_model(role)
        if r['machine_id']=='local' and r['model']:names.add(canonical(r['model']))
    return names
def snapshot():
    with LOCK:s=state()
    try:disk=rpc()
    except Exception:disk=dict(online=False,models=[],free=None,progress={},used=None,error='Servizio Garage non raggiungibile')
    from core.model_downloads import jobs
    return {**s,**disk,'download':next((j for j in jobs() if j['machine_id']=='local' and j['status']=='running'),None),'protected':sorted(protected(s)),'fixed':sorted(PERMANENT),'reserve':150*G,'budget':800*G}
def enqueue(action,name='',size=None,confirm=False):
    from core.model_downloads import MODEL_NAME
    if not SOCKET:raise ValueError('Garage non configurato')
    with LOCK:
        s=state()
        if action in ('night','auto'):
            s[action]=confirm
        elif action=='cancel':
            if not any(j['id']==name and j['status']=='waiting' for j in s['queue']):raise ValueError('Attività già avviata')
            s['queue']=[j for j in s['queue'] if j['id']!=name]
        else:
            if not MODEL_NAME.fullmatch(name) or '..' in name:raise ValueError('Nome non valido')
            name=canonical(name)
            if action in ('pin','unpin','exclude','include'):
                k='pinned' if action in ('pin','unpin') else 'rejected'
                vals=set(s[k])
                if action in ('pin','exclude'):vals.add(name)
                else:vals.discard(name)
                s[k]=sorted(vals)
                if action=='pin':s.get('loans',{}).pop(name,None)
            else:
                if action not in ('archive','return','restore','test','tonight','download','borrow'):raise ValueError('Azione sconosciuta')
                if action=='borrow' and not confirm:raise ValueError('Conferma la prova temporanea')
                if action=='tonight' and (not s['night'] or name in s['rejected']):raise ValueError('Prove in pausa o modello escluso')
                if action=='return' and (not confirm or name in protected(s)):raise ValueError('Serve conferma e il modello deve essere libero')
                if any(j['model']==name for j in s['queue']):raise ValueError('Modello già in coda')
                if len(s['queue'])>=30:raise ValueError('Coda piena')
                if action in ('download','tonight') and not size and name not in models() and not any(m['model']==name for m in rpc()['models']):
                    raise ValueError('Dimensione non disponibile. Scegli una variante con dimensione nota.')
                s['queue'].append(dict(id=uuid4().hex,model=name,action=action,size=size,status='waiting',created=int(time.time())))
        save(s)
    return {'ok':True}
def room(disk,size,local,s):
    if not size or size<0:raise ValueError('Dimensione non disponibile')
    if not disk['online']:raise ValueError('NAS non disponibile. Riprova dopo la riconnessione.')
    if disk['free']-size<150*G:raise ValueError('Spazio insufficiente. Riserva SSD di 150 GiB.')
    temporary=sum(m['size'] for n,m in local.items() if n not in protected(s))
    if size+temporary>150*G:raise ValueError('Limite dei modelli temporanei di 150 GiB')
def note_temp(name,digest):
    with LOCK:
        s=state()
        s['temporary'][name]=dict(at=int(time.time()),digest=digest)
        save(s)
def ensure(name,disk,local,s,*,allow_web=False,size=None):
    if name in local:return 'SSD'
    row=next((m for m in disk['models'] if m['model']==name),None)
    if row:
        room(disk,row['size'],local,s)
        result=rpc('restore',name)
        note_temp(name,result['digest'])
        return 'NAS'
    if not allow_web:raise ValueError('Nessuna copia verificata. Usa il catalogo per scaricare.')
    if name in s['rejected']:raise ValueError('Escluso dalle prove. Riabilitalo prima di continuare.')
    room(disk,int((size or 0)*1.10),local,s)
    from core.model_downloads import jobs, start
    j=start('local',name,managed=True)
    while True:
        job=next(x for x in jobs() if x['id']==j['id'])
        if job['status']=='completed':break
        if job['status']=='failed':raise ValueError(job.get('error') or 'Download interrotto')
        time.sleep(2)
    item=models().get(name)
    if not item:raise ValueError('Controlla il nome installato in Ollama')
    note_temp(name,item['digest'])
    return 'Catalogo'
def idle():
    from core.model_downloads import jobs
    from core.runtime import runtime
    return not runtime.snapshot() and not any(j['status']=='running' and j['machine_id']=='local' for j in jobs())
def verdict(t):
    results=t.get('results',{})
    return t['status']=='completed' and all(results.get(k,{}).get('status')=='pass' for k in ('italiano','istruzioni','json','strumenti'))
def process(j):
    from core.model_trials import run_trial
    name,action=j['model'],j['action']
    disk=rpc()
    local=models()
    with LOCK:s=state()
    if action=='tonight' and name in s['rejected']:raise ValueError('Modello escluso')
    if action=='borrow' and name in local:raise ValueError('Modello già su SSD')
    if action in ('archive','return'):
        if name not in local:raise ValueError('Modello assente')
        if action=='return' and j.get('automatic') and s.get('loans',{}).get(name,{}).get('digest')!=local[name]['digest']:raise ValueError('Prestito cambiato')
        if action=='return' and name in protected(s):raise ValueError('Modello protetto')
        result=rpc('archive',name)
        if action=='return':
            with LOCK:s=state()
            if (j.get('automatic') and name not in s.get('loans',{})) or not idle() or name in protected(s) or any(m['name']==name for m in ollama('ps')['models']):
                raise ValueError('Copia verificata. SSD conservato perché in uso o protetto.')
            if not rpc()['online'] or models().get(name,{}).get('digest')!=result['digest']:
                raise ValueError('Versione cambiata o NAS scollegato. SSD conservato.')
            ollama('delete',{'model':name},'DELETE')
            if name in models():raise ValueError('Copia locale ancora presente')
            with LOCK:
                s=state();s.get('loans',{}).pop(name,None);s['temporary'].pop(name,None);s['cold']=sorted(set(s.get('cold',[]))|{name});save(s)
            return 'Copia NAS verificata e spazio SSD liberato'
        return 'Copia NAS verificata, originale disponibile su SSD'
    origin=ensure(name,disk,local,s,allow_web=action in ('tonight','download'),size=j.get('size'))
    if action=='borrow':
        with LOCK:
            updated=state()
            updated.setdefault('loans',{})[name]=dict(until=int(time.time())+86400,digest=updated['temporary'][name]['digest'])
            save(updated)
    if action in ('restore','download'):return 'Disponibile su SSD · origine '+origin
    if not idle():raise ValueError('Server impegnato. Modello disponibile per una nuova prova.')
    def guard():
        if j.get('automatic') and (not idle() or not night_window(datetime.now(ZoneInfo('Europe/Rome')))):
            raise ValueError('Prova sospesa per lasciare libero il server')
    t=run_trial('local',name,'Server Cora',checkpoint=guard)
    if t['status']=='failed':raise ValueError('Prova interrotta. Verifica gli esiti prima di riprovare.')
    if not verdict(t):
        with LOCK:
            s=state();s['rejected']=sorted(set(s['rejected'])|{name});save(s)
        return 'Prova incompleta o non superata · escluso dalle prove automatiche'
    if action=='tonight' and name not in protected(s) and name not in s['rejected'] and not any(m['model']==name for m in disk['models']):
        rpc('archive',name)
        return '4/4 prove superate · copia verificata sul NAS'
    return '4/4 prove superate · origine '+origin
def night_window(dt):
    return 285<=dt.hour*60+dt.minute<390
def candidate(s,local,disk):
    from core.model_catalog import ollama_library, ollama_tags
    from core.model_trials import latest
    avoid=set(s['rejected'])|{j['model'] for j in s['history'] if j['status']=='failed'}
    for m in sorted(local.values(),key=lambda x:x['size']):
        n=m['name']
        if n in avoid or 'embed' in n or n.startswith('bge-') or latest('local',n) or m['size']>12*G:continue
        if 'completion' in (ollama('show',{'model':n}).get('capabilities') or []):return n,m['size']
    if not s['auto'] or time.time()-s['last_search']<7*86400:return None
    import re
    blocked=avoid|set(local)|{m['model'] for m in disk['models']}
    for row in ollama_library('popular')[:20]:
        if not (row.get('pulls') or 0)>=100000 or 'tools' not in [c.lower() for c in row['capabilities']]:continue
        if not re.fullmatch(r'(?:qwen|llama|gemma|mistral|phi)[0-9.]+',row['name']):continue
        if not re.match(r'^\d+ (?:day|hour|week|minute)s? ago',row.get('updated') or ''):continue
        if any(n.split(':')[0]==row['name'] for n in blocked):continue
        variants=[v for v in ollama_tags(row['name']) if v['model'] not in blocked and 2*G<=(v.get('size_bytes') or 0)<=8*G
                  and re.fullmatch(r'[0-9.]+b',v['model'].split(':')[-1])]
        if variants:
            v=max(variants,key=lambda x:x['size_bytes'])
            return v['model'],v['size_bytes']
def expired(s,local):
    for name,row in s.get('loans',{}).items():
        if name in protected(s) or name not in local or row['until']>time.time():continue
        if row['digest']!=local[name]['digest']:continue
        from core.api.models_hub_api import _usage
        last=_usage().get(('local',name),{}).get('last_used')
        if last and time.time()-datetime.fromisoformat(last).timestamp()<86400:continue
        return name

def tick():
    global NEXT_SCAN
    dt=datetime.now(ZoneInfo('Europe/Rome'))
    today=str(dt.date())
    with LOCK:s=state()
    j=next((j for j in s['queue'] if j['action']!='tonight'),None)
    nightly=j is None
    if not nightly and not idle():return
    if nightly:
        if not s['night'] or not night_window(dt) or s['today']==today or not idle():return
        disk=rpc()
        if not disk['online'] or disk['free']<151*G or ollama('ps')['models']:return
        j=next(iter(s['queue']),None)
        if not j:
            if time.monotonic()<NEXT_SCAN:return
            local=models()
            loan=expired(s,local)
            choice=(loan,0) if loan else candidate(s,local,disk)
            if not choice:
                NEXT_SCAN=time.monotonic()+600
                return
            j=dict(id=uuid4().hex,model=choice[0],size=choice[1],action='return' if loan else 'tonight',automatic=True,created=int(time.time()))
    with LOCK:
        s=state()
        if nightly and (not s['night'] or s['today']==today):return
        if j.get('automatic'):
            if s['queue'] or (not loan and j['model'] in s['rejected']):return
            if j['model'] not in local:
                if not s['auto']:return
                s['last_search']=int(time.time())
            s['queue'].append(j)
        else:
            j=next((x for x in s['queue'] if x['id']==j['id']),None)
            if not j:return
        if nightly:s['today']=today
        j.update(status='running',started=int(time.time()))
        save(s)
    try:msg=process(j);status='completed'
    except Exception as e:
        msg=str(e)[:200] if isinstance(e,ValueError) else 'Operazione interrotta. Verifica gli accessi a Ollama e al NAS. '+type(e).__name__
        status='failed'
    with LOCK:
        s=state()
        s['queue']=[x for x in s['queue'] if x['id']!=j['id']]
        s['history']=[dict(j,status=status,detail=msg,finished=int(time.time()))]+s['history'][:49]
        save(s)
def loop():
    import logging
    with LOCK:
        s=state()
        for j in s['queue'][:]:
            if j['status']=='running':
                s['history'].insert(0,dict(j,status='failed',detail='Riavvio durante il lavoro. Controlla prima di riprovare.'))
                s['queue'].remove(j)
        save(s)
    while not STOP.wait(5):
        try:tick()
        except Exception as e:
            logging.warning('Garage: %s',type(e).__name__)
            STOP.wait(60)
def start():
    if SOCKET:
        STOP.clear()
        threading.Thread(target=loop,name='cora-garage',daemon=True).start()
def stop():STOP.set()



def restore_if_archived(name):
    if not SOCKET:return
    name=canonical(name)
    if name in PERMANENT:return
    # Never make permanently installed chat models depend on the disk bridge.
    with LOCK:s=state()
    if name not in s.get("cold",[]):return
    if name not in models():ensure(name,rpc(),models(),s)
