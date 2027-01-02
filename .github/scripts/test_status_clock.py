"""Exercise the actual dashboard and account clocks without API requests."""
from pathlib import Path
import subprocess
import unittest


class StatusClockTests(unittest.TestCase):
    def test_running_duration_ticks_and_completed_duration_stays_fixed(self):
        root=Path(__file__).resolve().parents[2]
        for name,factory in [('account_detail.html',"accountConfig('test@example.test')"),('index.html','dashboard()')]:
            with self.subTest(page=name):
                template=(root/'app/templates'/name).read_text()
                fn='function accountConfig(' if 'account_' in name else 'function dashboard('
                source=template[template.index(fn):template.index('</script>',template.index(fn))]
                harness="""
const assert = require('assert/strict');
let now = Date.parse('2026-01-02T10:02:00Z');
Date.now = () => now;
const timers = [];
global.setInterval = (callback, delay) => {timers.push({callback,delay}); return timers.length};
global.clearInterval = () => {};
global.t = (key,values) => JSON.stringify(values);
eval(require('fs').readFileSync(0,'utf8'));
(async () => {
 const screen = FACTORY;
 for (const method of ['loadAccount','loadConfig','loadBackupStatus','loadAccounts',
   'loadSchedule','loadStorageStats','loadBackupDiskUsage','loadBackupStatuses','loadIcloudStorage']) {
   if (screen[method]) screen[method] = async () => {};
 }
 await screen.init();
 const status = {status:'running',last_backup_started_at:'2026-01-02T10:00:00Z',last_backup_duration_seconds:999};
 assert.equal(screen.durationSeconds(status),120);
 now += 1000;
 timers.find(timer=>timer.delay===1000).callback();
 assert.equal(screen.durationSeconds(status),121);
 assert.equal(screen.formatDuration(0),JSON.stringify({s:0}));
 status.status = 'success';
 status.last_backup_duration_seconds = 42;
 now += 10000;
 timers.find(timer=>timer.delay===1000).callback();
 assert.equal(screen.durationSeconds(status),42);
 assert.equal(screen.durationSeconds({}),null);
 screen.destroy();
 process.stdout.write('live-clock');
})().catch(error=>{console.error(error);process.exitCode=1});
""".replace('FACTORY',factory)
                result=subprocess.run(['node','-e',harness],input=source,text=True,capture_output=True)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertEqual(result.stdout,'live-clock')
