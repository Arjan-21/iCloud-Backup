"""Offline layout tests: no Apple mutations and no real downloads."""
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pyicloud.services.photos.constants import ObjectTypeEnum
from pyicloud.services.photos.service import PhotoAlbumFolder

from app.services import photo_layout as pl, backup_service as bs


class Album:
    object_type = ObjectTypeEnum.CONTAINER
    def __init__(self, identity='album', name='Holiday', parent=None, photos=()):
        self.id, self.name, self.parent_id = identity, name, parent
        self.photos = list(photos)
    def __iter__(self):
        return iter(self.photos)


class Folder(PhotoAlbumFolder):
    def __init__(self, identity, name, parent=None):
        self._record_id, self._name, self._parent_id = identity, name, parent
        self._obj_type = ObjectTypeEnum.CONTAINER


def photo(identity='asset', name='original.jpg', date=None):
    return SimpleNamespace(id=identity, filename=name, asset_date=date, created=None,
                           added_date=None, size=4)


def library(albums=(), photos=()):
    return SimpleNamespace(server_albums=Mock(return_value=list(albums)), all=list(photos))


@pytest.fixture
def download(monkeypatch):
    def write(asset, path, stats):
        path.write_bytes(b'data')
        stats['downloaded'] += 1
    mock = Mock(side_effect=write)
    monkeypatch.setattr(bs, '_download_photo', mock)
    monkeypatch.setattr(bs, '_photo_fingerprint', lambda p: 'fingerprint-' + p.id)
    return mock


def backup(lib, layout='albums', shared=False, dry_run=False, policy='keep', collision='error', combined=False, selected=None, unfiled=True, excluded=None):
    stats = dict.fromkeys(('downloaded', 'skipped', 'deleted', 'archived', 'errors'), 0)
    count = pl.backup(lib, 'dest', 'SharedSync-family' if shared else 'primary', layout,
                      shared, None, stats, dry_run, None, policy, bs.settings.archive_path, collision_policy=collision, combined=combined, selected_ids=selected, include_unfiled=unfiled, excluded_ids=excluded)
    stats['processed'] = count
    return stats


def files():
    return sorted(p.relative_to(bs.settings.backup_path).as_posix()
                  for p in bs.settings.backup_path.rglob('*') if p.is_file())


def test_nested_albums_make_independent_copies_and_keep_original_names(download):
    asset = photo()
    lib = library([Folder('folder', 'Trips'), Album('a', 'Sea', 'folder', [asset]),
                   Album('b', 'Favourites', photos=[asset])], [asset])
    result = backup(lib)
    assert result['downloaded'] == download.call_count == 2
    targets = [call.args[1] for call in download.call_args_list]
    assert any('albums/Trips/Sea/original.jpg' in str(p) for p in targets)
    assert targets[0].stat().st_ino != targets[1].stat().st_ino
    assert len(files()) == 2
    assert backup(lib)['skipped'] == 2
    assert download.call_count == 2


def test_new_album_is_discovered_next_run(download):
    asset = photo()
    lib = library([Album('a', 'First', photos=[asset])], [asset])
    backup(lib)
    lib.server_albums.return_value.append(Album('b', 'New', photos=[asset]))
    assert backup(lib)['downloaded'] == 1
    assert lib.server_albums.call_count == 2


@pytest.mark.parametrize('shared', [False, True])
@pytest.mark.parametrize('date,directory', [(None, 'unknown_date'), ('', 'unknown_date'), (datetime(2025, 1, 2), '2025')])
def test_years_are_separate_per_library(download, shared, date, directory):
    stats = backup(library(photos=[photo(date=date)]), 'years', shared=shared)
    assert stats['downloaded'] == 1
    expected = 'shared-SharedSync-family' if shared else 'personal'
    assert files() == [f'dest/photos/{expected}/years/{directory}/original.jpg']


def test_unsafe_duplicate_and_empty_album_names_remain_inside_root(download):
    albums = [Album('a', '../bad/name', photos=[photo('a', 'special:name.jpg')]),
              Album('b', '', photos=[photo('b')]), Album('c', 'same', photos=[photo('c')]),
              Album('d', 'same', photos=[photo('d')])]
    backup(library(albums))
    assert len(files()) == 4
    assert all('/albums/' in f and '..' not in Path(f).parts for f in files())
    assert not (bs.settings.backup_path.parent / 'escape.jpg').exists()


