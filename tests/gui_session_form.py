"""Real dynamic session form, ports, serial settings and inactive future protocols."""
import os
from pathlib import Path
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
root = tempfile.TemporaryDirectory()
os.environ['XDG_CONFIG_HOME'] = root.name
os.environ['XDG_DATA_HOME'] = str(Path(root.name) / 'data')
from nordterm.app import Gtk, Gio, GLib, Window
from nordterm.widgets import ChoiceButton
from nordterm.i18n import tr
from nordterm import serial_support
serial_support.devices = lambda: ['/dev/ttyUSB0', '/dev/serial/by-id/test-uart']
app = Gtk.Application(application_id='io.github.vimasterd.NordTerm.SessionFormTest', flags=Gio.ApplicationFlags.NON_UNIQUE)
app.register(None)
window = Window(app)
errors, opened = [], []
window.error = lambda error: errors.append(str(error))
window.open_session = lambda profile, command=None: opened.append(profile)

def drive():
    dialog = next(d for d in Gtk.Window.list_toplevels() if isinstance(d, Gtk.Dialog) and d.get_visible())
    grid = next(c for c in dialog.get_content_area().get_children() if isinstance(c, Gtk.Grid))
    labels = {child.get_text(): child for child in grid.get_children() if isinstance(child, Gtk.Label)}
    def field(name):
        label = labels[tr(name)]
        row = grid.child_get_property(label, 'top-attach')
        return grid.get_child_at(1, row)
    try:
        protocol = field('Protocol')
        assert isinstance(protocol, ChoiceButton)
        for row in protocol.rows.get_children():
            assert row.get_sensitive() == (row.identity in ('ssh', 'local', 'telnet', 'serial', 'rdp'))
        port = field('Port')
        assert port.get_text() == '22'
        assert field('User').get_visible()
        port.set_text('2222')
        protocol.set_active_id('telnet')
        assert port.get_text() == '23' and port.get_visible()
        assert not field('User').get_visible()
        port.set_text('2323')
        protocol.set_active_id('local')
        assert not port.get_visible() and not field('Baud rate').get_visible()
        protocol.set_active_id('ssh')
        assert port.get_text() == '2222'
        protocol.set_active_id('telnet')
        assert port.get_text() == '2323'
        protocol.set_active_id('rdp')
        assert port.get_text() == '3389'
        assert field('Domain').get_visible() and field('Share clipboard').get_visible()
        assert field('Redirect printers').get_visible() and not field('Identity file').get_visible()
        protocol.set_active_id('serial')
        assert not port.get_visible() and field('Baud rate').get_visible()
        assert not field('Save password').get_visible()
        field('Name').set_text('Serial test')
        host_box = field('Host')
        host = next(w for w in host_box.get_children() if isinstance(w, Gtk.Entry))
        host.set_text('/dev/ttyUSB0')
        field('Baud rate').set_active_id('57600')
        field('Data bits').set_active_id('7')
        field('Stop bits').set_active_id('2')
        field('Parity').set_active_id('even')
        field('Flow control').set_active_id('hardware')
        dialog.response(Gtk.ResponseType.OK)
    except Exception as exc:
        errors.append(str(exc))
        dialog.response(Gtk.ResponseType.CANCEL)
    return False

def run():
    GLib.timeout_add(100, drive)
    window.new_session()
    try:
        assert not errors, errors
        profile = window.store.load()[0]
        assert (profile.protocol, profile.host, profile.baud, profile.data_bits, profile.stop_bits, profile.parity, profile.flow_control) == ('serial', '/dev/ttyUSB0', 57600, 7, 2, 'even', 'hardware')
        assert not profile.user and not profile.key and not profile.monitoring and not profile.save_password
        assert len(opened) == 1
        print('Dynamic form: protocol fields/default ports/custom ports, disabled future protocols and serial persistence passed')
    except Exception as exc:
        errors.append(str(exc))
    window.destroy()
    Gtk.main_quit()
    return False
GLib.idle_add(run)
Gtk.main()
assert not errors, errors
