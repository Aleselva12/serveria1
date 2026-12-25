"""Private local inference on the server. No user-defined URLs, paths or launch flags."""
import json
import os
import socket
import threading

from fastapi.encoders import jsonable_encoder

NAME='qwen4-gguf:35b-a3b'
SOCK=os.getenv('CORA_GARAGE_SOCKET','')
INFO={'capabilities':['completion','tools'],'model_info':{'llama.context_length':4096}}

def rpc(op,**kw):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(330 if op=='native_chat' else 12)
        s.connect(SOCK)
        data=json.dumps(dict(op=op,**kw)).encode()
        if len(data)>1000000:raise ValueError('Richiesta GGUF troppo grande')
        s.sendall(data+b'\n')
        result=json.loads(s.makefile('rb').readline(4000000))
        if result.get('error'):raise ValueError(result['error'])
        return result

def extra():
    if SOCK:
        try:return [dict(name=NAME,**rpc('native_info'))]
        except Exception:pass
    return []

def chat(payload):
    make_room()
    body=jsonable_encoder({k:v for k,v in payload.items() if k in ('messages','options','tools','format')},exclude_none=True)
    return rpc('native_chat',payload=dict(body,model=NAME))

class Monitor:
    def __init__(self,model):
        self.model=model
        self.stop=threading.Event()
        self.samples=[]
        self.thread=threading.Thread(target=self.loop,daemon=True)
    def start(self):
        if self.model!=NAME:rpc('native_release')
        else:make_room()
        self.device=rpc('gpu_sample',container=self.model!=NAME)['name']
        self.thread.start()
    def loop(self):
        while not self.stop.is_set():
            try:
                x=rpc('gpu_sample')
                if x['name']==self.device:self.samples.append(x)
            except Exception:pass
            self.stop.wait(.55)
    def finish(self):
        self.stop.set()
        if self.thread.ident is not None:self.thread.join(2)
        samples=[x for x in self.samples if x['mib']>120]
        peak=max((x['busy'] for x in samples),default=0)
        mem=max((x['mib'] for x in samples),default=0)
        valid=peak>0 and (self.model!=NAME or mem>=2000)
        if self.model!=NAME and valid:
            from core.model_garage import ollama
            try:valid=any(m['name']==self.model and m.get('size_vram',0)>0 for m in ollama('ps')['models'])
            except Exception:valid=False
        return dict(verified=valid,name=getattr(self,'device','GPU'),mib=mem,busy=peak)

def make_room():
    """Only retire idle Ollama caches, never delete weights or stop services."""
    import time

    from core.model_garage import ollama
    from core.runtime import runtime
    if rpc('native_info')['running']:return
    rows=ollama('ps')['models']
    if not rows:return
    quiet=0
    for _ in range(14):
        quiet=quiet+1 if rpc('gpu_sample')['busy']<=5 else 0
        if len(runtime.snapshot())>1:
            raise ValueError('GPU occupata. Riprovare a server libero.')
        if quiet>=3:break
        time.sleep(.4)
    else:raise ValueError("GPU occupata")
    for row in rows:
        ollama('generate',dict(model=row['name'],keep_alive=0,stream=False))
    for _ in range(30):
        if rpc('gpu_sample')['mib']<1400:return
        time.sleep(.4)

def release():
    try:rpc('native_release')
    except (OSError,ValueError):pass