def test_empty_folders_and_unfiled_assets_are_preserved(download):
    backup(library([Folder('folder', 'Empty')], [photo()]))
    base = bs.settings.backup_path / 'dest/photos/personal/albums'
    assert (base / 'Empty').is_dir()
    assert (base / '_unfiled/original.jpg').is_file()


def test_dry_run_changes_neither_data_nor_manifest(download):
    before = list(bs.settings.config_path.iterdir())
    stats = backup(library([Album(photos=[photo()])]), dry_run=True)
    assert stats['downloaded'] == 1 and len(stats['preview']) == 1
    assert files() == []
    assert list(bs.settings.config_path.iterdir()) == before
    download.assert_not_called()


def test_layout_switch_preserves_previous_files_even_with_delete_policy(download):
    legacy = bs.settings.backup_path / 'dest/photos/Mediathek/old.jpg'
    legacy.parent.mkdir(parents=True)
    legacy.write_bytes(b'old')
    lib = library([Album(photos=[photo()])], [photo()])
    backup(lib, policy='delete')
    album_file = next(p for p in bs.settings.backup_path.rglob('original.jpg'))
    backup(lib, 'years', policy='delete')
    # First run after switching back is additive even if an album disappeared.
    backup(library(), policy='delete')
    assert legacy.read_bytes() == b'old' and album_file.exists()
    backup(library(), policy='delete')
    assert not album_file.exists() and legacy.exists()


def test_only_manifest_owned_files_are_reconciled(download):
    lib = library([Album(photos=[photo()])])
    backup(lib)
    owned = next(bs.settings.backup_path.rglob('original.jpg'))
    user_file = owned.parent / 'my-file.jpg'
    user_file.write_bytes(b'preserve')
    backup(library(), policy='delete')
    assert not owned.exists() and user_file.read_bytes() == b'preserve'


def test_failed_inventory_never_deletes_or_commits_manifest(download):
    backup(library([Album(photos=[photo()])]))
    state, _ = pl.state_paths('dest', 'primary:photos')
    state = state.with_name(state.stem + '-albums.json')
    original = state.read_bytes()
    broken = library()
    broken.server_albums.side_effect = RuntimeError('unavailable')
    with pytest.raises(RuntimeError):
        backup(broken, policy='delete')
    assert len(files()) == 1 and state.read_bytes() == original


def test_shared_albums_missing_requires_explicit_years_choice(download):
    with pytest.raises(ValueError, match='years'):
        backup(library(photos=[photo()]), shared=True)
    assert files() == []
    assert backup(library(photos=[photo()]), 'years', shared=True)['downloaded'] == 1


def test_shared_album_inventory_uses_selected_library(download):
    lib = library([Album(photos=[photo()])])
    assert backup(lib, shared=True)['downloaded'] == 1
    lib.server_albums.assert_called_once_with(max_records=10000)
    assert '/shared-SharedSync-family/' in '/' + files()[0]


def test_preexisting_file_and_name_collisions_do_not_overwrite(download):
    root = bs.settings.backup_path / 'dest/photos/personal/albums/Holiday'
    root.mkdir(parents=True)
    existing = root / 'original.jpg'
    existing.write_bytes(b'precious')
    lib = library([Album(photos=[photo('a'), photo('b')])])
    with pytest.raises(ValueError, match='Filename conflict'):
        backup(lib)
    assert existing.read_bytes() == b'precious'
    backup(lib, collision='suffix')
    assert len(files()) == 3 and existing.read_bytes() == b'precious'
    assert backup(lib, collision='suffix')['skipped'] == 2


def test_symlink_escape_is_rejected(download, tmp_path):
    root = bs.settings.backup_path / 'dest'
    root.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError):
        backup(library([Album(photos=[photo()])]))
    download.assert_not_called()


def test_broken_parent_or_cycle_does_not_flatten_album(download):
    with pytest.raises(ValueError, match='metadata'):
        backup(library([Album(parent='missing', photos=[photo()])]))
    with pytest.raises(ValueError, match='metadata'):
        backup(library([Folder('a', 'A', 'b'), Folder('b', 'B', 'a')]))


