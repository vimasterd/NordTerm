"""Native GTK application; terminal emulation is delegated to VTE."""
import os
from pathlib import Path
import signal
import sys
import time
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
# X11 embedding also works inside Wayland desktops through XWayland.
if os.environ.get('DISPLAY'):
    os.environ.setdefault('GDK_BACKEND', 'x11')
# A consistent dark appearance in both packaged runtimes.
os.environ['GTK_THEME'] = 'Adwaita:dark'
import gi

gi.require_version('Gtk', '3.0')
gi.require_version('Vte', '2.91')
from gi.repository import Gtk, Gdk, Gio, GLib, Pango, Vte
from .core import Session, Store, PROTOCOLS, ENABLED_PROTOCOLS
from .widgets import ChoiceButton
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
        Gtk.Settings.get_default().set_property('gtk-application-prefer-dark-theme', True)
        style = Gtk.CssProvider()
        style.load_from_data(b"button.nordterm-file-action { min-width: 20px; min-height: 20px; padding: 3px; } .nordterm-sidebar header tab { padding: 4px; min-width: 16px; }")
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.store = Store()
        configure(self.store.root)
        self.set_title(tr('NordTerm — Linux workspace'))
        self.pending_samples = set()
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="monitor")
        self.samples = {}
        self.monitor_rows = {}
        self.tunnel_page = None
        self.terminals = {}
        self.desktops = set()
        self.editors = {}
        self.monitor = None

        self.closed = False
        from .auth import AuthBroker
        self.auth = AuthBroker(self)
        self.monitor_services = {}
        self.tunnel_states = {}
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
        toolbar = self.toolbar = Gtk.Box(spacing=5)
        self.rdp_fullscreen = None
        toolbar.set_border_width(8)
        for label, callback in [('＋ Session', self.new_session), ('⌘ Terminal', lambda: self.open_session(Session())),
                                ('▥ Monitoring', self.open_monitor), ('⇄ Tunnels', self.new_tunnel),
                                ('Sidebar', self.toggle_sidebar), ('Editor', self.editor), ('Multi-exec', self.broadcast),
                                ('Macro', self.macro), ('Tools', self.tools), ('Settings', self.settings)]:
            toolbar.pack_start(button(label, callback), False, False, 0)
        language = ChoiceButton()
        language.append('en', 'English')
        language.append('ru', 'Русский')
        from . import i18n
        language.set_active_id(i18n.LANGUAGE)
        language.connect('changed', self.change_language)
        toolbar.pack_end(language, False, False, 0)
        root.pack_start(toolbar, False, False, 0)
        split = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        self.main_split = split
        root.pack_start(split, True, True, 0)
        sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        sidebar.set_border_width(10)
        sidebar.pack_start(Gtk.Label(label=tr('SESSIONS'), xalign=0), False, False, 0)
        search = Gtk.SearchEntry(placeholder_text=tr('Filter sessions…'))
        search.connect('search-changed', lambda e: self.refresh(e.get_text()))
        sidebar.pack_start(search, False, False, 0)
        self.session_list = Gtk.ListBox()
        self.session_list.set_activate_on_single_click(False)
        from .session_drag import configure_list
        configure_list(self)
        self.session_gesture = Gtk.GestureMultiPress.new(self.session_list)
        self.session_gesture.set_button(3)
        self.session_gesture.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        self.session_gesture.connect('pressed', self.right_click)
        self.session_list.connect('row-activated', lambda _, row: self.open_session(row.session))
        scroll = Gtk.ScrolledWindow()
        scroll.add(self.session_list)
        sidebar.pack_start(scroll, True, True, 0)
        sidebar.pack_start(button('Delete selected session', self.delete_session), False, False, 0)
        self.sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.sidebar.pack_start(button('Hide sidebar', self.toggle_sidebar), False, False, 2)
        self.side_tabs = Gtk.Notebook()
        self.side_tabs.get_style_context().add_class('nordterm-sidebar')
        self.side_tabs.set_tab_pos(Gtk.PositionType.LEFT)
        self.side_tabs.append_page(sidebar, Gtk.Label(label=tr('Sessions'), angle=90))
        self.file_stack = Gtk.Stack()
        self.file_empty = Gtk.Label(label=tr('Connect to a server to browse files'), wrap=True, max_width_chars=22)
        self.file_stack.add_named(self.file_empty, 'empty')
        self.side_tabs.append_page(self.file_stack, Gtk.Label(label=tr('Files'), angle=90))
        self.sidebar.pack_start(self.side_tabs, True, True, 0)
        split.pack1(self.sidebar, False, False)
        split.set_position(270)
        self.tabs = Gtk.Notebook(scrollable=True)
        split.pack2(self.tabs, True, False)
        self.tabs.connect('switch-page', self.switch_page)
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
                entry = ChoiceButton()
                for item in value:
                    enabled = key != 'Protocol' or item in ENABLED_PROTOCOLS
                    entry.append(item, tr(item) if enabled else item.upper() + ' · ' + tr('Coming later'), enabled)
                entry.set_active(0)
            elif isinstance(value, bool):
                entry = Gtk.CheckButton()
                entry.set_active(value)
            else:
                entry = Gtk.Entry(text=str(value), width_chars=36)
                if key == 'Password (blank = keep saved)':
                    entry.set_visibility(False)
                    entry.set_input_purpose(Gtk.InputPurpose.PASSWORD)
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
        if title in ('New session', 'Edit session'):
            from .session_form import configure_session_form
            configure_session_form(dialog, grid, widgets, labels)
        from .form_validation import errors as field_errors
        hints = {}
        css = Gtk.CssProvider()
        css.load_from_data(b'.invalid-field { border: 1px solid #e06c75; } .field-error { color: #e06c75; }')
        for index, key in enumerate(widgets):
            hint = Gtk.Label(xalign=0, wrap=True, max_width_chars=35)
            hint.get_style_context().add_class('field-error')
            hint.get_style_context().add_provider(css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            widgets[key].get_style_context().add_provider(css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            grid.attach(hint, 2, index, 1, 1)
            hints[key] = hint
        def clear_hint(key):
            widgets[key].get_style_context().remove_class('invalid-field')
            hints[key].hide()
        for key, widget in widgets.items():
            if isinstance(widget, (Gtk.Entry, ChoiceButton)):
                widget.connect('changed', lambda _, key=key: clear_hint(key))
        if 'Protocol' in widgets:
            widgets['Protocol'].connect('changed', lambda *_: [clear_hint(key) for key in widgets])
        result = None
        while dialog.run() == Gtk.ResponseType.OK:
            data = {k: w.get_active_id() if isinstance(w, ChoiceButton) else w.get_active() if isinstance(w, Gtk.CheckButton) else w.get_text() for k, w in widgets.items()}
            invalid = field_errors(title, data)
            for key, widget in widgets.items():
                style = widget.get_style_context()
                style.remove_class('invalid-field')
                hints[key].hide()
                if key in invalid:
                    style.add_class('invalid-field')
                    hints[key].set_text(tr(invalid[key]))
                    hints[key].show()
            if not invalid:
                result = data
                break
            widgets[next(iter(invalid))].grab_focus()
        dialog.destroy()
        return result

    def selected(self):
        row = self.session_list.get_selected_row()
        return row.session if row else None

    def refresh(self, query=None):
        if query is not None:
            self.session_query = query
        query = getattr(self, 'session_query', '')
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

    def change_language(self, combo):
        from . import i18n
        language = combo.get_active_id()
        if language == i18n.LANGUAGE:
            return
        from .tunnels import save_json
        try:
            from .vault import settings
            values = settings(self.store.root)
            values['language'] = language
            save_json(self.store.root / 'settings.json', values)
        except OSError as exc:
            return self.error(exc)
        dialog = Gtk.MessageDialog(transient_for=self, modal=True, buttons=Gtk.ButtonsType.OK,
                                   text='Перезапустите NordTerm для смены языка.' if language == 'ru'
                                   else 'Restart NordTerm to change the language.')
        dialog.run()
        dialog.destroy()

    def settings(self):
        from .vault import settings, atomic_json
        dialog = Gtk.Dialog(title=tr('Settings'), transient_for=self, modal=True)
        dialog.add_buttons(tr('Cancel'), Gtk.ResponseType.CANCEL, tr('Save'), Gtk.ResponseType.OK)
        box = dialog.get_content_area()
        box.set_border_width(16)
        box.pack_start(Gtk.Label(label=tr('Password storage'), xalign=0), False, False, 6)
        storage = ChoiceButton()
        storage.append('keyring', tr('System keyring'))
        storage.append('master', tr('Encrypted vault with master password'))
        storage.set_active_id(self.auth.vault.backend)
        box.pack_start(storage, False, False, 6)
        remember = Gtk.CheckButton(label=tr('Unlock automatically on this computer'))
        remember.set_active(self.auth.vault.remember_unlock)
        box.pack_start(remember, False, False, 8)
        box.pack_start(Gtk.Label(label=tr('The local unlock key is protected by your Linux account. A copied vault still needs its master password.'),
                                 wrap=True, max_width_chars=60), False, False, 8)
        change = button('Change master password', self.change_master_password)
        change.set_sensitive(self.auth.vault.master.path.exists())
        box.pack_start(change, False, False, 4)
        box.pack_start(Gtk.Label(label=tr('Existing passwords stay in their original storage. Re-save session passwords after switching.'),
                                 wrap=True, max_width_chars=60), False, False, 8)
        dialog.show_all()
        if dialog.run() == Gtk.ResponseType.OK:
            try:
                values = settings(self.store.root)
                values['password_storage'] = storage.get_active_id()
                values['remember_master'] = remember.get_active()
                atomic_json(self.store.root / 'settings.json', values)
                self.auth.vault.backend = values['password_storage']
                self.auth.vault.remember_unlock = values['remember_master']
                if not values['remember_master']:
                    self.auth.vault.local_unlock.forget()
                elif self.auth.vault.master.key is not None:
                    self.auth.vault.local_unlock.remember(self.auth.vault.master)
                self.auth.passwords.clear()
                for service in self.monitor_services.values():
                    service.stop()
                self.monitor_services.clear()
                self.samples.clear()
            except (ValueError, OSError) as exc:
                self.error(exc)
        dialog.destroy()

    def change_master_password(self):
        dialog = Gtk.Dialog(title=tr('Change master password'), transient_for=self, modal=True)
        dialog.add_buttons(tr('Cancel'), Gtk.ResponseType.CANCEL, tr('Save'), Gtk.ResponseType.OK)
        box = dialog.get_content_area()
        box.set_border_width(16)
        entries = []
        for label in ('Current master password', 'New master password', 'Repeat master password'):
            entry = Gtk.Entry(visibility=False, placeholder_text=tr(label), width_chars=36)
            entries.append(entry)
            box.pack_start(entry, False, False, 5)
        dialog.show_all()
        result = dialog.run()
        values = [entry.get_text() for entry in entries]
        for entry in entries:
            entry.set_text('')
        dialog.destroy()
        if result != Gtk.ResponseType.OK:
            return
        old, new, repeated = values
        if new != repeated or len(new) < 10:
            return self.error(tr('Passwords must match and contain at least 10 characters'))
        def work():
            try:
                self.auth.vault.master.change_password(old, new)
                if self.auth.vault.remember_unlock:
                    self.auth.vault.local_unlock.remember(self.auth.vault.master)
                else:
                    self.auth.vault.local_unlock.forget()
                def done():
                    notice = Gtk.MessageDialog(transient_for=self, modal=True, buttons=Gtk.ButtonsType.OK,
                                               text=tr('Master password changed'))
                    notice.run()
                    notice.destroy()
                    return False
                GLib.idle_add(done)
            except Exception as exc:
                GLib.idle_add(self.error, tr(str(exc)))
        threading.Thread(target=work, daemon=True).start()

    def toggle_sidebar(self):
        if self.rdp_fullscreen:
            return
        self.sidebar.set_visible(not self.sidebar.get_visible())
        self.sidebar.set_no_show_all(not self.sidebar.get_visible())

    def toggle_rdp_fullscreen(self, page):
        if self.rdp_fullscreen:
            old_page, sidebar_visible = self.rdp_fullscreen
            self.rdp_fullscreen = None
            self.unfullscreen()
            self.toolbar.show()
            self.status.show()
            self.tabs.set_show_tabs(True)
            self.sidebar.set_no_show_all(not sidebar_visible)
            self.sidebar.set_visible(sidebar_visible)
            old_page.fullscreen_button.set_label(tr('Full screen'))
        else:
            self.rdp_fullscreen = (page, self.sidebar.get_visible())
            self.sidebar.set_no_show_all(True)
            self.sidebar.hide()
            self.toolbar.hide()
            self.status.hide()
            self.tabs.set_show_tabs(False)
            page.fullscreen_button.set_label(tr('Exit full screen'))
            self.fullscreen()
        GLib.idle_add(page.focus_remote)


    def switch_page(self, notebook, page, number):
        if page in self.desktops:
            GLib.idle_add(page.focus_remote)
        state = self.terminals.get(page, {})
        if state.get('browser'):
            self.file_stack.set_visible_child(state['browser'])
        elif page not in self.editors:
            self.file_stack.set_visible_child(self.file_empty)
            self.side_tabs.set_current_page(0)

    def right_click(self, gesture, count, x, y):
        row = self.session_list.get_row_at_y(int(y))
        if row is None:
            return
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        self.session_menu(row, None)

    def session_menu(self, row, event):
        if event is not None and event.button != 3:
            return False
        self.session_list.select_row(row)
        menu = Gtk.Menu()
        for label, callback in [('Connect', lambda: self.open_session(row.session)),
                                ('Edit', lambda: self.new_session(row.session)),
                                ('Duplicate', lambda: self.duplicate_session(row.session)),
                                ('Delete', self.delete_session)]:
            item = Gtk.MenuItem(label=tr(label))
            item.connect('activate', lambda _, cb=callback: cb())
            if label == 'Connect' and row.session.protocol not in ENABLED_PROTOCOLS:
                item.set_sensitive(False)
            menu.append(item)
        menu.show_all()
        self.context_menu = menu
        menu.popup_at_pointer(event)
        return True

    def duplicate_session(self, session):
        import uuid
        copy = replace(session, name=session.name + tr(' (copy)'), uid=uuid.uuid4().hex, save_password=False)
        self.sessions.append(copy)
        try:
            self.persist()
        except (OSError, ValueError) as exc:
            self.sessions.pop()
            return self.error(exc)
        self.refresh()
        self.refresh_monitor()

    def new_session(self, existing=None):
        from .serial_client import BAUD_RATES
        selected = existing or Session(protocol='ssh', name='', port=22)
        protocols = (selected.protocol, *[p for p in PROTOCOLS if p != selected.protocol])
        def choices(value, options):
            value = str(value)
            return (value, *[str(v) for v in options if str(v) != value])
        data = self.form('Edit session' if existing else 'New session', {
            'Name': selected.name, 'Protocol': protocols, 'Host / device': selected.host,
            'User': selected.user, 'Port': str(selected.port), 'Identity file': selected.key,
            'SSH gateway': selected.gateway, 'X11 forwarding': selected.x11,
            'Monitoring': selected.monitoring, 'Password (blank = keep saved)': '',
            'Save password': selected.save_password,
            'Domain': selected.domain, 'Share clipboard': selected.rdp_clipboard, 'Redirect printers': selected.rdp_printers,
            'Baud rate': choices(selected.baud, BAUD_RATES),
            'Data bits': choices(selected.data_bits, (8, 7, 6, 5)), 'Stop bits': choices(selected.stop_bits, (1, 2)),
            'Parity': choices(selected.parity, ('none', 'even', 'odd', 'mark', 'space')),
            'Flow control': choices(selected.flow_control, ('none', 'hardware', 'software'))})
        if not data:
            return
        try:
            protocol = data['Protocol']
            if protocol not in ENABLED_PROTOCOLS:
                raise ValueError('This protocol is planned for a future version')
            ssh, serial, network = protocol == 'ssh', protocol == 'serial', protocol in ('ssh', 'telnet', 'rdp')
            credentialed = protocol in ('ssh', 'rdp')
            session = replace(selected, name=data['Name'], protocol=protocol,
                              host=data['Host / device'].strip() if protocol != 'local' else '',
                              user=data['User'].strip() if credentialed else '', port=int(data['Port']) if network else 22,
                              key=data['Identity file'] if ssh else '', gateway=data['SSH gateway'] if ssh else '',
                              x11=ssh and data['X11 forwarding'] in (True, 'Yes'),
                              monitoring=network and data.get('Monitoring', False), save_password=credentialed and data.get('Save password', False),
                              baud=int(data.get('Baud rate', selected.baud)) if serial else selected.baud,
                              data_bits=int(data.get('Data bits', selected.data_bits)) if serial else selected.data_bits,
                              stop_bits=int(data.get('Stop bits', selected.stop_bits)) if serial else selected.stop_bits,
                              parity=data.get('Parity', selected.parity) if serial else selected.parity,
                              flow_control=data.get('Flow control', selected.flow_control) if serial else selected.flow_control,
                              domain=data.get('Domain', '').strip() if protocol == 'rdp' else '',
                              rdp_clipboard=data.get('Share clipboard', True), rdp_printers=data.get('Redirect printers', False))
            session.validate()
            if session.protocol == 'local' and session.host:
                raise ValueError('A remote host requires SSH or another remote protocol. Local starts a shell on this computer.')
            if session.monitoring and session.protocol in ('local', 'serial'):
                raise ValueError('Monitoring is available for remote resources only')
            password = data.get('Password (blank = keep saved)', '') if credentialed else ''
            if password:
                from .auth import credential_key
                self.auth.passwords[credential_key(session)] = password
            def commit():
                original = self.sessions[:]
                if existing and existing in self.sessions:
                    self.sessions[self.sessions.index(existing)] = session
                else:
                    self.sessions.append(session)
                try:
                    self.persist()
                except Exception as exc:
                    self.sessions = original
                    return self.error(exc)
                self.refresh()
                self.refresh_monitor()
                self.samples.pop(sampling_key(session), None)
                for key, service in list(self.monitor_services.items()):
                    if service.session.uid == session.uid:
                        self.monitor_services.pop(key).stop()
                if not existing:
                    self.open_session(session)
                return False
            if session.save_password or (existing and existing.save_password):
                def credentials():
                    try:
                        if session.save_password:
                            if password:
                                self.auth.vault.set(session, password)
                            elif not self.auth.vault.get(session):
                                raise ValueError(tr('Enter a password to save'))
                        elif existing:
                            self.auth.vault.delete(existing)
                        GLib.idle_add(commit)
                    except Exception as exc:
                        GLib.idle_add(self.error, str(exc))
                threading.Thread(target=credentials, daemon=True).start()
            else:
                commit()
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
                if session.save_password:
                    def forget():
                        try:
                            self.auth.vault.delete(session)
                        except Exception as exc:
                            GLib.idle_add(self.error, str(exc))
                    threading.Thread(target=forget, daemon=True).start()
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
                                   text=tr('Close running sessions?'), secondary_text=tr('Active connections will be closed.'))
        result = dialog.run() == Gtk.ResponseType.YES
        dialog.destroy()
        return result

    def stop(self, page):
        if page in self.desktops:
            self.desktops.remove(page)
            page.stop()
        state = self.terminals.pop(page, None)
        if state:
            self.auth.revoke(state.get('auth_env'))
            if state.get('browser'):
                state['browser'].destroy()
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
        if ((page in self.terminals and self.terminals[page]['pid']) or
                (page in self.desktops and page.running)) and not self.confirm_close():
            return
        if self.rdp_fullscreen and self.rdp_fullscreen[0] is page:
            self.toggle_rdp_fullscreen(page)
        self.stop(page)
        if page is self.monitor:
            self.monitor = None
            self.monitor_rows = {}
        if page is self.tunnel_page:
            self.tunnel_page = None
        self.tabs.remove_page(self.tabs.page_num(page))
        page.destroy()

    def open_session(self, session, command=None):
        if session.protocol not in ENABLED_PROTOCOLS:
            return self.error(tr('This protocol is planned for a future version'))
        if session.protocol == 'rdp' and command is None:
            from .rdp import Desktop
            try:
                session.validate()
                page = Desktop(self, session)
            except (ValueError, OSError) as exc:
                return self.error(exc)
            self.desktops.add(page)
            self.add_tab(page, 'RDP · ' + session.name)
            GLib.timeout_add(100, lambda: (page.start() if page in self.desktops else None) or False)
            return page
        if session.protocol in ('serial', 'telnet') and command is None:
            from .serial_support import helper_path
            try:
                command = session.command()
                command[1] = helper_path(session.protocol + '_client.py')
            except (ValueError, OSError) as exc:
                return self.error(tr(str(exc)))
        connection = None
        auth_env = None
        try:
            if session.protocol == 'ssh' and command is None:
                connection = Connection(session)
            if connection:
                from .background import authenticated_launch
                auth_env = self.auth.register(session, interactive=True)
                argv, child_env = authenticated_launch(connection.master(), auth_env)
            else:
                argv, child_env = prepare_launch(command or session.command())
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
            self.file_stack.add_named(browser, connection.socket)
            browser.show_all()
        page.pack_start(term, True, True, 0)
        self.terminals[page] = {'term': term, 'pid': None, 'session': session, 'exit_code': None, 'argv': argv,
                                'connection': connection, 'browser': browser, 'auth_env': auth_env}
        self.add_tab(page, f'{session.protocol.upper()} · ' + (tr('Local terminal') if session.protocol == 'local' and session.name == 'Local terminal' else session.name))
        if browser:
            self.file_stack.set_visible_child(browser)
            self.side_tabs.set_current_page(1)
            self.sidebar.show()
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
                self.auth.revoke(auth_env)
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
        page = self.tabs.get_nth_page(self.tabs.get_current_page())
        if page in self.desktops:
            return False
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
        self.monitor.pack_start(Gtk.Label(label=tr('Selected resources are monitored in the background, even with all terminal tabs closed.'),
                                           xalign=0, wrap=True), False, False, 0)
        self.monitor_model = Gtk.ListStore(bool, str, str, str, int, int, int, str, str, str, str, str, str, str, str)
        self.monitor_view = Gtk.TreeView(model=self.monitor_model)
        self.monitor_view.set_rules_hint(True)
        toggle = Gtk.CellRendererToggle()
        toggle.connect('toggled', self.monitor_toggled)
        self.monitor_view.append_column(Gtk.TreeViewColumn(tr('Monitor'), toggle, active=0))
        for name, column in [('Resource', 1), ('Availability', 3), ('CPU', 4), ('Memory', 5),
                             ('Disk /', 6), ('↓ Receive', 7), ('↑ Send', 8), ('Updated', 9)]:
            if column in (4, 5, 6):
                renderer = Gtk.CellRendererProgress()
                col = Gtk.TreeViewColumn(tr(name), renderer, value=column, text=column + 7)
                col.set_min_width(90)
            else:
                renderer = Gtk.CellRendererText()
                col = Gtk.TreeViewColumn(tr(name), renderer, text=column)
                if column == 3:
                    col.add_attribute(renderer, 'foreground', 14)
            col.set_resizable(True)
            self.monitor_view.append_column(col)
        self.monitor_profiles = [s for s in self.sessions if s.protocol not in ('local', 'serial')]
        for session in self.monitor_profiles:
            it = self.monitor_model.append([session.monitoring, session.name + '\n' + session.host + ':' + str(session.port),
                                            session.uid, tr('Waiting…') if session.monitoring else tr('Not monitored'),
                                            0, 0, 0, '—', '—', '—', '', '—', '—', '—', '#777777'])
            self.monitor_rows[session.uid] = self.monitor_model[it]
        scroll = Gtk.ScrolledWindow()
        scroll.add(self.monitor_view)
        self.monitor.pack_start(scroll, True, True, 0)
        self.monitor_detail = Gtk.Label(label=tr('CPU and network rates appear after two samples. RX/TX are measured on the server.'),
                                        xalign=0, wrap=True, selectable=True, max_width_chars=100)
        self.monitor.pack_start(self.monitor_detail, False, False, 0)
        self.monitor.pack_start(button('Authenticate / reconnect', self.monitor_authenticate), False, False, 0)
        self.monitor_view.get_selection().connect('changed', self.monitor_selection)
        self.monitor.show_all()

    def monitor_selection(self, selection):
        model, it = selection.get_selected()
        if it is not None:
            self.monitor_detail.set_text(model[it][10] or tr('No connection errors'))

    def monitor_toggled(self, renderer, path):
        session = self.monitor_profiles[int(path)]
        old = session.monitoring
        session.monitoring = not old
        try:
            self.persist()
        except (OSError, ValueError) as exc:
            session.monitoring = old
            return self.error(exc)
        self.monitor_rows[session.uid][0] = session.monitoring
        if not session.monitoring:
            self.monitor_rows[session.uid][3] = tr('Not monitored')
            for column in (7, 8, 9, 11, 12, 13):
                self.monitor_rows[session.uid][column] = '—'
            for column in (4, 5, 6):
                self.monitor_rows[session.uid][column] = 0
        self.tick()

    def monitor_authenticate(self):
        model, it = self.monitor_view.get_selection().get_selected()
        if it is None:
            return
        session = self.monitor_profiles[model.get_path(it).get_indices()[0]]
        if session.protocol != 'ssh':
            return self.error(tr('Metrics require SSH'))
        if not session.monitoring:
            session.monitoring = True
            try:
                self.persist()
            except Exception as exc:
                session.monitoring = False
                return self.error(exc)
            self.monitor_rows[session.uid][0] = True
        key = sampling_key(session)
        previous = self.monitor_services.pop(key, None)
        if previous:
            previous.stop()
        from .background import BackgroundSSH
        try:
            self.monitor_services[key] = BackgroundSSH(session, self.auth, interactive=True)
            self.samples.pop(key, None)
        except (OSError, ValueError) as exc:
            self.error(exc)

    def tick(self):
        if self.closed:
            return False
        active_page = self.tabs.get_nth_page(self.tabs.get_current_page())
        active = self.terminals.get(active_page, {})
        needed = {sampling_key(s): s for s in self.sessions if s.monitoring and s.protocol in ('ssh', 'telnet')}
        connections = {}
        selected = {sampling_key(s): s for s in self.sessions if s.monitoring and s.protocol == 'ssh'}
        for key in list(self.monitor_services):
            if key not in selected:
                self.monitor_services.pop(key).stop()
        for key, session in selected.items():
            service = self.monitor_services.get(key)
            auth_failed = service and any(reason in service.error.lower() for reason in ('permission denied', 'host key verification failed', 'remote host identification has changed'))
            if service is None or (service.process.poll() is not None and not auth_failed and time.monotonic() - service.started >= 30):
                if service:
                    service.stop()
                from .background import BackgroundSSH
                try:
                    service = BackgroundSSH(session, self.auth, interactive=False)
                    self.monitor_services[key] = service
                except (ValueError, OSError):
                    continue
            if service.ready:
                connections[key] = service.connection
        for state in self.terminals.values():
            connection = state.get('connection')
            if connection and connection.ready:
                state['browser'].connected()
                connections.setdefault(sampling_key(state['session']), connection)
                if state is active:
                    needed[sampling_key(state['session'])] = state['session']
        # Prune state for removed/unselected resources; in-flight callbacks check identity.
        for uid in list(self.samples):
            if uid not in needed:
                self.samples.pop(uid)
        for uid, session in needed.items():
            sample = self.samples.setdefault(uid, {'sampler': RemoteSampler(), 'busy': False, 'last': 0, 'data': None})
            ready = uid in connections
            if ready and not sample.get('connection_ready'):
                sample['last'] = 0
            sample['connection_ready'] = ready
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
                            sample['updated'] = time.strftime('%H:%M:%S')
                        return False
                    GLib.idle_add(update)
                future.add_done_callback(finished)
            data = sample['data']
            if data and session.uid in self.monitor_rows and any(s.monitoring and sampling_key(s) == uid for s in self.sessions):
                row = self.monitor_rows[session.uid]
                service = self.monitor_services.get(uid)
                error = service.error if service and not service.ready else data.get('error', '')
                row[3] = tr('Reachable') if data['available'] else tr('Unavailable')
                row[14] = '#218739' if data['available'] else '#b52a2a'
                if service and service.process.poll() is None and not service.ready:
                    row[3] = tr('Connecting…')
                    row[14] = '#aa6900'
                elif error and data['available']:
                    auth_error = any(text in error.lower() for text in ('permission denied', 'host key', 'password', 'publickey'))
                    row[3] = tr('SSH login required') if auth_error else tr('Metrics unavailable')
                    row[14] = '#aa6900'
                for name, column in [('cpu', 4), ('memory', 5), ('disk', 6)]:
                    value = data.get(name)
                    row[column] = int(value or 0)
                    row[column + 7] = '—' if value is None else f'{value:.0f}%'
                for name, column in [('download', 7), ('upload', 8)]:
                    value = data.get(name)
                    row[column] = '—' if value is None else f'{value / 1024:.1f} KiB/s'
                row[9] = sample.get('updated', '—')
                row[10] = error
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
            self.sidebar.show()
            self.side_tabs.set_current_page(1)
            self.file_stack.set_visible_child(state['browser'])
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
        return bool((any(s['pid'] for s in self.terminals.values()) or any(p.running for p in self.desktops)) and not self.confirm_close())

    def destroyed(self, *_):
        self.closed = True
        GLib.source_remove(self.timer)
        self.pool.shutdown(wait=False, cancel_futures=True)
        for service in list(self.monitor_services.values()) + list(self.tunnel_states.values()):
            service.stop()
        for page in list(self.desktops):
            self.stop(page)
        self.auth.close()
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
