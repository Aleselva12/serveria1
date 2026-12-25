import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import httpx

from updater.engine import CommandFailure, Engine, atomic, safe_diagnostic
from updater.service import handler


@unittest.skipUnless(os.name == "posix", "Requires POSIX file permissions")
class AtomicPermissionTests(unittest.TestCase):
    def test_creation_and_replacement_are_private_under_permissive_umask(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            original_umask = os.umask(0o002)
            try:
                atomic(path, {"version": 1})
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                path.chmod(0o664)
                atomic(path, {"version": 2})
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(json.loads(path.read_text()), {"version": 2})
                self.assertEqual(list(path.parent.iterdir()), [path])
            finally:
                os.umask(original_umask)

    def test_temporary_file_is_private_before_serialization(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            original_dump = json.dump

            def check_mode(value, output, **kwargs):
                self.assertEqual(os.fstat(output.fileno()).st_mode & 0o777, 0o600)
                return original_dump(value, output, **kwargs)

            original_umask = os.umask(0)
            try:
                with patch("updater.engine.json.dump", side_effect=check_mode):
                    atomic(path, {"secret": "fixture"})
            finally:
                os.umask(original_umask)

    def test_failed_serialization_preserves_previous_file_and_cleans_temp(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            atomic(path, {"version": 1})
            with self.assertRaises(TypeError):
                atomic(path, {"invalid": object()})
            self.assertEqual(json.loads(path.read_text()), {"version": 1})
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(list(path.parent.iterdir()), [path])


@unittest.skipUnless(os.name == "posix" and shutil.which("git"), "Requires Linux host and Git")
class UpdaterTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        base=Path(self.temp.name);project=base/'project';project.mkdir()
        subprocess.run(['git','init','-q',str(project)],check=True)
        for name,content in {'.gitignore':'.env\n', '.dockerignore':'.git\n', 'app.py':'value=1\n', 'compose.yml':'services: {}\n', 'Dockerfile':'FROM python:3.12-slim AS api\n', 'tests/test_example.py':'import unittest\n'}.items():
            path=project/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(content)
        (project/'.env').write_text('PRIVATE=hidden')
        subprocess.run(['git','add','.'],cwd=project,check=True)
        subprocess.run(['git','-c','user.name=Test','-c','user.email=test@localhost','commit','-qm','Initial'],cwd=project,check=True)
        self.base_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=project,text=True).strip()
        root=base/'control';root.mkdir();state=base/'state';state.mkdir()
        subprocess.run(['git','clone','-q','--bare',str(project),str(root/'repo.git')],check=True)
        atomic(root/'config.json',{'state_root':str(state),'project':'cora-test','uid':os.getuid(),'gid':os.getgid(),'api_target':'api','listen':'127.0.0.1','port':0})
        atomic(root/'current.json',{'commit':self.base_commit});atomic(root/'compose.json',{'services':{}})
        self.engine=Engine(root);self.workspace=self.engine.create_workspace('Requested update')
        self.files=state/'programmer'/self.workspace['id']/'files'

    def change(self):
        (self.files/'app.py').write_text('value=2\n')
        return self.engine.commit_workspace(self.workspace['id'],'Requested change')['commit']

    def ready(self):
        commit=self.change();row=self.engine.submit('prepare',self.workspace['id'],commit)
        full=self.engine.load(row['id']);full.update(status='ready',images={'api':'sha256:new-api','web':'sha256:new-web'});self.engine.save(full)
        return full

    def test_failed_setup_restores_existing_deployment_configuration(self):
        from updater.setup import initialize
        project=Path(self.temp.name)/'project'
        deploy=project/'deploy.env'
        original='CORA_STATE_ROOT='+str(self.engine.state)+'\nCORA_UID='+str(os.getuid())+'\n'
        deploy.write_text(original);deploy.chmod(0o640)
        root=Path(self.temp.name)/'failed-control'
        revision=subprocess.check_output(['git','rev-parse','HEAD'],cwd=project,text=True)
        with patch('updater.setup.subprocess.check_output',side_effect=[revision,RuntimeError('Docker unavailable')]):
            with self.assertRaises(RuntimeError):initialize(root,project,'HEAD',listen='127.0.0.1')
        self.assertFalse(root.exists())
        self.assertEqual(deploy.read_text(),original)
        self.assertEqual(deploy.stat().st_mode & 0o777,0o640)

    def test_setup_keeps_all_compose_overrides_in_order(self):
        from updater.setup import initialize
        project=Path(self.temp.name)/'project'
        (project/'deploy.env').write_text('CORA_STATE_ROOT='+str(self.engine.state)+'\nCORA_UID='+str(os.getuid())+'\n')
        (project/'nas.yml').write_text('services: {}')
        (project/'local.yml').write_text('services: {}')
        commands=[]
        def output(command, **kwargs):
            commands.append(command)
            return self.base_commit if command[0]=='git' else '{"services":{}}'
        root = Path(self.temp.name)/'new-control'
        original_umask = os.umask(0o002)
        try:
            with patch('updater.setup.subprocess.check_output',side_effect=output), patch('updater.setup.subprocess.run'):
                initialize(root,project,'HEAD',listen='127.0.0.1',compose_files=['nas.yml','local.yml'])
        finally:
            os.umask(original_umask)
        for name in ('config.json', 'compose.json', 'bridge.token', 'current.json'):
            self.assertEqual((root/name).stat().st_mode & 0o777, 0o600, name)
        command=next(c for c in commands if c[0]=='docker')
        self.assertEqual([command[i+1] for i,arg in enumerate(command) if arg=='-f'],[str(project/name) for name in ['compose.yml','nas.yml','local.yml']])

    def test_git_workspace_is_full_and_commit_forces_ignored_sources_without_secrets(self):
        self.assertTrue((self.files/'.dockerignore').is_file())
        self.assertFalse((self.files/'.env').exists())
        (self.files/'.gitignore').write_text('generated.py\n')
        (self.files/'generated.py').write_text('value=42\n')
        commit=self.engine.commit_workspace(self.workspace['id'],'Add tool')['commit']
        self.assertEqual(self.engine.git('show',commit+':generated.py'),'value=42')
        job=self.engine.submit('prepare',self.workspace['id'],commit)
        self.assertEqual(job['status'],'queued')
        self.assertEqual(job['base_commit'],self.base_commit)
        with self.assertRaises(ValueError):self.engine.submit('prepare',self.workspace['id'],commit)

    def test_dirty_workspace_or_changed_active_version_cannot_release(self):
        commit=self.change();(self.files/'app.py').write_text('value=3\n')
        with self.assertRaises(ValueError):self.engine.submit('prepare',self.workspace['id'],commit)
        ready=self.ready();atomic(self.engine.root/'current.json',{'commit':'f'*40})
        with self.assertRaises(ValueError):self.engine.submit('apply',commit=ready['commit'],release_id=ready['id'])

    def test_build_uses_exact_git_commit_and_isolated_test_runner(self):
        commit=self.change();job=self.engine.submit('prepare',self.workspace['id'],commit);row=self.engine.load(job['id'])
        original=self.engine.cmd;calls=[]
        def command(args,**kwargs):
            if args[0]!='docker':return original(args,**kwargs)
            calls.append(args)
            if args[1:3]==['image','inspect']:return 'sha256:'+'a'*64
            if args[1]=='run':return 'Ran 3 tests in 0.1s\nOK (skipped=1)'
            return ''
        with patch.object(self.engine,'cmd',side_effect=command):self.engine.execute(row)
        result=self.engine.load(job['id']);self.assertEqual(result['status'],'ready')
        self.assertEqual((self.engine.path(job['id'])/'source'/'app.py').read_text(),'value=2\n')
        run=next(c for c in calls if c[1]=='run')
        for flag in ('--network=none','--read-only','--cap-drop=ALL'):self.assertIn(flag,run)
        self.assertEqual(self.engine.current()['commit'],self.base_commit)

    def test_migration_copy_waits_for_final_tcp_server_before_restoring(self):
        ready=self.ready()
        job=self.engine.submit('apply',commit=ready['commit'],release_id=ready['id'])
        row=self.engine.load(job['id'])
        backup=self.engine.path(row['id'])/'backup';backup.mkdir()
        (backup/'database.dump').write_bytes(b'database copy')
        events=[];attempts=0
        def command(args, **kwargs):
            nonlocal attempts
            if 'pg_isready' in args:
                # The socket-only initialization server is already up, but TCP isn't.
                if '-h' not in args: return ''
                self.assertEqual(args[args.index('-h')+1], '127.0.0.1')
                attempts+=1
                if attempts==1:
                    events.append('initializing')
                    raise RuntimeError('TCP not ready')
                events.append('ready')
            elif 'pg_restore' in args:
                events.append('restore')
                self.assertEqual(kwargs['stdin'].read(), b'database copy')
                self.assertEqual(args[args.index('-h')+1], '127.0.0.1')
            elif '--entrypoint=python' in args: events.append('migrate')
            return 'sha256:postgres' if 'inspect' in args else ''
        with patch.object(self.engine,'compose',return_value='postgres-container'), patch.object(self.engine,'cmd',side_effect=command), patch('time.sleep'):
            self.engine.migration_trial(row,ready['images']['api'])
        self.assertEqual(events,['initializing','ready','restore','migrate'])
        self.assertTrue(row['checks']['migration_copy'])


    def test_updater_diagnostics_redact_credentials(self):
        text = (
            "postgresql://cora:supersecret@db:5432/cora\n"
            "PGPASSWORD=anothersecret\n"
            "Authorization: Bearer token-value\n"
            "RuntimeError: Applied migration changed: 0001_baseline\n"
        )
        safe = safe_diagnostic(text)
        self.assertNotIn("supersecret", safe)
        self.assertNotIn("anothersecret", safe)
        self.assertNotIn("token-value", safe)
        self.assertIn("Applied migration changed", safe)

    def test_migration_trial_records_exact_failed_stage_and_safe_output(self):
        ready=self.ready()
        job=self.engine.submit('apply',commit=ready['commit'],release_id=ready['id'])
        row=self.engine.load(job['id'])
        backup=self.engine.path(row['id'])/'backup';backup.mkdir()
        (backup/'database.dump').write_bytes(b'database copy')

        def command(args, **kwargs):
            if 'inspect' in args:
                return 'sha256:postgres'
            if args[:3] == ['docker','network','create']:
                return ''
            if args[:2] == ['docker','run'] and '--name' in args:
                return 'container-id'
            if 'pg_isready' in args:
                return ''
            if 'pg_restore' in args:
                return ''
            if args[:2] == ['docker','run'] and '--entrypoint=python' in args:
                raise CommandFailure(
                    args,
                    1,
                    "postgresql://cora:hidden@db/cora\nRuntimeError: migration exploded",
                )
            if args[:3] == ['docker','rm','--force']:
                return ''
            if args[:3] == ['docker','network','rm']:
                return ''
            return ''

        with patch.object(self.engine,'compose',return_value='postgres-container'), patch.object(self.engine,'cmd',side_effect=command):
            with self.assertRaises(CommandFailure):
                self.engine.migration_trial(row, ready['images']['api'])

        saved=self.engine.load(row['id'])
        self.assertEqual(saved['error_stage'],'Applicazione migrazioni con immagine API candidata')
        self.assertIn('migration exploded', saved['error_detail'])
        self.assertNotIn('hidden', saved['error_detail'])

    def test_failed_activation_recovers_previous_images_and_data(self):
        ready=self.ready();public=self.engine.submit('apply',commit=ready['commit'],release_id=ready['id']);row=self.engine.load(public['id'])
        previous={'api':'sha256:old-api','web':'sha256:old-web'};restores=[]
        def backup(r):r['backup_valid']=True;self.engine.phase(r,'backup_complete')
        def compose(*args,**kwargs):
            if kwargs.get('images')==ready['images']:raise RuntimeError('Candidate failed')
            return ''
        def restore(r,backup_id,images,commit):restores.append((backup_id,images,commit));r['rollback']='restored';self.engine.save(r)
        with patch.object(self.engine,'images',return_value=previous),patch.object(self.engine,'backup',side_effect=backup),patch.object(self.engine,'migration_trial'),patch.object(self.engine,'compose',side_effect=compose),patch.object(self.engine,'restore',side_effect=restore):self.engine.execute(row)
        self.assertEqual(restores,[(row['id'],previous,self.base_commit)])
        self.assertEqual(self.engine.load(row['id'])['status'],'failed')
        self.assertEqual(self.engine.load(row['id'])['rollback'],'restored')

    def test_recovery_failure_blocks_subsequent_releases(self):
        ready=self.ready();job=self.engine.submit('apply',commit=ready['commit'],release_id=ready['id']);row=self.engine.load(job['id'])
        row.update(previous_commit=self.base_commit,previous_images={'api':'old','web':'old'},backup_valid=True,phase='candidate_starting')
        with patch.object(self.engine,'apply',side_effect=RuntimeError('Failure')),patch.object(self.engine,'recover',side_effect=RuntimeError('Recovery failed')):self.engine.execute(row)
        self.assertEqual(self.engine.load(job['id'])['status'],'recovery_required')
        with self.assertRaises(ValueError):self.engine.submit('apply',commit=ready['commit'],release_id=ready['id'])

    def test_manual_rollback_preserves_new_data_backup_before_restoring_old(self):
        ready=self.ready();original=self.engine.submit('apply',commit=ready['commit'],release_id=ready['id']);apply_row=self.engine.load(original['id'])
        old={'api':'old-api','web':'old-web'};new=ready['images']
        apply_row.update(status='completed',previous_images=old,previous_commit=self.base_commit,backup_valid=True);self.engine.save(apply_row)
        ready.update(status='applied',applied_job=original['id']);self.engine.save(ready)
        atomic(self.engine.root/'current.json',{'commit':ready['commit']})
        requested=self.engine.submit('rollback',commit=ready['commit'],release_id=ready['id']);row=self.engine.load(requested['id']);events=[]
        def backup(r):events.append(('backup',r['id']))
        def restore(r,key,images,commit):events.append(('restore',key,images,commit))
        with patch.object(self.engine,'images',return_value=new),patch.object(self.engine,'backup',side_effect=backup),patch.object(self.engine,'restore',side_effect=restore):self.engine.execute(row)
        self.assertEqual(events,[('backup',row['id']),('restore',original['id'],old,self.base_commit)])
        self.assertEqual(self.engine.load(row['id'])['status'],'completed')

    def fake_job(self, index, *, status='completed', backup=True, **extra):
        from uuid import uuid4
        row={'id':str(uuid4()),'kind':'apply','status':status,'phase':status,'created_at':f'2026-11-{index+1:02d}T10:00:00+00:00',**extra}
        folder=self.engine.jobs/row['id'];folder.mkdir()
        if backup:(folder/'backup').mkdir();(folder/'backup'/'database.dump').write_bytes(b'dump')
        atomic(folder/'job.json',row);return row

    def test_prune_keeps_newest_release_backups_and_active_rollback_point(self):
        jobs=[self.fake_job(i,backup_valid=True) for i in range(8)]
        running=self.fake_job(20,status='running')
        release=self.fake_job(21,backup=False,kind='prepare',commit='active',applied_job=jobs[0]['id'])
        atomic(self.engine.root/'current.json',{'commit':'active'})
        removed=self.engine.prune_release_backups(keep=5)
        self.assertEqual(sorted(removed),sorted([jobs[1]['id'],jobs[2]['id']]))
        for row in jobs[1:3]:
            saved=self.engine.load(row['id'])
            self.assertFalse((self.engine.path(row['id'])/'backup').exists())
            self.assertFalse(saved['backup_valid']);self.assertIn('backup_pruned_at',saved)
        for row in [jobs[0],*jobs[3:],running]:
            self.assertTrue((self.engine.path(row['id'])/'backup'/'database.dump').exists())
        self.assertNotIn('backup_pruned_at',self.engine.load(release['id']))

    def test_successful_apply_prunes_and_cleanup_failure_keeps_release(self):
        ready=self.ready();public=self.engine.submit('apply',commit=ready['commit'],release_id=ready['id']);row=self.engine.load(public['id'])
        def backup(r):r['backup_valid']=True;self.engine.phase(r,'backup_complete')
        with patch.object(self.engine,'handoff',return_value=False),patch.object(self.engine,'images',return_value={'api':'old','web':'old'}),\
             patch.object(self.engine,'backup',side_effect=backup),patch.object(self.engine,'migration_trial'),\
             patch.object(self.engine,'compose',return_value=''),patch.object(self.engine,'restore') as restore,\
             patch.object(self.engine,'prune_release_backups',side_effect=OSError('disk busy')) as prune:
            self.engine.execute(row)
        saved=self.engine.load(row['id'])
        prune.assert_called_once();restore.assert_not_called()
        self.assertEqual(saved['status'],'completed')
        self.assertIn('Pulizia backup pre-rilascio',saved['cleanup_error'])
        self.assertEqual(self.engine.current()['commit'],ready['commit'])

    def test_private_service_requires_token_and_returns_no_secrets(self):
        server=ThreadingHTTPServer(('127.0.0.1',0),handler(self.engine,'private-token'))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with httpx.Client(base_url='http://127.0.0.1:'+str(server.server_port),trust_env=False) as client:
                self.assertEqual(client.get('/status').status_code,401)
                response=client.get('/status',headers={'Authorization':'Bearer private-token'})
                self.assertEqual(response.status_code,200)
                self.assertNotIn('private-token',response.text)
                self.assertEqual(response.json()['active_commit'],self.base_commit)
        finally:server.shutdown();server.server_close();thread.join()

    def test_private_service_exposes_only_fixed_host_diagnostics(self):
        server=ThreadingHTTPServer(('127.0.0.1',0),handler(self.engine,'private-token'))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        snapshot={"schema":1,"os":{"ID":"debian"},"identity":{"uidMatchesConfigured":True},
                  "packages":{},"systemd":{},"scope":"read-only"}
        try:
            with patch("updater.service.host_diagnostics", return_value=snapshot) as diagnostic, \
                 httpx.Client(base_url='http://127.0.0.1:'+str(server.server_port),trust_env=False) as client:
                self.assertEqual(client.get('/host/diagnostics').status_code,401)
                response=client.get('/host/diagnostics',headers={'Authorization':'Bearer private-token'})
                self.assertEqual(response.status_code,200)
                self.assertEqual(response.json(),snapshot)
                diagnostic.assert_called_once_with(self.engine.root,self.engine.config)
                self.assertEqual(client.get('/host/arbitrary',headers={'Authorization':'Bearer private-token'}).status_code,404)
        finally:server.shutdown();server.server_close();thread.join()

    def test_host_telemetry_requires_bridge_token(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.engine, "private-token"))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        snapshot = {"cpuTemperatureC": 50, "gpu": {"label": "Tesla P40", "percent": 0, "temperatureC": 39}}
        try:
            with patch("updater.service.host_telemetry", return_value=snapshot) as probe, httpx.Client(
                base_url=f"http://127.0.0.1:{server.server_port}", trust_env=False
            ) as client:
                self.assertEqual(client.get("/host/telemetry").status_code, 401)
                probe.assert_not_called()
                response = client.get("/host/telemetry", headers={"Authorization": "Bearer private-token"})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), snapshot)
                probe.assert_called_once_with()
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def test_restore_validates_archive_before_destructive_commands(self):
        import tarfile

        from updater.engine import file_digest
        ready=self.ready();job=self.engine.submit('apply',commit=ready['commit'],release_id=ready['id']);row=self.engine.load(job['id'])
        backup=self.engine.path(row['id'])/'backup';backup.mkdir();(backup/'database.dump').write_bytes(b'fake dump')
        with tarfile.open(backup/'state.tar.gz','w:gz') as archive:
            member=tarfile.TarInfo('state/external');member.type=tarfile.SYMTYPE;member.linkname='/outside';archive.addfile(member)
        atomic(backup/'manifest.json',{p.name:file_digest(p) for p in (backup/'database.dump',backup/'state.tar.gz')})
        with patch.object(self.engine,'compose') as compose:
            with self.assertRaises(tarfile.FilterError):self.engine.restore(row,row['id'],{'api':'old','web':'old'},self.base_commit)
            compose.assert_not_called()

    def test_recovery_uses_persisted_candidate_flag_even_after_completion_phase(self):
        ready=self.ready();job=self.engine.submit('apply',commit=ready['commit'],release_id=ready['id']);row=self.engine.load(job['id'])
        row.update(candidate_may_have_started=True,phase='completed',backup_valid=True,previous_images={'api':'old','web':'old'},previous_commit=self.base_commit)
        with patch.object(self.engine,'restore') as restore:self.engine.recover(row)
        restore.assert_called_once_with(row,row['id'],row['previous_images'],self.base_commit)
        self.assertEqual(self.engine.load(ready['id'])['status'],'ready')

    def remote_fixture(self):
        remote=Path(self.temp.name)/'github.git'
        subprocess.run(['git','clone','-q','--bare',str(Path(self.temp.name)/'project'),str(remote)],check=True)
        branch=subprocess.check_output(['git','--git-dir='+str(remote),'symbolic-ref','--short','HEAD'],text=True).strip()
        self.engine.config.update(github_repository='owner/project',github_branch=branch)
        return remote,branch

    def test_exported_code_can_update_after_clean_merge(self):
        from updater.publication import publish, review
        remote, branch = self.remote_fixture()
        active = self.change()
        atomic(self.engine.root/'current.json',{'commit':active})
        with patch.object(self.engine,'remote',return_value=str(remote)):
            info, _ = review(self.engine)
            result = publish(self.engine,info['digest'],['app.py'])
            self.engine.git('push',str(remote),result['commit']+':refs/heads/'+branch)
            self.assertEqual(self.engine.github_status()['state'],'behind')
            self.assertEqual(self.engine.fetch_source(),result['commit'])
            self.assertEqual(review(self.engine)[0]['files'],[])

    def test_source_export_excludes_private_history_and_unselected_files(self):
        from updater.publication import publish, review
        remote, branch = self.remote_fixture()
        (self.files/'app.py').write_text("password='synthetic'\n")
        hidden = self.engine.commit_workspace(self.workspace['id'],'Private history')['commit']
        (self.files/'config.py').write_text('example=1')
        (self.files/'profile.json').write_text('{}')
        (self.files/'other.py').write_text('value=1')
        (self.files/'unsafe.py').write_text("token='synthetic'")
        active = self.change()
        atomic(self.engine.root/'current.json',{'commit':active})
        with patch.object(self.engine,'remote',return_value=str(remote)):
            with self.assertRaises(ValueError):
                self.engine.publish_guard(active)
            info, _ = review(self.engine)
            self.assertEqual([x['path'] for x in info['files']],['app.py','other.py'])
            self.assertEqual(len(info['excluded']),3)
            self.assertNotIn('synthetic', json.dumps(info))
            for selection in ([], ['config.py'], ['../app.py'], ['app.py','app.py']):
                with self.assertRaises(ValueError):
                    publish(self.engine,info['digest'],selection)
            result = publish(self.engine,info['digest'],['app.py'])
            self.assertEqual(result,publish(self.engine,info['digest'],['app.py']))
            self.assertEqual(self.engine.git('rev-parse',result['commit']+'^'),self.base_commit)
            self.assertEqual(self.engine.git('diff','--name-only',self.base_commit,result['commit']),'app.py')
            self.assertFalse(self.engine.is_ancestor(hidden,result['commit']))
            self.assertEqual(self.engine.fetch_upstream(),self.base_commit)
            atomic(self.engine.root/'current.json',{'commit':self.base_commit})
            with self.assertRaises(ValueError):
                publish(self.engine,info['digest'],['app.py'])

    def test_publish_exact_verified_commit_and_refuse_remote_divergence(self):
        remote,branch=self.remote_fixture();ready=self.ready()
        with patch.object(self.engine,'remote',return_value=str(remote)):
            row=self.engine.submit('publish',commit=ready['commit'],release_id=ready['id'])
            self.engine.execute(self.engine.load(row['id']))
            result=self.engine.load(row['id'])
            self.assertEqual(result['status'],'completed')
            ref='refs/heads/cora/'+self.workspace['id']
            self.assertEqual(subprocess.check_output(['git','--git-dir='+str(remote),'rev-parse',ref],text=True).strip(),ready['commit'])
            self.assertIn('https://github.com/owner/project/compare/',result['compare_url'])
            # Advance the remote independently. Publishing the old commit must not rewind it.
            newer=self.change()
            (self.files/'app.py').write_text('value=99\n')
            newer=self.engine.commit_workspace(self.workspace['id'],'Remote advance')['commit']
            self.engine.git('push',str(remote),newer+':'+ref)
            row=self.engine.submit('publish',commit=ready['commit'],release_id=ready['id'])
            self.engine.execute(self.engine.load(row['id']))
            self.assertEqual(self.engine.load(row['id'])['status'],'failed')
            self.assertEqual(subprocess.check_output(['git','--git-dir='+str(remote),'rev-parse',ref],text=True).strip(),newer)
            self.assertEqual(self.engine.current()['commit'],self.base_commit)

    def test_new_workspace_fetches_github_without_changing_active_version(self):
        remote,branch=self.remote_fixture();newer=self.change()
        self.engine.git('push',str(remote),newer+':refs/heads/'+branch)
        with patch.object(self.engine,'remote',return_value=str(remote)):
            created=self.engine.create_workspace('From GitHub')
        self.assertEqual(created['source_commit'],newer)
        self.assertEqual(created['base_commit'],self.base_commit)
        self.assertEqual((self.engine.workspaces/created['id']/'files/app.py').read_text(),'value=2\n')
        self.assertEqual(self.engine.current()['commit'],self.base_commit)

    def test_github_status_counts_ahead_behind_and_lists_unpublished_releases(self):
        remote,branch=self.remote_fixture()
        with patch.object(self.engine,'remote',return_value=str(remote)):
            state=self.engine.github_status()
            self.assertEqual((state['state'],state['ahead'],state['behind'],state['pending']),('aligned',0,0,[]))
            ready=self.ready();ready['status']='applied';self.engine.save(ready)
            atomic(self.engine.root/'current.json',{'commit':ready['commit']})
            state=self.engine.github_status()
            self.assertEqual((state['state'],state['ahead'],state['behind']),('ahead',1,0))
            self.assertEqual([(p['release_id'],p['active'],p['published']) for p in state['pending']],[(ready['id'],True,None)])
            row=self.engine.submit('publish',commit=ready['commit'],release_id=ready['id'])
            self.engine.execute(self.engine.load(row['id']))
            published=self.engine.github_status()['pending'][0]['published']
            self.assertIn('/compare/',published['compare_url'])
            # A squash-like commit on GitHub makes the histories diverge.
            other=Path(self.temp.name)/'other';subprocess.run(['git','clone','-q',str(remote),str(other)],check=True)
            (other/'app.py').write_text('value=3\n')
            subprocess.run(['git','-c','user.name=T','-c','user.email=t@localhost','commit','-qam','Squash'],cwd=other,check=True)
            subprocess.run(['git','push','-q','origin','HEAD:'+branch],cwd=other,check=True)
            state=self.engine.github_status()
            self.assertEqual((state['state'],state['ahead'],state['behind']),('diverged',1,1))
            with self.assertRaisesRegex(ValueError,'divergono'):self.engine.fetch_source()
            # Once the branch is merged, the server is simply behind and no longer pending.
            subprocess.run(['git','-C',str(other),'fetch','-q','origin','refs/heads/cora/'+self.workspace['id']+':merged'],check=True)
            subprocess.run(['git','-c','user.name=T','-c','user.email=t@localhost','merge','-q','--no-edit','-X','ours','merged'],cwd=other,check=True)
            subprocess.run(['git','push','-q','origin','HEAD:'+branch],cwd=other,check=True)
            state=self.engine.github_status()
            self.assertEqual((state['state'],state['ahead'],state['pending']),('behind',0,[]))

    def test_publish_refuses_credential_like_files(self):
        remote,branch=self.remote_fixture()
        (self.files/'api_token.txt').write_text('not for github\n')
        commit=self.engine.commit_workspace(self.workspace['id'],'Leak')['commit']
        row=self.engine.submit('prepare',self.workspace['id'],commit)
        full=self.engine.load(row['id']);full['status']='ready';self.engine.save(full)
        with patch.object(self.engine,'remote',return_value=str(remote)):
            job=self.engine.submit('publish',commit=commit,release_id=row['id'])
            self.engine.execute(self.engine.load(job['id']))
        result=self.engine.load(job['id'])
        self.assertEqual(result['status'],'failed');self.assertIn('api_token.txt',result['error'])
        refs=subprocess.check_output(['git','--git-dir='+str(remote),'for-each-ref','refs/heads/cora/'],text=True)
        self.assertEqual(refs,'')

    def test_private_service_exposes_github_comparison(self):
        server=ThreadingHTTPServer(('127.0.0.1',0),handler(self.engine,'private-token'))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with patch.object(self.engine,'github_status',return_value={'configured':False}) as status, \
                 httpx.Client(base_url='http://127.0.0.1:'+str(server.server_port),trust_env=False) as client:
                self.assertEqual(client.get('/host/github').status_code,401)
                response=client.get('/host/github',headers={'Authorization':'Bearer private-token'})
                self.assertEqual(response.json(),{'configured':False});status.assert_called_once()
        finally:server.shutdown();server.server_close();thread.join()

    def test_unverified_commit_cannot_be_published(self):
        self.engine.config['github_repository']='owner/project'
        commit=self.change();row=self.engine.submit('prepare',self.workspace['id'],commit)
        full=self.engine.load(row['id']);full['status']='failed';self.engine.save(full)
        with self.assertRaises(ValueError):self.engine.submit('publish',commit=commit,release_id=row['id'])
