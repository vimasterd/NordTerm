"""A saved encrypted password must start monitoring before any SSH terminal."""
import json
import os
from pathlib import Path
import time
from nordterm.core import Store, Session
from nordterm.auth import credential_key
from nordterm.vault import MasterVault, LocalUnlock, atomic_json
from nordterm.monitoring import sampling_key

config = json.loads(Path(os.environ['NORDTERM_PASSWORD_FIXTURE']).read_text())
store = Store()
os.environ['XDG_DATA_HOME'] = str(store.root / 'test-data')
profile = Session('Boot monitor', 'ssh', '127.0.0.1', 'nordtermtest', config['port'], monitoring=True, save_password=True)
store.save([profile])
atomic_json(store.root / 'settings.json', {'password_storage': 'master', 'remember_master': True})
vault = MasterVault(store.root / 'passwords.enc')
vault.unlock('test-master-password')
vault.set(credential_key(profile), 'NordTerm-test-only-2026')
LocalUnlock(vault.path).remember(vault)
vault.clear()
original = Session.command
def trusted(self):
    command = original(self)
    if self.protocol == 'ssh':
        return command[:-1] + ['-o', 'StrictHostKeyChecking=yes', '-o', 'UserKnownHostsFile=' + config['known'], command[-1]]
    return command
Session.command = trusted
from nordterm.app import Gtk, Gio, GLib, Window
app = Gtk.Application(application_id='io.github.vimasterd.NordTerm.BootTest', flags=Gio.ApplicationFlags.NON_UNIQUE)
app.register(None)
window = Window(app)
errors = []
window.error = lambda error: errors.append(str(error))
window.auth.prompt = lambda *_: (_ for _ in ()).throw(AssertionError('Monitoring asked for a password'))
started = time.monotonic()
def check():
    sample = window.samples.get(sampling_key(profile), {}).get('data')
    if not sample or sample.get('cpu') is None:
        if time.monotonic() - started < 35:
            return True
        errors.append('No boot metrics: ' + str(sample))
    try:
        assert sample and sample['available'] and sample['memory'] is not None and sample['cpu'] is not None
        assert not any(s['session'].protocol == 'ssh' for s in window.terminals.values())
        assert not errors, errors
        print('Startup monitoring with real saved encrypted password, no prompt and no SSH terminal passed')
    except Exception as exc:
        errors.append(str(exc))
    window.destroy()
    Gtk.main_quit()
    return False
GLib.timeout_add_seconds(1, check)
Gtk.main()
assert not errors, errors
