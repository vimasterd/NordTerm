"""Real GtkSource widgets and master-password dialog/storage integration."""
import os
from pathlib import Path
import sys
import tempfile
import threading
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
root = tempfile.TemporaryDirectory()
os.environ['XDG_CONFIG_HOME'] = root.name
os.environ['XDG_DATA_HOME'] = str(Path(root.name) / 'data')
from nordterm.app import Gtk, GLib, Gio, Window, Session
from nordterm.editor import source_view
from nordterm.files import RemoteBrowser, file_icon
from nordterm.vault import settings, atomic_json
from nordterm.auth import PasswordStorage

app = Gtk.Application(application_id='io.github.vimasterd.NordTerm.EditorVaultTest', flags=Gio.ApplicationFlags.NON_UNIQUE)
app.register(None)
window = Window(app)
errors = []
view = source_view('test.py')
assert view.get_show_line_numbers()
assert view.get_buffer().get_language().get_id() == 'python'
assert view.get_buffer().get_highlight_syntax()
view.get_buffer().set_text('# NordTerm syntax preview\nimport json\n\ndef load_settings(path):\n    with open(path) as stream:\n        return json.load(stream)\n')
scroll = Gtk.ScrolledWindow()
scroll.add(view)
window.add_tab(scroll, 'settings.py')
readonly = source_view('config.json', True)
assert not readonly.get_editable() and readonly.get_show_line_numbers()
assert readonly.get_buffer().get_language().get_id() == 'json'
assert isinstance(file_icon('folder', True), Gio.Icon)
# A failed or repeated navigation must not consume browser history.
browser = RemoteBrowser(window, type('Connection', (), {'ready': True})())
browser.work = lambda operation, done, **kw: done((operation(type('Files', (), {'listdir': lambda _, path: (path, [])})())))
browser.load('/root'); browser.load('/etc'); browser.load('/etc')
assert browser.history == ['/root']
browser.back()
assert browser.current == '/root' and not browser.history
browser.destroy()
values = {'language': 'en', 'password_storage': 'master'}
atomic_json(window.store.root / 'settings.json', values)
window.auth.vault = PasswordStorage(window)
profile = Session('Encrypted test', 'ssh', 'example.invalid')
completed = threading.Event()
prompt_count = [0]

def children(widget):
    yield widget
    if isinstance(widget, Gtk.Container):
        for child in widget.get_children():
            yield from children(child)

def answer():
    for dialog in Gtk.Window.list_toplevels():
        if isinstance(dialog, Gtk.Dialog) and dialog.get_visible():
            entries = [child for child in children(dialog) if isinstance(child, Gtk.Entry)]
            if entries:
                prompt_count[0] += 1
                for entry in entries:
                    entry.set_text('test-master-password')
                dialog.response(Gtk.ResponseType.OK)
    return not completed.is_set()

def work():
    try:
        window.auth.vault.set(profile, 'session-secret-value')
        assert window.auth.vault.get(profile) == 'session-secret-value'
        window.auth.vault.master.clear()
        # New provider simulates application restart and unlocks the same vault.
        reopened = PasswordStorage(window)
        assert reopened.get(profile) == 'session-secret-value'
        assert settings(window.store.root) == values
        assert prompt_count[0] == 1, 'Master password was requested again after reopening'
        assert 'session-secret-value' not in (window.store.root / 'passwords.enc').read_text()
    except Exception as exc:
        errors.append(str(exc))
    completed.set()
    GLib.idle_add(finish)

def finish():
    if os.environ.get('NORDTERM_SCREENSHOT'):
        from gi.repository import Gdk
        picture = Gdk.pixbuf_get_from_window(window.get_window(), 0, 0, window.get_allocated_width(), window.get_allocated_height())
        picture.savev(os.environ['NORDTERM_SCREENSHOT'], 'png', [], [])
    window.destroy()
    Gtk.main_quit()
    return False

GLib.timeout_add(100, answer)
GLib.timeout_add_seconds(25, lambda: (errors.append('Timeout'), finish(), False)[-1])
threading.Thread(target=work, daemon=True).start()
Gtk.main()
assert not errors, errors
print('GtkSource line numbers/languages/read-only, file icons/back and master-vault creation/automatic reopening passed')
