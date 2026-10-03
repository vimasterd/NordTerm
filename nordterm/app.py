"""Native GTK application; terminal emulation is delegated to VTE."""
import os
from pathlib import Path
import signal
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import gi

gi.require_version('Gtk', '3.0')
gi.require_version('Vte', '2.91')
from gi.repository import Gtk, Gdk, Gio, GLib, Pango, Vte
from .core import Session, Store, PROTOCOLS
from .launch import prepare_launch, exit_description
from .i18n import tr, configure
from .remote import Connection
from .monitoring import RemoteSampler, metric_text, sampling_key


def button(label, callback):
    widget = Gtk.Button(label=tr(label))
    widget.connect('clicked', lambda _: callback())
    return widget


def terminal_text(term):
    if hasattr(term, 'get_text_selected'):
        term.select_all()
        return term.get_text_selected(Vte.Format.TEXT) or ''
    return term.get_text(None, None)[0] or ''


class Window(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=tr('NordTerm — Linux workspace'))
        self.set_default_size(1200, 760)
        self.store = Store()
        configure(self.store.root)
        self.set_title(tr('NordTerm — Linux workspace'))
        self.pending_samples = set()
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="monitor")
        self.samples = {}
        self.monitor_rows = {}
        self.tunnel_page = None
        self.terminals = {}
        self.editors = {}
        self.monitor = None

        self.closed = False
        try:
            self.sessions = self.store.load()
        except (ValueError, OSError, TypeError) as exc:
            self.sessions = []
            GLib.idle_add(self.error, tr('Cannot load sessions: {error}. Original file was preserved.').format(error=exc))
            self.store_broken = True
        else:
            self.store_broken = False
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.add(root)
        toolbar = Gtk.Box(spacing=5)
        toolbar.set_border_width(8)
        for label, callback in [('＋ Session', self.new_session), ('⌘ Terminal', lambda: self.open_session(Session())),
                                ('▥ Monitoring', self.open_monitor), ('⇄ Tunnels', self.new_tunnel),
                                ('Files', self.files), ('Editor', self.editor), ('Multi-exec', self.broadcast),
                                ('Macro', self.macro), ('Tools', self.tools)]:
            toolbar.pack_start(button(label, callback), False, False, 0)
        language = Gtk.ComboBoxText()
        language.append('en', 'English')
        language.append('ru', 'Русский')
        from . import i18n
        language.set_active_id(i18n.LANGUAGE)
        language.connect('changed', self.change_language)
        toolbar.pack_end(language, False, False, 0)
        root.pack_start(toolbar, False, False, 0)
        split = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        root.pack_start(split, True, True, 0)
        sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        sidebar.set_border_width(10)
        sidebar.pack_start(Gtk.Label(label=tr('SESSIONS'), xalign=0), False, False, 0)
        search = Gtk.SearchEntry(placeholder_text=tr('Filter sessions…'))
        search.connect('search-changed', lambda e: self.refresh(e.get_text()))
        sidebar.pack_start(search, False, False, 0)
        self.session_list = Gtk.ListBox()
        self.session_list.connect('row-activated', lambda _, row: self.open_session(row.session))
        scroll = Gtk.ScrolledWindow()
        scroll.add(self.session_list)
        sidebar.pack_start(scroll, True, True, 0)
        sidebar.pack_start(button('Delete selected session', self.delete_session), False, False, 0)
        split.pack1(sidebar, False, False)
        split.set_position(240)
        self.tabs = Gtk.Notebook(scrollable=True)
        split.pack2(self.tabs, True, False)
        self.status = Gtk.Label(label=tr('Ready · native VTE · Ctrl+Shift+T new terminal'), xalign=0)
        self.status.set_margin_start(10)
        root.pack_end(self.status, False, False, 5)
        self.refresh()
        self.connect('key-press-event', self.keypress)
        self.connect('delete-event', self.on_close)
        self.connect('destroy', self.destroyed)
        self.timer = GLib.timeout_add_seconds(1, self.tick)
        self.show_all()
        self.open_session(Session())

    def error(self, message):
        dialog = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.ERROR,
                                   buttons=Gtk.ButtonsType.CLOSE, text=tr(str(message)))
        dialog.run()
        dialog.destroy()
        return False

    def form(self, title, fields):
        dialog = Gtk.Dialog(title=tr(title), transient_for=self, modal=True)
        dialog.add_buttons(tr('Cancel'), Gtk.ResponseType.CANCEL, tr('OK'), Gtk.ResponseType.OK)
        grid = Gtk.Grid(column_spacing=12, row_spacing=8, margin=16)
        dialog.get_content_area().add(grid)
        widgets = {}
        labels = {}
        for index, (key, value) in enumerate(fields.items()):
            labels[key] = Gtk.Label(label=tr(key), xalign=0)
            grid.attach(labels[key], 0, index, 1, 1)
            if isinstance(value, tuple):
                entry = Gtk.ComboBoxText()
                for item in value:
                    entry.append(item, tr(item))
                entry.set_active(0)
            elif isinstance(value, bool):
                entry = Gtk.CheckButton()
                entry.set_active(value)
            else:
                entry = Gtk.Entry(text=str(value), width_chars=36)
            widgets[key] = entry
            grid.attach(entry, 1, index, 1, 1)
        if title == 'SSH tunnel':
            hint = Gtk.Label(xalign=0, wrap=True, max_width_chars=60)
            grid.attach(hint, 0, len(fields), 2, 1)
            def tunnel_kind(_):
                kind = widgets['Type'].get_active_id()
                remote = kind == 'Remote forwarding'
                socks = kind == 'SOCKS proxy'
                for key, value in {
                    'Listening address': 'Remote listening address' if remote else 'Local address',
                    'Listening port': 'Remote listening port' if remote else 'Local port',
                    'Destination address': 'Local destination address' if remote else 'Remote address',
                    'Destination port': 'Local destination port' if remote else 'Remote port',
                }.items():
                    labels[key].set_text(tr(value))
                for key in ('Destination address', 'Destination port'):
                    widgets[key].set_sensitive(not socks)
                    labels[key].set_sensitive(not socks)
                hint.set_text(tr('SOCKS: set this local address and port as the SOCKS5 proxy in your application. No fixed destination.' if socks else
                                 'Remote: the SSH server listens on the remote port and forwards to an address reachable from this computer.' if remote else
                                 'Local: connect to the local address and port. Traffic goes through SSH to the remote destination.'))
            widgets['Type'].connect('changed', tunnel_kind)
            tunnel_kind(None)
        dialog.show_all()
        result = None
        if dialog.run() == Gtk.ResponseType.OK:
            result = {k: w.get_active_id() if isinstance(w, Gtk.ComboBoxText) else w.get_active() if isinstance(w, Gtk.CheckButton) else w.get_text() for k, w in widgets.items()}
        dialog.destroy()
        return result

    def selected(self):
        row = self.session_list.get_selected_row()
        return row.session if row else None

    def refresh(self, query=''):
        for child in self.session_list.get_children():
            self.session_list.remove(child)
        for session in self.sessions:
            if query.lower() not in (session.name + session.host).lower():
                continue
            row = Gtk.ListBoxRow()
            row.session = session
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, margin=7)
            box.pack_start(Gtk.Label(label=session.name, xalign=0), False, False, 0)
            box.pack_start(Gtk.Label(label=f'{session.protocol.upper()}  {session.host}', xalign=0), False, False, 0)
            row.add(box)
            row.connect('button-press-event', self.session_menu)
            self.session_list.add(row)
        self.session_list.show_all()

    def persist(self):
        if self.store_broken:
            raise ValueError('Repair sessions.json before saving; original data is preserved')
        self.store.save(self.sessions)

    def change_language(self, combo):
        from . import i18n
        language = combo.get_active_id()
        if language == i18n.LANGUAGE:
            return
        from .tunnels import save_json
        try:
            save_json(self.store.root / 'settings.json', {'language': language})
        except OSError as exc:
            return self.error(exc)
        dialog = Gtk.MessageDialog(transient_for=self, modal=True, buttons=Gtk.ButtonsType.OK,
                                   text='Перезапустите NordTerm для смены языка.' if language == 'ru'
                                   else 'Restart NordTerm to change the language.')
        dialog.run()
        dialog.destroy()

    def session_menu(self, row, event):
        if event.button != 3:
            return False
        self.session_list.select_row(row)
        menu = Gtk.Menu()
        for label, callback in [('Connect', lambda: self.open_session(row.session)),
                                ('Edit', lambda: self.new_session(row.session)),
                                ('Duplicate', lambda: self.duplicate_session(row.session)),
                                ('Delete', self.delete_session)]:
            item = Gtk.MenuItem(label=tr(label))
            item.connect('activate', lambda _, cb=callback: cb())
            menu.append(item)
        menu.show_all()
        menu.popup_at_pointer(event)
        return True

    def duplicate_session(self, session):
        import uuid
        copy = replace(session, name=session.name + tr(' (copy)'), uid=uuid.uuid4().hex)
        self.sessions.append(copy)
        try:
            self.persist()
        except (OSError, ValueError) as exc:
            self.sessions.pop()
            return self.error(exc)
        self.refresh()
        self.refresh_monitor()

    def new_session(self, existing=None):
        selected = existing or Session(protocol='ssh', name='', port=0)
        protocols = (selected.protocol, *[p for p in ('ssh', 'local', *PROTOCOLS[2:]) if p != selected.protocol])
        data = self.form('Edit session' if existing else 'New session', {
            'Name': selected.name, 'Protocol': protocols, 'Host / device': selected.host,
            'User': selected.user, 'Port (0 = default)': str(selected.port), 'Identity file': selected.key,
            'SSH gateway': selected.gateway, 'X11 forwarding': ('Yes', 'No') if selected.x11 else ('No', 'Yes'),
            'Monitoring': selected.monitoring})
        if not data:
            return
        try:
            protocol = data['Protocol']
            defaults = {'ssh': 22, 'sftp': 22, 'ftp': 21, 'telnet': 23, 'rdp': 3389, 'vnc': 5900}
            session = replace(selected, name=data['Name'], protocol=protocol, host=data['Host / device'],
                              user=data['User'], port=int(data['Port (0 = default)']) or defaults.get(protocol, 22),
                              key=data['Identity file'], gateway=data['SSH gateway'], x11=data['X11 forwarding'] == 'Yes',
                              monitoring=data.get('Monitoring', False))
            session.validate()
            if session.protocol == 'local' and session.host:
                raise ValueError('A remote host requires SSH or another remote protocol. Local starts a shell on this computer.')
            if session.monitoring and session.protocol in ('local', 'serial'):
                raise ValueError('Monitoring is available for remote resources only')
            original = self.sessions[:]
            if existing:
                self.sessions[self.sessions.index(existing)] = session
            else:
                self.sessions.append(session)
            try:
                self.persist()
            except Exception:
                self.sessions = original
                raise
            self.refresh()
            self.refresh_monitor()
            self.samples.pop(sampling_key(session), None)
            if not existing:
                self.open_session(session)
        except (ValueError, OSError) as exc:
            self.error(tr(str(exc)))

    def delete_session(self):
        session = self.selected()
        if session:
            original = self.sessions[:]
            self.sessions.remove(session)
            try:
                self.persist()
                self.refresh()
                self.refresh_monitor()
            except (OSError, ValueError) as exc:
                self.sessions = original
                self.error(exc)

    def add_tab(self, page, title):
        label = Gtk.Box(spacing=8)
        label.pack_start(Gtk.Label(label=title), True, True, 0)
        label.pack_end(button('×', lambda: self.close_tab(page)), False, False, 0)
        label.show_all()
        index = self.tabs.append_page(page, label)
        self.tabs.set_tab_reorderable(page, True)
        page.show_all()
        self.tabs.set_current_page(index)

    def confirm_close(self):
        dialog = Gtk.MessageDialog(transient_for=self, modal=True, buttons=Gtk.ButtonsType.YES_NO,
                                   text=tr('Close running sessions?'), secondary_text=tr('Processes in these terminals will receive SIGHUP.'))
        result = dialog.run() == Gtk.ResponseType.YES
        dialog.destroy()
        return result

    def stop(self, page):
        state = self.terminals.pop(page, None)
        if state and state.get('connection'):
            state['connection'].close()
        if state and state['pid']:
            try:
                os.killpg(state['pid'], signal.SIGHUP)
            except ProcessLookupError:
                pass

    def close_tab(self, page):
        if page in self.editors and self.editors[page].get_modified() and not self.discard_edits():
            return
        self.editors.pop(page, None)
        if page in self.terminals and self.terminals[page]['pid'] and not self.confirm_close():
            return
        self.stop(page)
        if page is self.monitor:
            self.monitor = None
            self.monitor_rows = {}
        if page is self.tunnel_page:
            self.tunnel_page = None
        self.tabs.remove_page(self.tabs.page_num(page))
        page.destroy()

    def open_session(self, session, command=None):
        connection = None
        try:
            if session.protocol == 'ssh' and command is None:
                connection = Connection(session)
            argv, child_env = prepare_launch(command or (connection.master() if connection else session.command()))
        except (ValueError, OSError) as exc:
            if connection:
                connection.close()
            return self.error(exc)
        term = Vte.Terminal()
        term.set_scrollback_lines(5000)
        term.set_font(Pango.FontDescription('Monospace 11'))
        term.set_audible_bell(False)
        term.set_allow_hyperlink(True)
        bg, fg = Gdk.RGBA(), Gdk.RGBA()
        bg.parse('#17212b')
        fg.parse('#d8e4ee')
        term.set_colors(fg, bg, [])
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        browser = None
        if connection:
            from .files import RemoteBrowser
            browser = RemoteBrowser(self, connection)
            split = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
            split.pack1(browser, False, False)
            split.pack2(term, True, False)
            split.set_position(320)
            page.pack_start(split, True, True, 0)
        else:
            page.pack_start(term, True, True, 0)
        self.terminals[page] = {'term': term, 'pid': None, 'session': session, 'exit_code': None, 'argv': argv,
                                'connection': connection, 'browser': browser}
        self.add_tab(page, f'{session.protocol.upper()} · ' + (tr('Local terminal') if session.protocol == 'local' and session.name == 'Local terminal' else session.name))
        def spawned(terminal, pid, error, *args):
            if page not in self.terminals:
                if pid > 0:
                    try:
                        os.killpg(pid, signal.SIGHUP)
                    except ProcessLookupError:
                        pass
                return
            if error:
                if connection:
                    connection.close()
                self.terminals[page]['exit_code'] = -1
                terminal.feed(('\r\n' + tr('Cannot start {command}: {error}').format(command=argv[0], error=error) + '\r\n').encode())
            else:
                self.terminals[page]['pid'] = pid
        def exited(terminal, status):
            if page in self.terminals:
                self.terminals[page]['pid'] = None
                self.terminals[page]['exit_code'] = os.waitstatus_to_exitcode(status)
                terminal.feed(f'\r\n[{exit_description(status)}]\r\n'.encode())
                if connection:
                    connection.close()
                    browser.status.set_text(tr('Disconnected'))
        term.connect('child-exited', exited)
        term.spawn_async(Vte.PtyFlags.DEFAULT, str(Path.home()), argv,
                         [f'{key}={value}' for key, value in child_env.items()],
                         GLib.SpawnFlags(Vte.SPAWN_NO_PARENT_ENVV), None, None, -1, None, spawned, None)
        term.grab_focus()
        return page

    def keypress(self, widget, event):
        if event.state & Gdk.ModifierType.CONTROL_MASK and event.state & Gdk.ModifierType.SHIFT_MASK:
            key = Gdk.keyval_name(event.keyval).lower()
            page = self.tabs.get_nth_page(self.tabs.get_current_page())
            terminal = self.terminals.get(page, {}).get('term')
            if key == 't':
                self.open_session(Session())
            elif key == 'c' and terminal:
                terminal.copy_clipboard_format(Vte.Format.TEXT)
            elif key == 'v' and terminal:
                terminal.paste_clipboard()
            elif key == 'w' and page:
                self.close_tab(page)
            else:
                return False
            return True
        return False

    def open_monitor(self):
        if self.monitor:
            self.tabs.set_current_page(self.tabs.page_num(self.monitor))
            return
        self.monitor = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=16)
        self.add_tab(self.monitor, tr('Monitoring'))
        self.refresh_monitor()

    def refresh_monitor(self):
        if self.monitor is None:
            return
        for child in self.monitor.get_children():
            child.destroy()
        self.monitor_rows = {}
        self.monitor.pack_start(Gtk.Label(label=tr('Select resources to monitor. Only checked resources are polled every 10 seconds.'),
                                           xalign=0, wrap=True), False, False, 0)
        self.monitor.pack_start(Gtk.Label(label=tr('SSH metrics: Linux CPU, memory, root disk, total network RX/TX. Other protocols: TCP availability.'),
                                           xalign=0, wrap=True), False, False, 0)
        scroll = Gtk.ScrolledWindow()
        rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        scroll.add(rows)
        self.monitor.pack_start(scroll, True, True, 0)
        for session in self.sessions:
            if session.protocol in ('local', 'serial'):
                continue
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin=6)
            check = Gtk.CheckButton(label=f'{session.name} · {session.host}:{session.port}')
            check.set_active(session.monitoring)
            check.connect('toggled', self.toggle_monitor, session)
            box.pack_start(check, False, False, 0)
            label = Gtk.Label(label=tr('Waiting…') if session.monitoring else tr('Not monitored'), xalign=0, wrap=True)
            box.pack_start(label, False, False, 0)
            rows.pack_start(box, False, False, 0)
            self.monitor_rows[session.uid] = label
        if not self.monitor_rows:
            rows.pack_start(Gtk.Label(label=tr('Add a remote session first')), False, False, 0)
        self.monitor.show_all()

    def toggle_monitor(self, check, session):
        old = session.monitoring
        session.monitoring = check.get_active()
        try:
            self.persist()
        except (OSError, ValueError) as exc:
            session.monitoring = old
            self.refresh_monitor()
            return self.error(exc)
        if not session.monitoring:
            self.monitor_rows[session.uid].set_text(tr('Not monitored'))
        self.tick()

    def tick(self):
        if self.closed:
            return False
        active_page = self.tabs.get_nth_page(self.tabs.get_current_page())
        active = self.terminals.get(active_page, {})
        needed = {sampling_key(s): s for s in self.sessions if s.monitoring and s.protocol not in ('local', 'serial')}
        connections = {}
        for state in self.terminals.values():
            connection = state.get('connection')
            if connection and connection.ready:
                state['browser'].connected()
                connections[sampling_key(state['session'])] = connection
                if state is active:
                    needed[sampling_key(state['session'])] = state['session']
        # Prune state for removed/unselected resources; in-flight callbacks check identity.
        for uid in list(self.samples):
            if uid not in needed:
                self.samples.pop(uid)
        for uid, session in needed.items():
            sample = self.samples.setdefault(uid, {'sampler': RemoteSampler(), 'busy': False, 'last': 0, 'data': None})
            if not sample['busy'] and time.monotonic() - sample['last'] >= 10:
                # No unbounded executor queue when many profiles are selected.
                if len(self.pending_samples) >= 4:
                    continue
                sample['busy'], sample['last'] = True, time.monotonic()
                connection = connections.get(uid)
                future = self.pool.submit(sample['sampler'].sample, session, connection)
                self.pending_samples.add(future)
                def finished(future, uid=uid, sample=sample):
                    try:
                        data = future.result()
                    except Exception as exc:
                        data = {'available': False, 'error': str(exc)}
                    def update():
                        self.pending_samples.discard(future)
                        if not self.closed and self.samples.get(uid) is sample:
                            sample['busy'], sample['data'] = False, data
                        return False
                    GLib.idle_add(update)
                future.add_done_callback(finished)
            data = sample['data']
            if data and session.uid in self.monitor_rows and any(s.monitoring and sampling_key(s) == uid for s in self.sessions):
                label = self.monitor_rows[session.uid]
                label.set_text(tr('Reachable') + ' · ' + metric_text(data, tr) if data['available'] else tr('Unavailable'))
                if data.get('error'):
                    label.set_text(label.get_text() + ' · ' + tr('Metrics unavailable; connect via SSH or check server support'))
                label.set_tooltip_text(data.get('error', ''))
        if active.get('connection'):
            session = active['session']
            data = self.samples.get(sampling_key(session), {}).get('data')
            text = metric_text(data, tr) if data else tr('Waiting for SSH login or metrics…')
            if active['exit_code'] is not None:
                text = tr('Disconnected')
            self.status.set_text(session.name + ' · ' + text)
            self.status.set_tooltip_text(data.get('error', '') if data else '')
        else:
            self.status.set_text(tr('Ready · Ctrl+Shift+T new terminal'))
        if self.tunnel_page is not None:
            self.tunnel_page.update_states()
        return True

    def new_tunnel(self):
        from .tunnels import TunnelManager
        if self.tunnel_page is None:
            self.tunnel_page = TunnelManager(self)
            self.add_tab(self.tunnel_page, tr('SSH tunnels'))
        else:
            self.tabs.set_current_page(self.tabs.page_num(self.tunnel_page))

    def broadcast(self):
        dialog = Gtk.Dialog(title=tr('Multi-execution'), transient_for=self, modal=True)
        dialog.add_buttons(tr('Cancel'), Gtk.ResponseType.CANCEL, tr('Execute'), Gtk.ResponseType.OK)
        box = dialog.get_content_area()
        box.set_border_width(16)
        entry = Gtk.Entry(placeholder_text=tr('Command to send to selected terminals'))
        box.pack_start(entry, False, False, 5)
        checks = []
        for state in self.terminals.values():
            if state['pid']:
                check = Gtk.CheckButton(label=state['session'].name)
                box.pack_start(check, False, False, 3)
                checks.append((check, state))
        dialog.show_all()
        if dialog.run() == Gtk.ResponseType.OK and entry.get_text():
            for check, state in checks:
                if check.get_active() and state['pid']:
                    state['term'].feed_child((entry.get_text() + '\n').encode())
        dialog.destroy()

    def macro(self):
        data = self.form('Run a command macro in current terminal', {'Commands (use ; to separate)': ''})
        page = self.tabs.get_nth_page(self.tabs.get_current_page())
        if data and page in self.terminals and self.terminals[page]['pid']:
            self.terminals[page]['term'].feed_child((data['Commands (use ; to separate)'] + '\n').encode())

    def files(self):
        page = self.tabs.get_nth_page(self.tabs.get_current_page())
        state = self.terminals.get(page, {})
        if state.get('browser'):
            state['browser'].show_all()
            state['browser'].connected()
            return
        session = self.selected()
        if session and session.protocol in ('ssh', 'sftp'):
            for existing, state in self.terminals.items():
                if state.get('connection') and state['session'].uid == session.uid and state['pid']:
                    self.tabs.set_current_page(self.tabs.page_num(existing))
                    return
            self.open_session(replace(session, protocol='ssh'))
            return
        from .files import Browser
        self.add_tab(Browser(self, Path.home().as_uri()), tr('Files'))

    def editor(self):
        from .files import open_editor
        chooser = Gtk.FileChooserDialog(title=tr('Open text file'), transient_for=self, action=Gtk.FileChooserAction.OPEN)
        chooser.add_buttons(tr('Cancel'), Gtk.ResponseType.CANCEL, tr('Open'), Gtk.ResponseType.OK)
        if chooser.run() == Gtk.ResponseType.OK:
            open_editor(self, Gio.File.new_for_path(chooser.get_filename()))
        chooser.destroy()

    def tools(self):
        data = self.form('Network tools', {'Tool': ('ping', 'tracepath', 'dig', 'ss'), 'Host': 'localhost'})
        if not data:
            return
        try:
            s = Session(name=data['Tool'], protocol='ssh', host=data['Host'])
            s.validate()
            command = [data['Tool'], data['Host']]
            if data['Tool'] == 'ping':
                command = ['ping', '-c', '5', data['Host']]
            elif data['Tool'] == 'ss':
                command = ['ss', '-tulpn']
            self.open_session(s, command)
        except ValueError as exc:
            self.error(exc)

    def discard_edits(self):
        dialog = Gtk.MessageDialog(transient_for=self, modal=True, buttons=Gtk.ButtonsType.YES_NO,
                                   text=tr('Discard unsaved text changes?'))
        result = dialog.run() == Gtk.ResponseType.YES
        dialog.destroy()
        return result

    def on_close(self, *_):
        if any(buf.get_modified() for buf in self.editors.values()) and not self.discard_edits():
            return True
        return bool(any(s['pid'] for s in self.terminals.values()) and not self.confirm_close())

    def destroyed(self, *_):
        self.closed = True
        GLib.source_remove(self.timer)
        self.pool.shutdown(wait=False, cancel_futures=True)
        for page in list(self.terminals):
            self.stop(page)


