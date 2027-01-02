# PR #2 requirements review

## Paths and the UI language

Changing `UI_LANGUAGE` never renames filesystem directories. The original date
layout still uses the literal names `Mediathek` and `Geteilte Mediathek`, even
with English UI text. Their case is significant on Linux: existing lowercase
`mediathek` directories are not automatically discovered, renamed or migrated.
Inspect the preview's actual destination before running a backup. A claim that
the legacy directory names were translated would be incorrect.

New separated layouts use English subdirectories of photos under the account destination,
for example `photos/personal/months/2025/10/`. Existing legacy directories and
caches remain untouched. This compatibility exception to removing German text
is deliberate; automatic renaming would contradict the migration-safety rule.

## Optional common photos root

`photos_combine_libraries` is false by default. When enabled, both selected
layouts must match; invalid combinations are rejected before contacting Apple.
It uses `photos` **inside the configured account destination**, as requested:

```text
/backups/<destination>/photos/2025/10/IMG_0001.JPG  # year/month
/backups/<destination>/photos/2025/IMG_0001.JPG     # year
/backups/<destination>/photos/2025/10/02/IMG_0001.JPG # existing date layout, combined
/backups/<destination>/photos/Holiday/IMG_0001.JPG  # albums
```

This combines future output, not historical directories. Nothing automatically
moves files out of `Mediathek`, `mediathek`, `Geteilte Mediathek` or `geteilte
mediathek`. Existing files are never silently adopted or overwritten. A preview
shows the actual paths and writes nothing. Original-name conflicts stop safely;
only the explicit ID-suffix option permits disambiguation. Each file remains a
standalone copy; this is not cross-library deduplication.

Each library has a separate ownership manifest, including in the shared root.
One library may reconcile only its own tracked files, not the other library's
files or existing directory contents. Switching between common/separated roots
has separate state and makes the first successful run additive. A failed shared
library does not invalidate the completed personal result. Archive paths also
keep library identities separate. Disabling the setting returns future writes
to the separate roots without moving or deleting the combined output.

## Requirement-by-requirement evidence

| Requirement | Implementation / evidence | Limit |
| --- | --- | --- |
| Fork only; PRs allowed, owner controls merges/builds/releases | Changes are on PR #2; no manual merge, tag/release or Build label | Server rules still require separate review/application as recorded in PR #1 |
| Ordinary files, compatible with NAS retention tools | Independent file copies; no symlinks/hardlinks/database required | Actual LuckyBackup/Zerobyte restore must be checked on the NAS |
| ADP stays enabled | Existing PCS request flow preserved; no grant spoofing or bypass | Apple consent expiry/per-service prompts cannot be eliminated by this app |
| Fewer duplicate prompts on page open | Actual page initializer is executed in a Node test; no automatic Drive/Photos discovery | Real device prompt count is not measured |
| Drive failure cannot block working Photos | Authentication check no longer probes Drive; orchestration regression test | Real session credentials/access must still be valid |
| Shared folder Huis selectable | UI no longer disables foreign/unknown shares; worker attempts actual access | Apple's denial still fails explicitly; a real Huis download is unverified |
| Album/folder structure and new albums | Fresh scoped bounded inventory, parent tree validation, next-run discovery tests | 10,000-record safety bound; incomplete/cyclic trees fail safely |
| Shared-library albums treated independently | Scoped inventory and explicit error when metadata is missing | Apple's actual shared-album support is not demonstrated; year/year-month are explicit alternatives |
| Choose photo albums like Drive folders | Automatic inclusion of new albums with stable-ID exclusions, Select all/none buttons, fixed selections retained, explicit load buttons | Album layout only; manual mode has no automatic new albums; unfiled fallback disabled with exclusions; deselected output preserved |
| Same asset in multiple albums | Standalone copies; independent inode test | Additional storage/downloads; conflict policy remains explicit |
| Independent personal/shared configuration | Schema, persistent YAML, manual/all-account/scheduled runners and UI | Combining requires equal layouts |
| Year and year/month remain possible | Separate tested `years` and `months` choices, including missing dates | Old date layout remains the default |
| Combined libraries are optional | False by default; common photos root, validation, collision, ownership and switching tests | Historical folders are not moved; conflicting names stop by default |
| Safe defaults and migration | Existing layout remains default; separate subdirectories or explicit common root; dry-run preview | No automatic import/reuse of historical data; preview plus test destination/keep policy required before migration |
| No unintended local deletion | Manifest-only reconciliation; first run after changing layout/root additive; failure/corrupt-manifest tests | Later complete runs intentionally apply the configured delete/archive policy |
| Names, original resources and metadata | Resource filenames/types and original bytes; alternative originals, Live Photo MOV, opaque Apple sidecar and generated XMP; independent tracking | Only resources and supported metadata exposed by Apple; see PHOTO-EXPORT.md; real exports remain unverified |
| No Apple-file writes | Only metadata queries and streaming downloads in new layout code; fixtures only | No real account integration test performed |
| Useful logs without secrets | Library/album context; response bodies omitted and URLs redacted in error diagnostics | Does not claim an exhaustive audit of every dependency's DEBUG log |
| Test coverage | Full application suite, workflow/UI suite, Docker suite and HTTP smoke previously passed; additional combined-root tests now included | Passing mocks do not establish Apple's production API availability |
| Unraid dev build/update guidance | `docs/ICLOUD-ACCESS.md`: mutable PR tag vs fixed commit tag, switching back after merge | Actual NAS update and first owner-requested dev publish need validation |

Current verification: **356 application tests passed on the host** (one root-only
check skipped), **357 passed inside Docker**, plus **31 workflow/UI tests**, Actions lint with
ShellCheck and a clean diff check. No real Apple account was used.

## Acceptance conclusion

The PR implements the application-side behavior and offline safety checks. It is
**not proven to satisfy every end-to-end requirement on the real Apple/NAS
setup**. Before treating it as production-ready: inspect the saved-settings
preview, use a separate test destination or keep policy, verify actual ADP
approval and Huis access, verify which shared album metadata Apple supplies,
and restore a small sample with the normal NAS backup tool. No full-library
download or real iCloud mutation is used as a development test.
