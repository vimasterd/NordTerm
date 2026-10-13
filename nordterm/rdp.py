"""Bundled FreeRDP embedded in a GTK socket; no external terminal or host RDP client."""
import os
from pathlib import Path
import re
import signal
import subprocess
import threading
from .i18n import tr


from .rdp_config import client_path, arguments

from gi.repository import Gtk, Gdk, GLib

class Desktop(Gtk.Box):
    def __init__(self, window, session):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        import gi
        gi.require_version('GdkX11', '3.0')
        from gi.repository import GdkX11
        if not isinstance(Gdk.Display.get_default(), GdkX11.X11Display):
            raise ValueError('Embedded RDP requires X11 or XWayland. Restart NordTerm with GDK_BACKEND=x11.')
        self.client = client_path()
        self.window, self.session = window, session
        self.process = None
        self.process_lock = threading.Lock()
        self.running = False
        self.generation = 0
        self.log = ''
        self.dialog = None
        bar = Gtk.Box(spacing=8, margin=6)
        self.status = Gtk.Label(label=tr('Connecting…'), xalign=0)
        bar.pack_start(self.status, True, True, 0)
        reconnect = Gtk.Button(label=tr('Reconnect'))
        reconnect.connect('clicked', lambda *_: self.start())
        bar.pack_end(reconnect, False, False, 0)
        sidebar = Gtk.Button(label=tr('Sidebar'))
        sidebar.connect('clicked', lambda *_: self.window.toggle_sidebar())
        bar.pack_end(sidebar, False, False, 0)
        self.fullscreen_button = Gtk.Button(label=tr('Full screen'))
        self.fullscreen_button.connect('clicked', lambda *_: self.window.toggle_rdp_fullscreen(self))
        bar.pack_end(self.fullscreen_button, False, False, 0)
        self.pack_start(bar, False, False, 0)
        self.socket = Gtk.Socket()
        self.socket.set_size_request(320, 240)
        self.socket.connect('plug-added', self.plug_added)
        self.socket.set_can_focus(True)
        self.socket.add_events(Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.BUTTON_PRESS_MASK)
        self.socket.connect('enter-notify-event', lambda *_: self.focus_remote())
        self.socket.connect('button-press-event', lambda *_: self.focus_remote())
        self.socket.connect('focus-in-event', lambda *_: self.focus_remote())
        self.socket.connect('plug-removed', lambda *_: True)
        self.pack_start(self.socket, True, True, 0)
        expander = Gtk.Expander(label=tr('Connection details'))
        self.details = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        scroll = Gtk.ScrolledWindow(min_content_height=100, max_content_height=160)
        scroll.add(self.details)
        expander.add(scroll)
        self.pack_end(expander, False, False, 0)
        self.connect('destroy', lambda *_: self.stop())

    def plug_added(self, *_):
        self.status.set_text(tr('Connected'))
        GLib.idle_add(self.focus_remote)

    def focus_remote(self):
        # FreeRDP is a native child window, not a GTK widget. GTK focus alone
        # does not move the X keyboard focus into that child.
        plug = self.socket.get_plug_window()
        if plug and self.get_mapped() and self.window.is_active():
            plug.focus(Gdk.CURRENT_TIME)
        return False

    def stop(self):
        with self.process_lock:
            self.generation += 1
            self.running = False
            process = self.process
            self.process = None
        if self.dialog:
            self.dialog.response(Gtk.ResponseType.CANCEL)
        if process and process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                return
            def reap():
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    process.wait()
            threading.Thread(target=reap, daemon=True).start()

    def trust(self, generation, details):
        done = threading.Event()
        answer = ['N']
        def show():
            if generation != self.generation or self.window.closed:
                done.set(); return False
            dialog = Gtk.MessageDialog(transient_for=self.window, modal=True,
                                       message_type=Gtk.MessageType.WARNING, buttons=Gtk.ButtonsType.NONE,
                                       text=tr('Verify the RDP server certificate'))
            self.dialog = dialog
            dialog.format_secondary_text(self.session.host + ':' + str(self.session.port))
            certificate = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
            certificate.get_buffer().set_text(details[-10000:])
            scroll = Gtk.ScrolledWindow(min_content_width=620, min_content_height=260, max_content_height=360)
            scroll.add(certificate)
            dialog.get_content_area().pack_start(scroll, True, True, 6)
            dialog.add_buttons(tr('Cancel'), Gtk.ResponseType.CANCEL, tr('Connect'), Gtk.ResponseType.OK)
            remember = Gtk.CheckButton(label=tr('Remember this certificate'))
            dialog.get_message_area().pack_end(remember, False, False, 4)
            dialog.show_all()
            if dialog.run() == Gtk.ResponseType.OK:
                answer[0] = 'Y' if remember.get_active() else 'T'
            dialog.destroy(); self.dialog = None; done.set()
            return False
        GLib.idle_add(show)
        while not done.wait(.2):
            if generation != self.generation or self.window.closed:
                return 'N'
        return answer[0]

    def start(self):
        if self.running:
            return
        self.generation += 1
        generation = self.generation
        self.running = True
        self.log = ''
        self.details.get_buffer().set_text('')
        self.status.set_text(tr('Connecting…'))
        parent = self.socket.get_id()
        width, height = self.socket.get_allocated_width(), self.socket.get_allocated_height()
        def work():
            read_fd = write_fd = None
            process = None
            try:
                from .auth import credential_key
                password = self.window.auth.passwords.get(credential_key(self.session))
                if password is None and self.session.save_password:
                    password = self.window.auth.vault.get(self.session)
                if password is None and generation == self.generation:
                    password = self.window.auth.prompt(self.session, tr('Password:'), True)
                if password is None or generation != self.generation:
                    return
                payload = arguments(self.session, parent, width, height, password)
                env = os.environ.copy()
                for name in ('FREERDP_ASKPASS', 'SSH_ASKPASS', 'NORDTERM_ASKPASS_TOKEN', 'NORDTERM_ASKPASS_SOCKET'):
                    env.pop(name, None)
                env['LC_ALL'] = 'C.UTF-8'
                env['XDG_CONFIG_HOME'] = str(self.window.store.root / 'rdp')
                Path(env['XDG_CONFIG_HOME']).mkdir(mode=0o700, parents=True, exist_ok=True)
                # Development and Flatpak builds keep RDP's libraries in a private directory.
                private_lib = self.client.parent.parent / 'lib/nordterm-rdp'
                if private_lib.is_dir():
                    env['LD_LIBRARY_PATH'] = str(private_lib) + ':' + env.get('LD_LIBRARY_PATH', '')
                read_fd, write_fd = os.pipe()
                process = subprocess.Popen([str(self.client), f'/args-from:fd:{read_fd}'],
                    pass_fds=(read_fd,), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT, env=env, start_new_session=True)
                os.close(read_fd); read_fd = None
                with self.process_lock:
                    if generation != self.generation:
                        process.terminate(); return
                    self.process = process
                os.write(write_fd, payload)
                os.close(write_fd); write_fd = None
                del payload
                pending = ''
                while True:
                    chunk = os.read(process.stdout.fileno(), 4096)
                    if not chunk:
                        break
                    text = re.sub(r'\x1b\[[0-9;]*[A-Za-z]', '', chunk.decode('utf-8', 'replace'))
                    if password:
                        text = text.replace(password, '••••')
                    pending = (pending + text)[-32768:]
                    self.log = (self.log + text)[-32768:]
                    snapshot = self.log
                    def update(snapshot=snapshot):
                        if generation == self.generation:
                            self.details.get_buffer().set_text(snapshot)
                        return False
                    GLib.idle_add(update)
                    if 'Do you trust the above certificate? (Y/T/N)' in pending:
                        answer = self.trust(generation, pending)
                        pending = ''
                        if generation == self.generation and process.poll() is None:
                            process.stdin.write((answer+'\n').encode()); process.stdin.flush()
                code = process.wait()
                message = tr('Disconnected') if code == 0 else tr('RDP connection failed. See connection details.')
            except Exception as exc:
                message = tr(str(exc))
            finally:
                for fd in (read_fd, write_fd):
                    if fd is not None:
                        os.close(fd)
                if process:
                    if process.poll() is None:
                        process.terminate()
                        try:
                            process.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            process.kill(); process.wait()
                    for stream in (process.stdin, process.stdout):
                        stream.close()
                def finish(message=locals().get('message', tr('Disconnected'))):
                    if generation == self.generation:
                        self.running = False
                        self.process = None
                        self.status.set_text(message)
                    return False
                GLib.idle_add(finish)
        threading.Thread(target=work, daemon=True).start()
