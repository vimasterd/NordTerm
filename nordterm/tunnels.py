"""Saved tunnel manager with explicit endpoints and start/stop actions."""
import json
import os
import tempfile
import uuid
from gi.repository import Gtk
from .core import Session
from .i18n import tr


def save_json(path, data):
    fd, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as out:
            json.dump(data, out, ensure_ascii=False, indent=2)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


class TunnelManager(Gtk.Box):
    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin=16)
        self.window = window
        self.path = window.store.root / 'tunnels.json'
        self.broken = False
        try:
            self.tunnels = json.loads(self.path.read_text()) if self.path.exists() else []
            if not isinstance(self.tunnels, list) or any(not isinstance(t, dict) or
                not {'id', 'name', 'session', 'kind', 'bind', 'port', 'destination', 'destination_port'} <= t.keys()
                for t in self.tunnels):
                raise ValueError('Invalid tunnels.json')
        except (OSError, ValueError) as exc:
            self.tunnels = []
            self.broken = True
            window.error(exc)
        # Runtime state belongs to the window and survives closing this manager tab.
        if not hasattr(window, 'tunnel_states'):
            window.tunnel_states = {}
        self.pack_start(Gtk.Label(label=tr('Local forwarding: local address:port → destination address:port through the selected SSH server.'),
                                  xalign=0, wrap=True), False, False, 0)
        self.pack_start(Gtk.Label(label=tr('Example: 127.0.0.1:5901 → localhost:5901. Destination localhost means the SSH server.'),
                                  xalign=0, wrap=True), False, False, 0)
        self.model = Gtk.ListStore(str, str, str, str, str, str)
        self.view = Gtk.TreeView(model=self.model)
        for index, title in enumerate(('Name', 'Type', 'Listening address', 'Destination', 'SSH server', 'Status')):
            column = Gtk.TreeViewColumn(tr(title), Gtk.CellRendererText(), text=index)
            column.set_resizable(True)
            self.view.append_column(column)
        scroll = Gtk.ScrolledWindow()
        scroll.add(self.view)
        self.pack_start(scroll, True, True, 0)
        bar = Gtk.Box(spacing=8)
        for label, cb in [('New tunnel', lambda: self.edit()), ('Edit', self.edit_selected),
                          ('Start', self.start), ('Stop', self.stop), ('Delete', self.delete)]:
            button = Gtk.Button(label=tr(label))
            button.connect('clicked', lambda _, cb=cb: cb())
            bar.pack_start(button, False, False, 0)
        self.pack_start(bar, False, False, 0)
        self.refresh()

    def save(self):
        if self.broken:
            raise ValueError('Repair tunnels.json before saving; original data is preserved')
        save_json(self.path, self.tunnels)

    def selected(self):
        model, it = self.view.get_selection().get_selected()
        return self.tunnels[model.get_path(it).get_indices()[0]] if it is not None else None

    def refresh(self):
        self.model.clear()
        for tunnel in self.tunnels:
            session = next((s for s in self.window.sessions if s.uid == tunnel['session']), None)
            self.model.append([tunnel['name'], tr({'L': 'Local forwarding', 'R': 'Remote forwarding', 'D': 'SOCKS proxy'}.get(tunnel['kind'], '?')),
                               f"{tunnel['bind']}:{tunnel['port']}",
                               'SOCKS5' if tunnel['kind'] == 'D' else f"{tunnel['destination']}:{tunnel['destination_port']}",
                               session.name if session else tr('Session deleted'), ''])
        self.update_states()

    def update_states(self):
        for row, tunnel in zip(self.model, self.tunnels):
            page = self.window.tunnel_states.get(tunnel['id'])
            state = self.window.terminals.get(page)
            if state and state['pid']:
                row[5] = tr('Running / authenticating — see terminal')
            elif state and state['exit_code'] is not None:
                row[5] = tr('Stopped') + f" ({state['exit_code']})"
            else:
                row[5] = tr('Stopped')

    def edit_selected(self):
        tunnel = self.selected()
        if tunnel:
            self.edit(tunnel)

    def edit(self, existing=None):
        sessions = [s for s in self.window.sessions if s.protocol == 'ssh']
        if not sessions:
            return self.window.error(tr('Add an SSH session first'))
        if existing and self.window.tunnel_states.get(existing['id']) in self.window.terminals:
            state = self.window.terminals[self.window.tunnel_states[existing['id']]]
            if state['pid'] or state['exit_code'] is None:
                return self.window.error(tr('Stop the tunnel before editing'))
        selected = self.window.selected()
        preferred = existing['session'] if existing else selected.uid if selected in sessions else sessions[0].uid
        sessions.sort(key=lambda s: s.uid != preferred)
        choices = {f'{index + 1}. {s.name} ({s.host}:{s.port})': s for index, s in enumerate(sessions)}
        names = {'L': 'Local forwarding', 'R': 'Remote forwarding', 'D': 'SOCKS proxy'}
        kinds = [names.get(existing['kind'], names['L']) if existing else names['L']]
        kinds.extend(k for k in names.values() if k not in kinds)
        value = existing or {}
        data = self.window.form('SSH tunnel', {
            'Name': value.get('name', tr('Tunnel')), 'SSH server': tuple(choices), 'Type': tuple(kinds),
            'Listening address': value.get('bind', '127.0.0.1'), 'Listening port': value.get('port', '5901'),
            'Destination address': value.get('destination', 'localhost'), 'Destination port': value.get('destination_port', '5901')})
        if not data:
            return
        try:
            session = choices[data['SSH server']]
            kind = next(k for k, name in names.items() if name == data['Type'])
            session.tunnel(kind, data['Listening port'], data['Destination address'], data['Destination port'], data['Listening address'])
            if not data['Name'].strip():
                raise ValueError('Session name is required')
            tunnel = dict(id=existing['id'] if existing else uuid.uuid4().hex, name=data['Name'],
                          session=session.uid, kind=kind, bind=data['Listening address'], port=int(data['Listening port']),
                          destination=data['Destination address'], destination_port=int(data['Destination port']) if kind != 'D' else 0)
            original = self.tunnels[:]
            if existing:
                self.tunnels[self.tunnels.index(existing)] = tunnel
            else:
                self.tunnels.append(tunnel)
            try:
                # Persist migrated profile IDs before referring to them from a tunnel.
                self.window.persist()
                self.save()
            except Exception:
                self.tunnels = original
                raise
            self.refresh()
        except (ValueError, OSError) as exc:
            self.window.error(tr(str(exc)))

    def start(self):
        tunnel = self.selected()
        if not tunnel:
            return
        page = self.window.tunnel_states.get(tunnel['id'])
        state = self.window.terminals.get(page)
        if state and (state['pid'] or state['exit_code'] is None):
            self.window.tabs.set_current_page(self.window.tabs.page_num(page))
            return
        session = next((s for s in self.window.sessions if s.uid == tunnel['session']), None)
        if not session:
            return self.window.error(tr('Session deleted'))
        try:
            command = session.tunnel(tunnel['kind'], tunnel['port'], tunnel['destination'], tunnel['destination_port'], tunnel['bind'])
            page = self.window.open_session(Session(name=tunnel['name']), command)
            if page:
                self.window.tunnel_states[tunnel['id']] = page
        except (ValueError, OSError) as exc:
            self.window.error(tr(str(exc)))

    def stop(self):
        tunnel = self.selected()
        if tunnel:
            page = self.window.tunnel_states.pop(tunnel['id'], None)
            if page in self.window.terminals:
                self.window.stop(page)
                self.window.tabs.remove_page(self.window.tabs.page_num(page))
                page.destroy()
            self.update_states()

    def delete(self):
        tunnel = self.selected()
        if tunnel:
            self.stop()
            original = self.tunnels[:]
            self.tunnels.remove(tunnel)
            try:
                self.save()
                self.refresh()
            except (ValueError, OSError) as exc:
                self.tunnels = original
                self.window.error(tr(str(exc)))
