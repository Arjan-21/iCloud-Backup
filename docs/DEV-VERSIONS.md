# Numbered development releases

Development releases use the same semantic prerelease version as their Git tag,
immutable image tag, OCI image-version label and application build metadata:

```text
v0.15.21-dev.pr.2.3.1
```

This means the next patch after the highest published stable version available
at build start, PR 2, workflow build number 3 and attempt 1. Workflow build numbers
are GitHub's counter for that workflow, not a per-PR counter. A retry gets a new
attempt suffix. With no published stable releases, the base is v0.0.1. Drafts,
prereleases and stable releases published after the build-start timestamp are
excluded. Changing/deleting release metadata during a build can cause a safe
version mismatch failure rather than publication with inconsistent metadata.

The read-only builder and trusted publisher calculate the version independently
from GitHub release/run metadata. The publisher checks both image commit and
image version before login/publication; it does not trust a version supplied by
PR code. No repository code is executed in the privileged publisher.

The existing mutable image `dev-pr-N` and commit image `dev-pr-N-COMMIT` remain
available for compatibility and Unraid updates. The numbered image is an extra
immutable choice. The GitHub prerelease title and Git tag both use the numbered
version. Existing dev releases/tags are not renamed by this change.

Cleanup recognizes both legacy dev-pr tags and the new numbered dev tags. It
matches the exact PR number and preserves stable releases, other PRs and image
versions carrying non-dev tags.

## Protect stable tags only

In Settings → Rules → Rulesets → Release Protect, include `v*` and exclude
`v*-*`. The equivalent API patterns are `refs/tags/v*` and `refs/tags/v*-*`.
Under this project's vX.Y.Z / vX.Y.Z-dev... naming convention, stable tags remain
protected while prerelease tags can be cleaned. GitHub patterns are globs, not
full semantic-version validation. Keep deletion/force-push protection and no
bypass for stable tags. This PR changes no live rule; the owner configures it.

## Activation

The change is included in application PR #2 and in a small workflow-only
companion PR. Merge the workflow companion first so the trusted publisher on
main understands the numbered version, then wait for PR #2's check and apply
Build. Its builder must match main, as required by the existing security guard.
Do not enable pull_request_target. No Build, tag or release is created manually
by preparing these changes.
