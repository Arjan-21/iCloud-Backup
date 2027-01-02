"""Byte-preserving original bundles with pyicloud's real resource mapper."""
import base64
from types import SimpleNamespace
from unittest.mock import Mock
from xml.etree import ElementTree

import pytest
from pyicloud.services.photos.service import PhotoAsset

from app.services import backup_service as bs, photo_layout as pl
from app.services.photo_export import parts
from tests.test_photo_layout import Album, library


def asset():
    blobs = {'original': b'HEIC-original-bytes', 'alternative': b'DNG-original-bytes',
             'original_video': b'MOV-motion-original', 'sidecar': b'Apple-adjustment-bytes'}
    fields = {'filenameEnc': {'value': base64.b64encode(b'IMG_0001.JPG').decode()},
              'itemType': {'value':'public.heic'}}
    for key, prefix, kind in [('original','resOriginal','public.heic'),
                              ('alternative','resOriginalAlt','com.adobe.raw-image'),
                              ('original_video','resOriginalVidCompl','com.apple.quicktime-movie'),
                              ('sidecar','resSidecar','public.data')]:
        fields[prefix+'Res'] = {'value':{'downloadURL':'https://example.test/'+key, 'size':len(blobs[key])}}
        fields[prefix+'FileType'] = {'value':kind}
        fields[prefix+'Fingerprint'] = {'value':key+'-fingerprint'}
    record = {'recordName':'asset', 'fields': {
        'assetDate': {'value':1735776000000},
        'captionEnc': {'value':base64.b64encode('Title & caption'.encode()).decode()},
        'isFavorite': {'value':1},
    }}

    def get(url, stream):
        assert stream is True
        key = url.rsplit('/',1)[1]
        data = blobs[key]
        return SimpleNamespace(raise_for_status=lambda: None, close=Mock(),
                               iter_content=lambda chunk_size: iter([data[:4], data[4:]]))
    session = SimpleNamespace(get=Mock(side_effect=get))
    photo = PhotoAsset(SimpleNamespace(session=session), {'recordName':'master','fields':fields}, record)
    return photo, blobs, session


def stats():
    return dict.fromkeys(('downloaded','skipped','deleted','archived','errors'),0)


def layout(photo, dry_run=False):
    result=stats()
    pl.backup(library([Album(photos=[photo])]), 'dest', 'primary', 'albums', False,
              None, result, dry_run, None, 'delete', bs.settings.archive_path)
    return result


def test_original_heic_raw_live_and_sidecar_are_saved_without_conversion():
    photo, blobs, session=asset()
    result=layout(photo)
    root=bs.settings.backup_path/'dest/photos/personal/albums/Holiday'
    for name,key in [('IMG_0001.HEIC','original'),('IMG_0001.DNG','alternative'),
                     ('IMG_0001.MOV','original_video'),('IMG_0001.HEIC.icloud-sidecar','sidecar')]:
        assert (root/name).read_bytes() == blobs[key]
    assert not (root/'IMG_0001.JPG').exists()
    xmp=ElementTree.fromstring((root/'IMG_0001.HEIC.xmp').read_bytes())
    assert xmp.find('.//{http://purl.org/dc/elements/1.1/}title').text == 'Title & caption'
    assert xmp.find('.//{http://ns.adobe.com/xap/1.0/}Rating').text == '5'
    assert result['downloaded']==5 and result['errors']==0
    assert session.get.call_count==4
    assert layout(photo)['skipped']==5
    assert session.get.call_count==4
    # An existing still must not prevent a missing motion part being repaired.
    (root/'IMG_0001.MOV').unlink()
    assert layout(photo)['downloaded']==1
    assert session.get.call_count==5


def test_missing_original_or_advertised_live_component_fails_without_jpeg_fallback():
    photo, _, session=asset()
    photo._master_record['fields'].pop('resOriginalVidComplRes')
    with pytest.raises(ValueError,match='original photo resource'):
        layout(photo)
    session.get.assert_not_called()
    photo._resources=None
    photo._master_record['fields'].pop('resOriginalRes')
    with pytest.raises(ValueError,match='original photo resource'):
        parts(photo)


