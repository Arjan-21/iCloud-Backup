"""Run the actual account-page initializer without contacting Apple."""
from pathlib import Path
import subprocess
import unittest


class AccountPageTests(unittest.TestCase):
    def test_opening_account_page_never_discovers_apple_services(self):
        template = (Path(__file__).resolve().parents[2] / 'app/templates/account_detail.html').read_text()
        source = template[template.index('function accountConfig('):template.index('</script>', template.index('function accountConfig('))]
        harness = """
    const data = require('fs').readFileSync(0, 'utf8');
    global.setInterval = () => 1;
    global.t = key => key;
    eval(data);
    const screen = accountConfig('test@example.test');
    screen.loadAccount = async () => {screen.account = {status: 'authenticated'}};
    screen.loadConfig = async () => {};
    screen.loadBackupStatus = async () => {};
    screen.loadDriveFolders = async () => {throw Error('Drive discovery on page open')};
    screen.loadPhotoLibraries = async () => {throw Error('Photos discovery on page open')};
    screen.init().then(() => process.stdout.write('local-only')).catch(e => {console.error(e);process.exitCode=1});
    """
        result = subprocess.run(['node', '-e', harness], input=source, text=True, capture_output=True)
        assert result.returncode == 0, result.stderr
        assert result.stdout == 'local-only'
