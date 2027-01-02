"""ADP service failures are not Apple sign-in failures; UI reads are local."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pyicloud.exceptions import PyiCloudAPIResponseException

from app import config_store
from app.services import backup_service as bs, icloud_service as service
from app.schemas import BackupConfigCreate, BackupConfigResponse




def test_normal_session_check_never_opens_drive(monkeypatch):
    class Api:
        requires_2fa = requires_2sa = False
        is_trusted_session = True
        @property
        def drive(self):
            raise AssertionError('No PCS request in an authentication check')
    monkeypatch.setattr(service, '_sessions', {})
    monkeypatch.setattr(service, 'PyiCloudService', lambda **kwargs: Api())
    assert service.check_connection('account@example.test')['valid']


def test_drive_failure_does_not_prevent_photos_backup(monkeypatch):
    monkeypatch.setattr(service, '_sessions', {})
    monkeypatch.setattr(service, 'PyiCloudService', lambda **kwargs: SimpleNamespace(
        is_trusted_session=True, requires_2fa=False, requires_2sa=False))
    monkeypatch.setattr(bs, '_DEFERRED_RETRY_MIN_DELAY', 0)
    monkeypatch.setattr(bs, 'run_drive_backup', Mock(side_effect=PyiCloudAPIResponseException('Unable to request PCS access!', None)))
    photos = Mock(return_value={'downloaded': 1, 'skipped': 0, 'errors': 0})
    monkeypatch.setattr(bs, 'run_photos_backup', photos)
    result = bs.run_backup('account@example.test', backup_drive=True, drive_folders=['Huis'], backup_photos=True)
    photos.assert_called_once()
    assert result['photos_stats']['downloaded'] == 1
    assert result['success'] is False
    assert not result.get('auth_expired')


@pytest.mark.parametrize('known_owner', [None, '_me'])
def test_shared_folder_is_attempted_even_without_ownership_metadata(monkeypatch, known_owner):
    node = SimpleNamespace(type='folder', data={'shareID': {'zoneID': {'ownerRecordName': '_other'}}})
    monkeypatch.setattr(service, 'get_session', lambda _: SimpleNamespace(drive={'Huis': node}))
    monkeypatch.setattr(service, 'get_user_record', lambda _: known_owner)
    walk = Mock(return_value=[])
    monkeypatch.setattr(bs, '_walk_remote', walk)
    stats = bs.sync_drive_folder('account@example.test', 'Huis', bs.settings.backup_path, 'dest')
    assert stats['errors'] == 0
    walk.assert_called_once()


def test_real_drive_denial_is_reported_as_error_not_empty_success(monkeypatch):
    class Drive:
        def __getitem__(self, _):
            raise PyiCloudAPIResponseException('PCS denied', 403)
    monkeypatch.setattr(service, 'get_session', lambda _: SimpleNamespace(drive=Drive()))
    assert bs.sync_drive_folder('account@example.test', 'Huis', bs.settings.backup_path, 'dest')['errors'] == 1


def test_shared_all_selection_does_not_expand_on_upgrade(monkeypatch):
    monkeypatch.setattr(service, 'get_drive_folders', lambda _: [
        {'name': 'Mine', 'type': 'folder'},
        {'name': 'Huis', 'type': 'folder', 'shared_not_owned': True}])
    assert bs._resolve_drive_folders('a', ['__ALL__']) == ['Mine']
    assert bs._resolve_drive_folders('a', ['Huis']) == ['Huis']


def test_layout_defaults_and_persistence(monkeypatch, tmp_path):
    monkeypatch.setattr(config_store, '_CONFIG_FILE', tmp_path / 'config.yaml')
    config_store.add_account('account@example.test')
    default = BackupConfigCreate()
    assert default.photos_personal_layout == default.photos_shared_layout == 'legacy'
    values = BackupConfigCreate(photos_personal_layout='albums', photos_shared_layout='years').model_dump()
    config_store.save_backup_config('account@example.test', values)
    stored = BackupConfigResponse(**config_store.get_backup_config('account@example.test'))
    assert stored.photos_personal_layout == 'albums' and stored.photos_shared_layout == 'years'


def test_library_layouts_are_passed_independently(monkeypatch):
    own = SimpleNamespace(all=[])
    shared = SimpleNamespace(all=[])
    photos = SimpleNamespace(_get_root_library=lambda: own)
    monkeypatch.setattr(service, 'get_session', lambda _: object())
    monkeypatch.setattr(bs, '_get_photos_service', lambda *args: photos)
    monkeypatch.setattr(bs, '_open_shared_photo_library', lambda *args: shared)
    from app.services import photo_layout
    run = Mock(return_value=0)
    monkeypatch.setattr(photo_layout, 'backup', run)
    result = bs.run_photos_backup('account@example.test', 'dest', include_family=True,
                                  shared_library_id='SharedSync-family',
                                  photos_personal_layout='albums', photos_shared_layout='years')
    assert result['errors'] == 0
    assert run.call_args_list[0].args[0] is own
    assert run.call_args_list[0].args[3] == 'albums'
    assert run.call_args_list[1].args[0] is shared
    assert run.call_args_list[1].args[3] == 'years'


def test_error_diagnostics_do_not_log_sensitive_response_data():
    error = PyiCloudAPIResponseException('https://secret.test/token?password=hidden', 403)
    error.response = SimpleNamespace(status_code=403, url='https://secret.test/signed?token=hidden', text='cookies=tokens')
    result = bs._describe_icloud_error(error)
    assert '403' in result
    assert not any(word in result for word in ('secret.test', 'hidden', 'cookies=tokens'))


@pytest.mark.asyncio
async def test_preview_uses_copied_credentials_and_saved_layouts(monkeypatch, tmp_path):
    from app.routers import backup as route
    monkeypatch.setattr(config_store, '_CONFIG_FILE', tmp_path / 'config.yaml')
    config_store.add_account('preview@example.test', status='authenticated')
    config_store.save_backup_config('preview@example.test', {
        'backup_photos': True, 'photos_personal_layout': 'albums', 'photos_shared_layout': 'years'})
    isolated_api = object()
    monkeypatch.setattr(service, '_read_session_query', lambda account, query: query(isolated_api))
    run = Mock(return_value={'errors': 0})
    monkeypatch.setattr(bs, 'run_photos_backup', run)
    assert await route.preview_photos('preview@example.test') == {'errors': 0, 'dry_run': True}
    kwargs = run.call_args.kwargs
    assert kwargs['api_override'] is isolated_api and kwargs['dry_run'] is True
    assert kwargs['photos_personal_layout'] == 'albums' and kwargs['photos_shared_layout'] == 'years'


def test_installed_pyicloud_exposes_required_scoped_album_hooks():
    import inspect
    from pyicloud.services.photos.service import PhotoLibrary, PhotosService
    assert hasattr(PhotosService, '_get_root_library')
    assert 'max_records' in inspect.signature(PhotoLibrary.server_albums).parameters


def test_ownership_warning_does_not_hide_shared_folder(monkeypatch):
    class Drive(dict):
        def dir(self):
            return list(self)
    api = SimpleNamespace(drive=Drive(Huis=SimpleNamespace(
        data={'shareID': {'zoneID': {'ownerRecordName': '_other'}}}, type='folder', size=0)))
    monkeypatch.setattr(service, '_fetch_cloudkit_owner', lambda _: None)
    monkeypatch.setattr(service, '_user_records', {})
    result = service._drive_folders('a@example.test', api)
    assert result[0]['name'] == 'Huis'
    assert result[0]['ownership_unknown'] is True
    page = Path('app/templates/account_detail.html').read_text()
    assert ':disabled="selectAllDrive || folder.shared_not_owned"' not in page


def test_combined_layout_is_explicit_and_requires_matching_settings():
    assert not BackupConfigCreate().photos_combine_libraries
    config = BackupConfigCreate(photos_combine_libraries=True, photos_personal_layout='months', photos_shared_layout='months')
    assert config.photos_combine_libraries
    with pytest.raises(ValueError, match='identical'):
        BackupConfigCreate(photos_combine_libraries=True, photos_personal_layout='months', photos_shared_layout='years')


def test_combined_invalid_direct_run_fails_before_apple_access(monkeypatch):
    factory = Mock(side_effect=AssertionError('No Apple access'))
    monkeypatch.setattr(service, 'get_session', factory)
    with pytest.raises(ValueError, match='identical'):
        bs.run_photos_backup('account@example.test', 'dest', photos_combine_libraries=True,
                             photos_personal_layout='months', photos_shared_layout='years')
    factory.assert_not_called()


def test_ui_language_does_not_change_legacy_photo_directories(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, 'ui_language','en')
    monkeypatch.setattr(service, 'get_session',lambda _: SimpleNamespace(photos=SimpleNamespace(all=[])))
    run = Mock(return_value=(0,set()))
    monkeypatch.setattr(bs,'_backup_photo_library',run)
    bs.run_photos_backup('account@example.test','dest')
    assert run.call_args.args[2].name == 'Mediathek'


def test_combined_legacy_uses_common_date_tree_not_german_wrappers(monkeypatch):
    own = SimpleNamespace(all=[])
    shared = SimpleNamespace(all=[])
    photos = SimpleNamespace(_get_root_library=lambda: own)
    monkeypatch.setattr(service, 'get_session',lambda _: SimpleNamespace(photos=photos))
    monkeypatch.setattr(bs,'_open_shared_photo_library',lambda *args:shared)
    from app.services import photo_layout
    run = Mock(return_value=0)
    monkeypatch.setattr(photo_layout,'backup',run)
    result=bs.run_photos_backup('account@example.test','dest',include_family=True,
                                shared_library_id='SharedSync-family',photos_combine_libraries=True)
    assert result['errors']==0
    assert len(run.call_args_list)==2
    for call in run.call_args_list:
        assert call.args[3]=='dates' and call.kwargs['combined'] is True
