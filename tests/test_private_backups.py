import io
import json
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from updater import data_backups as backup
from updater.engine import atomic, file_digest


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root=Path(self.temporary.name)
        control=self.root/'control';control.mkdir()
        state=self.root/'state';state.mkdir()
        self.engine=Mock(root=control,state=state)
        self.engine.config={}
        self.settings={'destination':str(self.root/'backups'),'audit_sha256':'approved',
                       'age_recipient':'age1example','keep':2}

    def external_settings(self):
        mount = self.root / 'nas'
        mount.mkdir()
        return {**self.settings, 'destination': str(mount / 'backups'),
                'required_mount': {'target': str(mount), 'source': '//nas/backup'}}

    def mount_result(self, target, source):
        return subprocess.CompletedProcess([], 0, stdout=json.dumps({
            'filesystems': [{'target': target, 'source': source}]}))

    def test_external_mount_missing_fails_tick_before_creating_destination_or_stopping_services(self):
        settings = self.external_settings()
        self.engine.config = {'data_backups': {**settings, 'enabled': True}}
        with (patch.object(backup, 'audit', return_value={'audit_sha256': 'approved'}),
              patch.object(backup.subprocess, 'run', return_value=self.mount_result('/', '/dev/sda1'))):
            backup.tick(self.engine)
        status = json.loads((self.engine.root / 'data-backup-status.json').read_text())
        self.assertEqual(status['status'], 'failed')
        self.assertIn('Mount backup esterno', status['error'])
        self.assertNotIn('//nas/backup', status['error'])
        self.assertFalse(Path(settings['destination']).exists())
        self.engine.compose.assert_not_called()

    def test_external_mount_wrong_source_rejected_and_matching_source_allowed(self):
        settings = self.external_settings()
        target = settings['required_mount']['target']
        with patch.object(backup.subprocess, 'run', return_value=self.mount_result(target, '//other/share')):
            with self.assertRaisesRegex(ValueError, 'Mount backup esterno'):
                backup.private_root(self.engine, settings)
        self.assertFalse(Path(settings['destination']).exists())
        with patch.object(backup.subprocess, 'run', return_value=self.mount_result(target, '//nas/backup')) as findmnt:
            self.assertEqual(backup.private_root(self.engine, settings), Path(settings['destination']))
        self.assertEqual(findmnt.call_args_list[0].args[0][3], target)
        self.assertEqual(findmnt.call_args_list[1].args[0][3], settings['destination'])

    def test_external_mount_nested_wrong_target_and_findmnt_failure_rejected(self):
        settings = self.external_settings()
        destination = Path(settings['destination'])
        destination.mkdir(mode=0o700)
        with patch.object(backup.subprocess, 'run', return_value=self.mount_result(str(destination), '//nas/backup')):
            with self.assertRaisesRegex(ValueError, 'Mount backup esterno'):
                backup.private_root(self.engine, settings)
        with patch.object(backup.subprocess, 'run', side_effect=FileNotFoundError):
            with self.assertRaisesRegex(ValueError, 'Mount backup esterno'):
                backup.private_root(self.engine, settings)

    def test_unconfigured_local_backup_keeps_existing_behavior(self):
        with patch.object(backup.subprocess, 'run') as run:
            self.assertEqual(backup.private_root(self.engine, self.settings), Path(self.settings['destination']))
        run.assert_not_called()

    def test_external_mount_lost_after_copy_does_not_publish_or_prune(self):
        settings = self.external_settings()
        target = settings['required_mount']['target']
        destination = Path(settings['destination'])
        for name in ('compose.json', 'config.json', 'current.json', 'bridge.token'):
            (self.engine.root / name).write_text('fixture')
        self.engine.images.return_value = {'api': 'sha256:api', 'web': 'sha256:web'}
        self.engine.config = {'data_backups': {**settings, 'enabled': True}}
        def check_mount(command, **kwargs):
            self.assertEqual(command[0], 'findmnt')  # Must not start age.
            if any(call.args[0] == 'up' for call in self.engine.compose.call_args_list):
                return self.mount_result('/', '/dev/sda1')
            return self.mount_result(target, '//nas/backup')
        with (patch.object(backup, 'audit', return_value={'audit_sha256': 'approved'}),
              patch.object(backup.shutil, 'which', return_value='/usr/bin/age'),
              patch.object(backup.subprocess, 'run', side_effect=check_mount),
              patch.object(backup, 'prune') as prune):
            backup.tick(self.engine)
        self.assertEqual(self.engine.compose.call_args.args[0], 'up')
        self.assertFalse(list(destination.glob('*/complete.json')))
        self.assertFalse(list(destination.glob('.staging-*')))
        self.assertFalse(list(self.engine.root.glob('.staging-*')))
        prune.assert_not_called()
        self.assertEqual(json.loads((self.engine.root / 'data-backup-status.json').read_text())['status'], 'failed')

    def test_changed_mounts_fail_before_stopping_any_service(self):
        with patch.object(backup,'audit',return_value={'audit_sha256':'changed'}):
            with self.assertRaises(ValueError):backup.create(self.engine,self.settings)
        self.engine.compose.assert_not_called()

    def test_retention_does_not_count_or_remove_incomplete_corrupt_or_unrelated(self):
        root=self.root/'backups';root.mkdir()
        for index in range(5):
            folder=root/f'cora-000{index}';folder.mkdir()
            (folder/'data.tar.age').write_bytes(b'encrypted')
            atomic(folder/'complete.json',{'sha256':file_digest(folder/'data.tar.age')})
        (root/'cora-0004/data.tar.age').write_bytes(b'corrupted')
        (root/'cora-incomplete').mkdir();(root/'release-backup').mkdir()
        backup.prune(root,2)
        self.assertFalse((root/'cora-0000').exists())
        self.assertFalse((root/'cora-0001').exists())
        for name in ('cora-0002','cora-0003','cora-0004','cora-incomplete','release-backup'):
            self.assertTrue((root/name).exists())

    def test_dump_failure_restarts_pinned_images_and_never_prunes(self):
        self.engine.images.return_value={'api':'sha256:old-api','web':'sha256:old-web'}
        self.engine.compose.side_effect=[None,RuntimeError('dump failed'),None]
        # This test exercises recovery after pg_dump fails, independently of
        # whether the runner's temporary directory is inside a Git checkout.
        destination=self.root/'backups';destination.mkdir(mode=0o700)
        with patch.object(backup,'private_root',return_value=destination),patch.object(backup,'audit',return_value={'audit_sha256':'approved'}),patch.object(backup.shutil,'which',return_value='/usr/bin/age'),patch.object(backup,'prune') as prune:
            with self.assertRaises(RuntimeError):backup.create(self.engine,self.settings)
        prune.assert_not_called()
        self.assertEqual(self.engine.compose.call_args.kwargs['images'],self.engine.images.return_value)
        self.assertFalse((self.engine.root/'data-backup-pending.json').exists())
        self.assertEqual(list((self.root/'backups').glob('*/complete.json')),[])

    def test_services_are_healthy_before_encryption_even_if_it_fails(self):
        for name in ('compose.json','config.json','current.json','bridge.token'):
            (self.engine.root/name).write_text('fixture')
        self.engine.images.return_value={'api':'sha256:api','web':'sha256:web'}
        destination=self.root/'backups'
        destination.mkdir(mode=0o700)

        def encrypt(*args, **kwargs):
            restart=self.engine.compose.call_args
            self.assertEqual(restart.args[0],'up')
            self.assertIn('--wait',restart.args)
            self.assertEqual(restart.kwargs['images'],self.engine.images.return_value)
            self.assertFalse((self.engine.root/'data-backup-pending.json').exists())
            raise RuntimeError('encryption failed')

        with (patch.object(backup,'private_root',return_value=destination),
              patch.object(backup,'audit',return_value={'audit_sha256':'approved'}),
              patch.object(backup.shutil,'which',return_value='/usr/bin/age'),
              patch.object(backup.subprocess,'run',side_effect=encrypt),
              patch.object(backup,'prune') as prune):
            with self.assertRaisesRegex(RuntimeError,'encryption failed'):
                backup.create(self.engine,self.settings)
        prune.assert_not_called()
        self.assertFalse(list(destination.glob('*/complete.json')))
        self.assertFalse(list(destination.glob('.staging-*')))
        self.assertEqual(sum(call.args[0]=='up' for call in self.engine.compose.call_args_list),1)

    def test_abandoned_encryption_does_not_stay_running(self):
        self.engine.config={'data_backups':{'enabled':True}}
        path=self.engine.root/'data-backup-status.json'
        atomic(path,{'status':'running','attempted_at':123})
        with patch.object(backup,'due',return_value=False):
            backup.tick(self.engine)
        self.assertEqual(json.loads(path.read_text())['status'],'failed')
        self.engine.compose.assert_not_called()

    def test_private_root_rejects_backup_inside_git_checkout(self):
        (self.root/'.git').mkdir()
        with self.assertRaisesRegex(ValueError,'checkout Git'):
            backup.private_root(self.engine,self.settings)
        self.assertFalse((self.root/'backups').exists())

    def test_failed_restart_keeps_recovery_marker_and_boot_recovers_exact_images(self):
        images={'api':'sha256:old','web':'sha256:old-web'}
        atomic(self.engine.root/'data-backup-pending.json',{'images':images})
        self.engine.compose.side_effect=RuntimeError('unhealthy')
        with self.assertRaises(RuntimeError):backup.recover_pending(self.engine)
        self.assertTrue((self.engine.root/'data-backup-pending.json').exists())
        self.engine.compose.side_effect=None
        backup.recover_pending(self.engine)
        self.assertEqual(self.engine.compose.call_args.kwargs['images'],images)
        self.assertFalse((self.engine.root/'data-backup-pending.json').exists())

    def test_unapproved_or_wrong_state_mount_audit_is_rejected(self):
        self.engine.compose.return_value='container'
        self.engine.cmd.return_value=json.dumps([{'Destination':'/state','Type':'bind','Source':str(self.root/'other')}])
        with self.assertRaises(ValueError):backup.audit(self.engine)

    def test_restore_checks_archive_traversal_before_stopping_services(self):
        from deploy import manage
        folder=self.root/'plain';folder.mkdir()
        with tarfile.open(folder/'state.tar.gz','w:gz') as archive:
            entry=tarfile.TarInfo('../escape');entry.size=1
            archive.addfile(entry,io.BytesIO(b'x'))
        for name in ('database.dump','deploy.env'):(folder/name).write_bytes(b'x')
        atomic(folder/'manifest.json',{'version':1,'sha256':{p.name:file_digest(p) for p in folder.iterdir()}})
        with patch.object(manage,'compose') as compose:
            with self.assertRaises(ValueError):manage.restore(folder)
        compose.assert_not_called()

    @unittest.skipUnless(shutil.which('age') and shutil.which('age-keygen'),'Requires real age binaries (Linux CI)')
    def test_encrypted_roundtrip_and_wrong_key_rejected(self):
        identity=self.root/'identity.txt'
        subprocess.run(['age-keygen','-o',str(identity)],check=True,capture_output=True)
        recipient=subprocess.check_output(['age-keygen','-y',str(identity)],text=True).strip()
        settings={**self.settings,'age_recipient':recipient}
        for name in ('compose.json','config.json','current.json','bridge.token'):
            (self.engine.root/name).write_text('private fixture')
        self.engine.images.return_value={'api':'sha256:api','web':'sha256:web'}
        def compose(*args,**kwargs):
            output=kwargs.get('stdout')
            if output:
                if 'pg_dump' in ' '.join(args):output.write(b'fixture dump')
                else:
                    with tarfile.open(fileobj=output,mode='w:gz') as archive:
                        item=tarfile.TarInfo('./proof.txt');item.size=5;archive.addfile(item,io.BytesIO(b'proof'))
            return ''
        self.engine.compose.side_effect=compose
        with patch.object(backup,'audit',return_value={'audit_sha256':'approved'}):
            folder=backup.create(self.engine,settings)
        target=self.root/'unpacked'
        backup.unpack(folder,target,identity)
        self.assertEqual((target/'bridge.token').read_text(),'private fixture')
        self.assertNotIn(b'private fixture',(folder/'data.tar.age').read_bytes())
        wrong=self.root/'wrong.txt'
        subprocess.run(['age-keygen','-o',str(wrong)],check=True,capture_output=True)
        with self.assertRaises(subprocess.CalledProcessError):backup.unpack(folder,self.root/'wrong-target',wrong)