def main():
    testing = '--self-test' in sys.argv
    app = Gtk.Application(application_id='io.github.vimasterd.NordTerm.SelfTest' if testing
                          else 'io.github.vimasterd.NordTerm',
                          flags=Gio.ApplicationFlags.NON_UNIQUE if testing else Gio.ApplicationFlags.FLAGS_NONE)
    if testing:
        import tempfile
        test_config = tempfile.TemporaryDirectory(prefix='nordterm-selftest-')
        os.environ['XDG_CONFIG_HOME'] = test_config.name
        errors = []
        def activate(app):
            window = Window(app)
            window.open_monitor()
            checks = []
            for title, command, marker in [
                ('Shell test', ['/bin/sh', '-c', 'printf NORDTERM_PACKAGE_OK'], 'NORDTERM_PACKAGE_OK'),
                ('SSH policy test', ['ssh', '-G', '-F', '/etc/ssh/ssh_config', 'localhost'], None),
            ]:
                window.open_session(Session(name=title), command)
                page = window.tabs.get_nth_page(window.tabs.get_current_page())
                checks.append((window.terminals[page], marker))
            def verify():
                try:
                    for state, marker in checks:
                        text = terminal_text(state['term'])
                        if (marker is not None and marker not in text) or state['exit_code'] != 0:
                            errors.append(text)
                except Exception as exc:
                    errors.append(str(exc))
                finally:
                    window.destroy()
                    app.quit()
                return False
            GLib.timeout_add_seconds(5, verify)
        app.connect('activate', activate)
        app.run([sys.argv[0]])
        if errors:
            raise RuntimeError('Package self-test failed: ' + repr(errors))
        test_config.cleanup()
        print('NordTerm package self-test passed (PTY shell + host SSH crypto policy)')
    else:
        app.connect('activate', lambda app: app.get_active_window().present() if app.get_active_window() else Window(app))
        app.run(None)
