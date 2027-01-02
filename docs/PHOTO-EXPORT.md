# Original Photos export and current-run status

Photo export now preserves the original resource bytes, with no image conversion
or embedded-EXIF rewrite. It exports these resources when Apple supplies them:

- `original`, using that resource's filename, extension and size. The general
  asset filename can say JPG even when the original resource is HEIC.
- `alternative`, including an alternate RAW original for RAW+JPEG assets.
- `original_video`, the original Live Photo motion companion.
- `sidecar`, saved unchanged as `<original filename>.icloud-sidecar`. Apple's
  adjustment sidecars are not necessarily XMP and are not relabeled as XMP.
- A generated `<original filename>.xmp` from available CloudKit metadata, using
  the pinned pyicloud XMP renderer. Supported fields include title, description,
  keywords, capture date/timezone, location, favorite/hidden rating and available
  orientation adjustments. It is an export of supported metadata, not an
  Apple-provided XMP download or a complete representation of every Photos edit.

No medium/thumbnail/JPEG-preview fallback is selected when an original is
missing. An advertised Live Photo/alternate/sidecar component without a usable
original URL fails explicitly. Nothing can reconstruct an original or metadata
that Apple does not expose to this session. A genuinely JPEG original stays
JPEG. This change does not establish why a particular real export appeared to
contain only JPEG files; all integration checks use offline fixtures.

Each part has independent size/fingerprint/path tracking. An existing still
image does not skip a missing MOV or XMP. Downloaded media is streamed through
the authenticated session to a temporary file; a known size mismatch rejects
the transfer before replacing the destination. XMP is generated locally and
updated separately when supported metadata changes. Downloads/preview counts
now count exported files, including companions and metadata, not just assets.

The bundle applies to existing dates, albums, years, months, combined roots and
both personal/shared libraries. Album selections and explicit filename-exclusion
patterns still apply. XMP and opaque Apple sidecars follow the actual original
output filename when a collision suffix is needed.

The first successful new-layout run after enabling original bundles is additive.
The legacy date export uses a new cache namespace with actual relative paths;
untracked historical files are preserved, and collisions receive a counter
suffix. Later complete legacy runs reconcile only files owned by that cache.
Failed/truncated exports neither commit ownership/cache changes nor authorize
reconciliation. Old JPEG copies are not automatically treated as replacements
for newly exported HEIC/RAW files. Existing unrelated files are not adopted.
An interrupted new-layout export can still leave untracked partial output,
which is preserved and may require collision review as described in
[the migration guide](ICLOUD-ACCESS.md).

Before a real run, save settings and inspect the preview. Test a small selected
album containing a known HEIC/RAW asset and Live Photo; verify the still and MOV,
XMP fields and a sample restore. No real Apple account, device prompt or NAS
restore is used in the automated tests.

Both the dashboard and account page calculate current elapsed duration from the
persisted start timestamp, ticking locally every second without extra API calls.
Completion freezes the reported final duration. Starting a new run clears the
previous message, duration and result statistics while retaining the historical
last-completed timestamp. Concurrent-start rejection does not reset the active
run's results.
