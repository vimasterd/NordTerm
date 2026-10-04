"""Saved tunnel manager with explicit endpoints and start/stop actions."""
import json
import os
import tempfile
import uuid
from gi.repository import Gtk
from .core import Session, tunnel_endpoint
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
        self.checks = {}
        self.checking = set()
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
        for tunnel in self.tunnels:
            try:
                tunnel['bind'], tunnel['port'] = tunnel_endpoint(tunnel['bind'], tunnel['port'])
                if tunnel['kind'] != 'D':
                    tunnel['destination'], tunnel['destination_port'] = tunnel_endpoint(tunnel['destination'], tunnel['destination_port'])
            except ValueError:
                pass  # Validation on Start/Edit will report the original invalid value.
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
                          ('Start', self.start), ('Check destination', self.check_destination), ('Stop', self.stop), ('Delete', self.delete)]:
            button = Gtk.Button(label=tr(label))
            button.connect('clicked', lambda _, cb=cb: cb())
            bar.pack_start(button, False, False, 0)
        self.pack_start(bar, False, False, 0)
        self.details = Gtk.Label(xalign=0, wrap=True, selectable=True)
        self.details.set_max_width_chars(100)
        self.pack_start(self.details, False, False, 0)
        self.view.get_selection().connect('changed', lambda *_: self.update_states())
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
            service = self.window.tunnel_states.get(tunnel['id'])
            row[5] = service.status if service else tr('Stopped')
        selected = self.selected()
        service = self.window.tunnel_states.get(selected['id']) if selected else None
        detail = self.checks.get(selected['id'], '') if selected else ''
        if selected and selected['kind'] == 'L':
            host = selected['bind']
            if host in ('0.0.0.0', '*', ''):
                host = '127.0.0.1'
            elif host == '::':
                host = '[::1]'
            elif ':' in host:
                host = '[' + host + ']'
            detail = tr('Browser: http(s)://{host}:{port}/ + original panel path. Destination on SSH server: {destination}:{remote_port}.').format(
                host=host, port=selected['port'], destination=selected['destination'], remote_port=selected['destination_port']) + '\n' + detail

        if service and service.error:
            detail += '\n' + service.status + '\n' + service.error
        self.details.set_text(detail.strip() or tr('Select a tunnel and click Check destination to test the service behind it.'))

    def check_destination(self):
        from gi.repository import GLib
        from .tunnel_check import check_destination
        import threading
        tunnel = self.selected()
        service = self.window.tunnel_states.get(tunnel['id']) if tunnel else None
        if not service or not service.ready:
            return self.window.error(tr('Start the tunnel and wait for SSH login first'))
        identity = tunnel['id']
        if identity in self.checking:
            return
        self.checking.add(identity)
        self.checks[identity] = tr('Checking destination…')
        self.update_states()
        def work():
            try:
                result = check_destination(service)
            except Exception as exc:
                result = tr('Destination check failed') + ': ' + str(exc)
            def done():
                self.checking.discard(identity)
                self.checks[identity] = result
                self.update_states()
                return False
            GLib.idle_add(done)
        threading.Thread(target=work, daemon=True).start()

    def edit_selected(self):
        tunnel = self.selected()
        if tunnel:
            self.edit(tunnel)

    def edit(self, existing=None):
        sessions = [s for s in self.window.sessions if s.protocol == 'ssh']
        if not sessions:
            return self.window.error(tr('Add an SSH session first'))
        service = self.window.tunnel_states.get(existing['id']) if existing else None
        if service and not service.stopped and service.process.poll() is None:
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
            'Destination address': value.get('destination', '127.0.0.1'), 'Destination port': value.get('destination_port', '5901')})
        if not data:
            return
        try:
            session = choices[data['SSH server']]
            kind = next(k for k, name in names.items() if name == data['Type'])
            session.tunnel(kind, data['Listening port'], data['Destination address'], data['Destination port'], data['Listening address'])
            if not data['Name'].strip():
                raise ValueError('Session name is required')
            bind, port = tunnel_endpoint(data['Listening address'], data['Listening port'])
            destination, destination_port = tunnel_endpoint(data['Destination address'], data['Destination port']) if kind != 'D' else ('', 0)
            tunnel = dict(id=existing['id'] if existing else uuid.uuid4().hex, name=data['Name'],
                          session=session.uid, kind=kind, bind=bind, port=port, destination=destination, destination_port=destination_port)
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
        from .background import BackgroundSSH
        tunnel = self.selected()
        if not tunnel:
            return
        service = self.window.tunnel_states.get(tunnel['id'])
        if service and not service.stopped and service.process.poll() is None:
            return
        if service:
            service.stop()
        session = next((s for s in self.window.sessions if s.uid == tunnel['session']), None)
        if not session:
            return self.window.error(tr('Session deleted'))
        try:
            self.checks.pop(tunnel['id'], None)
            self.window.tunnel_states[tunnel['id']] = BackgroundSSH(session, self.window.auth, interactive=True, tunnel=tunnel)
            self.update_states()
        except (ValueError, OSError) as exc:
            self.window.error(tr(str(exc)))

    def stop(self):
        tunnel = self.selected()
        if tunnel:
            service = self.window.tunnel_states.get(tunnel['id'])
            if service:
                service.stop()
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
