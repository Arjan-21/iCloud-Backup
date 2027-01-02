# ADP access, photo layouts and Unraid testing

## Findings and scope

The starting default branch was the merge of PR #1 (`84e7842`). The fork had
published `v0.15.17`, with `pyicloud==2026.12.7` still pinned. No upstream files,
Apple account data, real media downloads or ADP settings were changed during
this work. All Apple-related tests use mocks or fixtures.

The account screen used to start Drive and photo-library discovery in parallel
on every page opening. Both use a fresh, disposable session to protect worker
credentials. pyicloud caches PCS grants for up to six hours within a service
instance, but those disposable instances do not share that in-memory cache.
These are concrete opportunities for duplicate access requests; the exact
number of Apple-device prompts for a real account was not measured.

The library implements `requestWebAccessState`, `enableDeviceConsentForPCS` and
`requestPCS`. It can ask a trusted Apple device for ADP web access, but cannot
make that permission permanent. A sign-in/2FA challenge is separate from ADP
service consent. Apple may request consent separately for Drive and Photos,
and again after expiry. This change does not fake, copy or extend PCS grants.

The old connection check also probed Drive and treated any Drive error as an
invalid account session, preventing all backup services from running. Shared
folders were disabled in the UI and skipped in `sync_drive_folder`, even though
owner-aware download fallbacks already existed. Missing `ownerRecordName`
proves only that ownership could not be established; it does not prove that
Apple denied the folder. The supplied PCS error alone cannot distinguish
expired consent, a missing approval, stale credentials, terms requirements or
an Apple-side failure. Photos working is evidence against assuming that the
entire account is broken.

## Resulting behavior

- Opening the account page loads saved configuration/status only. Explicit
  **Load Drive folders** and **Load photo libraries** buttons request one service
  at a time; each button prevents concurrent duplicate clicks.
- **Check connection** validates authentication without opening Drive. A service
  failure remains a service failure; it cannot by itself invalidate Photos.
- Shared folders such as `Huis` can be selected explicitly in simple or advanced
  mode. Actual listing/download denial is reported as an error. The existing
  **all folders** marker retains its former exclusion of foreign/unknown shared
  folders, so upgrades do not silently expand the backup scope. To select a
  shared folder, disable that marker and select individual folders.
- Discovery and photo preview still use disposable copied credentials. They
  never overwrite a worker's renewed cookie jar or start a competing password
  login. Apple-file access remains read-only.
- Errors retain service/type/status context without dumping HTTP response bodies
  or signed URLs. Local library and album paths identify the failing step.

See [original Photos export and live status](PHOTO-EXPORT.md) for original
resource filenames, Live Photo motion, XMP, sidecars and upgrade behavior.

## Settings and files

Personal and shared libraries have independent layout settings:

| Setting | Values | Default |
| --- | --- | --- |
| `photos_personal_layout` | `legacy`, `albums`, `years`, `months` | `legacy` |
| `photos_shared_layout` | `legacy`, `albums`, `years`, `months` | `legacy` |
| `photos_combine_libraries` | `false`, `true` (matching layouts required) | `false` |
| `photos_personal_album_ids`, `photos_shared_album_ids` | `null` (all), or album ID list (empty means none) | `null` |
| `photos_personal_excluded_album_ids`, `photos_shared_excluded_album_ids` | Stable IDs excluded from automatic selection | `[]` |
| `photos_personal_unfiled`, `photos_shared_unfiled` | Include unfiled assets only with all albums and no exclusions | `true` |
| `photos_collision_policy` | `error`, `suffix` | `error` |

`legacy` keeps the exact existing date paths and existing fingerprint caches.
All layouts write inside `photos` in the account destination. Separate-library
layouts use `personal` and `shared-…` subdirectories; the explicit combined-root
option omits those wrappers, as
described in the requirements review below:

```text
<destination>/photos/personal/albums/Trips/Sea/IMG_0001.JPG
<destination>/photos/personal/albums/_unfiled/IMG_0002.JPG
<destination>/photos/personal/years/2025/IMG_0001.JPG
<destination>/photos/personal/months/2025/10/IMG_0001.JPG
<destination>/photos/shared-SharedSync-.../months/2025/10/IMG_0001.JPG
```