def test_corrupt_manifest_fails_closed(download):
    backup(library([Album(photos=[photo()])]))
    state, _ = pl.state_paths('dest', 'primary:photos')
    state = state.with_name(state.stem + '-albums.json')
    state.write_text('{broken')
    with pytest.raises(ValueError):
        backup(library(), policy='delete')
    assert len(files()) == 1


def test_archive_policy_only_moves_owned_files(download):
    backup(library([Album(photos=[photo()])]))
    backup(library(), policy='archive')
    assert not files()
    archives = list(bs.settings.archive_path.rglob('original.jpg'))
    assert len(archives) == 1
    assert archives[0].read_bytes() == b'data'


def test_failed_download_preserves_existing_files_and_manifest(download, monkeypatch):
    lib = library([Album(photos=[photo()])])
    backup(lib)
    state, _ = pl.state_paths('dest', 'primary:photos')
    state = state.with_name(state.stem + '-albums.json')
    original = state.read_bytes()
    lib.server_albums.return_value[0].photos.append(photo('new', 'new.jpg'))
    def failure(asset, path, stats):
        stats['errors'] += 1
    monkeypatch.setattr(bs, '_download_photo', failure)
    with pytest.raises(ValueError):
        backup(lib, policy='delete')
    assert state.read_bytes() == original
    assert len(files()) == 1


def test_stats_include_new_photo_layouts(download):
    backup(library([Album(photos=[photo()])]))
    stats = bs.get_backup_storage_stats('dest')
    assert stats['photos'] == {'count': 1, 'size_bytes': 4}


def test_unsafe_original_filename_fails_without_renaming(download):
    with pytest.raises(ValueError, match='unsafe'):
        backup(library([Album(photos=[photo(name='../escape.jpg')])]))
    assert files() == []
    download.assert_not_called()


@pytest.mark.parametrize('shared', [False, True])
@pytest.mark.parametrize('date,suffix', [(datetime(2025, 10, 2), '2025/10'), (None, 'unknown_date'), ('', 'unknown_date')])
def test_year_month_layout_is_independent_and_preserves_dates(download, shared, date, suffix):
    stats = backup(library(photos=[photo(date=date)]), 'months', shared=shared)
    expected = 'shared-SharedSync-family' if shared else 'personal'
    assert stats['downloaded'] == 1
    assert files() == [f'dest/photos/{expected}/months/{suffix}/original.jpg']


def test_year_month_layout_is_an_explicit_saved_choice():
    from app.schemas import BackupConfigCreate
    config = BackupConfigCreate(photos_personal_layout='months', photos_shared_layout='years')
    assert config.photos_personal_layout == 'months'
    assert config.photos_shared_layout == 'years'


@pytest.mark.parametrize('layout,suffix', [('years','2025'), ('months','2025/10'), ('dates','2025/10/02')])
def test_combined_libraries_use_destination_photos_without_library_wrappers(download, layout, suffix):
    own = library(photos=[photo('own', 'own.jpg', datetime(2025,10,2))])
    shared = library(photos=[photo('shared', 'shared.jpg', datetime(2025,10,2))])
    backup(own, layout, combined=True)
    backup(shared, layout, shared=True, combined=True)
    assert files() == [f'dest/photos/{suffix}/own.jpg', f'dest/photos/{suffix}/shared.jpg']


def test_combined_reconciliation_cannot_delete_other_library_or_existing_folders(download):
    root = bs.settings.backup_path / 'dest/photos'
    old = root / 'mediathek/2020/keep.jpg'
    old.parent.mkdir(parents=True)
    old.write_bytes(b'old')
    own = library(photos=[photo('own', 'own.jpg')])
    shared = library(photos=[photo('shared', 'shared.jpg')])
    backup(own, 'months', combined=True)
    backup(shared, 'months', shared=True, combined=True)
    backup(library(), 'months', combined=True, policy='delete')
    assert not (root/'unknown_date/own.jpg').exists()
    assert (root/'unknown_date/shared.jpg').read_bytes() == b'data'
    assert old.read_bytes() == b'old'


def test_combined_collisions_fail_safe_or_use_explicit_library_specific_suffix(download):
    own = library(photos=[photo('same-id')])
    shared = library(photos=[photo('same-id')])
    backup(own, 'years', combined=True)
    with pytest.raises(ValueError, match='Filename conflict'):
        backup(shared, 'years', shared=True, combined=True)
    backup(shared, 'years', shared=True, combined=True, collision='suffix')
    assert len(files()) == 2
    assert backup(shared, 'years', shared=True, combined=True, collision='suffix')['skipped'] == 1
    backup(library(), 'years', shared=True, combined=True, policy='delete')
    assert files() == ['dest/photos/unknown_date/original.jpg']


