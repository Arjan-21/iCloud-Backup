"""Exercise the actual cleanup workflow against a fake GitHub API; no network calls."""
import json
from pathlib import Path
import subprocess
import unittest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = yaml.safe_load((ROOT / '.github/workflows/reset-build-label.yml').read_text())['jobs']['cleanup']['steps'][0]['with']['script']
SHA = 'a' * 40
TAG = f'dev-pr-7-{SHA}'
HARNESS = r'''
const fs = require('fs');
const data = JSON.parse(fs.readFileSync(0, 'utf8'));
const calls = [];
const context = {repo: {owner: 'owner', repo: 'repo'}, payload: {
  number: 7, action: data.action || 'closed',
  pull_request: {head: {sha: data.eventSha || 'current'}},
  repository: {owner: {type: 'User'}}
}};
const github = {
  rest: {
    pulls: {get: async () => ({data: {head: {sha: 'current'}, labels: [{name: 'Build'}], merged: true}})},
    issues: {removeLabel: async args => calls.push(['label', args.name])},
    repos: {listReleases: 'releases', deleteRelease: async args => calls.push(['release', args.release_id])},
    git: {listMatchingRefs: 'refs', deleteRef: async args => calls.push(['ref', args.ref])}
  },
  paginate: async route => {
    if (typeof route === 'string' && route.startsWith('GET ')) {
      if (data.packageError) throw {status: data.packageError};
      return data.versions || [];
    }
    return route === 'releases' ? data.releases || [] : data.refs || [];
  },
  request: async route => calls.push(['package', route.split('/').pop()])
};
const run = new Function('github', 'context', 'core', `return (async () => {${data.script}})()`);
run(github, context, {info: () => {}}).then(() => process.stdout.write(JSON.stringify(calls)))
  .catch(error => {process.stderr.write(String(error.status || error)); process.exitCode = 1;});
'''


def run(**data):
    result = subprocess.run(['node', '-e', HARNESS], input=json.dumps({'script': SCRIPT, **data}),
                            text=True, capture_output=True)
    if result.returncode:
        raise RuntimeError(result.stderr)
    return json.loads(result.stdout)


def version(number, *tags):
    return {'id': number, 'metadata': {'container': {'tags': list(tags)}}}


class DevCleanupTests(unittest.TestCase):
    def test_new_commit_removes_only_label(self):
        self.assertEqual(run(action='synchronize', versions=[version(1, TAG)]), [['label', 'Build']])

    def test_delayed_old_commit_event_does_not_remove_new_approval(self):
        self.assertEqual(run(action='synchronize', eventSha='old'), [])

    def test_merge_removes_only_this_pr_temporary_assets(self):
        calls = run(versions=[version(1, TAG, 'dev-pr-7'), version(2, 'dev-pr-8'),
                              version(3, TAG, 'latest'), version(4)],
                    releases=[{'id': 5, 'tag_name': TAG, 'prerelease': True},
                              {'id': 6, 'tag_name': 'v1.0.0', 'prerelease': False}],
                    refs=[{'ref': 'refs/tags/' + TAG}, {'ref': 'refs/tags/dev-pr-70'},
                          {'ref': 'refs/tags/v1.0.0'}])
        self.assertEqual(calls, [['label', 'Build'], ['package', '1'], ['release', 5], ['ref', 'tags/' + TAG]])

    def test_no_package_still_cleans_release_and_tag(self):
        calls = run(packageError=404, releases=[{'id': 5, 'tag_name': TAG, 'prerelease': True}],
                    refs=[{'ref': 'refs/tags/' + TAG}])
        self.assertIn(['release', 5], calls)
        self.assertIn(['ref', 'tags/' + TAG], calls)

    def test_permission_failure_is_reported(self):
        with self.assertRaisesRegex(RuntimeError, '403'):
            run(packageError=403)

    def test_non_prerelease_tag_is_protected(self):
        calls = run(releases=[{'id': 6, 'tag_name': TAG, 'prerelease': False}],
                    refs=[{'ref': 'refs/tags/' + TAG}])
        self.assertEqual(calls, [['label', 'Build']])
