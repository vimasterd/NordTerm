"""Protocol-specific fields and asynchronous host serial-device discovery."""
import threading
from gi.repository import Gtk, GLib
from .core import ENABLED_PROTOCOLS
from .widgets import ChoiceButton
from .i18n import tr


def configure_session_form(dialog, grid, widgets, labels):
    protocol = widgets['Protocol']
    initial = protocol.get_active_id()
    ports = {'ssh': '22', 'telnet': '23', 'rdp': '3389'}
    if initial in ports:
        ports[initial] = widgets['Port'].get_text()
    state = {'protocol': initial, 'closed': False, 'generation': 0, 'scanned': False}
    dialog.connect('destroy', lambda *_: state.update(closed=True))
    host = widgets['Host / device']
    position = grid.child_get_property(host, 'top-attach')
    grid.remove(host)
    host_box = Gtk.Box(spacing=5)
    host_box.pack_start(host, True, True, 0)
    devices = ChoiceButton()
    devices.caption.set_text(tr('Choose device'))
    devices.connect('changed', lambda choice: host.set_text(choice.get_active_id() or ''))
    refresh = Gtk.Button(label=tr('Refresh'))
    host_box.pack_start(devices, False, False, 0)
    host_box.pack_start(refresh, False, False, 0)
    grid.attach(host_box, 1, position, 1, 1)
    note = Gtk.Label(xalign=0, wrap=True, max_width_chars=65)
    grid.attach(note, 0, len(widgets), 2, 1)

    def scan(*_):
        from .serial_support import devices as find_devices
        state['scanned'] = True
        state['generation'] += 1
        generation = state['generation']
        refresh.set_sensitive(False)
        note.set_text(tr('Looking for serial devices…'))
        def work():
            try:
                paths, error = find_devices(), None
            except Exception as exc:
                paths, error = [], str(exc)
            def done():
                if state['closed'] or generation != state['generation']:
                    return False
                for row in devices.rows.get_children():
                    devices.rows.remove(row)
                devices.items.clear()
                devices.active_id = None
                devices.caption.set_text(tr('Choose device'))
                for path in paths:
                    devices.append(path, path)
                devices.set_sensitive(bool(paths))
                refresh.set_sensitive(True)
                if protocol.get_active_id() == 'serial':
                    note.set_text(tr('Select a device or enter its /dev/ path.') if paths else
                                  tr('No serial devices found. Enter the /dev/ path manually.'))
                    if error:
                        note.set_tooltip_text(error)
                return False
            GLib.idle_add(done)
        threading.Thread(target=work, daemon=True).start()
    refresh.connect('clicked', scan)

    common = {'Name', 'Protocol'}
    fields = {
        'local': set(),
        'telnet': {'Host / device', 'Port', 'Monitoring'},
        'ssh': {'Host / device', 'Port', 'User', 'Identity file', 'SSH gateway', 'X11 forwarding',
                'Monitoring', 'Password (blank = keep saved)', 'Save password'},
        'rdp': {'Host / device', 'Port', 'User', 'Domain', 'Password (blank = keep saved)', 'Save password', 'Share clipboard', 'Redirect printers'},
        'serial': {'Host / device', 'Baud rate', 'Data bits', 'Stop bits', 'Parity', 'Flow control'},
    }
    def changed(*_):
        current = protocol.get_active_id()
        previous = state['protocol']
        if current != previous:
            if previous in ports:
                ports[previous] = widgets['Port'].get_text()
            if current in ports:
                widgets['Port'].set_text(ports[current])
            state['protocol'] = current
        allowed = common | fields.get(current, set())
        for key, widget in widgets.items():
            labels[key].set_visible(key in allowed)
            (host_box if key == 'Host / device' else widget).set_visible(key in allowed)
        labels['Host / device'].set_text(tr('Serial device') if current == 'serial' else tr('Host'))
        devices.set_visible(current == 'serial')
        refresh.set_visible(current == 'serial')
        note.set_visible(current == 'serial' or current not in ENABLED_PROTOCOLS)
        dialog.set_response_sensitive(Gtk.ResponseType.OK, current in ENABLED_PROTOCOLS)
        if current == 'serial' and not state['scanned']:
            scan()
        elif current not in ENABLED_PROTOCOLS:
            note.set_text(tr('This protocol is planned for a future version'))
    protocol.connect('changed', changed)
    dialog.show_all()
    changed()
    return changed
