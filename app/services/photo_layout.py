"""Read-only Apple inventory and isolated, manifest-owned local photo layouts."""
import hashlib
import json
import logging
import re
from pathlib import Path

from pyicloud.services.photos.constants import ObjectTypeEnum
from pyicloud.services.photos.service import PhotoAlbumFolder

from app.config import settings
from app.i18n import t

log = logging.getLogger('icloud-backup')


def digest(value):
    return hashlib.sha256(str(value).encode()).hexdigest()[:32]


def component(value):
    """Keep normal names; disambiguate sanitized names deterministically."""
    original = str(value or '').rstrip()
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', original).rstrip(' .')[:180]
    if clean in ('', '.', '..'):
        clean = 'unnamed'
    if clean != original:
        clean += '--' + digest(original)[:8]
    return clean


def confined(root, relative):
    rel = Path(relative)
    if rel.is_absolute() or '..' in rel.parts:
        raise ValueError(t('backup.layout_path_invalid'))
    path = root / rel
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(t('backup.layout_path_invalid'))
    for node in [path, *path.parents]:
        if node == root.parent:
            break
        if node.is_symlink():
            raise ValueError(t('backup.layout_path_invalid'))
    return path


def state_paths(destination, library):
    key = digest(destination + '\0' + library)
    return (settings.config_path / f'.photo-layout-{key}.json',
            settings.config_path / f'.photo-layout-active-{key}.json')


def read_json(path, default):
    if not path.exists():
        return default
    # A corrupt manifest must fail closed, never act like an empty inventory.
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        raise ValueError(t('backup.layout_manifest_invalid')) from None


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False))
    tmp.replace(path)


def mark_legacy(destination, library):
    _, active = state_paths(destination, library)
    write_json(active, 'legacy')


def album_inventory(library, shared):
    # The normal .albums property intentionally omits user albums in shared
    # libraries. Use the public bounded server inventory, respecting its scope.
    albums = list(library.server_albums(max_records=10000))
    albums = [a for a in albums if a.object_type == ObjectTypeEnum.CONTAINER]
    if shared and not albums:
        raise ValueError(t('backup.shared_albums_unavailable'))
    by_id = {}
    for album in albums:
        if not album.id or album.id in by_id:
            raise ValueError(t('backup.layout_inventory_invalid'))
        by_id[album.id] = album
    paths, used = {}, {}

    def path_for(album, visiting):
        if album.id in visiting:
            raise ValueError(t('backup.layout_inventory_invalid'))
        if album.id in paths:
            return paths[album.id]
        parent = album.parent_id
        base = Path('.')
        if parent:
            if parent not in by_id or not isinstance(by_id[parent], PhotoAlbumFolder):
                raise ValueError(t('backup.layout_inventory_invalid'))
            base = path_for(by_id[parent], visiting | {album.id})
        name = component(album.name)
        if not parent and name.casefold() == '_unfiled':
            name += '--' + digest(album.id)[:8]
        siblings = [a for a in albums if a.parent_id == parent
                    and component(a.name).casefold() == name.casefold()]
        if len(siblings) > 1:
            name += '--' + digest(album.id)[:8]
        result = base / name
        key = str(result).casefold()
        if key in used and used[key] != album.id:
            raise ValueError(t('backup.layout_inventory_invalid'))
        used[key] = album.id
        paths[album.id] = result
        return result

    return [(album, path_for(album, set())) for album in albums]