if __name__=='__main__':unittest.main()


class NightlyScheduleTests(unittest.TestCase):
    def at(self, text):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        return datetime.fromisoformat(text).replace(tzinfo=ZoneInfo('Europe/Rome')).timestamp()

    def test_without_hour_the_interval_alone_decides(self):
        now = self.at('2026-12-01T15:00')
        self.assertTrue(backup.due({}, now - 86400, now))
        self.assertFalse(backup.due({}, now - 3600, now))

    def test_runs_once_in_the_night_window(self):
        settings = {'hour': 2}
        yesterday = self.at('2026-11-30T02:05')
        self.assertFalse(backup.due(settings, yesterday, self.at('2026-12-01T01:59')))
        self.assertTrue(backup.due(settings, yesterday, self.at('2026-12-01T02:00')))
        self.assertFalse(backup.due(settings, self.at('2026-12-01T02:01'), self.at('2026-12-01T03:30')))
        # Outside the window during the day: wait for the next night.
        self.assertFalse(backup.due(settings, yesterday, self.at('2026-12-01T14:00')))

    def test_catches_up_after_a_missed_night_and_on_the_first_run(self):
        settings = {'hour': 2}
        self.assertTrue(backup.due(settings, self.at('2026-11-29T02:05'), self.at('2026-12-01T14:00')))
        self.assertTrue(backup.due(settings, 0, self.at('2026-12-01T14:00')))

    def test_invalid_hour_is_rejected(self):
        with self.assertRaises(ValueError):
            backup.due({'hour': 24}, 0, self.at('2026-12-01T14:00'))


