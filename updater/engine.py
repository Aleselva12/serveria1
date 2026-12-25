"""Host-side Git and release engine. Installed separately from mutable Cora code."""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import tarfile
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

BUSY = {'queued', 'running'}
# Services the updater builds and switches as one release. 'terminal' is part of
# it only when the host Compose snapshot declares the optional terminal.
RELEASE_SERVICES = ('api', 'web', 'terminal')
BUILD_TARGETS = {'web': 'web', 'terminal': 'terminal'}
# Stable DB probe for every image generation: core/database.py moved to
# core/infra/database.py, and an updater must still check older images (rollback).
DB_IMPORT = ("try:\n from core.infra.database import db_connection\n"
             "except ModuleNotFoundError:\n from core.database import db_connection\n")
MAX_FILE, MAX_TOTAL = 1_000_000, 40_000_000
# Pre-release backups (DB dump + state) kept on disk. The rollback point of the
# active release is kept as well, even when it is older.
RELEASE_BACKUP_KEEP = 5


def now(): return datetime.now(UTC).isoformat()
def sha(value): return hashlib.sha256(value).hexdigest()


def safe_diagnostic(text):
    """Return a short operator-facing diagnostic without credentials."""
    value = str(text or "")
    value = re.sub(r'(?i)(postgresql://[^:\s/@]+:)[^@\s/]+(@)', r'\1***\2', value)
    value = re.sub(r'(?i)\b(PGPASSWORD|POSTGRES_PASSWORD|TOKEN|SECRET|PASSWORD)=([^\s]+)', r'\1=***', value)
    value = re.sub(r'(?i)(authorization:\s*bearer\s+)[^\s]+', r'\1***', value)
    lines = [line.strip() for line in value.splitlines() if line.strip()]
    return "\n".join(lines[-30:])[-5000:]


class CommandFailure(RuntimeError):
    def __init__(self, command, returncode, output):
        self.command = Path(command[0]).name if command else "command"
        self.returncode = int(returncode)
        self.safe_output = safe_diagnostic(output)
        self.raw_output = output
        super().__init__(
            "Comando " + self.command + " non riuscito (codice " + str(self.returncode) + ")."
        )


def file_digest(path):
    digest=hashlib.sha256()
    with path.open('rb') as source:
        for chunk in iter(lambda:source.read(1024*1024),b''):digest.update(chunk)
    return digest.hexdigest()


def atomic(path, value):
    """Write private updater JSON atomically, regardless of the host umask."""
    temporary = None
    try:
        # A unique, owner-only file in the same directory prevents exposing
        # configuration contents before the atomic replacement.
        with tempfile.NamedTemporaryFile(
            mode='w', dir=path.parent, prefix=f'.{path.name}.',
            suffix='.tmp', delete=False,
        ) as output:
            temporary = Path(output.name)
            os.fchmod(output.fileno(), 0o600)
            json.dump(value, output, ensure_ascii=False, indent=2)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def source_name(name):
    parts = Path(name).parts
    if any(p.lower().startswith('.env') and p.lower()!='.env.example' for p in parts):raise ValueError('File ambiente privato non consentito.')
    if not name or Path(name).is_absolute() or any(p in {'..', '.git', '.env', 'deploy.env', 'state', 'data', 'backups', 'node_modules', '__pycache__'} for p in parts):
        raise ValueError('Percorso sorgente non consentito.')
    if Path(name).suffix == '.json' and any(word in Path(name).name.lower() for word in ('credential', 'secret', 'token')):
        raise ValueError('Credenziali non ammesse nel sorgente del rilascio.')
    return name


