"""Desktop Secret Service and per-process SSH askpass IPC. No secrets in argv/files."""
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import struct
import tempfile
import threading
from .i18n import tr

HELPER = '''#!/usr/bin/python3
import json, os, socket, sys
s = socket.socket(socket.AF_UNIX)
s.settimeout(180)
s.connect(os.environ['NORDTERM_ASKPASS_SOCKET'])
s.sendall((json.dumps({'token': os.environ['NORDTERM_ASKPASS_TOKEN'], 'prompt': sys.argv[1] if len(sys.argv)>1 else ''})+'\\n').encode())
data = bytearray()
while not data.endswith(b'\\n'):
    chunk = s.recv(4096)
    if not chunk or len(data)>65536: sys.exit(1)
    data.extend(chunk)
answer = json.loads(data)
if answer is None: sys.exit(1)
sys.stdout.write(answer+'\\n')
'''


def credential_key(session):
    identity = [session.uid, session.host, session.user, session.port, session.gateway]
    if session.protocol == 'rdp':
        identity += ['rdp', session.domain]
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest()


class Vault:
    def _call(self, method, session, password=None):
        import gi
        gi.require_version('Secret', '1')
        from gi.repository import Secret, Gio
        schema = Secret.Schema.new('io.github.vimasterd.NordTerm', Secret.SchemaFlags.NONE,
                                   {'connection': Secret.SchemaAttributeType.STRING})
        attributes = {'connection': credential_key(session)}
        cancel = Gio.Cancellable()
        timeout = threading.Timer(60, cancel.cancel)
        timeout.daemon = True
        timeout.start()
        try:
            if method == 'get':
                return Secret.password_lookup_sync(schema, attributes, cancel)
            if method == 'set':
                return Secret.password_store_sync(schema, attributes, Secret.COLLECTION_DEFAULT,
                                                  'NordTerm · ' + session.name, password, cancel)
            return Secret.password_clear_sync(schema, attributes, cancel)
        except Exception as exc:
            raise OSError(tr('System password storage is unavailable') + ': ' + str(exc)) from exc
        finally:
            timeout.cancel()

    def get(self, session):
        return self._call('get', session)

    def set(self, session, password):
        if not self._call('set', session, password):
            raise OSError(tr('Password was not saved'))

    def delete(self, session):
        self._call('delete', session)