class StableAuditTests(unittest.TestCase):
    MOUNTS = [
        {"Type": "bind", "Source": "/srv/state", "Destination": "/state", "RW": True, "Propagation": "rprivate", "Mode": ""},
        {"Type": "bind", "Source": "/srv/nas", "Destination": "/nas/drive", "RW": True, "Propagation": "rprivate", "Mode": ""},
        {"Type": "bind", "Source": "/", "Destination": "/host", "RW": False, "Propagation": "rslave", "Mode": ""},
    ]
    DB = [{"Type": "volume", "Name": "cora_postgres_data", "Source": "/var/lib/docker/volumes/x/_data",
           "Destination": "/var/lib/postgresql/data", "RW": True, "Driver": "local", "Mode": "rw"}]

    def fingerprint(self, api_mounts, extra=None):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        root = Path(temp.name); (root / 'compose.json').write_text('{}')
        engine = Mock(root=root, state=Path('/srv/state'))
        engine.compose.side_effect = lambda *args, **kwargs: {'api': 'a1', 'postgres': 'p1'}[args[2]]
        def inspect(command, timeout):
            mounts = api_mounts if command[-1] == 'a1' else self.DB
            return json.dumps([{**m, **(extra or {})} for m in mounts])
        engine.cmd.side_effect = inspect
        with patch.object(Path, 'resolve', lambda self, strict=False: self):
            return backup.audit(engine)['audit_sha256']

    def test_mount_order_and_extra_docker_fields_do_not_change_the_fingerprint(self):
        # Docker returned these mounts in a different order between two inspects:
        # every nightly backup failed with "Audit volumi mancante o cambiato".
        first = self.fingerprint(self.MOUNTS)
        self.assertEqual(first, self.fingerprint(list(reversed(self.MOUNTS))))
        self.assertEqual(first, self.fingerprint(self.MOUNTS, extra={"Propagation": "rshared"}))

    def test_a_real_volume_change_still_changes_it(self):
        moved = [self.MOUNTS[0], dict(self.MOUNTS[1], Source='/elsewhere/nas'), self.MOUNTS[2]]
        self.assertNotEqual(self.fingerprint(self.MOUNTS), self.fingerprint(moved))
        read_only = [self.MOUNTS[0], dict(self.MOUNTS[1], RW=False), self.MOUNTS[2]]
        self.assertNotEqual(self.fingerprint(self.MOUNTS), self.fingerprint(read_only))


