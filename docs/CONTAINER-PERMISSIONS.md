# Docker user, group and file permissions

The image entrypoint accepts numeric host IDs and an octal creation mask:

| Variable | Default | Meaning |
| --- | --- | --- |
| `PUID` | Current container UID (normally `0`) | UID running the app and backup workers; set together with PGID |
| `PGID` | Current container GID (normally `0`) | Primary GID running the app and workers |
| `UMASK` | `022` | Creation mask inherited by the app and workers |

For Unraid's usual `nobody:users` ownership, add these environment variables to
the container template, then recreate the container with an image containing
this feature:

```text
PUID=99
PGID=100
UMASK=002
```

UID 99 is normally `nobody` and GID 100 is normally `users` on the **Unraid
host**. Ownership is determined by these numbers; the Debian image's account
named nobody uses a different UID and must not be used as a substitute.
Verify your host IDs if its accounts have been customized.

For Compose, set the same values in the Compose `.env` file. That file's
`CONFIG_PATH`/`BACKUP_PATH`/`ARCHIVE_PATH` are host bind-mount locations. Inside
the standard container these remain `/config`, `/backups` and `/archive`.
Without explicit IDs, the existing root behavior is retained for compatibility.
The direct image also honors Docker `--user`: omit PUID/PGID or set both to the
same IDs, and prepare writable mounts on the host. A non-root entrypoint cannot
switch to a different UID/GID.

## Resulting permissions

With UMASK `002`, ordinary files created with mode 666 become `664` (`rw-rw-r--`)
and directories created with mode 777 become `775` (`rwxrwxr-x`). UMASK `022`
gives ordinary files `644` and directories `755`; `007` gives `660` and `770`.
Explicitly private files/directories created with 600/700 stay private: UMASK
only removes permissions and never forces broader access. Renaming or archiving
an existing file preserves its existing mode/ownership. Host ACLs, SMB/NFS mount
options and setgid directories can further affect the resulting permissions.
Keep the config/session directory on private appdata, separate from exported
media shares.

The entrypoint starts as root only to prepare the three data-directory roots
and transfer **config-directory ownership**, including old private session
files, to the requested IDs. It does not recursively chmod config or follow
symlinks. It then clears supplementary groups, sets GID and UID, sets HOME to
/config and starts the app. Web requests and backup workers run under those IDs.
The init process remains root; a plain `docker exec` command can also default
to root. This does not indicate the app itself is running as root.

## Existing backups and archive data

Startup changes ownership of the mount roots but does **not** recursively scan,
chown or chmod backup/archive contents. This avoids traversing an entire photo
library on every restart. Existing nested folders must already allow the chosen
identity to write. If old files/folders belong to root, arrange a one-time host
ownership/permission migration for the exact backup/archive folders before
running the app as nobody. Changing UMASK does not retroactively change them.
No host migration is performed by this repository change.

Startup checks writes as the chosen identity and fails clearly when a mount
root is unwritable, rather than silently continuing as root. Nested mount/ACL
problems can still appear during a later backup. Network filesystems that reject
ownership changes must have compatible ownership/access configured on the host.
Data paths must be absolute, cannot point into container system directories or
through symlinked directories, and CONFIG_PATH cannot contain the backup/archive
roots (config ownership migration must never sweep the photo library).
