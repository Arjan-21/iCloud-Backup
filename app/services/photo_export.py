"""Original Photos resources and generated XMP; never select JPEG previews."""
from hashlib import sha256
from pathlib import Path
from xml.etree import ElementTree

from pyicloud.services.photos.mappers import build_photo_resource, record_field_value
from pyicloud.services.photos.service import PhotoAsset
from pyicloud.services.photos.materialize import build_xmp_metadata, _render_xmp_xml

from app.i18n import t


class ExportPart:
    def __init__(self, photo, key, info, filename):
        self.source = photo
        self.id = str(photo.id) if key == 'original' else f'{photo.id}:resource:{key}'
        self._filename = filename
        self.key = key
        self.original_part = None
        self.exported_filename = None
        self.size = info.get('size')
        self.versions = {'original': info}
        from app.services.backup_service import _photo_fingerprint
        self.export_fingerprint = 'bundle-v1:' + sha256(repr((
            key, filename, self.size, info.get('checksum'),
            info.get('content'), _photo_fingerprint(photo),
        )).encode()).hexdigest()

    @property
    def filename(self):
        if self.original_part is not None and self.original_part.exported_filename:
            suffix = '.xmp' if self.key == 'xmp' else '.icloud-sidecar'
            return self.original_part.exported_filename + suffix
        return self._filename

    def __getattr__(self, name):
        return getattr(self.source, name)


def parts(photo):
    versions = getattr(photo, 'versions', None)
    if versions is None or not isinstance(versions, dict):
        # Non-CloudKit adapters/fixtures still use the existing single-file path.
        return [photo]
    original = versions.get('original')
    if not original or not original.get('url'):
        raise ValueError(t('backup.original_resource_unavailable'))
    original_name = original.get('filename') or photo.filename
    result, names = [], set()
    master = getattr(photo, 'master_record', None)
    for key, prefix in [('original', 'resOriginal'), ('alternative', 'resOriginalAlt'),
                        ('original_video', 'resOriginalVidCompl'), ('sidecar', 'resSidecar')]:
        info = versions.get(key)
        expected = master is not None and any(
            record_field_value(master, prefix + field) is not None
            for field in ('Res', 'FileType', 'Fingerprint')
        )
        if key == 'original_video':
            expected = expected or getattr(photo, 'has_live_photo_components', False) is True
        if not info and expected and master is not None:
            # Some media classifications omit companion keys from .versions.
            resource = build_photo_resource(
                key=key, prefix=prefix, master_record=master, filename=photo.filename,
                item_type_extensions=PhotoAsset.FILE_TYPE_EXTENSIONS,
                is_live_photo=True, item_type_lookup=PhotoAsset.ITEM_TYPES,
            )
            info = resource.as_dict() if resource is not None else None
        if not info or not info.get('url'):
            if expected:
                raise ValueError(t('backup.original_resource_unavailable'))
            continue
        name = info.get('filename') or original_name
        if key == 'sidecar':
            # Apple adjustment sidecars are not necessarily XMP (often plist/AAE).
            name = original_name + '.icloud-sidecar'
        if name.casefold() in names:
            path = Path(name)
            name = path.stem + '--' + key + path.suffix
        if not name or Path(name).name != name or name in ('.', '..') or any(ord(c) < 32 for c in name) or '\\' in name:
            raise ValueError(t('backup.layout_asset_invalid'))
        names.add(name.casefold())
        part = ExportPart(photo, key, info, name)
        if key == 'sidecar':
            part.original_part = result[0]
        result.append(part)
    record = getattr(photo, 'asset_record', None)
    if record is not None:
        metadata = build_xmp_metadata(record)
        if metadata is not None:
            content = ElementTree.tostring(_render_xmp_xml(metadata), encoding='utf-8', xml_declaration=True)
            part = ExportPart(photo, 'xmp', {'content': content, 'size': len(content)}, original_name + '.xmp')
            part.original_part = result[0]
            result.append(part)
    return result
