"""Host-only transfer bridge. No model paths or shell commands supplied by the UI."""
import hashlib
import json
import os
import re
import shutil
import socketserver
import subprocess as sp
import threading
import time
import uuid
from pathlib import Path
from urllib.request import urlopen

GiB=1024**3
MOUNT=Path(os.environ.get('CORA_GARAGE_MOUNT','/mnt/ugreen'))
SOURCE=os.environ.get('CORA_GARAGE_SOURCE','')
ROOT=MOUNT/'Modelli'/'Ollama'
META=Path.home()/'.local/share/cora-garage'
SOCK=str(META/'bridge'/'garage.sock')
def stale():
    try:
        lines=sp.check_output(DOCKER+['ollama','find',BASE+'blobs','-maxdepth','1','-type','f','-name','*-partial','-printf','%T@ %b\\n'],timeout=3,text=True).splitlines()
        return [dict(days=int((time.time()-float(ts))/86400),size=int(blocks)*512) for ts,blocks in (x.split() for x in lines)]
    except Exception:return []
LOCK=threading.Lock()
STATUS={}
BASE='/root/.ollama/models/'
DOCKER=['/usr/bin/docker','exec']
def require(ok,msg):
    if not ok: raise ValueError(msg)
def manifest(name):
    parts=name.split('/')
    require(len(parts)==1 or (len(parts)==3 and parts[0]=='hf.co'),'Origine non supportata')
    model,sep,tag=parts[-1].partition(':')
    if not sep: tag='latest'
    for piece in parts[:-1]+[model,tag]:
        require(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}',piece),'Nome non valido')
    prefix='registry.ollama.ai/library' if len(parts)==1 else '/'.join(parts[:-1])
    return 'manifests/'+prefix+'/'+model+'/'+tag
def local():
    with urlopen('http://127.0.0.1:11434/api/tags',timeout=6) as r:
        return {m['name']:m for m in json.load(r)['models']}
def online():
    with open('/proc/self/mountinfo') as f:
        return bool(SOURCE) and MOUNT.is_absolute() and any(line.split()[4]==str(MOUNT) and f' - fuse.sshfs {SOURCE} ' in line for line in f)
def connect():
    require(online(),'NAS scollegato. Nessuna scrittura locale.')
    for d in (ROOT.parent,ROOT,ROOT/'blobs',ROOT/'schede'):
        if not d.exists(): d.mkdir(mode=0o700)
        require(not d.is_symlink() and d.is_dir(),'Cartella NAS non valida')
def digest(b):return hashlib.sha256(b).hexdigest()
def chunks(raw):
    obj=json.loads(raw)
    require(obj['schemaVersion']==2 and 0<len(obj['layers'])<512,'Manifest non riconosciuto')
    files={}
    for item in [obj['config']]+obj['layers']:
        d=item['digest']
        require(re.fullmatch('sha256:[0-9a-f]{64}',d) and type(item['size']) is int and item['size']>=0,'Blocco non valido')
        files[d[7:]]=item['size']
    return files
def catalogue():
    return {row['model']:row for f in META.glob('*.json') if (row:=json.loads(f.read_text()))}
def copy(src,dst,key,n):
    h=hashlib.sha256()
    size=0
    while b:=src.read(2**20):
        if dst: dst.write(b)
        size+=len(b)
        h.update(b)
        STATUS['done']=STATUS.get('done',0)+len(b)
    require(size==n and h.hexdigest()==key,'Impronta del blocco diversa. Originale preservato.')
def put_file(path,data):
    if not path.exists():
        tmp=path.with_name('.'+uuid.uuid4().hex)
        tmp.write_bytes(data)
        tmp.rename(path)
    require(not path.is_symlink() and path.read_bytes()==data,'Scheda NAS non valida')
def path_for(name):
    return META/(digest(name.encode())+'.json')
