"""Private host service; browser requests go through Cora's owner authentication."""
import argparse
import hmac
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from updater.engine import Engine
from updater.hardware_telemetry import snapshot as host_telemetry
from updater.host_diagnostics import inspect as host_diagnostics
from updater.managed_apps import AppManager


def handler(engine, token, apps=None):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args): pass
        def reply(self, code, value):
            data=json.dumps(value,ensure_ascii=False).encode()
            self.send_response(code);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
        def dispatch(self):
            if self.command=='GET' and self.path.strip('/') in {'host/components', 'host/telemetry'}:
                # Read-only host probes run independently of update jobs.
                return self.dispatch_locked()
            with engine.lock:
                return self.dispatch_locked()
        def dispatch_locked(self):
            if not hmac.compare_digest(self.headers.get('Authorization',''),'Bearer '+token):
                return self.reply(401,{'detail':'Accesso non autorizzato.'})
            try:
                parts=self.path.strip('/').split('/')
                if self.command=='GET':
                    if parts==['status']: return self.reply(200,{'available':True,'active_commit':engine.current()['commit'],'jobs':engine.list_jobs()})
                    if parts==['host','maintenance']:
                        from updater.maintenance import status
                        return self.reply(200,status(engine.root))
                    if parts==['host','diagnostics']: return self.reply(200,host_diagnostics(engine.root,engine.config))
                    if parts==['host','telemetry']: return self.reply(200,host_telemetry())
                    if parts==['host','components']:
                        from updater.components import inspect as components
                        return self.reply(200,components(engine))
                    if parts==['host','github']: return self.reply(200,engine.github_status())
                    if parts==['host','source-review']:
                        from updater.publication import review
                        return self.reply(200,review(engine)[0])
                    if len(parts)==3 and parts[:2]==['host','dependencies']:
                        return self.reply(200,engine.dependency_versions(parts[2] if parts[2]!='installed' else ''))
                    if parts==['host','dependency-topics']:
                        return self.reply(200,{'topics':engine.dependency_topics()})
                    if parts==['managed-apps'] and apps is not None: return self.reply(200,apps.status())
                    if len(parts)==2 and parts[0]=='jobs': return self.reply(200,engine.public(engine.load(parts[1])))
                elif self.command=='POST':
                    if (engine.root/'maintenance.request').exists():
                        return self.reply(409,{'detail':'Manutenzione updater in corso; attendi la conclusione.'})
                    length=int(self.headers.get('Content-Length','0'))
                    if not 0<length<=20000: raise ValueError('Richiesta troppo grande o vuota.')
                    data=json.loads(self.rfile.read(length))
                    if not isinstance(data,dict): raise ValueError('Richiesta non valida.')
                    if parts==['host','source-review'] and set(data)=={'digest','paths'}:
                        from updater.engine import BUSY
                        from updater.publication import publish
                        if any(j['status'] in BUSY | {'recovery_required'} for j in engine.list_jobs()):
                            raise ValueError("Updater occupato")
                        return self.reply(200,publish(engine,data["digest"],data["paths"]))
                    if parts==['host','maintenance'] and set(data)=={'commit','digest'} and apps is not None:
                        from updater.maintenance import submit
                        return self.reply(202,submit(engine,apps,data['commit'],data['digest']))
                    if len(parts)==3 and parts[0]=='managed-apps' and parts[2] in {'install','update'} and not data and apps is not None:
                        return self.reply(202,apps.submit(parts[1],parts[2]))
                    if len(parts)==3 and parts[0]=='workspaces' and parts[2]=='check' and set(data)=={'profile','workspace_digest'}:
                        return self.reply(200,engine.check_workspace(parts[1],data['profile'],data['workspace_digest']))
                    if parts==['workspaces'] and set(data)=={'title'}: return self.reply(201,engine.create_workspace(data['title']))
                    if len(parts)==3 and parts[0]=='workspaces' and parts[2]=='commit' and set(data)=={'message'}:
                        return self.reply(200,engine.commit_workspace(parts[1],data['message']))
                    if len(parts)==3 and parts[:2]==['host','dependency-topics'] and not data:
                        return self.reply(200,engine.discuss_dependency(parts[2]))
                    if len(parts)==3 and parts[0]=='jobs' and parts[2]=='error-analysis':
                        row = engine.load(parts[1])
                        if row['status'] not in {'failed', 'recovery_required'}:
                            raise ValueError('Job senza errore.')
                        previous = row.get('error_analysis', {})
                        if set(data)=={'retry'} and isinstance(data['retry'], bool):
                            if previous and not data['retry']:
                                return self.reply(200, {'claimed': False})
                            row['error_analysis'] = {'status': 'running'}
                            engine.save(row, touch=False)
                            return self.reply(200, {'claimed': True})
                        if set(data)=={'status', 'summary'} and data['status'] in {'done', 'unavailable'} and isinstance(data['summary'], str) and len(data['summary']) <= 2400 and previous.get('status')=='running':
                            row['error_analysis'] = data
                            engine.save(row, touch=False)
                            return self.reply(200, data)
                    if parts==['jobs'] and set(data)<= {'kind','workspace_id','commit','release_id'}:
                        return self.reply(202,engine.submit(data['kind'],data.get('workspace_id',''),data.get('commit',''),data.get('release_id','')))
                self.reply(404,{'detail':'Operazione non disponibile.'})
            except FileNotFoundError: self.reply(404,{'detail':'Risorsa non trovata.'})
            except (ValueError,KeyError,TypeError,UnicodeError): self.reply(409,{'detail':'Richiesta non valida o stato cambiato: ricontrolla workspace e commit.'})
            except Exception: self.reply(503,{'detail':'Servizio aggiornamenti non disponibile. Controllare il log host.'})
        do_GET=dispatch
        do_POST=dispatch
    return Handler


def main():
    import fcntl
    parser=argparse.ArgumentParser();parser.add_argument('--root',required=True);args=parser.parse_args()
    root=Path(args.root).resolve()
    with (root/'service.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        engine=Engine(root)
        apps=AppManager(engine.config,engine.root)
        engine.apps=apps  # before start(): a resumed apply may hand off to a newer updater
        engine.start()
        server=ThreadingHTTPServer((engine.config['listen'],engine.config['port']),handler(engine,(root/'bridge.token').read_text().strip(),apps))
        import threading
        serving=threading.Thread(target=server.serve_forever,daemon=True);serving.start()
        try:
            while engine.worker.is_alive():threading.Event().wait(1)
            raise RuntimeError('Worker updater terminato; il supervisore deve riavviare il servizio.')
        finally:server.shutdown();server.server_close()


if __name__=='__main__': main()