Missing/empty dates go to `unknown_date`. Personal/shared roots are separate.
Empty album folders are retained in all-albums mode. The app scans for new
albums each run in automatic selection mode. Exclusions remain skipped.
A photo in two albums gets two standalone files, with no hardlink/symlink
requirements for Unraid, LuckyBackup or Zerobyte. This increases storage and may
repeat downloads. Original filenames/timestamps are preserved for ordinary
files. Unsafe original filenames fail rather than escape the destination.
Album/folder names are made safe and collisions disambiguated by stable IDs.
The reserved `_unfiled` folder holds assets not in a user album.

By default, conflicting original filenames stop the run and preserve existing
files. The separate UI setting explicitly permits deterministic asset-ID
suffixes on conflicts, if desired. Neither choice renames an existing backup.

Small JSON manifests in `/config` track paths/fingerprints owned by each new
layout; this is not a new database. Reconciliation only touches tracked files
inside that exact layout root. The first successful run after a layout change
is additive. Other local files, old layout roots and legacy caches are never
swept as leftovers. Later complete runs honor the explicit `keep`, `delete` or
`archive` policy. A failed/incomplete scan cannot authorize reconciliation.
A corrupt manifest fails closed. An interrupted run can leave untracked files;
these are preserved and may require conflict review or the explicit suffix
policy on retry, rather than being silently adopted or overwritten.

See [the requirements review](REQUIREMENTS-REVIEW.md) for the optional common
photos root, exact path examples, legacy name/case handling and acceptance gaps.

## Choosing photo albums

With the **Albums** layout, personal and shared libraries default to automatic
selection: all albums start checked. Click **Load album choices**, uncheck only
the albums to skip, save, and inspect the preview. For example, with 150 albums
and 10 unwanted collections, uncheck those 10; there is no need to tick 140.
New albums are automatically included on the next backup, without reopening the
settings. Exclusions are saved by stable ID and survive album renames, temporary
absence and reappearance under the same ID. A deleted/recreated album with a new
ID counts as new and will be included.

**Select all, including new albums** clears exclusions and enables automatic
selection, including when upgrading a previously saved manual selection.
**Select none** switches to an empty manual selection: no photos from that
library. Checking individual albums after Select none creates a fixed selection;
new albums are not automatically added in that mode. Existing fixed selections
remain fixed on upgrade until Select all is clicked, so upgrading does not
silently expand backup scope.

Manual selection and automatic selection with exclusions never read the full
library for an `_unfiled` fallback: excluded-album photos must not come back
through that folder. **Include photos outside albums** is available only when
all albums are included without exclusions. Existing `_unfiled` output remains
local when the fallback is disabled. Folder paths are shown for nested albums;
select leaf albums individually. Date layouts (existing dates, year and
year/month) still process the whole library, independently of saved choices.
Two included albums containing the same photo still produce two independent
copies; this is not content deduplication.

Loading choices happens only on an explicit click, through disposable copied
credentials, and can request ADP access. Discovery failure preserves saved
selections and exclusions. A missing manually selected album fails explicitly;
a missing excluded ID remains excluded if it returns. Deselecting albums or
turning off unfiled output preserves existing local files, even across later
`delete` or `archive` runs. Empty manual selection also preserves all local
output. Source deletions inside still-included albums follow the configured
local sync policy after a complete successful scan. Save and inspect the preview
before starting a backup; a small fixed selection can be used for the initial test.

## Album API limitations

The pinned dependency exposes album IDs, parent IDs, folder objects and a public
bounded `server_albums(max_records=...)` reader. The normal `.albums` view omits
user albums for shared libraries. The new implementation uses a fresh bounded
inventory in the selected library's scope, capped at 10,000 album/folder records.
Cycles, missing parents, incomplete metadata and inventory errors fail safely.
Virtual collections are excluded when the API identifies them as non-container
objects. There is no name blacklist: a real album named Recent remains
selectable, and Apple may expose smart collections as ordinary containers.

Personal and shared inventories are not assumed equivalent. If Apple exposes
shared container metadata, it can be used; if it is unavailable or empty, shared
album mode reports an error. Select **year** or **year/month** explicitly instead.
There is no silent fallback and no dependency modification claiming universal
shared-album support. Real shared-album availability and the `Huis` download
remain unverified without a controlled account test.

## Preview and migration

1. Back up `/config` and the existing NAS files with your normal retention tool.
   Keep the same container volume mappings and encryption/signing key settings.
2. Start with both layouts set to **existing date layout**. Upgrading alone does
   not move any existing files.
