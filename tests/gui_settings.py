"""Exercise password rotation through the real settings dialogs."""
import os
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
root = tempfile.TemporaryDirectory()
os.environ['XDG_CONFIG_HOME'] = root.name
os.environ['XDG_DATA_HOME'] = str(Path(root.name) / 'data')
from nordterm.core import Store
from nordterm.vault import MasterVault, LocalUnlock, atomic_json
store = Store()
atomic_json(store.root / 'settings.json', {'password_storage': 'master'})
vault = MasterVault(store.root / 'passwords.enc')
vault.unlock('old-master-password')
vault.set('resource', 'saved-secret')
LocalUnlock(vault.path).remember(vault)
from nordterm.app import Gtk, Gio, GLib, Window
from nordterm.i18n import tr
from nordterm.widgets import ChoiceButton
app = Gtk.Application(application_id='io.github.vimasterd.NordTerm.SettingsTest', flags=Gio.ApplicationFlags.NON_UNIQUE)
app.register(None)
window = Window(app)
errors, state = [], {'stage': 0}
window.error = lambda error: errors.append(str(error))

def children(widget):
    yield widget
    if isinstance(widget, Gtk.Container):
        for child in widget.get_children():
            yield from children(child)

def drive():
    dialogs = [d for d in Gtk.Window.list_toplevels() if isinstance(d, Gtk.Dialog) and d.get_visible()]
    for dialog in dialogs:
        if state['stage'] == 0 and dialog.get_title() == tr('Settings'):
            assert any(isinstance(w, ChoiceButton) for w in children(dialog))
            state['stage'] = 1
            control = next(w for w in children(dialog) if isinstance(w, Gtk.Button) and w.get_label() == tr('Change master password'))
            GLib.idle_add(lambda: (control.clicked(), False)[-1])
        elif state['stage'] == 1 and dialog.get_title() == tr('Change master password'):
            entries = [w for w in children(dialog) if isinstance(w, Gtk.Entry)]
            for entry, value in zip(entries, ('old-master-password', 'new-master-password', 'new-master-password')):
                entry.set_text(value)
            state['stage'] = 2
            dialog.response(Gtk.ResponseType.OK)
        elif state['stage'] == 2 and isinstance(dialog, Gtk.MessageDialog):
            assert dialog.get_property('text') == tr('Master password changed')
            state['stage'] = 3
            dialog.response(Gtk.ResponseType.OK)
        elif state['stage'] == 3 and dialog.get_title() == tr('Settings'):
            state['stage'] = 4
            dialog.response(Gtk.ResponseType.OK)
    return state['stage'] < 4

def run():
    GLib.timeout_add(100, drive)
    window.settings()
    try:
        assert state['stage'] == 4 and not errors, errors
        reopened = MasterVault(vault.path)
        reopened.unlock('new-master-password')
        assert reopened.get('resource') == 'saved-secret'
        assert LocalUnlock(vault.path).restore(MasterVault(vault.path))
        print('Settings: master-password rotation preserves records and refreshes automatic unlock passed')
    except Exception as exc:
        errors.append(str(exc))
    window.destroy()
    Gtk.main_quit()
    return False
GLib.idle_add(run)
GLib.timeout_add_seconds(30, lambda: (errors.append('Timeout'), Gtk.main_quit(), False)[-1])
Gtk.main()
assert not errors, errors