def selected_manifest(raw,expected):
    obj=json.loads(raw)
    if 'manifests' in obj:
        require(obj.get('schemaVersion')==2 and re.fullmatch('[a-f0-9]{64}',expected) and
                any(m.get('digest')=='sha256:'+expected for m in obj['manifests']),
                'Variante installata assente dal catalogo Ollama')
        raw=sp.check_output(DOCKER+['ollama','cat',BASE+'blobs/sha256-'+expected],timeout=30)
    require(digest(raw)==expected,'Modello modificato durante la lettura')
    return raw

def checked_chunks(raw,from_nas=False):
    files=chunks(raw)
    # Some published config sizes are stale. Validate the actual small config
    # by its full manifest SHA-256; never relax constraints on weight files.
    k=json.loads(raw)['config']['digest'][7:]
    if from_nas:
        path=ROOT/'blobs'/k
        require(not path.is_symlink() and path.is_file(),'Configurazione NAS assente')
        n=path.stat().st_size
    else:
        path=BASE+'blobs/sha256-'+k
        n=int(sp.check_output(DOCKER+['ollama','stat','-c','%s',path],timeout=10))
    require(0<n<=16777216,'Dimensione configurazione non valida')
    data=path.read_bytes() if from_nas else sp.check_output(DOCKER+['ollama','cat',path],timeout=15)
    require(len(data)==n and digest(data)==k,'Configurazione non integra')
    files[k]=n
    return files

def archive(name):
    connect()
    path=manifest(name)
    item=local().get(name)
    require(item,'Modello assente sul server')
    v2=path.replace('manifests/','manifests-v2/',1).replace('/registry.ollama.ai/','/ollama.com/')
    if sp.run(DOCKER+['ollama','test','-f',BASE+v2]).returncode==0:path=v2
    raw=sp.check_output(DOCKER+['ollama','cat',BASE+path],timeout=30)
    raw=selected_manifest(raw,item['digest'])
    key=digest(raw)
    files=checked_chunks(raw)
    old=catalogue()
    require(name not in old or old[name]['digest']==key,'Versione NAS diversa. Assegna un altro nome alla nuova versione.')
    unique={k:v for row in old.values() for k,v in row['files'].items()}
    require(sum((unique|files).values())<=800*GiB,'Limite Garage di 800 GiB raggiunto')
    STATUS.update(total=sum(files.values())+sum(n for k,n in files.items() if not (ROOT/'blobs'/k).exists()))
    for k,n in files.items():
        dest=ROOT/'blobs'/k
        if not dest.exists():
            tmp=dest.with_name('.'+k+'.partial')
            require(not tmp.is_symlink(),'Percorso non valido')
            with sp.Popen(DOCKER+['ollama','cat',BASE+'blobs/sha256-'+k],stdout=sp.PIPE) as src:
                try:
                    with tmp.open('wb') as out:copy(src.stdout,out,k,n)
                    require(src.wait()==0,'Lettura locale interrotta')
                finally:
                    if src.poll() is None:src.kill()
            tmp.rename(dest)
        require(not dest.is_symlink(),'Percorso non valido')
        with dest.open('rb') as src:copy(src,None,k,n)
    put_file(ROOT/'schede'/(key+'.manifest'),raw)
    row=dict(model=name,digest=key,v2=path.startswith('manifests-v2/'),files=files,size=sum(files.values()),verified=int(time.time()))
    put_file(ROOT/'schede'/(digest(name.encode())+'.json'),json.dumps(dict(model=name,digest=key)).encode())
    target=path_for(name)
    tmp=target.with_suffix('.tmp')
    tmp.write_text(json.dumps(row))
    tmp.replace(target)
    return key

