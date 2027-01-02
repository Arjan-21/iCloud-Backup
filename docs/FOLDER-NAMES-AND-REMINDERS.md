# Folder names and Reminders export

## Trailing whitespace

A photo album named `Holiday ` now writes into `Holiday`, without adding a hash
just because of trailing whitespace. Other Unicode characters and internal
spaces stay intact. The original Apple album name and ID remain unchanged.
Actual album-name collisions still receive stable ID suffixes. Unsafe names
still need filesystem-safe substitutions; this is not a promise that every
Apple name is valid on every NAS/SMB filesystem.

Drive trims trailing whitespace from local folder components while preserving
original filenames and exact Apple lookup names. This applies to selected root
folders and nested folders. Folder/file collisions after trimming or case-folding
fail explicitly instead of merging unrelated contents. Drive exclusion patterns
continue to match original source paths, including their whitespace.

The first successful run after this naming change is additive. Old photo
folders with hash suffixes and old Drive folders with trailing whitespace are
not automatically renamed or swept away. The Drive etag cache is refreshed for
the changed mapping. Cached unchanged subtrees remain protected from local
reconciliation rather than being mistaken for deleted files.

## Reminders

The JSON export runs after Drive and Photos in the current backup sequence.
During a long Photos run, no Reminders folder may exist yet. Reminders must be
enabled and the account configuration saved. Actual Apple access problems still
require the completed-run log/status to diagnose; offline tests do not establish
why an individual user's export is missing.

The exporter now:

- Reads each non-deleted content list with its full private/shared routing
  object and `include_completed=True`, without treating list groups as content
  lists or rediscovering all lists for every snapshot.
- Refuses incomplete shared discovery and unreadable text instead of exporting
  a successful empty snapshot. Failed fetches are marked unavailable and enter
  the existing deferred retry after the other backup steps.
- Keeps same-ID lists in different scopes/zones separate and gives colliding
  list filenames stable suffixes. A list named Reminders cannot overwrite the
  reserved combined `reminders.json` dump.
- Stages JSON into exclusive temporary files and atomically replaces each file,
  honoring the process UMASK. This is per-file atomicity, not a whole-directory
  transaction. Failed exports never authorize cleanup or commit a new manifest.
- Tracks output ownership in a destination-specific manifest. Only exports owned
  by a previous successful manifest can be removed after a complete snapshot.
  Unrelated historical files are not swept, and first adoption is additive.

The output remains a combined `reminders.json` plus one JSON per list. It exports
list/reminder model data; it is not an Apple-native restore package or a download
of image attachments and all related CloudKit records. These limits are unchanged
by the fetch/error-handling fixes.
