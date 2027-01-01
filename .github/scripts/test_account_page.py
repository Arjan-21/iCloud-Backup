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
    screen.loadPhotoAlbums = async () => {throw Error('Album discovery on page open')};
    screen.init().then(() => process.stdout.write('local-only')).catch(e => {console.error(e);process.exitCode=1});
    """
        result = subprocess.run(['node', '-e', harness], input=source, text=True, capture_output=True)
        assert result.returncode == 0, result.stderr
        assert result.stdout == 'local-only'

    def test_album_loading_preserves_saved_selection_on_failure(self):
        template = (Path(__file__).resolve().parents[2] / 'app/templates/account_detail.html').read_text()
        source = template[template.index('function accountConfig('):template.index('</script>', template.index('function accountConfig('))]
        harness = """
    const assert = require('assert/strict');
    global.t = key => key;
    eval(require('fs').readFileSync(0, 'utf8'));
    (async () => {
      const screen = accountConfig('test@example.test');
      screen.config.photos_personal_album_ids = ['saved'];
      screen.config.photos_personal_excluded_album_ids = ['excluded'];
      global.fetch = async () => ({ok:false});
      await screen.loadPhotoAlbums('primary');
      assert.deepEqual(screen.config.photos_personal_album_ids, ['saved']);
      assert.deepEqual(screen.config.photos_personal_excluded_album_ids, ['excluded']);
      assert(screen.albumErrors.primary);
      assert.equal(screen.albumLoading.primary, false);
      global.fetch = async url => {
        assert(url.includes('library=primary'));
        return {ok:true, json:async () => [{id:'saved',path:'Trips/Holiday'}]};
      };
      await screen.loadPhotoAlbums('primary');
      assert.deepEqual(screen.config.photos_personal_album_ids, ['saved']);
      assert.equal(screen.albumLists.primary[0].path, 'Trips/Holiday');
      assert.equal(screen.albumErrors.primary, '');
      global.fetch = async () => {throw Error('Missing shared ID must not call API')};
      await screen.loadPhotoAlbums('shared');
      assert(screen.albumErrors.shared);
      process.stdout.write('safe-selection');
    })().catch(e => {console.error(e);process.exitCode=1});
    """
        result = subprocess.run(['node', '-e', harness], input=source, text=True, capture_output=True)
        assert result.returncode == 0, result.stderr
        assert result.stdout == 'safe-selection'

    def test_auto_selection_and_bulk_buttons_use_exclusions(self):
        template = (Path(__file__).resolve().parents[2] / 'app/templates/account_detail.html').read_text()
        source = template[template.index('function accountConfig('):template.index('</script>', template.index('function accountConfig('))]
        harness = """
    const assert = require('assert/strict');
    global.t = key => key;
    eval(require('fs').readFileSync(0, 'utf8'));
    const screen = accountConfig('test@example.test');
    // All albums start selected without 140 manual clicks.
    for (let i=0; i<150; i++) assert(screen.isPhotoAlbumSelected('primary', String(i)));
    for (let i=0; i<10; i++) screen.setPhotoAlbumSelected('primary', String(i), false);
    assert.equal(screen.config.photos_personal_album_ids, null);
    assert.equal(screen.config.photos_personal_excluded_album_ids.length, 10);
    assert.equal(screen.isPhotoAlbumSelected('primary', '0'), false);
    assert(screen.isPhotoAlbumSelected('primary', 'new-album'));
    assert(screen.isPhotoAlbumSelected('shared', '0')); // Independent libraries.
    screen.setPhotoAlbumSelected('primary', '0', true);
    screen.setPhotoAlbumSelected('primary', '0', true);
    assert.equal(screen.config.photos_personal_excluded_album_ids.length, 9);
    screen.selectNoPhotoAlbums('primary');
    assert.equal(screen.isPhotoAlbumSelected('primary', 'new-album'), false);
    screen.setPhotoAlbumSelected('primary', 'one', true);
    assert(screen.isPhotoAlbumSelected('primary', 'one'));
    assert.equal(screen.isPhotoAlbumSelected('primary', 'another-new'), false);
    screen.selectAllPhotoAlbums('primary');
    assert.equal(screen.config.photos_personal_album_ids, null);
    assert.deepEqual(screen.config.photos_personal_excluded_album_ids, []);
    assert(screen.isPhotoAlbumSelected('primary', 'another-new'));
    process.stdout.write('auto-exclusions');
    """
        result = subprocess.run(['node', '-e', harness], input=source, text=True, capture_output=True)
        assert result.returncode == 0, result.stderr
        assert result.stdout == 'auto-exclusions'