class AuthBroker:
    def __init__(self, window):
        self.window = window
        self.vault = PasswordStorage(window)
        self.closed = False
        self.requests = {}
        self.passwords = {}
        root = Path.home() / '.cache/nordterm/auth'
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.directory = Path(tempfile.mkdtemp(prefix='a-', dir=root))
        self.path = str(self.directory / 's')
        self.helper = self.directory / 'askpass'
        self.helper.write_text(HELPER)
        self.helper.chmod(0o700)
        self.server = socket.socket(socket.AF_UNIX)
        self.server.bind(self.path)
        os.chmod(self.path, 0o600)
        self.server.listen(16)
        self.server.settimeout(.5)
        threading.Thread(target=self.serve, daemon=True).start()

    def register(self, session, interactive=True):
        if interactive:
            self.vault.unlock_cancelled = False
        token = secrets.token_hex(32)
        self.requests[token] = {'session': session, 'interactive': interactive, 'used': False}
        return {'SSH_ASKPASS': str(self.helper), 'SSH_ASKPASS_REQUIRE': 'force',
                'NORDTERM_ASKPASS_SOCKET': self.path, 'NORDTERM_ASKPASS_TOKEN': token}

    def revoke(self, env):
        if env:
            self.requests.pop(env.get('NORDTERM_ASKPASS_TOKEN'), None)

    def serve(self):
        while not self.closed:
            try:
                client, _ = self.server.accept()
                threading.Thread(target=self.answer, args=(client,), daemon=True).start()
            except socket.timeout:
                continue
            except OSError:
                break

    def answer(self, client):
        with client:
            try:
                client.settimeout(180)
                _, uid, _ = struct.unpack('3i', client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                if uid != os.getuid():
                    return
                data = bytearray()
                while not data.endswith(b'\n'):
                    chunk = client.recv(4096)
                    if not chunk or len(data) > 16384:
                        return
                    data.extend(chunk)
                request = json.loads(data)
                state = self.requests.get(request['token'])
                answer = None
                if state and not self.closed:
                    session, prompt = state['session'], request['prompt']
                    # Do not send the target password to a jump host or key-passphrase prompt.
                    expected = f"{session.user + '@' if session.user else ''}{session.host}'s password:"
                    password_prompt = prompt.strip() == expected or (not session.user and prompt.strip().endswith('@' + session.host + "'s password:"))
                    if not session.gateway and prompt.strip().lower() in ('password:', 'password for ' + session.user.lower() + ':'):
                        password_prompt = True
                    if password_prompt and not state['used']:
                        state['used'] = True
                        answer = self.passwords.get(credential_key(session))
                        if answer is None and session.save_password:
                            try:
                                answer = self.vault.get(session)
                            except Exception as exc:
                                if state['interactive']:
                                    from gi.repository import GLib
                                    GLib.idle_add(self.window.error, str(exc))
                    if answer is None and state['interactive']:
                        answer = self.prompt(session, prompt, password_prompt)
                client.sendall((json.dumps(answer) + '\n').encode())
            except (OSError, ValueError, KeyError):
                pass

    def prompt(self, session, prompt, allow_save):
        from gi.repository import Gtk, GLib
        result, event = {}, threading.Event()
        def show():
            if self.closed:
                event.set()
                return False
            dialog = Gtk.Dialog(title=tr('RDP authentication' if session.protocol == 'rdp' else 'SSH authentication') + ' · ' + session.name,
                                transient_for=self.window, modal=True)
            dialog.add_buttons(tr('Cancel'), Gtk.ResponseType.CANCEL, tr('Continue'), Gtk.ResponseType.OK)
            box = dialog.get_content_area()
            box.set_border_width(16)
            label = Gtk.Label(label=prompt, wrap=True, selectable=True, max_width_chars=70)
            box.pack_start(label, False, False, 8)
            entry = Gtk.Entry(visibility=False, activates_default=True)
            confirm = 'yes/no' in prompt.lower() or 'fingerprint' in prompt.lower()
            if confirm:
                entry.set_visibility(True)
                entry.set_placeholder_text(tr('Type yes to trust this host key'))
            box.pack_start(entry, False, False, 8)
            remember = Gtk.CheckButton(label=tr('Save password'))
            if allow_save:
                remember.set_active(session.save_password)
                box.pack_start(remember, False, False, 4)
            dialog.set_default_response(Gtk.ResponseType.OK)
            dialog.show_all()
            if dialog.run() == Gtk.ResponseType.OK:
                result['answer'] = entry.get_text()
                result['save'] = allow_save and remember.get_active()
            entry.set_text('')
            dialog.destroy()
            event.set()
            return False
        GLib.idle_add(show)
        while not event.wait(.2):
            if self.closed:
                return None
        if allow_save and result.get('answer') is not None:
            self.passwords[credential_key(session)] = result['answer']
        if result.get('save'):
            try:
                self.vault.set(session, result['answer'])
                def saved():
                    for saved_session in self.window.sessions:
                        if credential_key(saved_session) == credential_key(session):
                            saved_session.save_password = True
                    session.save_password = True
                    try:
                        self.window.persist()
                    except Exception as exc:
                        self.window.error(exc)
                    return False
                GLib.idle_add(saved)
            except Exception as exc:
                GLib.idle_add(self.window.error, str(exc))
        return result.get('answer')

    def close(self):
        self.closed = True
        self.requests.clear()
        self.passwords.clear()
        self.vault.master.clear()
        self.server.close()
        self.helper.unlink(missing_ok=True)
        Path(self.path).unlink(missing_ok=True)
        self.directory.rmdir()


class PasswordStorage:
    """Select the global backend; serialize unlock dialogs on the GTK thread."""
    def __init__(self, window):
        from .vault import MasterVault, LocalUnlock, settings
        self.window = window
        self.system = Vault()
        self.master = MasterVault(window.store.root / 'passwords.enc')
        preferences = settings(window.store.root)
        self.backend = preferences.get('password_storage', 'keyring')
        self.remember_unlock = preferences.get('remember_master', True)
        self.local_unlock = LocalUnlock(self.master.path)
        if self.remember_unlock:
            self.local_unlock.restore(self.master)
        self.unlock_lock = threading.Lock()
        self.unlock_cancelled = False

    def ensure_unlocked(self):
        from gi.repository import GLib, Gtk
        with self.unlock_lock:
            if self.master.key is not None:
                return
            if self.unlock_cancelled:
                raise OSError(tr('Password vault is locked'))
            result, event = {}, threading.Event()
            def show():
                if self.window.closed:
                    event.set()
                    return False
                creating = not self.master.path.exists()
                dialog = Gtk.Dialog(title=tr('Create master password') if creating else tr('Unlock password vault'),
                                    transient_for=self.window, modal=True)
                dialog.add_buttons(tr('Cancel'), Gtk.ResponseType.CANCEL, tr('Continue'), Gtk.ResponseType.OK)
                box = dialog.get_content_area()
                box.set_border_width(16)
                box.pack_start(Gtk.Label(label=tr('Master password protects saved passwords on this computer. It cannot be recovered.'),
                                         wrap=True, max_width_chars=55), False, False, 8)
                entry = Gtk.Entry(visibility=False, placeholder_text=tr('Master password'), activates_default=True)
                box.pack_start(entry, False, False, 4)
                confirm = Gtk.Entry(visibility=False, placeholder_text=tr('Repeat master password'), activates_default=True)
                if creating:
                    box.pack_start(confirm, False, False, 4)
                error = Gtk.Label(wrap=True)
                box.pack_start(error, False, False, 4)
                dialog.set_default_response(Gtk.ResponseType.OK)
                dialog.show_all()
                while dialog.run() == Gtk.ResponseType.OK:
                    password = entry.get_text()
                    if creating and (password != confirm.get_text() or len(password) < 10):
                        error.set_text(tr('Passwords must match and contain at least 10 characters'))
                        continue
                    result['password'] = password
                    break
                entry.set_text('')
                confirm.set_text('')
                dialog.destroy()
                event.set()
                return False
            GLib.idle_add(show)
            while not event.wait(.2):
                if self.window.closed:
                    raise OSError(tr('Password vault is locked'))
            password = result.pop('password', None)
            if password is None:
                self.unlock_cancelled = True
                raise OSError(tr('Password vault is locked'))
            try:
                self.master.unlock(password)
                if self.remember_unlock:
                    self.local_unlock.remember(self.master)
            except ValueError as exc:
                self.unlock_cancelled = True
                raise OSError(tr(str(exc))) from exc

    def get(self, session):
        if self.backend == 'keyring':
            return self.system.get(session)
        self.ensure_unlocked()
        return self.master.get(credential_key(session))

    def set(self, session, password):
        if self.backend == 'keyring':
            return self.system.set(session, password)
        self.ensure_unlocked()
        self.master.set(credential_key(session), password)

    def delete(self, session):
        if self.backend == 'keyring':
            return self.system.delete(session)
        self.ensure_unlocked()
        self.master.delete(credential_key(session))
