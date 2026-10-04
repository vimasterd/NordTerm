"""Real X11 mouse regression: right click must never activate a session."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
config = tempfile.TemporaryDirectory()
os.environ['XDG_CONFIG_HOME'] = config.name
os.environ['SHELL'] = '/bin/sh'
from nordterm.app import Gtk, Gdk, Gio, GLib, Window, Session
import gi
gi.require_version('GdkX11', '3.0')
from gi.repository import GdkX11
app = Gtk.Application(application_id='io.github.vimasterd.NordTerm.MouseTest', flags=Gio.ApplicationFlags.NON_UNIQUE)
app.register(None)
window = Window(app)
window.sessions = [Session('Mouse test', 'ssh', 'must-not-connect.invalid')]
window.refresh()
opened = []
window.open_session = lambda *args: opened.append(args)
errors = []
def click():
    row = window.session_list.get_row_at_index(0)
    x, y = row.translate_coordinates(window, 15, 15)
    subprocess.run(['xdotool', 'mousemove', '--window', str(window.get_window().get_xid()), str(x), str(y), 'click', '3'], check=True)
    GLib.timeout_add(500, verify)
    return False

def verify():
    try:
        assert not opened, 'Right click activated a connection'
        assert window.context_menu.get_visible(), 'Context menu did not open'
        labels = [item.get_label() for item in window.context_menu.get_children()]
        assert len(labels) == 4, labels
        print('Real mouse: right click opens context menu without starting SSH')
    except Exception as exc:
        errors.append(exc)
    finally:
        window.destroy()
        Gtk.main_quit()
    return False
GLib.timeout_add_seconds(1, click)
Gtk.main()
if errors:
    raise errors[0]
