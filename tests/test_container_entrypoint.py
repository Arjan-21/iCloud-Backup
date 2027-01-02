"""Container identity changes happen before importing app/config code."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / 'docker/entrypoint.py'
if not SCRIPT.exists():
    SCRIPT = Path('/usr/local/bin/icloud-backup-entrypoint.py')
spec = importlib.util.spec_from_file_location('container_entrypoint', SCRIPT)
entrypoint = importlib.util.module_from_spec(spec)
spec.loader.exec_module(entrypoint)


@pytest.mark.parametrize('environment', [
    {'PUID':'nobody','PGID':'100'}, {'PUID':'99'}, {'PGID':'100'},
    {'PUID':'-1','PGID':'100'}, {'PUID':'4294967295','PGID':'100'},
    {'UMASK':'888'}, {'UMASK':'1777'}, {'UMASK':'2'},
])
def test_invalid_identity_is_rejected(environment):
    with pytest.raises(entrypoint.StartupError):
        entrypoint.identity(environment,0,0)


def test_defaults_honor_existing_docker_user_and_strict_mask():
    assert entrypoint.identity({},99,100)==(99,100,0o022)
    assert entrypoint.identity({'PUID':'99','PGID':'100','UMASK':'0002'},0,0)==(99,100,0o002)


@pytest.mark.parametrize('path',['/','/etc','/app/config','relative','/config/../etc'])
def test_system_or_ambiguous_data_paths_are_rejected(path):
    with pytest.raises(entrypoint.StartupError):
        entrypoint.data_paths({'CONFIG_PATH':path})


def test_symlink_data_root_is_rejected(tmp_path):
    (tmp_path/'target').mkdir()
    (tmp_path/'link').symlink_to(tmp_path/'target',target_is_directory=True)
    with pytest.raises(entrypoint.StartupError):
        entrypoint.data_paths({'CONFIG_PATH':str(tmp_path/'link')})


def test_entrypoint_applies_real_identity_umask_and_config_migration():
    # /tmp/pytest-of-root is private to root; use a directly traversable fixture
    # for the child identity. The fixture contains no real credentials.
    uid,gid=(99,100) if os.geteuid()==0 else (os.geteuid(),os.getegid())
    with tempfile.TemporaryDirectory(prefix='icloud-identity-') as directory:
        base=Path(directory)
        base.chmod(0o755)
        for name in ('config','backups','archive'):
            (base/name).mkdir()
        session=base/'config/sessions'
        session.mkdir(mode=0o700)
        (session/'fake-cookie').write_text('fixture')
        (session/'fake-cookie').chmod(0o600)
        old=base/'backups/existing'
        old.write_text('preserve')
        old_owner=old.stat().st_uid
        target=base/'not-config'
        target.write_text('outside')
        outside_owner=target.stat().st_uid
        (session/'external').symlink_to(target)
        env=dict(os.environ,PUID=str(uid),PGID=str(gid),UMASK='002',
                 CONFIG_PATH=str(base/'config'),BACKUP_PATH=str(base/'backups'),ARCHIVE_PATH=str(base/'archive'))
        command="""
import json,os,stat
from pathlib import Path
result={'uid':os.geteuid(),'gid':os.getegid(),'groups':os.getgroups(),'paths':[]}
for key in ('CONFIG_PATH','BACKUP_PATH','ARCHIVE_PATH'):
 path=Path(os.environ[key]); (path/'created').mkdir(); file=path/'created/file';file.write_text('new')
 result['paths'].append([file.stat().st_uid,file.stat().st_gid,stat.S_IMODE(file.stat().st_mode),stat.S_IMODE(file.parent.stat().st_mode)])
assert (Path(os.environ['CONFIG_PATH'])/'sessions/fake-cookie').read_text()=='fixture'
print(json.dumps(result))
"""
        result=subprocess.run([sys.executable,str(SCRIPT),sys.executable,'-c',command],env=env,text=True,capture_output=True)
        assert result.returncode==0,result.stderr
        data=json.loads(result.stdout)
        assert (data['uid'],data['gid'])==(uid,gid)
        assert data['paths']==[[uid,gid,0o664,0o775]]*3
        if os.geteuid()==0:
            assert data['groups']==[]
        assert (session/'fake-cookie').stat().st_uid==uid
        assert (session/'fake-cookie').stat().st_mode & 0o777==0o600
        assert old.stat().st_uid==old_owner and old.read_text()=='preserve'
        assert target.stat().st_uid==outside_owner


@pytest.mark.skipif(os.geteuid()!=0,reason='Privilege drop is exercised by the Docker pytest job')
def test_unwritable_volume_fails_after_drop_without_root_fallback():
    with tempfile.TemporaryDirectory(prefix='icloud-no-write-') as directory:
        base=Path(directory);base.chmod(0o755)
        for name in ('config','backups','archive'):
            (base/name).mkdir()
        (base/'backups').chmod(0o555)
        env=dict(os.environ,PUID='99',PGID='100',UMASK='002',CONFIG_PATH=str(base/'config'),BACKUP_PATH=str(base/'backups'),ARCHIVE_PATH=str(base/'archive'))
        result=subprocess.run([sys.executable,str(SCRIPT),sys.executable,'-c',"print('command-started')"],env=env,text=True,capture_output=True)
        assert result.returncode==1
        assert 'Container startup failed' in result.stderr
        assert 'command-started' not in result.stdout
        assert (base/'backups').stat().st_mode & 0o777==0o555


def test_config_migration_cannot_contain_backup_data():
    with pytest.raises(entrypoint.StartupError):
        entrypoint.data_paths({'CONFIG_PATH':'/data','BACKUP_PATH':'/data/photos','ARCHIVE_PATH':'/archive'})


def test_conflicting_nonroot_docker_user_fails_before_exec(monkeypatch, tmp_path):
    monkeypatch.setattr(entrypoint.os,'geteuid',lambda:1000)
    monkeypatch.setattr(entrypoint.os,'getegid',lambda:1000)
    calls=[]
    before=set(tmp_path.iterdir())
    monkeypatch.setattr(entrypoint.os,'execvpe',lambda *args:calls.append(args))
    assert entrypoint.main(['python','-c','pass'],{
        'PUID':'99','PGID':'100','CONFIG_PATH':str(tmp_path/'config'),
        'BACKUP_PATH':str(tmp_path/'backups'),'ARCHIVE_PATH':str(tmp_path/'archive'),
    })==1
    assert calls==[]
    assert set(tmp_path.iterdir())==before