def test_bundle_preview_writes_nothing_and_makes_no_media_requests():
    photo, _, session=asset()
    result=layout(photo, dry_run=True)
    assert result['downloaded']==5 and len(result['preview'])==5
    assert not list(bs.settings.backup_path.rglob('*'))
    session.get.assert_not_called()


def test_truncated_component_keeps_old_data_and_manifest():
    photo, blobs, _=asset()
    layout(photo)
    root=bs.settings.backup_path/'dest/photos/personal/albums/Holiday'
    movie=root/'IMG_0001.MOV'
    original=movie.read_bytes()
    # Advertise a new larger original, but return the old short payload.
    photo._master_record['fields']['resOriginalVidComplRes']['value']['size'] += 10
    photo._resources=None
    state, _ = pl.state_paths('dest', 'primary:photos')
    state = state.with_name(state.stem + '-albums.json')
    before = state.read_bytes()
    assert layout(photo)['errors'] == 1
    assert state.read_bytes() == before
    assert movie.read_bytes()==original
    assert not list(root.glob('*.tmp'))
    assert (root/'IMG_0001.HEIC').read_bytes()==blobs['original']


def test_legacy_date_layout_exports_all_parts_and_reuses_owned_collision_names():
    photo, blobs, session=asset()
    dest=bs.settings.backup_path/'dest/photos/Mediathek'
    collision=dest/'2025/01/02/IMG_0001.HEIC'
    collision.parent.mkdir(parents=True)
    collision.write_bytes(b'preserve-existing')
    def run():
        result=stats()
        bs._backup_photo_library(None,[photo],dest,'Mediathek',None,result,False,None,'delete',bs.settings.archive_path,destination='dest')
        return result
    assert run()['downloaded']==5
    assert collision.read_bytes()==b'preserve-existing'
    assert (collision.parent/'IMG_0001_1.HEIC').read_bytes()==blobs['original']
    assert (collision.parent/'IMG_0001_1.HEIC.xmp').is_file()
    assert (collision.parent/'IMG_0001_1.HEIC.icloud-sidecar').is_file()
    result=run()
    assert result['skipped']==5 and result['errors']==0
    assert (collision.parent/'IMG_0001_1.HEIC').exists()
    assert collision.read_bytes()==b'preserve-existing'
    assert session.get.call_count==4


def test_metadata_change_updates_only_xmp_without_redownloading_originals():
    photo, _, session=asset()
    layout(photo)
    photo._asset_record['fields']['captionEnc']['value']=base64.b64encode(b'New caption').decode()
    result=layout(photo)
    assert result['downloaded']==1 and result['skipped']==4
    assert session.get.call_count==4
    xmp=bs.settings.backup_path/'dest/photos/personal/albums/Holiday/IMG_0001.HEIC.xmp'
    assert b'New caption' in xmp.read_bytes()


def test_missing_original_never_selects_medium_jpeg():
    from app.services.photo_export import parts
    photo=SimpleNamespace(id='a',filename='photo.JPG',versions={
        'medium':{'url':'https://example.test/preview','filename':'photo.JPG'},
    })
    with pytest.raises(ValueError,match='original photo resource'):
        parts(photo)


def test_original_companions_are_read_even_when_facade_classifies_asset_as_movie():
    photo, _, _=asset()
    photo._master_record['fields']['filenameEnc']['value']=base64.b64encode(b'IMG_0001.HEIF').decode()
    photo._master_record['fields']['itemType']['value']='public.unknown-still'
    photo._master_record['fields']['resOriginalFileType']['value']='public.unknown-still'
    assert photo.item_type=='movie'
    assert 'original_video' not in photo.versions
    exported=parts(photo)
    assert [part.key for part in exported]==['original','alternative','original_video','sidecar','xmp']
    assert exported[0].filename=='IMG_0001.HEIF'
