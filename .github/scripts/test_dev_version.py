"""Exercise the actual inline version calculator in builder and trusted publisher."""
import json
from pathlib import Path
import subprocess
import unittest
import yaml
ROOT=Path(__file__).resolve().parents[2]
def functions():
 build=yaml.safe_load((ROOT/'.github/workflows/build-label.yml').read_text())
 publish=yaml.safe_load((ROOT/'.github/workflows/publish-dev.yml').read_text())
 a=next(s['with']['script'] for s in build['jobs']['build']['steps'] if s.get('id')=='version')
 b=publish['jobs']['publish']['steps'][0]['with']['script']
 return a.split('const {owner, repo} = context.repo;')[0], b.split('const {owner, repo} = context.repo;')[0]
def release(tag,**kwargs):
 return {'tag_name':tag,'draft':False,'prerelease':False,'published_at':'2027-01-01T10:00:00Z',**kwargs}
def calculate(releases,**kwargs):
 run={'run_number':3,'run_attempt':1,'created_at':'2027-01-01T11:00:00Z',**kwargs}
 source=functions()[0]+"\nconst d=JSON.parse(require('fs').readFileSync(0,'utf8'));process.stdout.write(devVersion(d.releases,2,d.run));"
 return subprocess.run(['node','-e',source],input=json.dumps({'releases':releases,'run':run}),text=True,capture_output=True)
class DevVersionTests(unittest.TestCase):
 def test_builder_and_publisher_compute_identically(self):
  self.assertEqual(*functions())
 def test_numeric_version_order_and_prerelease_filter(self):
  result=calculate([release('v0.15.9'),release('v0.15.20'),release('v99.0.0',draft=True),release('v98.0.0',prerelease=True),release('v0.15.21-dev.pr.2.2.1',prerelease=True)])
  self.assertEqual(result.returncode,0,result.stderr)
  self.assertEqual(result.stdout,'v0.15.21-dev.pr.2.3.1')
 def test_release_after_build_start_does_not_change_base(self):
  result=calculate([release('v0.15.20'),release('v1.0.0',published_at='2027-01-01T12:00:00Z')])
  self.assertEqual(result.stdout,'v0.15.21-dev.pr.2.3.1')
 def test_retries_get_unique_versions(self):
  self.assertEqual(calculate([],run_attempt=2).stdout,'v0.0.1-dev.pr.2.3.2')
 def test_invalid_identity_is_rejected(self):
  for args in [{'run_number':0},{'run_attempt':-1},{'created_at':'invalid'}]:
   with self.subTest(args=args):self.assertNotEqual(calculate([],**args).returncode,0)