def test_switching_separated_combined_and_back_is_additive(download):
    own = library(photos=[photo()])
    backup(own, 'years', combined=True)
    backup(own, 'years')
    backup(library(), 'years', combined=True, policy='delete')
    assert len(files()) == 2


def test_combined_album_same_names_keep_standalone_files(download):
    own = library([Album('a','Holiday',photos=[photo('a','own.jpg')])])
    shared = library([Album('b','Holiday',photos=[photo('b','shared.jpg')])])
    backup(own, combined=True)
    backup(shared, shared=True, combined=True)
    assert files() == ['dest/photos/Holiday/own.jpg', 'dest/photos/Holiday/shared.jpg']


def test_combined_preview_is_non_mutating_and_shows_actual_root(download):
    stats = backup(library(photos=[photo()]), 'months', combined=True, dry_run=True)
    assert stats['preview'] == ['dest/photos/unknown_date/original.jpg']
    assert not files()
    download.assert_not_called()


class SelectedLibrary:
    def __init__(self, albums):
        self.server_albums = Mock(return_value=albums)

    @property
    def all(self):
        raise AssertionError('Manual selection must not read the full library')


def test_manual_selection_never_downloads_unselected_or_unfiled_photos(download):
    selected = Album('chosen', 'Holiday', photos=[photo()])
    recent = Album('recent', 'Recent', photos=[photo()])
    lib = SelectedLibrary([Folder('folder', 'Empty'), selected, recent])
    result = backup(lib, selected=['chosen'])
    assert result['downloaded'] == download.call_count == 1
    assert files() == ['dest/photos/personal/albums/Holiday/original.jpg']
    # Album names are not an exclusion rule: a real album named Recent is selectable.
    backup(lib, selected=['recent'])
    assert len(files()) == 2


def test_empty_manual_selection_is_not_all_and_never_reconciles(download):
    backup(library([Album(photos=[photo()])]))
    lib = SelectedLibrary([])
    lib.server_albums.side_effect = AssertionError('No inventory needed')
    assert backup(lib, selected=[], policy='delete')['processed'] == 0
    assert backup(lib, selected=[], policy='delete')['processed'] == 0
    assert len(files()) == 1
    lib.server_albums.assert_not_called()


def test_missing_selected_album_fails_without_fallback_or_deletion(download):
    backup(library([Album(photos=[photo()])]))
    original = files()
    with pytest.raises(ValueError, match='Selected album metadata'):
        backup(SelectedLibrary([]), selected=['album'], policy='delete')
    assert files() == original
    assert download.call_count == 1


def test_deselected_album_stays_local_across_repeated_delete_policy_runs(download):
    lib = library([Album('a', 'First', photos=[photo('a')]),
                   Album('b', 'Second', photos=[photo('b')])])
    backup(lib)
    for _ in range(2):
        backup(lib, selected=['a'], policy='delete')
    assert len(files()) == 2
    # Deletion inside the selected album still follows the configured policy.
    lib.server_albums.return_value[0].photos.clear()
    backup(lib, selected=['a'], policy='delete')
    assert files() == ['dest/photos/personal/albums/Second/original.jpg']


def test_disable_unfiled_preserves_old_files_without_full_library_query(download):
    backup(library(photos=[photo()]))
    lib = SelectedLibrary([])
    for _ in range(2):
        backup(lib, unfiled=False, policy='delete')
    assert files() == ['dest/photos/personal/albums/_unfiled/original.jpg']


def test_legacy_manifest_without_album_ids_is_preserved_in_manual_mode(download):
    import json
    backup(library([Album(photos=[photo()])]))
    state, _ = pl.state_paths('dest', 'primary:photos')
    state = state.with_name(state.stem + '-albums.json')
    data = json.loads(state.read_text())
    for record in data['files'].values():
        record.pop('album_id')
    state.write_text(json.dumps(data))
    for _ in range(2):
        backup(library([Album('other', 'Other')]), selected=['other'], policy='delete')
    assert len(files()) == 1


