"""UI regression: profile actions, persisted tunnels, opt-in monitoring and languages."""
import json
import os
from pathlib import Path
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
config = tempfile.TemporaryDirectory()
os.environ['XDG_CONFIG_HOME'] = config.name
from nordterm.app import Gtk, GLib, Gdk, Window, Session
from nordterm import i18n
from nordterm.monitoring import RemoteSampler
from nordterm.tunnels import save_json
app = Gtk.Application(application_id='io.github.vimasterd.NordTerm.Features')
app.register(None)
window = Window(app)
errors = []
window.error = lambda error: errors.append(str(error))
opened = []
original_open = window.open_session
window.open_session = lambda session, command=None: opened.append((session, command))
window.form = lambda title, fields: dict(Name='Server', Protocol='ssh', **{'Host / device': 'example.invalid',
    'User': 'test', 'Port (0 = default)': '22', 'Identity file': '', 'SSH gateway': '',
    'X11 forwarding': 'No', 'Monitoring': True})
window.new_session()
assert len(window.sessions) == 1 and window.sessions[0].monitoring
session = window.sessions[0]
window.form = lambda title, fields: dict(Name='Renamed', Protocol='ssh', **{'Host / device': 'changed.invalid',
    'User': 'test', 'Port (0 = default)': '2222', 'Identity file': '/tmp/key with spaces', 'SSH gateway': '',
    'X11 forwarding': 'Yes', 'Monitoring': True})
window.new_session(session)
assert len(window.sessions) == 1 and window.sessions[0].uid == session.uid
session = window.sessions[0]
assert session.name == 'Renamed' and session.port == 2222
window.duplicate_session(session)
assert len(window.sessions) == 2 and window.sessions[1].uid != session.uid
window.sessions[1].monitoring = False
window.refresh()
row = window.session_list.get_row_at_index(0)
# Dispatch the actual right-click handler and inspect the generated menu actions.
event = Gdk.EventButton()
event.type = Gdk.EventType.BUTTON_PRESS
event.button = 3
event.window = window.get_window()
assert window.session_menu(row, event)
menus = [w for w in Gtk.Window.list_toplevels() if w.get_visible() and w is not window]
# Persisted selection is exercised with a fake sampler to avoid external network traffic.
calls = []
from nordterm import background
class FakeBackground:
    def __init__(self, session, broker, interactive=False, tunnel=None):
        import time
        self.started = time.monotonic()
        self.ready = False
        self.stopped = False
        self.error = ''
        self.status = 'Connecting'
        self.process = self
        if tunnel:
            opened.append((session, session.tunnel(tunnel['kind'], tunnel['port'], tunnel['destination'], tunnel['destination_port'], tunnel['bind'])))
    def poll(self):
        return None
    def stop(self):
        self.stopped = True
background.BackgroundSSH = FakeBackground
def sample(self, selected, connection=None):
    calls.append(selected.uid)
    return dict(available=True, cpu=12, memory=34, disk=56, download=1024, upload=2048, error='')
RemoteSampler.sample = sample
window.open_monitor()
window.tick()
window.new_tunnel()
manager = window.tunnel_page
window.form = lambda title, fields: {'Name': 'VNC', 'SSH server': fields['SSH server'][0],
    'Type': 'Local forwarding', 'Listening address': '127.0.0.1', 'Listening port': '5901',
    'Destination address': 'localhost', 'Destination port': '5900'}
manager.edit()
assert len(manager.tunnels) == 1
assert json.loads(manager.path.read_text())[0]['port'] == 5901
manager.view.get_selection().select_path(0)
manager.start()
assert '-L' in opened[-1][1] and '127.0.0.1:5901:localhost:5900' in opened[-1][1]
window.close_tab(manager)
window.new_tunnel()
assert len(window.tunnel_page.tunnels) == 1
assert not errors, errors
assert i18n.RU['Local address'] == 'Локальный адрес'
save_json(window.store.root / 'settings.json', {'language': 'ru'})
i18n.configure(window.store.root)
assert i18n.tr('New tunnel') == 'Новый туннель'
save_json(window.store.root / 'settings.json', {'language': 'en'})
i18n.configure(window.store.root)
assert i18n.tr('New tunnel') == 'New tunnel'
def verify():
    try:
        assert calls and set(calls) == {session.uid}, calls
        # Delete selected profile through the same action used by the context menu.
        window.session_list.select_row(window.session_list.get_row_at_index(1))
        window.delete_session()
        assert len(window.store.load()) == 1
        print('UI features: create/edit/duplicate/delete, context menu, tunnel persistence, selected-only monitoring, EN/RU passed')
    except Exception as exc:
        errors.append(exc)
    finally:
        window.destroy()
        Gtk.main_quit()
    return False
GLib.timeout_add_seconds(2, verify)
Gtk.main()
if errors:
    raise AssertionError(errors)