def backup(library, destination, library_id, layout, shared, excludes, stats,
           dry_run, config_id, sync_policy, archive_base, collision_policy="error",
           combined=False, selected_ids=None, include_unfiled=True, excluded_ids=None):
    from app.services import backup_service as bs

    if layout not in ('albums', 'years', 'months', 'dates'):
        raise ValueError(t('backup.layout_invalid'))
    base = settings.backup_path.resolve()
    relative_root = (Path(destination) / 'photos' if combined else
                     Path(destination) / 'photos' /
                     ('shared-' + component(library_id) if shared else 'personal') / layout)
    root = confined(base, relative_root)
    state, _ = state_paths(destination, library_id + (':combined' if combined else ':photos'))
    _, active = state_paths(destination, library_id)
    excluded = set(excluded_ids or [])
    use_unfiled = include_unfiled and selected_ids is None and not excluded
    active_mode = layout + (':combined' if combined else ':photos') + ':bundle-v1:names-v2'
    if layout == 'albums':
        selection = [sorted(set(selected_ids)) if selected_ids is not None else None,
                     bool(use_unfiled), sorted(excluded)]
        active_mode += ':' + digest(json.dumps(selection, sort_keys=True))
    state = state.with_name(state.stem + '-' + layout + '.json')
    previous = read_json(state, {'version': 1, 'files': {}})
    if previous.get('version') != 1 or not isinstance(previous.get('files'), dict):
        raise ValueError(t('backup.layout_manifest_invalid'))
    old = previous['files']
    current = {}
    claimed = {}
    seen = set()
    processed = 0
    start_errors = stats['errors']
    stats['preview'] = []
    stats['layout'] = layout

    from app.services.photo_export import parts

    def process(photo, folder, album_id):
        for part in parts(photo):
            process_part(part, folder, album_id)

    def process_part(photo, folder, album_id):
        nonlocal processed
        bs._check_cancel(config_id)
        if not photo.id:
            raise ValueError(t('backup.layout_asset_invalid'))
        photo_id = str(photo.id)
        if not photo_id:
            raise ValueError(t('backup.layout_asset_invalid'))
        name = str(photo.filename or '')
        if not name or (excludes and bs.is_excluded(name, excludes)):
            return
        if name in ('.', '..') or re.search(r'[/\\\x00-\x1f]', name):
            raise ValueError(t('backup.layout_asset_invalid'))
        rel = folder / name
        identity = digest(album_id + '\0' + photo_id)
        if identity in current:
            return
        record = old.get(identity)
        # Never adopt or overwrite an untracked existing file. Normal source
        # filenames remain unchanged; only genuine collisions get a suffix.
        candidate = str(rel)
        target = confined(root, rel)
        if ((candidate.casefold() in claimed and claimed[candidate.casefold()] != identity)
                or (target.exists() and (not record or record.get('path') != candidate))):
            if collision_policy != 'suffix':
                raise ValueError(t('backup.layout_name_conflict') % str(rel))
            rel = rel.with_name(rel.stem + '--' + digest(library_id + '\0' + photo_id) + rel.suffix)
            target = confined(root, rel)
            if target.exists() and (not record or record.get('path') != str(rel)):
                raise ValueError(t('backup.layout_name_conflict') % str(rel))
        photo.exported_filename = Path(rel).name
        rel = str(rel)
        if rel.casefold() in claimed and claimed[rel.casefold()] != identity:
            raise ValueError(t('backup.layout_name_conflict') % str(rel))
        claimed[rel.casefold()] = identity
        fingerprint = bs._photo_fingerprint(photo)
        remote_size = getattr(photo, 'size', None)
        unchanged = (record and record.get('path') == rel and target.is_file()
                     and (not fingerprint or record.get('fingerprint') == fingerprint)
                     and (remote_size is None or target.stat().st_size == remote_size))
        processed += 1
        current[identity] = {'path': rel, 'fingerprint': fingerprint, 'album_id': album_id}
        if len(stats['preview']) < 100:
            stats['preview'].append(str(target.relative_to(base)))
        if unchanged:
            stats['skipped'] += 1
        elif dry_run:
            stats['downloaded'] += 1
            log.info(t('backup.layout_preview'), library_id, rel)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            bs._download_photo(photo, target, stats)
            if not target.is_file():
                raise ValueError(t('backup.layout_download_failed'))
        if config_id:
            bs._set_progress(config_id, {'phase': 'photos', 'folder': str(folder),
                                        'current_file': name, 'processed': processed,
                                        **{k: stats[k] for k in ('downloaded', 'skipped', 'errors')}})

    if layout == 'albums':
        if selected_ids == []:
            # Empty manual selection never means All, nor does it delete old output.
            return 0
        inventory = album_inventory(library, shared)
        leaves = {str(album.id) for album, _ in inventory if not isinstance(album, PhotoAlbumFolder)}
        if selected_ids is not None and not set(selected_ids).issubset(leaves):
            raise ValueError(t('backup.selected_albums_unavailable'))
        for album, folder in inventory:
            bs._check_cancel(config_id)
            if str(album.id) in excluded or (selected_ids is not None and str(album.id) not in selected_ids):
                continue
            log.info(t('backup.layout_target'), library_id, str(folder))
            target = confined(root, folder)
            if not dry_run:
                target.mkdir(parents=True, exist_ok=True)
            if isinstance(album, PhotoAlbumFolder):
                continue
            for photo in album:
                seen.add(str(photo.id))
                process(photo, folder, str(album.id))
        # Excluded albums must not reappear through a full-library fallback.
        if use_unfiled:
            for photo in library.all:
                if str(photo.id) not in seen:
                    process(photo, Path('_unfiled'), 'unfiled')
    else:
        for photo in library.all:
            date = bs._photo_date(photo)
            if date:
                folder = Path(f'{date:%Y}')
                if layout in ('months', 'dates'):
                    folder /= f'{date:%m}'
                if layout == 'dates':
                    folder /= f'{date:%d}'
            else:
                folder = Path('unknown_date')
            process(photo, folder, layout)

    # Only a complete successful inventory can authorize reconciliation.
    # A layout switch's first successful run is always additive.
    can_reconcile = state.exists() and read_json(active, None) == active_mode
    if not dry_run and stats['errors'] == start_errors:
        current_paths = {record['path'] for record in current.values()}
        for identity, record in old.items():
            if layout == 'albums' and (
                    (selected_ids is not None and record.get('album_id') not in selected_ids) or
                    record.get('album_id') in excluded or
                    (not use_unfiled and record.get('album_id') in (None, 'unfiled'))):
                current.setdefault(identity, record)
                continue
            if identity in current or record['path'] in current_paths:
                continue
            path = confined(root, record['path'])
            if can_reconcile and sync_policy != 'keep' and path.is_file():
                bs._apply_sync_policy(path, record['path'], sync_policy,
                                      archive_base / 'photos' / ('shared-' + component(library_id) if shared else 'personal') / layout, stats)
            if path.exists():
                # Retain ownership of preserved files for a later explicit
                # policy change; never claim other files found on disk.
                current[identity] = record
        write_json(state, {'version': 1, 'files': current})
        write_json(active, active_mode)
    return processed
