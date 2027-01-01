"""Security regression checks for privilege boundaries and release identity."""
import copy
import json
from pathlib import Path
import subprocess
import unittest
import yaml

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    return yaml.safe_load((ROOT / '.github/workflows' / name).read_text())


def isolated(workflow, publisher=None):
    jobs = workflow['jobs']
    pub = publisher or jobs['publish']
    assert all(value == 'read' for value in jobs['build']['permissions'].values())
    for step in jobs['build']['steps']:
        assert not step.get('uses','').startswith('docker/login-action')
        assert 'docker push' not in step.get('run','')
    for step in pub['steps']:
        assert not step.get('uses','').startswith(('actions/checkout','docker/build-push-action'))
        script = step.get('run','')
        assert 'docker run' not in script and 'docker build' not in script
        assert '.github/scripts/' not in script
        for line in script.splitlines():
            if 'gh release ' in line: assert '--repo "$GITHUB_REPOSITORY"' in line
    upload=next(s for s in jobs['build']['steps'] if s.get('id')=='archive')
    download=next(s for s in pub['steps'] if s.get('uses','').startswith('actions/download-artifact'))
    name=download['with']['name'].replace('github.event.workflow_run.id','github.run_id').replace('github.event.workflow_run.run_attempt','github.run_attempt')
    assert name==upload['with']['name']
    assert upload['with']['retention-days']==1


class IsolationTests(unittest.TestCase):
    def test_build_and_publish_are_separated(self):
        isolated(load('release-main.yml'))
        isolated(load('build-label.yml'),load('publish-dev.yml')['jobs']['publish'])

    def test_no_target_event_remains(self):
        for path in (ROOT/'.github/workflows').glob('*.yml'):
            data=yaml.safe_load(path.read_text());events=data.get(True,data.get('on',{}))
            assert 'pull_request_target' not in events

    def test_contract_rejects_privileged_builder(self):
        w=load('build-label.yml');w['jobs']['build']['permissions']['contents']='write'
        with self.assertRaises(AssertionError):isolated(w,load('publish-dev.yml')['jobs']['publish'])

    def test_contract_rejects_application_execution_in_publisher(self):
        w=load('release-main.yml');w['jobs']['publish']['steps'].append({'run':'docker run unsafe-image'})
        with self.assertRaises(AssertionError):isolated(w)

    def test_contract_rejects_artifact_substitution(self):
        w=load('release-main.yml')
        next(s for s in w['jobs']['publish']['steps'] if s.get('uses','').startswith('actions/download-artifact'))['with']['name']='other-run'
        with self.assertRaises(AssertionError):isolated(w)

    def test_owner_head_and_cross_run_download_guards_remain(self):
        assert 'github.repository_owner' in load('build-label.yml')['jobs']['build']['if']
        steps=load('publish-dev.yml')['jobs']['publish']['steps']
        download=next(s for s in steps if s.get('uses','').startswith('actions/download-artifact'))
        assert download['with']['run-id']=='${{ github.event.workflow_run.id }}'
        assert download['with']['github-token']=='${{ github.token }}'
        assert 'release_approved' in steps[-1]['if']

    def test_contract_rejects_missing_repository_context(self):
        w=load('release-main.yml');w['jobs']['publish']['steps'][-1]['run']=w['jobs']['publish']['steps'][-1]['run'].replace(' --repo "$GITHUB_REPOSITORY"','')
        with self.assertRaises(AssertionError):isolated(w)

    def test_stable_version_is_checked_against_authoritative_metadata(self):
        script=load('release-main.yml')['jobs']['publish']['steps'][0]['with']['script']
        harness=r'''
const data=JSON.parse(require('fs').readFileSync(0,'utf8'));
process.env.RELEASE_TAG=data.tag;
const calls=[];
const github={paginate:async()=>data.refs||[{ref:'refs/tags/v0.15.17',object:{type:'commit',sha:'old'}}],rest:{git:{listMatchingRefs:'refs',getTag:async()=>({data:{object:{type:'commit',sha:'current'}}})},repos:{getContent:async()=>({data:{content:Buffer.from('## [0.15.16] - date').toString('base64')}})}}};
const context={repo:{owner:'owner',repo:'repo'},sha:'current'};
const run=new Function('github','context','core',`return(async()=>{${data.script}})()`);
run(github,context,{setOutput:(k,v)=>calls.push([k,v])}).then(()=>process.stdout.write(JSON.stringify(calls))).catch(()=>{process.exitCode=1});
'''
        for tag,refs,expected in [
            ('v0.15.18',None,0), ('v0.15.19',None,1), ('bad-tag',None,1),
            ('v0.15.17',None,1),
            ('v0.15.17',[{'ref':'refs/tags/v0.15.17','object':{'type':'commit','sha':'current'}}],0),
            ('v0.15.17',[{'ref':'refs/tags/v0.15.17','object':{'type':'tag','sha':'annotated'}}],0)]:
            with self.subTest(tag=tag,refs=refs):
                result=subprocess.run(['node','-e',harness],input=json.dumps({'script':script,'tag':tag,'refs':refs}),text=True,capture_output=True)
                self.assertEqual(result.returncode,expected,result.stderr)
