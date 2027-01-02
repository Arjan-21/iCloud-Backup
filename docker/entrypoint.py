"""Configure the container identity before starting the application."""
import os
from pathlib import Path
import re
import sys
import tempfile

# Import translations/settings only; do not load persisted account data as root.
app_root = Path(__file__).resolve().parents[1]
if not (app_root / "app").is_dir():
    app_root = Path("/app")
sys.path.insert(0, str(app_root))
from app.i18n import t


class StartupError(Exception):
    pass


def identity(environ, current_uid, current_gid):
    supplied = [bool(environ.get(name)) for name in ('PUID', 'PGID')]
    if any(supplied) and not all(supplied):
        raise StartupError(t('container.ids_together'))
    values = []
    for name, current in [('PUID', current_uid), ('PGID', current_gid)]:
        value = environ.get(name)
        if not value:
            values.append(current)
        elif not re.fullmatch(r'[0-9]{1,10}', value) or int(value) > 4294967294:
            raise StartupError(t('container.invalid_id', name=name))
        else:
            values.append(int(value))
    value = environ.get('UMASK', '022')
    if not re.fullmatch(r'[0-7]{3,4}', value) or int(value, 8) > 0o777:
        raise StartupError(t('container.invalid_umask'))
    return *values, int(value, 8)


def data_paths(environ):
    paths = []
    for name, default in [('CONFIG_PATH', '/config'), ('BACKUP_PATH', '/backups'), ('ARCHIVE_PATH', '/archive')]:
        path = Path(environ.get(name, default))
        if not path.is_absolute() or '..' in path.parts or path == Path('/'):
            raise StartupError(t('container.invalid_path', name=name))
        if path.parts[1] in {'app', 'bin', 'sbin', 'etc', 'usr', 'lib', 'lib64', 'proc', 'sys', 'dev', 'run', 'root'}:
            raise StartupError(t('container.system_path', name=name))
        if any(node.is_symlink() for node in (path, *path.parents)):
            raise StartupError(t('container.symlink_path', name=name))
        paths.append(path)
    if any(path.is_relative_to(paths[0]) for path in paths[1:]):
        raise StartupError(t('container.overlap'))
    return paths


def set_owner(path, uid, gid):
    stat = path.stat(follow_symlinks=False)
    if (stat.st_uid, stat.st_gid) != (uid, gid):
        os.chown(path, uid, gid, follow_symlinks=False)


def prepare(paths, uid, gid):
    for path in paths:
        path.mkdir(parents=True, exist_ok=True)
        if os.geteuid() == 0 and (uid, gid) != (0, 0):
            set_owner(path, uid, gid)
    if os.geteuid() == 0 and (uid, gid) != (0, 0):
        # Configuration includes private session directories from older root-run
        # containers. Transfer only config ownership, never chmod or follow links.
        for directory, dirs, files in os.walk(paths[0], followlinks=False):
            dirs[:] = [name for name in dirs if not (Path(directory) / name).is_symlink()]
            for name in [*dirs, *files]:
                path = Path(directory) / name
                if not path.is_symlink():
                    set_owner(path, uid, gid)


def main(argv=None, environ=None):
    argv = sys.argv[1:] if argv is None else argv
    environ = os.environ if environ is None else environ
    try:
        uid, gid, mask = identity(environ, os.geteuid(), os.getegid())
        paths = data_paths(environ)
        if not argv:
            raise StartupError(t('container.no_command'))
        if os.geteuid() != 0 and (uid, gid) != (os.geteuid(), os.getegid()):
            raise StartupError(t('container.user_mismatch'))
        os.umask(mask)
        prepare(paths, uid, gid)
        if os.geteuid() == 0 and (uid, gid) != (0, 0):
            os.setgroups([])
            os.setgid(gid)
            os.setuid(uid)
        # Verify access using the actual application identity, before importing
        # config loaders that might mistake unreadable config for empty config.
        for path in paths:
            with tempfile.TemporaryFile(dir=path):
                pass
        if os.geteuid() != 0:
            environ['HOME'] = str(paths[0])
        environ['PYTHONDONTWRITEBYTECODE'] = '1'
        os.execvpe(argv[0], argv, environ)
    except (StartupError, OSError) as exc:
        print(t('container.failed', error=exc), file=sys.stderr)
        print(t('container.access_hint'), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