def test_virtual_collections_are_not_selectable_container_albums(download):
    virtual = Album('virtual', 'Recent', photos=[photo()])
    virtual.object_type = ObjectTypeEnum.ALL
    lib = library([virtual, Album('real', 'Real', photos=[photo()])])
    assert [a.id for a, _ in pl.album_inventory(lib, False)] == ['real']
    with pytest.raises(ValueError, match='Selected album metadata'):
        backup(lib, selected=['virtual'])
    download.assert_not_called()


def test_selection_dry_run_uses_only_chosen_album_without_writing(download):
    stats = backup(SelectedLibrary([Album(photos=[photo()])]), selected=['album'], dry_run=True)
    assert stats['preview'] == ['dest/photos/personal/albums/Holiday/original.jpg']
    assert not files()
    download.assert_not_called()


def test_former_dev_root_manifest_cannot_claim_files_inside_photos(download):
    """An old dev manifest must not authorize overwriting the new destination."""
    identity = pl.digest('album\0asset')
    state, _ = pl.state_paths('dest', 'primary')
    state = state.with_name(state.stem + '-albums.json')
    pl.write_json(state, {'version': 1, 'files': {
        identity: {'path':'Holiday/original.jpg', 'fingerprint':'old', 'album_id':'album'},
    }})
    old = bs.settings.backup_path / 'dest/photos-v2/personal/albums/Holiday/original.jpg'
    old.parent.mkdir(parents=True)
    old.write_bytes(b'old')
    existing = bs.settings.backup_path / 'dest/photos/personal/albums/Holiday/original.jpg'
    existing.parent.mkdir(parents=True)
    existing.write_bytes(b'precious')
    with pytest.raises(ValueError, match='Filename conflict'):
        backup(library([Album(photos=[photo()])]), policy='delete')
    assert existing.read_bytes() == b'precious'
    assert old.read_bytes() == b'old'
    download.assert_not_called()



def test_automatic_selection_adds_new_albums_and_keeps_id_exclusions(download):
    own = Album('own', 'Holiday', photos=[photo('own', 'own.jpg')])
    excluded = Album('skip', 'Recent', photos=[photo('skip', 'skip.jpg')])
    lib = SelectedLibrary([own, excluded])
    assert backup(lib, excluded=['skip'])['downloaded'] == 1
    excluded.name = 'Renamed collection'
    lib.server_albums.return_value.append(Album('new', 'New album', photos=[photo('new', 'new.jpg')]))
    result = backup(lib, excluded=['skip'])
    assert result['downloaded'] == 1 and result['skipped'] == 1
    assert files() == ['dest/photos/personal/albums/Holiday/own.jpg',
                       'dest/photos/personal/albums/New album/new.jpg']
    assert download.call_count == 2


@pytest.mark.parametrize('policy', ['delete', 'archive'])
def test_excluded_albums_and_unfiled_are_preserved_on_later_runs(download, policy):
    lib = library([Album('a', 'First', photos=[photo('a', 'a.jpg')]),
                   Album('b', 'Second', photos=[photo('b', 'b.jpg')])], [photo('u', 'u.jpg')])
    backup(lib)
    original = files()
    for _ in range(2):
        backup(lib, excluded=['b'], policy=policy)
    assert files() == original
    assert not list(bs.settings.archive_path.rglob('*.jpg'))
    # Deletion inside a still-included album follows the explicit policy.
    lib.server_albums.return_value[0].photos.clear()
    backup(lib, excluded=['b'], policy=policy)
    assert files() == ['dest/photos/personal/albums/Second/b.jpg',
                       'dest/photos/personal/albums/_unfiled/u.jpg']


def test_exclusions_survive_temporary_absence_and_same_id_return(download):
    lib = SelectedLibrary([Album('a', 'Included', photos=[photo('a')])])
    backup(lib, excluded=['missing'])
    lib.server_albums.return_value.append(Album('missing', 'Returned', photos=[photo('missing')]))
    backup(lib, excluded=['missing'])
    assert len(files()) == download.call_count == 1


def test_automatic_exclusions_apply_to_preview_without_downloads(download):
    lib = SelectedLibrary([Album('a', 'Included', photos=[photo('a')]),
                           Album('b', 'Excluded', photos=[photo('b')])])
    stats = backup(lib, excluded=['b'], dry_run=True)
    assert stats['preview'] == ['dest/photos/personal/albums/Included/original.jpg']
    assert not files()
    download.assert_not_called()
