# Build/publication privilege separation

Current dev-label design: [Build without pull_request_target](LABEL-WORKFLOW.md).
It replaces the earlier event-policy activation instructions below. Keep that
event blocked; the sections below retain the prior implementation history.

Both dev and stable workflows now have a read-only build job and a separate
publisher on a fresh runner. The publisher does not check out the application,
run its tests, build a Dockerfile or start a container.

1. The build job has `contents: read` (dev also has `pull-requests: read`). It
   builds/tests/smoke-checks one amd64 image with no registry login or publishing
   token passed into its containers.
2. Only after successful tests does it save that image as a Docker archive and
   upload an immutable, same-run artifact. Its name includes run ID and attempt;
   retention is one day and compression is disabled to limit transfer CPU time.
3. The publisher downloads only that run/attempt's named artifact, loads it
   without executing it, checks the expected commit revision and tags it using
   trusted workflow context. It then logs in to GHCR and publishes it. The image
   is not rebuilt. These checks are identity safeguards, not proof that arbitrary
   application code is benign; applying Build still approves the PR contents.
4. Dev publishing rechecks the open PR's label and exact head before publishing,
   and again before creating its prerelease. Owner-only, same-repository guards
   and cancellation on a new commit remain. No automatic label is added.
5. The stable publisher validates the proposed version against GitHub tags and
   the changelog at the selected commit. It rejects malformed/stale versions and
   tags belonging to another commit without executing a repository helper.

Separate runners isolate the write-scoped token from application execution.
Artifacts and Actions caches still use their normal scoped runtime access.
Each requested build adds one short publication job, rather than a second image
build. Artifact retention adds temporary storage usage; PR checks remain light.

## Activation and remaining external prerequisite

Merge this workflow-only PR before requesting a Build for an application PR.
`pull_request_target` executes the trusted definition from main, so changing only
an unmerged application PR cannot install the new trusted workflow.

GitHub currently blocks this event on this public repository by default with
`startup_failure`. Splitting jobs does not change that policy. The owner must
review/allow the event through an appropriate Actions policy. This task does not
weaken that setting, edit repository rules, rerun a publishing workflow, add a
Build label, merge, or create tags/releases. Once the trusted definition and
policy are in place, the owner can request the actual dev build.

## Validation

Workflow regression tests enforce read-only builders, fresh publishers with no
checkout/build/container execution, successful same-run artifact dependency,
owner/head approval checks and short retention. Negative tests reject the old
privileged builder arrangement, PR execution in the publisher, cross-run
artifacts, invalid/stale versions and tags pointing to a different commit.
The stable version guard runs against a fake GitHub API, with no tag mutations.
Actions lint is run with ShellCheck enabled. Registry publication and hosted
artifact transfer remain unverified until an owner-requested GitHub run succeeds.

Local validation passed 16 workflow tests and Actions lint with ShellCheck. An
actual Docker archive save/load round trip exercised the publisher's load script
and rejected a wrong revision, without starting a container or contacting a
registry for publication. Hosted artifact upload/download still requires the
owner-requested GitHub acceptance run.

## Release CLI context

Publisher jobs have no checkout, so every `gh release` command must include
`--repo "$GITHUB_REPOSITORY"`. GitHub API calls with explicit repository paths
already have their context. A regression test rejects release commands that
implicitly rely on a local Git directory. Artifact upload/download Actions are
pinned to Node 24 releases to remove the forced-Node-20-runtime warnings.

The first split-job release run built, transferred and pushed its image, then
failed on the context-free release command. Its Git tag was already created.
This fix does not rewrite tags, delete images or manually complete that release;
publication recovery remains an owner-controlled action.
