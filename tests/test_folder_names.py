"""Trim trailing whitespace locally without changing Apple lookup keys."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from app.services import backup_service as bs, photo_layout as pl
from tests.test_drive_listing_failure import Folder, File
from tests.test_photo_layout import Album, library, photo, download


def test_photo_album_trailing_spaces_do_not_get_hash_suffix(download):
    stats=dict.fromkeys(('downloaded','skipped','deleted','archived','errors'),0)
    pl.backup(library([Album('a','Holiday  ',photos=[photo()])]),'dest','primary','albums',False,None,stats,False,None,'keep',bs.settings.archive_path)
    assert (bs.settings.backup_path/'dest/photos/personal/albums/Holiday/original.jpg').is_file()
    assert pl.component('Zomer 🌞\u00a0')=='Zomer 🌞'


def test_photo_real_name_collisions_keep_distinct_album_ids():
    paths=pl.album_inventory(library([Album('a','Trips'),Album('b','Trips ')]),False)
    assert len({str(path) for _,path in paths})==2
    assert all(str(path).startswith('Trips--') for _,path in paths)


def test_drive_trims_nested_folders_but_looks_up_original_names(monkeypatch):
    leaf=File()
    nested=Folder({'original.jpg':leaf})
    root=Folder({'Nested  ':nested})
    monkeypatch.setattr(bs.icloud_service,'get_session',lambda _:SimpleNamespace(drive={'Trips ':root}))
    def response(*args,**kwargs):
        import io
        return SimpleNamespace(raw=io.BytesIO(b'0123456789'))
    open_file=Mock(side_effect=response)
    monkeypatch.setattr(bs,'_open_drive_node',open_file)
    result=bs.sync_drive_folder('a','Trips ',bs.settings.backup_path/'dest/drive','dest')
    target=bs.settings.backup_path/'dest/drive/Trips/Nested/original.jpg'
    assert result['downloaded']==1 and target.read_bytes()==b'0123456789'
    assert open_file.call_args.args[1]=='Nested  /original.jpg'
    # The second run hits the folder etag. Reconciliation must keep its files.
    result=bs.sync_drive_folder('a','Trips ',bs.settings.backup_path/'dest/drive','dest',sync_policy='delete')
    assert result['errors']==0 and target.exists()
    assert open_file.call_count==1


def test_drive_trim_collision_fails_without_merging_or_deleting(monkeypatch):
    root=Folder({'Nested':Folder(), 'Nested ':Folder()})
    monkeypatch.setattr(bs.icloud_service,'get_session',lambda _:SimpleNamespace(drive={'Trips':root}))
    target=bs.settings.backup_path/'dest/drive/Trips/Nested/keep.jpg'
    target.parent.mkdir(parents=True);target.write_bytes(b'keep')
    with pytest.raises(ValueError,match='collide'):
        bs.sync_drive_folder('a','Trips',bs.settings.backup_path/'dest/drive','dest',sync_policy='delete')
    assert target.read_bytes()==b'keep'


def test_drive_dry_run_does_not_commit_a_skip_cache(monkeypatch):
    root=Folder({'Nested ':Folder({'original.jpg':File()})})
    monkeypatch.setattr(bs.icloud_service,'get_session',lambda _:SimpleNamespace(drive={'Trips ':root}))
    save=Mock()
    monkeypatch.setattr(bs,'_save_cache',save)
    bs.sync_drive_folder('a','Trips ',bs.settings.backup_path/'dest/drive','dest',dry_run=True)
    save.assert_not_called()
