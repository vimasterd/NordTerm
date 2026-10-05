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
window.sessions = [Session('Alpha'),Session('Beta'),Session('Gamma')]
window.refresh()
opened = []
window.open_session = lambda *args: opened.append(args)
errors = []
def click():
    first, last = window.session_list.get_row_at_index(0), window.session_list.get_row_at_index(2)
    x, y = first.translate_coordinates(window, 20, 10)
    tx, ty = last.translate_coordinates(window, 20, last.get_allocated_height()-5)
    xid=str(window.get_window().get_xid())
    # Schedule motion as separate events so GTK can process drag initiation.
    subprocess.run(['xdotool','mousemove','--window',xid,str(x),str(y),'mousedown','1'],check=True)
    def motion():
        subprocess.run(['xdotool','mousemove','--window',xid,str(tx),str(ty)],check=True)
        GLib.timeout_add(300, hover)
        return False
    def hover():
        subprocess.run(['xdotool','mousemove','--window',xid,str(tx+2),str(ty)],check=True)
        GLib.timeout_add(300,release)
        return False
    def release():
        subprocess.run(['xdotool','mouseup','1'],check=True)
        GLib.timeout_add(500,verify)
        return False
    GLib.timeout_add(300,motion)
    return False

def verify():
    try:
        assert not opened, 'Drag activated a connection'
        assert [s.name for s in window.sessions]==['Beta','Gamma','Alpha'], [s.name for s in window.sessions]
        assert [s.name for s in window.store.load()]==['Beta','Gamma','Alpha']
        print('Real mouse drag reorders sessions and saves without connecting')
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