3. Choose each library's desired layout and save the configuration. For the
   shared library, year or year/month is a practical explicit alternative.
4. Click **Preview saved photo settings**. This performs an Apple metadata scan
   with copied credentials, downloads nothing, writes no layout manifests or
   backup files, and returns counts plus at most 100 proposed paths per library.
   It may legitimately request ADP access. Errors must be resolved first.
5. For the first actual run, use a separate test destination or leave the Photos
   sync policy on **keep**. Check paths, timestamps, duplicate album copies and
   a sample restore through LuckyBackup/Zerobyte before using destructive local
   retention policies. No full-library real download was used as a development test.
6. Existing date directories remain intact. Remove or migrate them only through
   a separate, reviewed operation; there is no automatic migration or cleanup.

Rollback means selecting the old layout and/or restoring the former image and
configuration. Restoring an old image alone does not move or remove the new
subdirectories inside `photos`. Earlier dev builds used `photos-v2`; upgrading
does not move or remove those files automatically. Separated layouts now use
a distinct manifest namespace so former dev-root ownership is not reused.
Treat the new manifest files as part of the `/config` backup.

## Switching Unraid to a dev build

A dev image exists only after a PR is created and the repository owner applies
its **Build** label successfully. Opening or updating a PR alone does not
publish a dev image; use the tag from a successful owner-requested Build run.

1. Record your current Repository value and back up `/config` plus the Unraid
   template. Avoid running two containers against the same backup destination.
2. In **Docker → container → Edit → Repository**, enter the actual built PR tag,
   for example `ghcr.io/arjan-21/icloud-backup:dev-pr-N`, replacing `N` with the
   correct PR number. Keep `/config`, `/backups`, `/archive` and key settings.
3. Apply the change. Verify the UI footer or `/health` build metadata matches
   the requested commit. If GHCR pulls are denied, check package visibility and
   authorized registry access; a published release alone does not prove that
   the image is publicly pullable.
4. Normal **Check for Updates/Update** can track new digests of that same mutable
   `dev-pr-N` tag. A new PR commit removes the Build label but does not publish
   another image; the owner must apply Build again. A fixed `dev-pr-N-COMMIT`
   tag intentionally stays on that commit. Likewise, a fixed stable version tag
   does not advance to the next version automatically.
5. On merge, the workflow deletes that PR's dev images/tags/prereleases. Switch
   Repository back to `ghcr.io/arjan-21/icloud-backup:latest`, or a specific stable
   version. Unraid does not automatically switch image channels; a removed tag
   can fail future pulls while an already-downloaded image remains local.

`latest` tracks stable releases, so the existing update action remains useful
on that channel. Unattended updating of experimental dev builds is a separate
choice in your Unraid update plugin. No remote dev build, merge or publication
was performed for this change.

## Changed components and validation

- `icloud_service.py`, `routers/accounts.py`: independent authentication checks,
  off-event-loop checks and honest ownership/denial reporting.
- `photo_layout.py`: read-only inventory, confined output paths, independent
  album copies, manifests, previews and conservative reconciliation.
- `backup_service.py`: per-library routing, corrected dry-run behavior, storage
  totals including new layouts and restricted error diagnostics.
- Schemas, config store, manual/scheduled runners: persist and propagate layout
  choices without changing old defaults.
- Account template and all four catalogs: explicit discovery buttons, separate
  layout selectors, conflict policy and saved-settings preview.
- Tests cover duplicate membership, nested/new/empty albums, unsafe names,
  dates, shared/primary separation, year/month, collisions, previews, manifest
  failures, policy behavior and Drive failure while Photos remains reachable.
- A Node test executes the actual page initializer and rejects automatic Drive
  or Photos discovery. It runs with workflow tests on the host; production
  containers do not need Node.

Verified locally: **356 application tests passed on the host** (one root-only
check skipped), **357 passed inside Docker**, and **31 workflow/UI tests**, Actions lint with ShellCheck and a clean diff check passed. Earlier container
HTTP smoke checks covered health, login, layout controls and the preview route.
The production Dockerfile is unchanged; Cloud build validation mounted the
managed CA through a temporary Dockerfile outside the checkout, keeping TLS
verification enabled.

All Apple behavior is tested offline. An actual Apple approval, shared album
inventory, shared-folder download and Unraid update were not exercised on your
account/NAS. These remain controlled acceptance checks, not demonstrated fixes
for Apple's permission policy.