# Only create missing immutable blobs. Publish the exact manifest last, without overwriting.
INSTALL=r"""
set -eu
cd /root/.ollama/models
path=$1
expected=$2
mkdir -p "$(dirname "$path")"
if test -f "$path"; then
    test "$(sha256sum "$path" | cut -d' ' -f1)" = "$expected"
    exit 0
fi
temp=$(mktemp .cora-import-XXXXXXXX)
trap 'rm -f -- "$temp"' EXIT
cat > "$temp"
test "$(sha256sum "$temp" | cut -d' ' -f1)" = "$expected"
chmod 644 "$temp"
ln "$temp" "$path"
"""
def install(path,key,source):
    cmd=DOCKER+['-i','ollama','sh','-c',INSTALL,'install',path,key]
    with sp.Popen(cmd,stdin=sp.PIPE,stderr=sp.DEVNULL) as p:
        try:
            while b:=source.read(2**20):
                p.stdin.write(b)
            p.stdin.close()
            require(p.wait()==0,'Installazione non riuscita. Nessun modello sovrascritto.')
        finally:
            if p.poll() is None:p.kill()
def restore(name):
    from io import BytesIO
    connect()
    path=manifest(name)
    row=catalogue().get(name)
    require(row,'Modello assente dal Garage')
    if row.get('v2'):path=path.replace('manifests/','manifests-v2/',1).replace('/registry.ollama.ai/','/ollama.com/')
    require(name not in local(),'Modello già presente sul server')
    key=row['digest']
    raw=(ROOT/'schede'/(key+'.manifest')).read_bytes()
    require(digest(raw)==key and checked_chunks(raw,from_nas=True)==row['files'],'Manifest diverso dalla copia verificata')
    STATUS.update(total=row['size'])
    for k,n in row['files'].items():
        target='blobs/sha256-'+k
        if sp.run(DOCKER+['ollama','test','-f',BASE+target]).returncode==0:
            check=sp.check_output(DOCKER+['ollama','sha256sum',BASE+target]).decode().split()[0]
            require(check==k,'Blocco locale danneggiato')
        else:
            require(shutil.disk_usage('/').free-n>150*GiB,'Riserva SSD di 150 GiB')
            src=ROOT/'blobs'/k
            require(not src.is_symlink() and src.stat().st_size==n,'Blocco NAS mancante')
            with src.open('rb') as data:install(target,k,data)
        STATUS['done']+=n
    install(path,key,BytesIO(raw))
    require(local().get(name,{}).get('digest')==key,'Ollama non ha riconosciuto la copia')
    return key
def handle(req):
    op=req['op']
    if op in ('native_info','native_chat','native_release','gpu_sample'):
        return dual.handle(req)
    if op=='status':
        rows=catalogue()
        unique={k:v for row in rows.values() for k,v in row['files'].items()}
        return dict(partials=stale(),online=online(),free=shutil.disk_usage('/').free,used=sum(unique.values()),progress=STATUS.copy(),
                    models=[{k:v for k,v in r.items() if k!='files'} for r in rows.values()])
    require(op in ('archive','restore'),'Azione non consentita')
    name=req['model']
    manifest(name)
    require(LOCK.acquire(False),'Trasferimento già in corso')
    try:
        STATUS.update(model=name,op=op,done=0,total=0)
        return {'digest':(archive if op=='archive' else restore)(name)}
    finally:
        STATUS.clear()
        LOCK.release()
class RPC(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(10)
        try: result=handle(json.loads(self.rfile.readline(1000002)))
        except ValueError as e:result={'error':str(e)[:160]}
        except Exception as e:result={'error':'Trasferimento interrotto. Verifica NAS e Ollama. '+type(e).__name__}
        self.wfile.write(json.dumps(result).encode()+b'\n')
if __name__=='__main__':
    import importlib.util
    spec=importlib.util.spec_from_file_location('dual',Path(__file__).with_name('dual.py'))
    dual=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dual)
    os.umask(0o077)
    META.mkdir(parents=True,exist_ok=True)
    Path(SOCK).parent.mkdir(exist_ok=True,mode=0o700)
    Path(SOCK).unlink(missing_ok=True)
    with socketserver.ThreadingUnixStreamServer(SOCK,RPC) as server:server.serve_forever()
