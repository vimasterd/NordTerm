"""Versioned authenticated password vault. No plaintext credentials on disk."""
import base64
import json
import os
import tempfile
import threading
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

AAD = b'NordTerm password vault v1'


def settings(root):
    path = Path(root) / 'settings.json'
    return json.loads(path.read_text()) if path.exists() else {}


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(value, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


class MasterVault:
    def __init__(self, path):
        self.path = Path(path)
        self.key = None
        self.salt = None
        self.lock = threading.RLock()

    @staticmethod
    def derive(password, salt):
        return Scrypt(salt=salt, length=32, n=2**17, r=8, p=1).derive(password.encode('utf-8'))

    def unlock(self, password):
        with self.lock:
            if self.path.exists():
                document = self._document()
                salt = base64.b64decode(document['salt'], validate=True)
                if len(salt) != 16:
                    raise ValueError('Invalid password vault')
                key = self.derive(password, salt)
                self._decode(document, key)
                self.salt, self.key = salt, key
            else:
                if len(password) < 10:
                    raise ValueError('Use at least 10 characters for the master password')
                salt = os.urandom(16)
                key = self.derive(password, salt)
                self.salt, self.key = salt, key
                try:
                    self._write({})
                except Exception:
                    self.clear()
                    raise

    def _document(self):
        if self.path.stat().st_size > 4 * 1024 * 1024:
            raise ValueError('Invalid password vault')
        data = json.loads(self.path.read_text())
        if data.get('version') != 1:
            raise ValueError('Unsupported password vault version')
        return data

    def _decode(self, document, key):
        try:
            nonce = base64.b64decode(document['nonce'], validate=True)
            if len(nonce) != 12:
                raise ValueError('Invalid password vault')
            raw = AESGCM(key).decrypt(nonce, base64.b64decode(document['data'], validate=True), AAD)
            values = json.loads(raw)
            if not isinstance(values, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in values.items()):
                raise ValueError('Invalid password vault')
            return values
        except InvalidTag as exc:
            raise ValueError('Wrong master password or damaged vault') from exc

    def _read(self):
        if self.key is None:
            raise ValueError('Password vault is locked')
        document = self._document()
        if base64.b64decode(document['salt'], validate=True) != self.salt:
            raise ValueError('Password vault changed; unlock it again')
        return self._decode(document, self.key)

    def _write(self, values):
        nonce = os.urandom(12)
        ciphertext = AESGCM(self.key).encrypt(nonce, json.dumps(values).encode(), AAD)
        atomic_json(self.path, {'version': 1, 'salt': base64.b64encode(self.salt).decode(),
                               'nonce': base64.b64encode(nonce).decode(), 'data': base64.b64encode(ciphertext).decode()})

    def get(self, identity):
        with self.lock:
            return self._read().get(identity)

    def set(self, identity, password):
        with self.lock:
            values = self._read()
            values[identity] = password
            self._write(values)

    def delete(self, identity):
        with self.lock:
            values = self._read()
            values.pop(identity, None)
            self._write(values)

    def clear(self):
        self.key = self.salt = None

    def change_password(self, old_password, new_password):
        """Verify the existing password, then atomically re-encrypt every record."""
        if len(new_password) < 10:
            raise ValueError('Use at least 10 characters for the master password')
        with self.lock:
            document = self._document()
            salt = base64.b64decode(document['salt'], validate=True)
            values = self._decode(document, self.derive(old_password, salt))
            previous_key, previous_salt = self.key, self.salt
            self.salt = os.urandom(16)
            self.key = self.derive(new_password, self.salt)
            try:
                self._write(values)
            except Exception:
                self.key, self.salt = previous_key, previous_salt
                raise


class LocalUnlock:
    """Optional local unlock key, protected by the Linux account's file permissions.

    Kept outside the portable encrypted vault. Copying passwords.enc alone still
    requires the master password. This is not protection from the same OS user.
    """
    def __init__(self, vault_path, directory=None):
        import hashlib
        root = Path(directory) if directory else Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local/share')) / 'nordterm/unlock'
        identity = hashlib.sha256(str(Path(vault_path).resolve()).encode()).hexdigest()
        self.path = root / (identity + '.json')

    def remember(self, vault):
        with vault.lock:
            vault._read()
            atomic_json(self.path, {'salt': base64.b64encode(vault.salt).decode(),
                                    'key': base64.b64encode(vault.key).decode()})

    def restore(self, vault):
        if not self.path.exists() or not vault.path.exists():
            return False
        with vault.lock:
            try:
                stat = self.path.stat()
                if stat.st_uid != os.getuid() or stat.st_mode & 0o077 or stat.st_size > 1024:
                    return False
                saved, document = json.loads(self.path.read_text()), vault._document()
                if saved['salt'] != document['salt']:
                    return False
                key = base64.b64decode(saved['key'], validate=True)
                vault._decode(document, key)
                vault.key, vault.salt = key, base64.b64decode(saved['salt'], validate=True)
                return True
            except (ValueError, OSError, KeyError, TypeError):
                return False

    def forget(self):
        self.path.unlink(missing_ok=True)
