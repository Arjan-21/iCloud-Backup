"""Photo album discovery and saved selection are scoped and fail closed."""
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app import config_store
from app.routers import accounts
from app.schemas import BackupConfigCreate, BackupConfigResponse
from app.services import backup_service as bs, photo_layout
from tests.test_photo_layout import Album, Folder, library


@pytest.mark.parametrize('scope', ['primary', 'shared'])
@pytest.mark.asyncio
async def test_album_endpoint_uses_copied_session_and_requested_library(monkeypatch, scope):
    own = library([Album('own', 'Own')])
    shared = library([Folder('folder', 'Trips'), Album('shared', 'Holiday', 'folder')])
    root = Mock(return_value=own)
    photos = SimpleNamespace(_get_root_library=root)
    resolve = Mock(return_value=shared)
    monkeypatch.setattr(bs, '_open_shared_photo_library', resolve)
    monkeypatch.setattr(config_store, 'get_account', lambda _: {'status': 'authenticated'})
    loop_thread = threading.get_ident()

    def read_session(account, query):
        assert account == 'a@b.c'
        assert threading.get_ident() != loop_thread
        return query(SimpleNamespace(photos=photos))

    monkeypatch.setattr(accounts.icloud_service, '_read_session_query', read_session)
    app = FastAPI()
    app.include_router(accounts.router)
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        response = await client.get('/api/accounts/a@b.c/photo-albums', params={
            'library': scope, 'shared_library_id': 'SharedSync-family',
        })
    assert response.status_code == 200
    if scope == 'primary':
        assert response.json() == [{'id':'own', 'name':'Own', 'path':'Own'}]
        resolve.assert_not_called()
        root.assert_called_once()
    else:
        assert response.json() == [{'id':'shared', 'name':'Holiday', 'path':'Trips/Holiday'}]
        resolve.assert_called_once_with(photos, 'SharedSync-family', 'a@b.c')
        root.assert_not_called()


@pytest.mark.asyncio
async def test_album_endpoint_failure_never_returns_empty_success(monkeypatch):
    monkeypatch.setattr(config_store, 'get_account', lambda _: {'status': 'authenticated'})
    monkeypatch.setattr(accounts.icloud_service, '_read_session_query', Mock(side_effect=RuntimeError('denied')))
    app = FastAPI()
    app.include_router(accounts.router)
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        response = await client.get('/api/accounts/a@b.c/photo-albums')
    assert response.status_code == 503
    assert response.json() == {'detail': accounts.t('backup.selected_albums_unavailable')}


def test_saved_album_configuration_roundtrip_preserves_none_empty_and_independent_choices(tmp_path, monkeypatch):
    monkeypatch.setattr(config_store, '_CONFIG_FILE', tmp_path / 'config.yaml')
    config_store.add_account('a@b.c', status='authenticated')
    for personal in (None, [], ['own']):
        request = BackupConfigCreate(
            photos_personal_layout='albums', photos_shared_layout='albums',
            photos_personal_album_ids=personal, photos_shared_album_ids=['shared'],
            photos_personal_excluded_album_ids=['excluded'], photos_shared_excluded_album_ids=[],
            photos_personal_unfiled=False, photos_shared_unfiled=True,
        )
        config_store.save_backup_config('a@b.c', request.model_dump())
        saved = BackupConfigResponse(**config_store.get_backup_config('a@b.c'))
        assert saved.photos_personal_album_ids == personal
        assert saved.photos_shared_album_ids == ['shared']
        assert saved.photos_personal_excluded_album_ids == ['excluded']
        assert saved.photos_shared_excluded_album_ids == []
        assert saved.photos_personal_unfiled is False
        assert saved.photos_shared_unfiled is True


def test_backup_runner_keeps_personal_and_shared_selections_separate(monkeypatch):
    own, shared = object(), object()
    photos = SimpleNamespace(_get_root_library=lambda: own)
    monkeypatch.setattr(bs.icloud_service, 'check_connection', lambda _: {'valid': True})
    monkeypatch.setattr(bs.icloud_service, 'get_session', lambda _: SimpleNamespace(photos=photos))
    monkeypatch.setattr(bs, '_open_shared_photo_library', lambda *args: shared)
    calls = []

    def run(source, *args, **kwargs):
        calls.append((source, kwargs['selected_ids'], kwargs['include_unfiled'], kwargs['excluded_ids']))
        return 0

    monkeypatch.setattr(photo_layout, 'backup', run)
    result = bs.run_backup(
        'a@b.c', backup_photos=True, photos_include_family=True,
        shared_library_id='SharedSync-family', destination='dest',
        photos_personal_layout='albums', photos_shared_layout='albums',
        photos_personal_album_ids=None, photos_shared_album_ids=[],
        photos_personal_excluded_album_ids=['skip'], photos_shared_excluded_album_ids=[],
        photos_personal_unfiled=False, photos_shared_unfiled=True,
    )
    assert result['success'], result
    assert calls == [(own, None, False, ['skip']), (shared, [], True, [])]
