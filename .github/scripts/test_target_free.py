"""Run trusted workflow JavaScript against fake GitHub metadata, never credentials."""
import json
from pathlib import Path
import subprocess
import unittest
import yaml
ROOT=Path(__file__).resolve().parents[2]
def script(file,job):
 return yaml.safe_load((ROOT/'.github/workflows'/file).read_text())['jobs'][job]['steps'][0]['with']['script']
HARNESS=r'''
const d=JSON.parse(require('fs').readFileSync(0,'utf8'));
const out=[];
const owner='owner',repo='repo';
const head='a'.repeat(40);
const run={id:42,run_number:3,run_attempt:1,event:'pull_request',conclusion:'success',path:'.github/workflows/build-label.yml',head_sha:head,head_repository:{full_name:'owner/repo'},actor:{login:owner},triggering_actor:{login:owner},pull_requests:[{number:7}],created_at:'2027-01-01T10:00:30Z',...d.run};
const pr={number:7,state:'open',base:{ref:'main'},head:{sha:head,repo:{full_name:'owner/repo'}},labels:[{name:'Build'}],...d.pr};
const context={repo:{owner,repo},payload:{workflow_run:{...run,...d.trigger},repository:{default_branch:'main'}}};
const github={rest:{
 actions:{getWorkflowRun:async()=>({data:run}),listJobsForWorkflowRunAttempt:'jobs'},
 pulls:{get:async()=>({data:pr})},
 repos:{listReleases:'releases',getContent:async ({ref})=>({data:{type:'file',sha:d.modified&&ref===head?'changed':'trusted'}})},
 issues:{listEvents:'events',removeLabel:async args=>out.push(['remove',args.issue_number])}
},paginate:async route=>route==='releases'?[]:route==='jobs'?[{name:'Build and test (read only)',conclusion:d.jobConclusion||'success'}]:[{event:'labeled',label:{name:'Build'},created_at:d.labelDate||'2027-01-01T10:00:20Z'}]};
const core={setOutput:(k,v)=>out.push([k,v]),notice:()=>{}};
new Function('github','context','core',`return(async()=>{${d.script}})()`)(github,context,core).then(()=>process.stdout.write(JSON.stringify(out))).catch(e=>{console.error(e);process.exitCode=1});
'''
def run(source,**fixture):
 r=subprocess.run(['node','-e',HARNESS],input=json.dumps({'script':source,**fixture}),text=True,capture_output=True)
 if r.returncode:raise AssertionError(r.stderr)
 return json.loads(r.stdout)

class TargetFreeTests(unittest.TestCase):
 def test_valid_owner_request_may_publish(self):
  result=run(script('publish-dev.yml','publish'))
  self.assertIn(['publish','true'],result)
  self.assertIn(['number','7'],result)
  self.assertIn(['head','a'*40],result)

 def test_untrusted_or_stale_requests_never_publish(self):
  cases=[{'run':{'actor':{'login':'someone'}}},
         {'run':{'triggering_actor':{'login':'someone'}}},
         {'run':{'head_repository':{'full_name':'fork/repo'}}},
         {'run':{'event':'push'}},{'run':{'conclusion':'failure'}},
         {'run':{'path':'.github/workflows/other.yml'}},
         {'run':{'pull_requests':[]}},{'pr':{'labels':[]}},
         {'pr':{'state':'closed'}},{'pr':{'head':{'sha':'old','repo':{'full_name':'owner/repo'}}}},
         {'trigger':{'run_attempt':2}},{'modified':True},{'jobConclusion':'skipped'},{'jobConclusion':'failure'}]
  for case in cases:
   with self.subTest(case=case):self.assertNotIn(['publish','true'],run(script('publish-dev.yml','publish'),**case))

 def test_new_commit_resets_only_old_label_approval(self):
  s=script('reset-build-label.yml','reset')
  self.assertEqual(run(s,run={'path':'.github/workflows/checks.yml'}),[['remove',7]])
  self.assertEqual(run(s,run={'path':'.github/workflows/checks.yml'},labelDate='2027-01-01T10:00:40Z'),[])

 def test_delayed_or_unrelated_checks_cannot_remove_new_label(self):
  s=script('reset-build-label.yml','reset')
  for fixture in [{'run':{'path':'.github/workflows/other.yml'}},
                  {'run':{'path':'.github/workflows/checks.yml','head_sha':'old'}},
                  {'run':{'path':'.github/workflows/checks.yml','head_repository':{'full_name':'fork/repo'}}}]:
   with self.subTest(fixture=fixture):self.assertEqual(run(s,**fixture),[])
