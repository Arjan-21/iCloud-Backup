# Repository workflow and security review

Current dev-label design: [Build without pull_request_target](LABEL-WORKFLOW.md).
It replaces the earlier event-policy activation instructions below. Keep that
event blocked; the sections below retain the prior implementation history.

This fork uses English as its default and fallback language. Legacy
`UI_LANGUAGE=de` is accepted and normalized to English; the German catalog has
been removed. French, Italian and Spanish remain available. Existing on-disk
photo directory names are intentionally unchanged: translating a storage path
would be a migration, not a UI translation.

## Checks and runner usage

| Event | Work | Standard Ubuntu jobs |
| --- | --- | --- |
| PR opened or updated | Python tests, dependency consistency, release/cleanup tests and Actions lint | 1 |
| `Build` label added to an in-repository PR | Build one amd64 image, run tests inside it, check health and login, publish dev image and prerelease | 2 |
| New commit in a PR | Cancel an obsolete dev build and remove `Build`; retain existing dev images/tags/releases | 1 short API job |
| Merge into main | Repeat repository checks; build/test/smoke one amd64 image and publish that same image as stable | 3 |
| PR merged | Remove `Build` and this PR's dev images, tags and prereleases | 1 short API job |

Obsolete PR checks are cancelled. Builds have timeouts and use cached layers
for stable images. There are no scheduled image builds. Dependabot checks pip
and Action updates weekly and proposes PRs; it never merges or releases them.
PR checks do not build a container. Dev images do not change `latest`.
The fork targets Unraid's amd64 platform; ARM/QEMU builds have been removed
from automatic publication to avoid unnecessary runner time.

This repository was public during the audit. Standard GitHub-hosted runners
for public repositories are normally free; private repositories, larger runners,
other repositories and account-level billing are separate. No account-wide
billing data was available. Job count is not a guaranteed minute estimate.

## Dev build lifecycle

Use the existing `Build` label (lowercase `build` is also accepted).
Only the repository owner can request publication with this label, and only
PRs whose head branch is inside this repository can publish dev builds.
A build publishes:

- `ghcr.io/arjan-21/icloud-backup:dev-pr-N` for the newest requested build;
- `ghcr.io/arjan-21/icloud-backup:dev-pr-N-COMMIT` for the exact revision;
- a Git tag and GitHub prerelease named `dev-pr-N-COMMIT`.

A new PR commit removes the label; it does not delete previous builds. Add the
label again to approve a new build. Merging removes this PR's temporary images,
Git tags and prereleases, including older requested builds. Closing without
merging retains them. Stable tags/releases, other PRs and image versions carrying
non-dev tags are protected by cleanup filters. Unexpected API/permission errors
fail visibly instead of reporting successful cleanup. Re-running cleanup is safe.

Cleanup uses a trusted `pull_request_target` workflow with no checkout. Dev and
stable image builds now run with read-only repository permissions; publication
runs on a fresh runner without checking out or executing the application. An
immutable same-run artifact transfers the tested image. Owner/current-head
checks remain in place. See [workflow isolation](WORKFLOW-ISOLATION.md) for the
security boundary, activation order, runner/storage cost and GitHub's currently
blocking Actions policy. External Actions remain pinned to commit SHAs.

## Stable release

A push to `main` repeats the small repository checks, then tests the built
container before pushing it. Branch rules must require PRs and green checks so
that this push is a reviewed merge. A manually dispatched run on `main` can retry
a failed release. The next patch version is derived from the highest stable tag
or historical changelog version. The first release from the audited fork would
be `v0.15.17`. Generated GitHub release notes describe merged PRs; the release
workflow does not commit changelog edits or dependency updates to `main`.

The tested amd64 image is pushed as `ghcr.io/arjan-21/icloud-backup:vX.Y.Z` and
`latest`; only then is the Git tag created and the release published. Rerunning
an already tagged commit reuses that version and can recover a missing GitHub
release; only an already published stable release skips image publication. GitHub Actions cannot make registry pushes, Git tags and
releases one atomic transaction: a failure can leave an image or tag published
before the following step fails. Inspect the failed step and retry that run.
No upstream Docker Hub account or personal token is needed. The workflow token
needs package write permission; package deletion requires admin access to the
associated GHCR package. A new package may need its visibility set to public
before unauthenticated NAS pulls work. Workflows cannot be exercised remotely
until these files are pushed and merged; no publication was performed locally.

## Live rules audit and proposed changes

The audit found one active ruleset, **Protect main** (ID 31037899):

- It restricts updates and requires a PR, allowing only merge commits.
- It blocks branch deletion and force pushes.
- Repository administrators have an **always** bypass across the entire ruleset.
- It requires no status checks and no review-thread resolution.
- No tag ruleset was returned.

The authenticated account is `Arjan-21`, with admin/push permission, and the
repository belongs to that personal account. Collaborator enumeration and the
legacy branch-protection endpoint returned HTTP 403, so additional access and
legacy protection could not be exhaustively verified. GitHub's Actions App ID
15368 was confirmed through `/apps/github-actions`. No remote rules were changed.

Keep the existing update restriction, and review these additive rulesets:

1. [main-checks.json](rulesets/main-checks.json): requires a PR and the single
   `Repository checks` check, with no administrator bypass. This prevents the
   existing administrator exemption from also bypassing checks/direct-push rules.
2. [tag-creators.json](rulesets/tag-creators.json): limits tag creation to the
   administrator role and the GitHub Actions integration. Automation is an
   explicit exception to "only me" because it must create release/dev tags.
3. [stable-tags.json](rulesets/stable-tags.json): forbids modifying/deleting `v*`
   tags without a bypass. Dev tags are outside this namespace and remain removable.

These are reviewable proposals, not installed rules. Verify that only the owner
has administrator access, that the GitHub Actions integration can be selected as
a bypass actor, and that the observed PR check is named `Repository checks`
before enforcing them. Import them through GitHub Settings → Rules → Rulesets
after the first check run exists. Keep Actions policy restricted to reviewed
workflows and never add a broad bypass to the required-check ruleset. If the
Actions integration cannot be granted the proposed tag bypass, do not enable a
rule that would block releases; a dedicated GitHub App would need separate setup.

The Actions secrets endpoint also returned HTTP 403. No secret values were read
or requested; the new workflows use only the repository-scoped GitHub token.
Billing, package visibility and live publishing/deletion permissions remain
unverified until a controlled GitHub run is authorized.

## Local verification

Use Python 3.12 and `requirements-dev.txt` in an isolated virtual environment:

```sh
python -m pip install -r requirements-dev.txt
python -m pip check
python -m pytest -q
python -m unittest discover -s .github/scripts -p 'test_*.py'
actionlint
```

Install ShellCheck and keep it on `PATH` when running actionlint locally.
GitHub Ubuntu runners include ShellCheck, so validating without it misses
embedded-shell diagnostics that CI will enforce.

The cleanup tests run the actual workflow JavaScript against a fake GitHub API
using Node.js; they do not delete remote assets. The release-version tests cover
an empty fork, numeric version ordering and ignoring dev tags. Docker checks
build the unchanged production Dockerfile and exercise health/login plus tests
inside the resulting container. This Cloud environment needs its managed CA
mounted as a BuildKit secret during pip installation; a temporary Dockerfile
outside the checkout supplies that trust without disabling TLS verification or
changing the production Dockerfile.

Functional changes for ADP, shared Drive folders and photo album layouts are
explicitly deferred. No Apple account access or storage migration was performed.
