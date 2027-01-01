# Build labels without pull_request_target

This replaces the earlier proposal to allow the public-repository event through
an Actions policy. No `pull_request_target` trigger remains in the workflows.
Keep that GitHub policy blocked. Repository rules do not need to be weakened.

## Flow

1. The owner applies Build to an in-repository PR after its check is green.
2. A `pull_request` labeled-event workflow builds, tests and exports the image
   with read-only repository permissions. No package or Git write access is given.
3. A separate `workflow_run` definition from main processes the completed run.
   It verifies GitHub-supplied run identity, successful completion, attempt,
   expected workflow path, same repository, owner as original/retry actor,
   exactly one open PR, current head, default base branch and current Build label.
4. It compares the builder workflow blob on that PR head with the trusted file
   on main. A modified/obsolete builder cannot authorize publication. Update a
   stale PR branch before requesting another build. Thus a PR cannot change the
   workflow into another trigger or bypass its checks and still be published.
5. The publisher downloads only the named artifact from that exact verified run
   and attempt. It treats image data as untrusted: no checkout, build, container
   start or artifact-provided script execution occurs. The expected commit label
   is checked and the PR/head/label are rechecked before publication and release.
   The same image is published, without rebuilding it.

The runtime image can still contain malicious application code if an owner
approves such a PR. These controls separate publication credentials from code
execution; they do not prove application behavior is benign. Review the PR
before applying Build. No personal token or new registry secret is required.

## New commits and merges

A trusted metadata-only workflow reacts when the lightweight Checks run finishes.
If the PR head is still current, it removes an existing Build approval dated no
later than that check's creation. A later label is preserved. Equal timestamps
are handled conservatively by removing the label, so apply Build after the PR
check finishes. Reset is now asynchronous, rather than immediate on push.
Previous dev images, tags and prereleases are retained on a new commit.

After a push to main, GitHub's associated-PR API identifies the merged PRs and a
fresh pull-request lookup verifies the merge commit and base. Existing narrow
cleanup filters remove only those PRs' reserved temporary assets. Other PRs,
stable releases and mixed-tag image versions are preserved. No PR code or
artifact is read by this cleanup job. Publication and merge cleanup serialize
through a common concurrency group to avoid deleting an image mid-publication.

All publishers and maintenance steps have only the necessary token scopes.
Build cancellation and current-head checks prevent a previous commit from being
approved for a newer head. A registry/GitHub release remains a multi-step
operation, so transient failures or cancellation can leave partially published
assets; do not treat it as an atomic transaction.

## Activation

1. Merge this workflow-only PR into main. Do not enable pull_request_target.
2. Update the application PR branch from main so its builder definition matches.
3. Wait for its lightweight check to finish, then add Build yourself.
4. Check both the read-only build run and the trusted publication run. The latter
   should create the dev tag/prerelease only after all guards succeed.

`workflow_run` executes the trusted workflow from the default branch. The first
real artifact transfer, registry push and dev prerelease must therefore be
verified after the owner installs this definition and requests Build. This task
does not merge, request Build, dispatch publication or change Actions policy.

## Verification

Offline tests execute the trusted JavaScript against fake GitHub metadata. They
cover valid requests, changed builder files, forks, unrelated workflows, stale
heads, absent labels, unauthorized actors/retries, run-attempt mismatch, delayed
checks, label timing and actual merge identity. Existing cleanup filters and
stable release-version checks remain tested. Actions lint runs with ShellCheck.
No test creates or deletes a real image, Git tag, release or Build label.

Local verification: 21 workflow tests pass, including the actual trusted scripts
with mocked GitHub responses, plus Actions lint with ShellCheck. No remote
publication or real metadata deletion is used by these tests. Superseded Build
requests cancel each other's read-only build; an intervening commit is blocked
by current-head checks even if an old read-only build has already started.

Numbered dev release titles/tags and stable-only tag protection are described in
[Development versions](DEV-VERSIONS.md). Mutable Unraid PR-image tags remain.
