import atexit
import http.client
import json
import os
import socket
import subprocess as sp
import threading
import time
from pathlib import Path

work=Path(os.environ.get('CORA_NATIVE_ROOT',Path.home()/'.local/share/cora-native'))
binary=work/'llama-vulkan/llama-b12973/llama-server'
parts=[work/f'qwen4-gguf/Qwen4-35B-A3B-Q4_K_M-{i:05}-of-00003.gguf' for i in range(1,4)]
root=Path.home()/'.local/share/cora-garage'
sock=root/'qwen.sock'
lock=threading.RLock()
proc=None
timer=None
def sample(container=False):
    cmd=['docker','exec','ollama'] if container else []
    raw=sp.check_output(cmd+['nvidia-smi','--query-gpu=name,memory.used,utilization.gpu','--format=csv,noheader,nounits'],timeout=5,text=True,stderr=sp.DEVNULL)
    name,mem,busy=raw.splitlines()[0].split(',')
    return dict(name=name,mib=int(mem),busy=int(busy))
def stop():
    global proc
    with lock:
        if proc and proc.poll() is None:
            proc.terminate()
            try:proc.wait(6)
            except sp.TimeoutExpired:proc.kill();proc.wait()
        proc=None
atexit.register(stop)
def call(path,data=None):
    con=http.client.HTTPConnection('localhost')
    con.sock=socket.socket(socket.AF_UNIX)
    try:
        con.sock.settimeout(180)
        con.sock.connect(str(sock))
        con.request('GET' if data is None else 'POST',path,None if data is None else json.dumps(data),{'Content-Type':'application/json'})
        r=con.getresponse()
        if r.status!=200:raise ValueError('Richiesta GGUF rifiutata '+str(r.status))
        return json.loads(r.read(4000000))
    finally:con.close()
def start():
    global proc
    if proc and proc.poll() is None:return
    if sample()['mib']>1400:raise ValueError('GPU occupata. Attendi che Ollama liberi la memoria.')
    sock.unlink(missing_ok=True)
    env=dict(os.environ,VK_DRIVER_FILES='/usr/share/vulkan/icd.d/nvidia_icd.json',LD_LIBRARY_PATH=str(binary.parent))
    proc=sp.Popen([binary,'--host',str(sock),'-m',parts[0],'-ngl','auto','--fit','on','--fit-target','2048','-c','4096','-np','1','-t','8','--jinja','--no-webui','--log-disable'],env=env,stdout=sp.DEVNULL,stderr=sp.DEVNULL)
    for _ in range(240):
        if proc.poll() is not None:break
        time.sleep(.5)
        try:
            if call('/health')['status']=='ok':
                if sample()['mib']<2000:break
                return
        except (OSError,ValueError,KeyError):pass
    raise ValueError('Caricamento GGUF sulla GPU non riuscito')
def generate(p):
    global timer
    with lock:
        if timer:timer.cancel()
        try:
            start()
            o=p.get('options') or {}
            msgs=p['messages']
            for m in msgs:
                if m.get('images'):raise ValueError('GGUF solo testo')
                m.pop('images',None)
                for c in m.get('tool_calls') or []:
                    f=c['function']
                    if not isinstance(f['arguments'],str):f['arguments']=json.dumps(f['arguments'])
            body=dict(messages=msgs,temperature=o.get('temperature',0),seed=o.get('seed',42),max_tokens=min(2048,max(1,o.get('num_predict') or 512)),chat_template_kwargs=dict(enable_thinking=False))
            if p.get('tools'):body['tools']=p['tools']
            if p.get('format'):body['response_format']=dict(type='json_object',**({'schema':p['format']} if isinstance(p['format'],dict) else {}))
            r=call('/v1/chat/completions',body)
            m=r['choices'][0]['message']
            m['content']=m.get('content') or ''
            for c in m.get('tool_calls') or []:
                f=c['function']
                if isinstance(f['arguments'],str):f['arguments']=json.loads(f['arguments'])
            t=r.get('timings',{})
            return dict(done=True,model=p['model'],message=m,eval_count=t.get('predicted_n'),eval_duration=int(t.get('predicted_ms',0)*1e6),prompt_eval_count=t.get('prompt_n'),prompt_eval_duration=int(t.get('prompt_ms',0)*1e6))
        except Exception:
            stop()
            raise
        finally:
            timer=threading.Timer(20,expire);timer.daemon=True;timer.start()

def handle(req):
    op=req['op']
    if op=='native_info':
        sizes=[p.stat().st_size for p in parts]
        if sizes!=[10948032,27989660224,4897230240] or not binary.is_file():
            raise ValueError('File GGUF incompleti')
        return dict(size=sum(sizes),running=proc is not None and proc.poll() is None)
    if op=='native_chat':
        return generate(req['payload'])
    if op=='gpu_sample':
        return sample(req.get('container',False))
    if op=='native_release':
        stop()
        return {}

def expire():
    with lock:
        if timer is threading.current_thread():stop()