class BackupVerdictTests(unittest.TestCase):
    def test_verdicts(self):
        from deploy.verify_nodes import data_backup_verdict as verdict
        now = 1_800_000_000
        self.assertEqual(verdict(None)['status'], 'unknown')
        self.assertEqual(verdict({'enabled': False})['status'], 'unknown')
        failed = verdict({'enabled': True, 'status': 'failed', 'error': 'Audit volumi mancante o cambiato'}, now)
        self.assertEqual(failed['status'], 'fail')
        self.assertIn('Audit volumi', failed['detail'])
        self.assertEqual(verdict({'enabled': True, 'status': 'completed', 'completedAt': now - 3600}, now)['status'], 'pass')
        self.assertEqual(verdict({'enabled': True, 'status': 'completed', 'completedAt': now - 40 * 3600}, now)['status'], 'fail')

    def test_host_diagnostics_exposes_status_without_recipient_or_paths(self):
        from updater.host_diagnostics import _data_backups
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / 'data-backup-status.json').write_text(json.dumps({'status': 'failed', 'error_type': 'ValueError', 'error': 'x'}))
        exposed = _data_backups(root, {'data_backups': {'enabled': True, 'age_recipient': 'age1secret', 'destination': '/home/x', 'hour': 2}})
        self.assertEqual((exposed['enabled'], exposed['status'], exposed['hour']), (True, 'failed', 2))
        self.assertNotIn('age1secret', json.dumps(exposed))
        self.assertNotIn('/home/x', json.dumps(exposed))