class Engine:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.config = json.loads((self.root/'config.json').read_text())
        self.repo = self.root/'repo.git'
        self.state = Path(self.config['state_root'])
        self.workspaces = self.state/'programmer'
        self.jobs = self.root/'jobs'; self.jobs.mkdir(exist_ok=True)
        self.lock = threading.RLock()
        self.wakeup = threading.Event()
        self.closed = threading.Event()
        self.worker = None
        # Set by updater.service: needed to hand off to a newer updater package.
        self.apps = None

    def cmd(self, arguments, *, cwd=None, stdin=None, stdout=None, timeout=1200):
        with __import__('tempfile').TemporaryFile() as log:
            process = subprocess.run(arguments, cwd=cwd, stdin=stdin, stdout=stdout or log, stderr=log,
                                     timeout=timeout, check=False, shell=False)
            size=log.seek(0,2);log.seek(max(0,size-12000));text=log.read(12000).decode(errors='replace')
        if process.returncode:
            (self.root/'last-error.log').write_text(text)
            (self.root/'last-error.log').chmod(0o600)
            # Keep the raw tail private on disk; only a redacted tail may reach the UI.
            raise CommandFailure(arguments, process.returncode, text)
        return text.strip()

    def git(self, *args, cwd=None):
        common = ['git', '-c', 'core.sshCommand=ssh -oBatchMode=yes', '-c', 'core.hooksPath=/dev/null', '-c', 'commit.gpgSign=false', '-c', 'user.name=Cora owner', '-c', 'user.email=cora@localhost']
        return self.cmd(common + ([] if cwd else ['--git-dir='+str(self.repo)]) + list(args), cwd=cwd, timeout=60)

    def compose(self, *args, images=None, stdin=None, stdout=None, timeout=1200):
        flags = ['docker', 'compose', '-p', self.config['project'], '-f', str(self.root/'compose.json')]
        if images:
            file = self.root/'images.json'
            atomic(file, {'services': {name: {'image': image} for name,image in images.items()}})
            flags += ['-f', str(file)]
        return self.cmd(flags+list(args), stdin=stdin, stdout=stdout, timeout=timeout)

    def current(self): return json.loads((self.root/'current.json').read_text())

    def release_services(self):
        declared = json.loads((self.root/'compose.json').read_text()).get('services', {})
        return [name for name in RELEASE_SERVICES if name in ('api', 'web') or name in declared]

    def up(self, images, timeout=550):
        services = [name for name in RELEASE_SERVICES if name in images]
        self.compose('up','-d','--no-build','--pull','never','--wait','--wait-timeout','180',*services,images=images,timeout=timeout)
    def path(self, key): return self.jobs/str(UUID(key))
    def load(self, key): return json.loads((self.path(key)/'job.json').read_text())
    def save(self, row, *, touch=True):
        if touch:
            row['updated_at'] = now()
        atomic(self.path(row['id'])/'job.json', row)
    def public(self, row):
        keys = ('id','workspace_id','kind','status','phase','commit','base_commit','created_at','updated_at','error','error_stage','error_detail','cleanup_error','checks','rollback','backup_valid','backup_pruned_at','previous_commit','branch','compare_url','updater_handoff','release_id','error_analysis')
        return {key: row[key] for key in keys if key in row}
    def list_jobs(self):
        return sorted([self.public(json.loads(p.read_text())) for p in self.jobs.glob('*/job.json')], key=lambda r:r['created_at'], reverse=True)[:100]
    def phase(self, row, value): row['phase']=value; self.save(row)

    def workspace(self, key):
        path = self.workspaces/str(UUID(key))
        if path.is_symlink(): raise ValueError('Workspace non valido.')
        manifest = json.loads((path/'manifest.json').read_text())
        if manifest.get('mode') != 'git': raise ValueError('Crea un workspace Git per preparare un rilascio.')
        return path, manifest

    def scan(self, files):
        result = {}
        total = 0
        for folder, dirs, names in os.walk(files, followlinks=False):
            dirs[:] = [d for d in dirs if d != '.git']
            for name in dirs+names:
                if (Path(folder)/name).is_symlink(): raise ValueError('Link non ammesso nel progetto.')
            for name in names:
                if name == '.git' and Path(folder) == files: continue
                path = Path(folder)/name; relative = source_name(path.relative_to(files).as_posix())
                info = path.stat()
                if not stat.S_ISREG(info.st_mode): raise ValueError('Sorgente non regolare.')
                total += info.st_size
                if len(result) >= 6000 or total > MAX_TOTAL: raise ValueError('Sorgenti oltre il limite (6000 file / 40 MB).')
                if info.st_size > MAX_FILE: raise ValueError('File oltre 1 MB: '+relative)
                with path.open('rb') as stream: data = stream.read(MAX_FILE + 1)
                if len(data) > MAX_FILE: raise ValueError('File oltre 1 MB: '+relative)
                data.decode('utf-8')
                result[relative] = sha(data)
        if len(result)>6000 or sum((files/p).stat().st_size for p in result)>MAX_TOTAL:
            raise ValueError('Sorgenti oltre il limite (6000 file / 40 MB).')
        return dict(sorted(result.items()))

    def remote(self):
        """The destination is provisioned by the owner, never supplied by the model."""
        repo=self.config.get('github_repository','')
        if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',repo):
            raise ValueError('Repository GitHub non configurata sul servizio host.')
        return 'git@github.com:'+repo+'.git'

    def fetch_upstream(self):
        branch=self.config.get('github_branch','main')
        self.git('check-ref-format','refs/heads/'+branch)
        self.git('fetch','--no-tags',self.remote(),'+refs/heads/'+branch+':refs/remotes/github/base')
        return self.git('rev-parse','refs/remotes/github/base')

    def fetch_source(self):
        base=self.current()['commit']
        if not self.config.get('github_repository'):return base
        upstream=self.fetch_upstream()
        common=self.git('merge-base',base,upstream)
        if common==base:return upstream
        if common==upstream:return base
        from updater.publication import incorporated
        if incorporated(self,base,upstream):return upstream
        raise ValueError('GitHub e versione attiva divergono. Integra il branch Cora su GitHub prima di creare un nuovo workspace.')

    def is_ancestor(self, older, newer):
        try: self.git('merge-base','--is-ancestor',older,newer); return True
        except CommandFailure as error:
            if error.returncode==1: return False
            raise

    def github_status(self):
        """Compare the active version with GitHub and list verified, unpublished releases."""
        active=self.current()['commit']
        result={'configured':bool(self.config.get('github_repository')),'active_commit':active,
                'repository':self.config.get('github_repository',''),'branch':self.config.get('github_branch','main')}
        if not result['configured']: return result
        upstream=self.fetch_upstream()
        behind,ahead=(int(x) for x in self.git('rev-list','--left-right','--count',upstream+'...'+active).split())
        result.update(github_commit=upstream,ahead=ahead,behind=behind,
                      state='aligned' if not ahead and not behind else 'ahead' if not behind else 'behind' if not ahead else 'diverged')
        if result["state"] == "diverged":
            from updater.publication import incorporated
            if incorporated(self,active,upstream):
                result.update(state="behind",ahead=0)
        jobs=[self.load(entry['id']) for entry in self.list_jobs()]
        published={}
        for job in jobs:
            if job['kind']=='publish' and job.get('compare_url'):
                published.setdefault((job.get('release_id'),job['commit']),{'branch':job.get('branch'),'compare_url':job['compare_url'],'job_id':job['id']})
        pending=[]
        seen=set()
        for job in jobs:
            if job['kind']!='prepare' or job['status'] not in {'ready','applied','rolled_back'} or job['commit'] in seen: continue
            try:
                if self.is_ancestor(job['commit'],upstream): continue
            except CommandFailure: continue
            seen.add(job['commit'])
            pending.append({'release_id':job['id'],'workspace_id':job['workspace_id'],'commit':job['commit'],'status':job['status'],
                            'active':job['commit']==active,'created_at':job['created_at'],
                            'published':published.get((job['id'],job['commit']))})
            if len(pending)>=10: break
        result['pending']=pending
        return result

    def dependency_versions(self, upstream):
        from updater.dependencies import compare
        active = self.current()["commit"]
        if upstream and not re.fullmatch(r"[0-9a-f]{40}", upstream):
            raise ValueError("Commit non valido.")
        result = {"installed_commit": active, "available_commit": upstream or None,
                  "dependencies": compare(self, active, upstream or active)}
        if not upstream:
            for dependency in result["dependencies"]:
                dependency.update(available=None, change="unknown")
        return result

    def dependency_topics(self):
        topics = {}
        for path in sorted(self.jobs.glob("*/job.json")):
            row = json.loads(path.read_text())
            if row["kind"] != "apply" or row["status"] != "completed":
                continue
            for change in row.get("dependency_changes", []):
                identifier = sha(json.dumps(change, sort_keys=True).encode())
                archived = identifier in row.get("discussed_dependencies", [])
                existing = topics.get(identifier)
                if existing:
                    existing["discussed"] |= archived
                else:
                    topics[identifier] = dict(change, id=identifier, discussed=archived,
                                              job_id=row["id"], installed_at=row.get("installed_at", row["updated_at"]))
        return sorted(topics.values(), key=lambda row: row["installed_at"], reverse=True)

    def discuss_dependency(self, identifier):
        topic = next((row for row in self.dependency_topics() if row["id"] == identifier), None)
        if topic is None:
            raise FileNotFoundError
        if not topic["discussed"]:
            row = self.load(topic["job_id"])
            row.setdefault("discussed_dependencies", []).append(identifier)
            self.save(row, touch=False)
        return dict(topic, discussed=True)

    def publish_guard(self, commit):
        """Refuse to push files that look like host configuration or credentials."""
        from updater.publication import guard_history
        upstream=self.fetch_upstream()
        changed=self.git('diff','--name-only','--no-renames',self.git('merge-base',upstream,commit),commit).splitlines()
        for name in changed:
            source_name(name)
            lower=Path(name).name.lower()
            if lower.endswith('.example'): continue
            if (lower in {'deploy.env','compose.json','bridge.token','images.json','current.json'}
                    or any(word in lower for word in ('credential','secret','token'))
                    or lower.endswith(('.pem','.key','.p12')) or lower.startswith(('id_rsa','id_ed25519'))):
                raise ValueError('File riservato non pubblicabile su GitHub: '+name)
        guard_history(self,commit,upstream)

    def publish(self, row):
        self.phase(row,'publishing')
        branch='cora/'+row['workspace_id']
        self.publish_guard(row['commit'])
        # No force push: concurrent changes on GitHub cause a failure, never data loss.
        self.git('push','--no-follow-tags',self.remote(),row['commit']+':refs/heads/'+branch)
        remote=self.git('ls-remote',self.remote(),'refs/heads/'+branch).split()
        if not remote or remote[0]!=row['commit']:raise ValueError('Commit remoto diverso: verificare GitHub.')
        from urllib.parse import quote
        row['branch']=branch
        row['compare_url']='https://github.com/'+self.config['github_repository']+'/compare/'+quote(self.config.get('github_branch','main'),safe='')+'...'+quote(branch,safe='')+'?expand=1'
        row['status']='completed';self.phase(row,'completed')

    def create_workspace(self, title):
        if not 1<=len(title.strip())<=120: raise ValueError('Titolo non valido.')
        with self.lock:
            if any(j['status'] in BUSY | {'recovery_required'} for j in self.list_jobs()):raise ValueError('Attendi il job di aggiornamento in corso.')
            source=self.fetch_source()
            key=str(uuid4()); path=self.workspaces/key; path.mkdir(parents=True)
            base=self.current()['commit']
            self.git('worktree','add','-b','cora/'+key,str(path/'files'),source)
            try:
                hashes=self.scan(path/'files')
                for relative in hashes:
                    destination=path/'baseline'/relative; destination.parent.mkdir(parents=True,exist_ok=True)
                    shutil.copyfile(path/'files'/relative,destination)
                manifest={'id':key,'title':title.strip(),'created_at':now(),'status':'draft','mode':'git','base_commit':base,'source_commit':source,
                          'baseline':hashes,'file_count':len(hashes),'source_digest':sha(json.dumps(list(hashes.items())).encode())}
                atomic(path/'manifest.json',manifest)
                if os.getuid()==0:
                    for item in [path,*path.rglob('*')]:os.chown(item,self.config['uid'],self.config['gid'],follow_symlinks=False)
                return {k:v for k,v in manifest.items() if k!='baseline'}
            except BaseException:
                self.git('worktree','remove','--force',str(path/'files')); shutil.rmtree(path); raise

    def commit_workspace(self, key, message):
        if not 1<=len(message.strip())<=200: raise ValueError('Messaggio commit non valido.')
        with self.lock:
            path,manifest=self.workspace(key); hashes=self.scan(path/'files')
            if any(j['status'] in BUSY | {'recovery_required'} for j in self.list_jobs()): raise ValueError('Attendi il job di aggiornamento in corso.')
            # Force tracked input even if generated .gitignore would hide a file.
            self.git('add','--force','--all',cwd=path/'files')
            if self.git('diff','--cached','--name-only',cwd=path/'files'):
                self.git('commit','-m',message,cwd=path/'files')
            commit=self.git('rev-parse','HEAD',cwd=path/'files')
            manifest['commit']=commit; manifest['committed_files']=hashes
            atomic(path/'manifest.json',manifest)
            return {'workspace_id':key,'commit':commit,'branch':'cora/'+key,'base_commit':manifest['base_commit']}

    def check_workspace(self, key, profile, expected_digest):
        """Run a fixed profile against a private immutable copy, never caller paths."""
        import stat
        import tempfile

        from updater.check_runner import run
        if profile not in {"python_tests", "typescript", "frontend_build"}:
            raise ValueError('Profilo non consentito.')
        if not isinstance(expected_digest, str) or not re.fullmatch(r'[a-f0-9]{64}', expected_digest):
            raise ValueError('Impronta workspace non valida.')
        if not self.lock.acquire(blocking=False):
            raise ValueError('Servizio occupato: riprova dopo il controllo corrente.')
        try:
            if self.closed.is_set() or any(j['status'] in BUSY | {'recovery_required'} for j in self.list_jobs()):
                raise ValueError('Attendi il job di aggiornamento in corso.')
            path = self.workspaces / str(UUID(key))
            for item in (path, path/'files', path/'manifest.json', self.workspaces, self.state):
                if item.is_symlink(): raise ValueError('Link non ammesso nel workspace.')
            if not (path/'manifest.json').is_file(): raise ValueError('Workspace non disponibile.')
            files = path/'files'
            hashes = self.scan(files)
            # The copy lives outside the API-mounted state and contains no Git metadata.
            with tempfile.TemporaryDirectory(prefix='check-', dir=self.root) as temporary:
                snapshot = Path(temporary)
                digest_rows = []
                for relative in hashes:
                    source = files/relative
                    if not stat.S_ISREG(source.stat().st_mode): raise ValueError('Sorgente non regolare.')
                    with source.open('rb') as stream: data = stream.read(MAX_FILE + 1)
                    if len(data) > MAX_FILE or sha(data) != hashes[relative]:
                        raise ValueError('Workspace cambiato durante la copia.')
                    # Match Python read_text newline normalization used by workspace_digest.
                    text = data.decode('utf-8').replace('\r\n', '\n').replace('\r', '\n')
                    digest_rows.append((relative, sha(text.encode('utf-8'))))
                    target = snapshot/relative; target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data); target.chmod(0o644)
                    # systemd uses UMask=0077; UID 65534 must traverse the mounted copy.
                    parent = target.parent
                    while parent != snapshot:
                        parent.chmod(0o755)
                        parent = parent.parent
                if sha(json.dumps(digest_rows).encode()) != expected_digest or self.scan(files) != hashes:
                    raise ValueError('Workspace cambiato: ripeti la verifica.')
                snapshot.chmod(0o755)
                result = run(snapshot, list(hashes), profile)
                result['environment'] = 'docker-host'
                return result
        finally:
            self.lock.release()

    def submit(self, kind, key='', commit='', release_id=''):
        with self.lock:
            if (self.root/'maintenance.request').exists(): raise ValueError('Manutenzione updater in corso')
            if self.closed.is_set():raise ValueError('Servizio in arresto: controllare il servizio host.')
            if any(j['status'] in BUSY | {'recovery_required'} for j in self.list_jobs()): raise ValueError('Un job di aggiornamento è già in corso.')
            if kind=='prepare':
                path,manifest=self.workspace(key)
                if commit != manifest.get('commit') or self.scan(path/'files') != manifest.get('committed_files'):
                    raise ValueError('Salva un commit della versione corrente prima di preparare il rilascio.')
                if manifest['base_commit']!=self.current()['commit']: raise ValueError('Il workspace deriva da una versione superata; crea un nuovo workspace Git.')
                base=manifest['base_commit']
            elif kind in {'apply','rollback','publish'}:
                release=self.load(release_id)
                if release['kind']!='prepare' or release['commit']!=commit: raise ValueError('Rilascio o commit non corrispondente.')
                if kind=='publish':
                    self.remote()
                    if release['status'] not in {'ready','applied','rolled_back'}:raise ValueError('Pubblica solo rilasci verificati.')
                if kind=='apply' and (release['status']!='ready' or release['base_commit']!=self.current()['commit']):
                    raise ValueError('Rilascio non pronto o versione attiva cambiata.')
                if kind=='rollback' and (release.get('applied_job') is None or self.current()['commit']!=commit):
                    raise ValueError('Puoi ripristinare soltanto il rilascio attualmente attivo.')
                key=release['workspace_id']; base=release['base_commit']
            else: raise ValueError('Operazione non consentita.')
            identifier=str(uuid4()); self.path(identifier).mkdir()
            row={'id':identifier,'kind':kind,'workspace_id':key,'commit':commit,'base_commit':base,
                 'release_id':release_id,'status':'queued','phase':'queued','created_at':now()}
            self.save(row); self.wakeup.set(); return self.public(row)

    def build(self, row):
        folder=self.path(row['id']); source=folder/'source'; source.mkdir(exist_ok=True)
        with (folder/'source.tar').open('wb') as output: self.git_archive(row['commit'], output)
        with tarfile.open(folder/'source.tar') as archive: archive.extractall(source,filter='data')
        self.scan(source)
        changed=self.git('diff','--name-only',row['base_commit'],row['commit']).splitlines()
        if 'compose.yml' in changed:raise ValueError('compose.yml modifica la configurazione host: serve una revisione/installazione separata del servizio updater.')
        self.phase(row,'building')
        tags={name:'cora-candidate-'+row['id']+'-'+name for name in self.release_services()}
        for name in tags:
            target=self.config['api_target'] if name=='api' else BUILD_TARGETS[name]
            self.cmd(['docker','build','--target',target,'--build-arg','CORA_UID='+str(self.config['uid']),
                      '--build-arg','CORA_GID='+str(self.config['gid']),
                      '--build-arg','CORA_GIT_COMMIT='+row['commit'],'-t',tags[name],str(source)],timeout=1800)
        images={name:self.cmd(['docker','image','inspect','--format={{.Id}}',tag],timeout=30) for name,tag in tags.items()}
        self.phase(row,'testing')
        output=self.cmd(['docker','run','--rm','--network=none','--read-only','--cap-drop=ALL','--security-opt=no-new-privileges',
                  '--pids-limit=256','--memory=2g','--cpus=2','--tmpfs=/tmp:rw,nosuid,size=256m',
                  '--entrypoint=python',images['api'],'-m','unittest','discover','-s','tests','-v'],timeout=300)
        summary=re.search(r'Ran (\d+) tests?',output);skipped=re.search(r'skipped=(\d+)',output)
        if not summary or int(summary[1]) <= (int(skipped[1]) if skipped else 0):raise ValueError('Nessun test Python effettivamente eseguito.')
        row['images']=images; row['checks']={'images_built':True,'frontend_build':True,'python_suite':True,
                                             'services':sorted(images)}
        row['status']='ready'; self.phase(row,'ready')

    def git_archive(self, commit, output):
        self.cmd(['git','--git-dir='+str(self.repo),'archive','--format=tar',commit],stdout=output,timeout=60)

    def running_image(self, name):
        container=self.compose('ps','-q',name,timeout=30)
        if not container: return None
        if '\n' in container: raise ValueError('Serve una sola istanza attiva per '+name)
        return self.cmd(['docker','inspect','--format={{.Image}}',container],timeout=30)

    def images(self):
        result={}
        for name in self.release_services():
            image=self.running_image(name)
            if image: result[name]=image
            elif name in ('api','web'): raise ValueError('Serve una sola istanza attiva per '+name)
        return result

    def backup(self, row):
        folder=self.path(row['id'])/'backup'; folder.mkdir(exist_ok=True)
        self.phase(row,'stopping')
        self.compose('stop','-t','330','web','api',timeout=400)
        self.phase(row,'backing_up')
        with (folder/'database.dump').open('wb') as output:
            self.compose('exec','-T','postgres','sh','-c','exec pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc',stdout=output)
        with tarfile.open(folder/'state.tar.gz','w:gz') as archive: archive.add(self.state,arcname='state')
        manifest={p.name:file_digest(p) for p in (folder/'database.dump',folder/'state.tar.gz')}
        atomic(folder/'manifest.json',manifest)
        row['backup_valid']=True; self.phase(row,'backup_complete')

    def validate_backup(self, job_id):
        folder=self.path(job_id)/'backup'; manifest=json.loads((folder/'manifest.json').read_text())
        if set(manifest)!={'database.dump','state.tar.gz'}: raise ValueError('Backup incompleto.')
        for name,digest in manifest.items():
            if file_digest(folder/name)!=digest: raise ValueError('Backup danneggiato.')
        return folder

    def restore(self, row, backup_id, images, commit):
        folder=self.validate_backup(backup_id)
        # Validate extraction before removing live files. Refuse external symlinks.
        temporary=self.path(row['id'])/'restore-state'
        if temporary.exists(): shutil.rmtree(temporary)
        temporary.mkdir()
        with tarfile.open(folder/'state.tar.gz') as archive: archive.extractall(temporary,filter='data')
        row['restore_may_have_started']=True
        self.phase(row,'restoring')
        self.compose('stop','-t','330','web','api',timeout=400)
        # Cora owns this database. Restoring the complete database also restores migration metadata.
        self.compose('exec','-T','postgres','psql','-U','cora','-d','postgres','-v','ON_ERROR_STOP=1','-c','DROP DATABASE IF EXISTS cora WITH (FORCE);')
        self.compose('exec','-T','postgres','psql','-U','cora','-d','postgres','-v','ON_ERROR_STOP=1','-c','CREATE DATABASE cora OWNER cora;')
        with (folder/'database.dump').open('rb') as source:
            self.compose('exec','-T','postgres','pg_restore','-U','cora','-d','cora','--exit-on-error','--no-owner','--no-privileges',stdin=source)
        for path in self.state.iterdir():
            if path.is_dir() and not path.is_symlink(): shutil.rmtree(path)
            else: path.unlink()
        for path in (temporary/'state').iterdir(): shutil.move(str(path),str(self.state/path.name))
        if os.getuid()==0:
            for path in [self.state,*self.state.rglob('*')]:os.chown(path,self.config['uid'],self.config['gid'],follow_symlinks=False)
        self.up(images)
        atomic(self.root/'current.json',{'commit':commit,'images':images,'updated_at':now()})
        row['rollback']='restored'; self.save(row)

    def migration_trial(self, row, image):
        """Run schema upgrades on a disposable copy, never on the live database."""
        network='cora-trial-'+row['id']; container=network+'-db'; password=secrets.token_hex(24)
        created_network=False; created_container=False; primary_error=None
        self.phase(row,'migration_trial')

        def mark(stage):
            row['error_stage']=stage
            row.pop('error_detail',None)
            self.save(row)

        try:
            mark('Individuazione immagine PostgreSQL')
            pg=self.compose('ps','-q','postgres',timeout=30)
            pg_image=self.cmd(['docker','inspect','--format={{.Image}}',pg],timeout=30)

            mark('Creazione rete Docker di prova')
            self.cmd(['docker','network','create','--internal',network],timeout=30)
            created_network=True

            mark('Avvio PostgreSQL temporaneo')
            self.cmd(['docker','run','--detach','--pull=never','--name',container,'--network',network,
                      '--memory=2g','--pids-limit=256','--tmpfs=/var/lib/postgresql/data:rw,nosuid,size=2g',
                      '-e','POSTGRES_USER=cora','-e','POSTGRES_DB=cora','-e','POSTGRES_PASSWORD='+password,pg_image],timeout=30)
            created_container=True

            mark('Attesa PostgreSQL temporaneo')
            import time
            deadline=time.monotonic()+60
            while True:
                try:
                    self.cmd(['docker','exec',container,'pg_isready','-h','127.0.0.1','-U','cora','-d','cora'],timeout=5)
                    break
                except Exception as probe_error:
                    # pg_isready is only a readiness probe: any ordinary command
                    # failure here means "not ready yet". Errors from restore or
                    # migrations are outside this loop and still fail immediately.
                    if time.monotonic()>deadline:
                        raise TimeoutError(
                            'Database di prova non pronto entro 60 secondi: '
                            + safe_diagnostic(str(probe_error))
                        ) from probe_error
                    time.sleep(.2)

            mark('Ripristino backup nel database di prova')
            with (self.path(row['id'])/'backup'/'database.dump').open('rb') as source:
                self.cmd(['docker','exec','-i','-e','PGPASSWORD='+password,container,'pg_restore','-h','127.0.0.1',
                          '-U','cora','-d','cora','--exit-on-error','--no-owner','--no-privileges'],stdin=source)

            mark('Applicazione migrazioni con immagine API candidata')
            self.cmd(['docker','run','--rm','--network',network,'--read-only','--cap-drop=ALL',
                      '--security-opt=no-new-privileges','--pids-limit=128','--memory=1g',
                      '--tmpfs=/tmp:rw,nosuid,size=128m',
                      '-e','CORA_DATABASE_URL=postgresql://cora:'+password+'@'+container+':5432/cora',
                      '--entrypoint=python',image,'-c',
                      DB_IMPORT+"c=db_connection(); conn=c.__enter__();"
                      "conn.execute('SELECT 1');c.__exit__(None,None,None)"],timeout=300)

            row['checks']={**row.get('checks',{}),'migration_copy':True}
            row.pop('error_stage',None); row.pop('error_detail',None); row.pop('cleanup_error',None)
            self.save(row)
        except BaseException as error:
            primary_error=error
            if isinstance(error, CommandFailure) and error.safe_output:
                row['error_detail']=error.safe_output
            elif str(error):
                row['error_detail']=safe_diagnostic(str(error))
            self.save(row)
            raise
        finally:
            cleanup=[]
            if created_container:
                try:self.cmd(['docker','rm','--force',container],timeout=30)
                except BaseException as error:cleanup.append('container: '+str(error))
            if created_network:
                try:self.cmd(['docker','network','rm',network],timeout=30)
                except BaseException as error:cleanup.append('rete: '+str(error))
            if cleanup:
                row['cleanup_error']=safe_diagnostic('; '.join(cleanup))
                self.save(row)
                # Cleanup must never hide the actual migration failure.
                if primary_error is None:
                    raise RuntimeError('Pulizia ambiente di prova non completata: '+row['cleanup_error'])

    def handoff(self, row):
        """Switch to the updater shipped with the release before touching Cora.

        Returns True when the job has been requeued and the host helper will
        restart this service with the candidate updater, which then resumes the
        same job. A second pass (after a successful switch or a helper rollback)
        never hands off again, so a broken candidate updater cannot loop.
        """
        from updater import maintenance
        if row.get('updater_handoff')=='requested':
            # Resumed after the helper ran: record which package carries on.
            try: switched=maintenance.installed_digest()==maintenance.commit_digest(self.repo,row['commit'])
            except Exception: switched=False
            row['updater_handoff']='switched' if switched else 'kept_previous'; self.save(row)
            return False
        if row.get('updater_handoff') or self.apps is None or not (self.root/'maintenance.enabled').is_file():
            row.setdefault('updater_handoff', 'unavailable'); self.save(row)
            return False
        try:
            expected=maintenance.commit_digest(self.repo,row['commit'])
            if maintenance.installed_digest()==expected:
                row['updater_handoff']='aligned'; self.save(row)
                return False
            row['updater_handoff']='requested'; row['status']='queued'; self.phase(row,'awaiting_updater')
            maintenance.handoff(self,self.apps,row['id'],row['commit'],expected)
        except Exception as error:
            # Keep the current updater: the release is still installed, as before.
            row['updater_handoff']='skipped: '+safe_diagnostic(str(error))[:200]
            row['status']='running'; self.save(row)
            return False
        return True

    def apply(self, row):
        release=self.load(row['release_id'])
        if self.current()['commit']!=row['base_commit']: raise ValueError('La versione attiva è cambiata.')
        if self.handoff(row): return
        row['previous_commit']=self.current()['commit']; row['previous_images']=self.images(); self.save(row)
        from updater.dependencies import compare
        try:
            row["dependency_changes"] = [
                change for change in compare(self, row["previous_commit"], row["commit"])
                if change["change"] in {"major", "minor"}
            ]
        except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
            # Older snapshots can lack supported locks. Inventory cannot block installation.
            row["dependency_changes"] = []
        self.backup(row)
        self.migration_trial(row,release['images']['api'])
        row['candidate_may_have_started']=True
        self.phase(row,'candidate_starting')
        self.up(release['images'])
        # Confirm HTTP and a real DB connection in addition to container healthchecks.
        self.compose('exec','-T','api','python','-c',
                     "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/auth/status',timeout=5)\n"
                     +DB_IMPORT+"with db_connection() as conn: conn.execute('SELECT 1')",timeout=30)
        row['installed_at'] = now()
        atomic(self.root/'current.json',{'commit':row['commit'],'images':release['images'],'updated_at':row['installed_at']})
        release['applied_job']=row['id']; release['status']='applied'; self.save(release)
        row['status']='completed'; self.phase(row,'completed')
        self.prune_after(row)

    def rollback(self, row):
        release=self.load(row['release_id']); original=self.load(release['applied_job'])
        # Preserve newer data separately before a requested restore to the old snapshot.
        row['previous_commit']=self.current()['commit']; row['previous_images']=self.images(); self.save(row)
        self.backup(row)
        self.restore(row,original['id'],original['previous_images'],original['previous_commit'])
        release['status']='rolled_back';self.save(release)
        row['status']='completed'; self.phase(row,'completed')
        self.prune_after(row)

    def prune_release_backups(self, keep=RELEASE_BACKUP_KEEP):
        """Delete pre-release backups beyond the newest `keep`; job history stays.

        Never touches a job that is queued, running or awaiting recovery, nor the
        backup a rollback of the active release would restore.
        """
        if keep<1: raise ValueError('Servono almeno un backup pre-rilascio.')
        rows=[]
        for path in self.jobs.glob('*/job.json'):
            try: rows.append((path.parent,json.loads(path.read_text())))
            except (OSError,ValueError): continue
        current=self.current().get('commit')
        # Same rule as submit(): only the active release can be rolled back.
        protected={r['applied_job'] for _,r in rows if r.get('kind')=='prepare' and r.get('applied_job') and r.get('commit')==current}
        backups=sorted(((f,r) for f,r in rows if (f/'backup').is_dir() and not (f/'backup').is_symlink()
                        and r.get('status') not in BUSY|{'recovery_required'}),
                       key=lambda item:item[1].get('created_at',''),reverse=True)
        removed=[]
        for folder,row in backups[keep:]:
            if row.get('id') in protected: continue
            shutil.rmtree(folder/'backup')
            row['backup_valid']=False; row['backup_pruned_at']=now()
            atomic(folder/'job.json',row); removed.append(row.get('id'))
        return removed

    def prune_after(self, row):
        # A completed release must never be undone because the cleanup failed.
        try: self.prune_release_backups()
        except Exception as error:
            row['cleanup_error']='Pulizia backup pre-rilascio non completata: '+safe_diagnostic(str(error))[:200]
            self.save(row)

    def cleanup_trial(self, row):
        self.cmd(['docker','info','--format={{.ID}}'],timeout=30)
        name='cora-trial-'+row['id']
        for object_type,identifier in [('container',name+'-db'),('network',name)]:
            try:self.cmd(['docker',object_type,'inspect',identifier],timeout=30)
            except RuntimeError:continue
            self.cmd(['docker',object_type,'rm',*(['--force'] if object_type=='container' else []),identifier],timeout=30)

    def recover(self, row):
        if row['phase']=='migration_trial':self.cleanup_trial(row)
        if row['kind'] in {'apply','rollback'} and row.get('previous_images'):
            if row.get('backup_valid') and (row.get('candidate_may_have_started') or row.get('restore_may_have_started') or row['phase'] in {'candidate_starting','restoring'}):
                self.restore(row,row['id'],row['previous_images'],row['previous_commit'])
            else:
                self.up(row['previous_images'])
                row['rollback']='previous_services_restarted'
        if row['kind']=='apply' and row.get('release_id'):
            release=self.load(row['release_id']);release['status']='ready';release.pop('applied_job',None);self.save(release)
        row['status']='failed'; self.save(row)

    def execute(self, row):
        row['status']='running'; self.save(row)
        try:
            {'prepare':self.build,'apply':self.apply,'rollback':self.rollback,'publish':self.publish}[row['kind']](row)
        except BaseException as error:
            if isinstance(error, CommandFailure):
                path = self.path(row["id"]) / "error.log"
                try:
                    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as log:
                        log.write(error.raw_output)
                except OSError:
                    pass  # Existing recovery must run even if diagnostic storage is full.
            stage = row.get('error_stage')
            detail = row.get('error_detail') or (error.safe_output if isinstance(error, CommandFailure) else '')
            summary = safe_diagnostic(detail).replace('\n', ' · ')[:700] if detail else ''
            row['error'] = (
                (stage + ': ' if stage else '')
                + type(error).__name__ + ': ' + str(error)[:300]
                + ((' · ' + summary) if summary else '')
            )[:1200]
            if isinstance(error, CommandFailure) and error.safe_output and not row.get('error_detail'):
                row['error_detail']=error.safe_output
            try: self.recover(row)
            except BaseException:
                row['status']='recovery_required'; row['error']='Ripristino non completato: controllare il servizio updater dal server.'; self.save(row)

    def start(self):
        def loop():
            from updater.data_backups import recover_pending
            recover_pending(self)
            for entry in self.list_jobs():
                row=self.load(entry['id'])
                if row['status']=='running':
                    row['error']='Servizio riavviato durante il lavoro.'
                    try: self.recover(row)
                    except BaseException: row['status']='recovery_required'; self.save(row)
            while not self.closed.is_set():
                with self.lock:
                    # A pending package switch owns the service: the requeued job resumes after it.
                    queued=None if (self.root/'maintenance.request').exists() else \
                        next((self.load(r['id']) for r in reversed(self.list_jobs()) if r['status']=='queued'),None)
                    if not queued and not (self.root/'maintenance.request').exists() and not any(r['status'] in BUSY | {'recovery_required'} for r in self.list_jobs()):
                        from updater.data_backups import tick
                        tick(self)
                if queued: self.execute(queued)
                else: self.wakeup.wait(1); self.wakeup.clear()
        def guarded_loop():
            try:loop()
            finally:self.closed.set()
        self.worker=threading.Thread(target=guarded_loop,name='cora-updater',daemon=True); self.worker.start()
