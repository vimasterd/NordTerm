"""Native GTK application; terminal emulation is delegated to VTE."""
import os
from pathlib import Path
import signal
import sys
import socket
import threading
import time
import gi

gi.require_version('Gtk', '3.0')
gi.require_version('Vte', '2.91')
from gi.repository import Gtk, Gdk, Gio, GLib, Pango, Vte
from .core import Session, Store, Sampler, PROTOCOLS
from .launch import prepare_launch, exit_description


def button(label, callback):
    widget = Gtk.Button(label=label)
    widget.connect('clicked', lambda _: callback())
    return widget


def terminal_text(term):
    if hasattr(term, 'get_text_selected'):
        term.select_all()
        return term.get_text_selected(Vte.Format.TEXT) or ''
    return term.get_text(None, None)[0] or ''


class Window(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title='NordTerm — Linux workspace')
        self.set_default_size(1200, 760)
        self.store = Store()
        self.terminals = {}
        self.editors = {}
        self.monitor = None
        self.sampler = Sampler()
        self.probe_busy = False
        self.closed = False
        try:
            self.sessions = self.store.load()
        except (ValueError, OSError, TypeError) as exc:
            self.sessions = []
            GLib.idle_add(self.error, f'Cannot load sessions: {exc}. Original file was preserved.')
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
        root.pack_start(toolbar, False, False, 0)
        split = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        root.pack_start(split, True, True, 0)
        sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        sidebar.set_border_width(10)
        sidebar.pack_start(Gtk.Label(label='SESSIONS', xalign=0), False, False, 0)
        search = Gtk.SearchEntry(placeholder_text='Filter sessions…')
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
        self.status = Gtk.Label(label='Ready · native VTE · Ctrl+Shift+T new terminal', xalign=0)
        self.status.set_margin_start(10)
        root.pack_end(self.status, False, False, 5)
        self.refresh()
        self.connect('key-press-event', self.keypress)
        self.connect('delete-event', self.on_close)
        self.connect('destroy', self.destroyed)
        self.timer = GLib.timeout_add_seconds(2, self.tick)
        self.show_all()
        self.open_session(Session())

    def error(self, message):
        dialog = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.ERROR,
                                   buttons=Gtk.ButtonsType.CLOSE, text=str(message))
        dialog.run()
        dialog.destroy()
        return False

    def form(self, title, fields):
        dialog = Gtk.Dialog(title=title, transient_for=self, modal=True)
        dialog.add_buttons('Cancel', Gtk.ResponseType.CANCEL, 'OK', Gtk.ResponseType.OK)
        grid = Gtk.Grid(column_spacing=12, row_spacing=8, margin=16)
        dialog.get_content_area().add(grid)
        widgets = {}
        for index, (key, value) in enumerate(fields.items()):
            grid.attach(Gtk.Label(label=key, xalign=0), 0, index, 1, 1)
            if isinstance(value, tuple):
                entry = Gtk.ComboBoxText()
                for item in value:
                    entry.append_text(item)
                entry.set_active(0)
            else:
                entry = Gtk.Entry(text=str(value), width_chars=36)
            widgets[key] = entry
            grid.attach(entry, 1, index, 1, 1)
        dialog.show_all()
        result = None
        if dialog.run() == Gtk.ResponseType.OK:
            result = {k: w.get_active_text() if isinstance(w, Gtk.ComboBoxText) else w.get_text() for k, w in widgets.items()}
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
            self.session_list.add(row)
        self.session_list.show_all()

    def persist(self):
        if self.store_broken:
            raise ValueError('Repair sessions.json before saving; original data is preserved')
        self.store.save(self.sessions)

    def new_session(self):
        data = self.form('New session', {'Name': '', 'Protocol': ('ssh', 'local', *PROTOCOLS[2:]), 'Host / device': '',
                                       'User': '', 'Port (0 = default)': '0', 'Identity file': '',
                                       'SSH gateway': '', 'X11 forwarding': ('No', 'Yes')})
        if not data:
            return
        try:
            protocol = data['Protocol']
            defaults = {'ssh': 22, 'sftp': 22, 'ftp': 21, 'telnet': 23, 'rdp': 3389, 'vnc': 5900}
            session = Session(data['Name'], protocol, data['Host / device'], data['User'],
                              int(data['Port (0 = default)']) or defaults.get(protocol, 22),
                              data['Identity file'], data['SSH gateway'], data['X11 forwarding'] == 'Yes')
            session.validate()
            if session.protocol == 'local' and session.host:
                raise ValueError('A remote host requires SSH or another remote protocol. Local starts a shell on this computer.')
            self.sessions.append(session)
            try:
                self.persist()
            except Exception:
                self.sessions.pop()
                raise
            self.refresh()
            self.open_session(session)
        except (ValueError, OSError) as exc:
            self.error(exc)

    def delete_session(self):
        session = self.selected()
        if session:
            original = self.sessions[:]
            self.sessions.remove(session)
            try:
                self.persist()
                self.refresh()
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
                                   text='Close running sessions?', secondary_text='Processes in these terminals will receive SIGHUP.')
        result = dialog.run() == Gtk.ResponseType.YES
        dialog.destroy()
        return result

    def stop(self, page):
        state = self.terminals.pop(page, None)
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
        self.tabs.remove_page(self.tabs.page_num(page))
        page.destroy()

    def open_session(self, session, command=None):
        try:
            argv, child_env = prepare_launch(command or session.command())
        except ValueError as exc:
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
        page.pack_start(term, True, True, 0)
        self.terminals[page] = {'term': term, 'pid': None, 'session': session, 'exit_code': None, 'argv': argv}
        self.add_tab(page, f'{session.protocol.upper()} · {session.name}')
        def spawned(terminal, pid, error, *args):
            if page not in self.terminals:
                if pid > 0:
                    try:
                        os.killpg(pid, signal.SIGHUP)
                    except ProcessLookupError:
                        pass
                return
            if error:
                terminal.feed(f'\r\nCannot start {argv[0]}: {error}\r\n'.encode())
            else:
                self.terminals[page]['pid'] = pid
        def exited(terminal, status):
            if page in self.terminals:
                self.terminals[page]['pid'] = None
                self.terminals[page]['exit_code'] = os.waitstatus_to_exitcode(status)
                terminal.feed(f'\r\n[{exit_description(status)}]\r\n'.encode())
        term.connect('child-exited', exited)
        term.spawn_async(Vte.PtyFlags.DEFAULT, str(Path.home()), argv,
                         [f'{key}={value}' for key, value in child_env.items()],
                         GLib.SpawnFlags(Vte.SPAWN_NO_PARENT_ENVV), None, None, -1, None, spawned, None)
        term.grab_focus()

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
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, margin=24)
        page.pack_start(Gtk.Label(label='RESOURCE MONITOR · local Linux host', xalign=0), False, False, 0)
        self.bars = {}
        for name in ('cpu', 'memory', 'disk'):
            bar = Gtk.ProgressBar(show_text=True)
            self.bars[name] = bar
            page.pack_start(bar, False, False, 0)
        self.load_label = Gtk.Label(xalign=0)
        page.pack_start(self.load_label, False, False, 0)
        page.pack_start(Gtk.Label(label='TCP availability · host:port · checked every 10 seconds', xalign=0), False, False, 0)
        self.target = Gtk.Entry(placeholder_text='example.org:443')
        page.pack_start(self.target, False, False, 0)
        self.probe_label = Gtk.Label(label='Enter a resource address to monitor', xalign=0)
        page.pack_start(self.probe_label, False, False, 0)
        self.last_probe = 0
        self.monitor = page
        self.add_tab(page, 'Monitoring')
        self.tick()

    def tick(self):
        if self.closed:
            return False
        if not self.monitor or self.tabs.get_nth_page(self.tabs.get_current_page()) is not self.monitor:
            return True
        try:
            data = self.sampler.sample()
            for name, bar in self.bars.items():
                bar.set_fraction(max(0, min(1, data[name] / 100)))
                bar.set_text(f'{name.upper()}  {data[name]:.1f}%  {data.get(name + "_text", "")}')
            self.load_label.set_text('Load average: ' + ' / '.join(f'{v:.2f}' for v in data['load']))
        except (OSError, ValueError, KeyError) as exc:
            self.load_label.set_text(str(exc))
        target = self.target.get_text().strip()
        if target and not self.probe_busy and time.monotonic() - self.last_probe >= 10:
            self.probe_busy = True
            self.last_probe = time.monotonic()
            page = self.monitor
            def work():
                try:
                    host, port = target.rsplit(':', 1)
                    started = time.monotonic()
                    with socket.create_connection((host.strip('[]'), int(port)), timeout=3):
                        result = f'{target} · reachable · {(time.monotonic()-started)*1000:.0f} ms'
                except (OSError, ValueError, OverflowError) as exc:
                    result = f'{target} · unavailable · {exc}'
                def finish():
                    self.probe_busy = False
                    if not self.closed and self.monitor is page and self.target.get_text().strip() == target:
                        self.probe_label.set_text(result)
                    return False
                GLib.idle_add(finish)
            threading.Thread(target=work, daemon=True).start()
        return True

    def new_tunnel(self):
        session = self.selected()
        if not session or session.protocol != 'ssh':
            return self.error('Select a saved SSH session first')
        data = self.form('SSH tunnel', {'Type': ('L', 'R', 'D'), 'Listening port': '8080',
                                      'Destination': 'localhost', 'Destination port': '80'})
        if data:
            try:
                cmd = session.tunnel(data['Type'], data['Listening port'], data['Destination'], data['Destination port'])
                self.open_session(Session(name=f'Tunnel · {session.name}'), cmd)
            except ValueError as exc:
                self.error(exc)

    def broadcast(self):
        dialog = Gtk.Dialog(title='Multi-execution', transient_for=self, modal=True)
        dialog.add_buttons('Cancel', Gtk.ResponseType.CANCEL, 'Execute', Gtk.ResponseType.OK)
        box = dialog.get_content_area()
        box.set_border_width(16)
        entry = Gtk.Entry(placeholder_text='Command to send to selected terminals')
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
        session = self.selected()
        uri = Path.home().as_uri()
        if session and session.protocol in ('ssh', 'sftp'):
            if session.gateway or session.key:
                return self.error('The desktop SFTP browser uses ~/.ssh/config for keys and gateways. Configure this host there first.')
            uri = f'sftp://{session.user + "@" if session.user else ""}{session.host}:{session.port}/'
        from .files import Browser
        self.add_tab(Browser(self, uri), 'Files')

    def editor(self):
        from .files import open_editor
        chooser = Gtk.FileChooserDialog(title='Open text file', transient_for=self, action=Gtk.FileChooserAction.OPEN)
        chooser.add_buttons('Cancel', Gtk.ResponseType.CANCEL, 'Open', Gtk.ResponseType.OK)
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
                                   text='Discard unsaved text changes?')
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
        for page in list(self.terminals):
            self.stop(page)


def main():
    testing = '--self-test' in sys.argv
    app = Gtk.Application(application_id='io.github.vimasterd.NordTerm.SelfTest' if testing
                          else 'io.github.vimasterd.NordTerm',
                          flags=Gio.ApplicationFlags.NON_UNIQUE if testing else Gio.ApplicationFlags.FLAGS_NONE)
    if testing:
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
        print('NordTerm package self-test passed (PTY shell + host SSH crypto policy)')
    else:
        app.connect('activate', lambda app: app.get_active_window().present() if app.get_active_window() else Window(app))
        app.run(None)
