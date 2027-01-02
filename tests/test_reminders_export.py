"""Reminders snapshots preserve routing, groups and safe failure behavior."""
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pyicloud.services.reminders.models import Reminder, RemindersList
from app.services import icloud_service as cloud, backup_service as bs


def test_scoped_reminder_reads_skip_groups_and_deleted_lists(monkeypatch):
    group=RemindersList(id='group',title='Group',is_group=True)
    gone=RemindersList(id='gone',title='Gone',deleted=True)
    own=RemindersList(id='list',title='Tasks')
    shared=RemindersList(id='list',title='Tasks',scope='shared',zone_owner='owner')
    def read(item,include_completed):
        assert include_completed
        assert item is own or item is shared
        return SimpleNamespace(reminders=[Reminder(id='r',list_id='list',title='Task',completed=True,scope=item.scope,zone_owner=item.zone_owner)])
    service=SimpleNamespace(lists=lambda:iter([group,gone,own,shared]),list_reminders=Mock(side_effect=read))
    monkeypatch.setattr(cloud,'get_session',lambda _:SimpleNamespace(reminders=service))
    data=cloud.get_reminders('a')
    assert len(data['lists'])==3 and len(data['reminders'])==2
    assert service.list_reminders.call_count==2
    assert all(rem['completed'] for rem in data['reminders'])
    assert {rem['scope'] for rem in data['reminders']}=={'private','shared'}


def snapshot():
    return {'lists':[{'id':'a','title':'Tasks'},{'id':'b','title':'Tasks '},{'id':'c','title':'reminders'}],
            'reminders':[{'id':'r','list_id':'b','title':'Buy','completed':True}]}


def test_export_collision_names_reserved_dump_and_repeat_run(monkeypatch):
    data=snapshot()
    monkeypatch.setattr(cloud,'get_reminders',lambda *args,**kwargs:data)
    result=bs.run_reminders_backup('a','dest')
    root=bs.settings.backup_path/'dest/reminders'
    files=list(root.glob('*.json'))
    assert result['downloaded']==4 and len(files)==4
    assert json.loads((root/'reminders.json').read_text())==data
    per_lists=[json.loads(path.read_text()) for path in files if path.name!='reminders.json']
    assert sorted(item['list']['id'] for item in per_lists)==['a','b','c']
    assert next(item for item in per_lists if item['list']['id']=='b')['reminders'][0]['title']=='Buy'
    assert bs.run_reminders_backup('a','dest')['skipped']==4
    unrelated=root/'my-notes.txt';unrelated.write_text('keep')
    assert bs.run_reminders_backup('a','dest')['errors']==0
    assert unrelated.read_text()=='keep'


def test_failed_fetch_retries_in_orchestrator_and_exports_after_recovery(monkeypatch):
    calls=[]
    def fetch(*args,**kwargs):
        calls.append(True)
        return None if len(calls)==1 else snapshot()
    monkeypatch.setattr(cloud,'get_reminders',fetch)
    monkeypatch.setattr(cloud,'check_connection',lambda _: {'valid':True})
    monkeypatch.setattr(bs,'_DEFERRED_RETRY_MIN_DELAY',0)
    result=bs.run_backup('a',backup_reminders=True,destination='dest')
    assert result['success'],result
    assert len(calls)==2
    assert (bs.settings.backup_path/'dest/reminders/reminders.json').is_file()


def test_failed_fetch_and_incomplete_snapshot_preserve_previous_exports(monkeypatch):
    monkeypatch.setattr(cloud,'get_reminders',lambda *args,**kwargs:snapshot())
    bs.run_reminders_backup('a','dest')
    root=bs.settings.backup_path/'dest/reminders'
    previous={path.name:path.read_bytes() for path in root.iterdir()}
    monkeypatch.setattr(cloud,'get_reminders',lambda *args,**kwargs:None)
    assert bs.run_reminders_backup('a','dest')['unavailable']
    bad={'lists':[],'reminders':[{'id':'r','list_id':'unknown'}]}
    monkeypatch.setattr(cloud,'get_reminders',lambda *args,**kwargs:bad)
    with pytest.raises(ValueError,match='incomplete'):
        bs.run_reminders_backup('a','dest')
    assert {path.name:path.read_bytes() for path in root.iterdir()}==previous


def test_incomplete_shared_discovery_does_not_become_empty_success(monkeypatch):
    service=SimpleNamespace(lists=lambda:iter([]),_discovery_order=2,_committed_discovery_order=1)
    monkeypatch.setattr(cloud,'get_session',lambda _:SimpleNamespace(reminders=service))
    info={}
    assert cloud.get_reminders('a',failure_info=info) is None
    assert 'incomplete' in info['cause']


def test_shared_and_private_same_list_id_are_not_mixed(monkeypatch):
    data={'lists':[{'id':'same','title':'Own','scope':'private'},
                   {'id':'same','title':'Shared','scope':'shared','zone_owner':'owner'}],
          'reminders':[{'id':'r','list_id':'same','title':'Own task','scope':'private'},
                       {'id':'r','list_id':'same','title':'Shared task','scope':'shared','zone_owner':'owner'}]}
    monkeypatch.setattr(cloud,'get_reminders',lambda *args,**kwargs:data)
    bs.run_reminders_backup('a','dest')
    root=bs.settings.backup_path/'dest/reminders'
    assert json.loads((root/'Own.json').read_text())['reminders'][0]['title']=='Own task'
    assert json.loads((root/'Shared.json').read_text())['reminders'][0]['title']=='Shared task'


def test_failed_staged_write_preserves_old_files_and_manifest(monkeypatch):
    data=snapshot()
    monkeypatch.setattr(cloud,'get_reminders',lambda *args,**kwargs:data)
    bs.run_reminders_backup('a','dest')
    root=bs.settings.backup_path/'dest/reminders'
    before={path.name:path.read_bytes() for path in root.iterdir()}
    state=next(bs.settings.config_path.glob('.reminders-export-*'))
    previous=state.read_bytes()
    data['reminders'][0]['title']='Changed task'
    from pathlib import Path
    original=Path.replace
    def fail(source,target):
        if source.name.startswith('.reminders-') and source.suffix=='.tmp':
            raise OSError('fixture write failure')
        return original(source,target)
    monkeypatch.setattr(Path,'replace',fail)
    with pytest.raises(OSError):
        bs.run_reminders_backup('a','dest')
    assert {path.name:path.read_bytes() for path in root.iterdir()}==before
    assert state.read_bytes()==previous


@pytest.mark.parametrize('kind',['login','2fa','2sa'])
def test_reminders_authentication_failures_are_not_swallowed(monkeypatch,kind):
    from pyicloud.exceptions import PyiCloudFailedLoginException,PyiCloud2FARequiredException,PyiCloud2SARequiredException
    errors={'login':PyiCloudFailedLoginException('fixture'),
            '2fa':PyiCloud2FARequiredException('fixture',None),
            '2sa':PyiCloud2SARequiredException('fixture')}
    def fail(_):
        raise errors[kind]
    monkeypatch.setattr(cloud,'get_session',fail)
    with pytest.raises(type(errors[kind])):
        cloud.get_reminders('a')
