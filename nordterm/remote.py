"""OpenSSH multiplexing and a small SFTP v3 client; no GVfs dependency."""
from contextlib import contextmanager
import os
from pathlib import Path
import posixpath
import select
import stat
import struct
import subprocess
import tempfile
import time
from .launch import prepare_launch


class Connection:
    def __init__(self, session):
        self.session = session
        # Explicit home path is also visible to flatpak-spawn on the host.
        root = Path.home() / '.cache/nordterm/ssh'
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.directory = Path(tempfile.mkdtemp(prefix='c-', dir=root))
        self.socket = str(self.directory / 's')
        if len(os.fsencode(self.socket)) > 100:
            self.close()
            raise ValueError('Home path is too long for an SSH control socket')
        self.closed = False

    def master(self):
        return ['ssh', '-o', 'ControlMaster=yes', '-o', 'ControlPersist=no',
                '-o', f'ControlPath={self.socket}', *self.session.command()[1:]]

    def command(self, tail, subsystem=False):
        if self.closed:
            raise OSError('Connection closed')
        # ProxyCommand=false forbids a silent new connection when the master exits.
        return ['ssh', '-S', self.socket, '-o', 'ControlMaster=no', '-o', 'ProxyCommand=false',
                '-o', 'BatchMode=yes', '-o', 'ClearAllForwardings=yes', '-o', 'RemoteCommand=none',
                '-T', *(['-s'] if subsystem else []), *self.session.command()[1:], *tail]

    @property
    def ready(self):
        return not self.closed and Path(self.socket).exists()

    def close(self):
        self.closed = True
        try:
            Path(self.socket).unlink(missing_ok=True)
            self.directory.rmdir()
        except OSError:
            pass


def run_remote(session, command, connection=None):
    if connection:
        cmd = connection.command([command])
    else:
        cmd = ['ssh', '-T', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
               '-o', 'ConnectTimeout=4', '-o', 'ConnectionAttempts=1',
               '-o', 'ControlMaster=no', '-o', 'ControlPath=none', '-o', 'ClearAllForwardings=yes',
               '-o', 'RemoteCommand=none', *session.command()[1:], command]
    argv, env = prepare_launch(cmd)
    result = subprocess.run(argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, timeout=8)
    if result.returncode:
        raise OSError(result.stderr.decode(errors='replace').strip() or 'SSH command failed')
    return result.stdout.decode(errors='replace')


def u32(n):
    return struct.pack('>I', n)


def string(value):
    if isinstance(value, str):
        value = value.encode('utf-8', 'surrogateescape')
    return u32(len(value)) + value


class Packet:
    def __init__(self, data):
        self.data = data
        self.offset = 0

    def take(self, size):
        if size < 0 or self.offset + size > len(self.data):
            raise OSError('Truncated SFTP response')
        result = self.data[self.offset:self.offset + size]
        self.offset += size
        return result

    def integer(self):
        return struct.unpack('>I', self.take(4))[0]

    def string(self):
        return self.take(self.integer())

    def text(self):
        return self.string().decode('utf-8', 'replace')

    def attrs(self):
        flags = self.integer()
        size, mode = 0, 0
        if flags & 1:
            size = struct.unpack('>Q', self.take(8))[0]
        if flags & 2:
            self.take(8)
        if flags & 4:
            mode = self.integer()
        if flags & 8:
            self.take(8)
        if flags & 0x80000000:
            for _ in range(self.integer()):
                self.string()
                self.string()
        return size, mode


class SFTP:
    def __init__(self, connection, cancelled=lambda: False):
        self.cancelled = cancelled
        self.sequence = 0
        argv, env = prepare_launch(connection.command(['sftp'], subsystem=True))
        self.errors = tempfile.TemporaryFile()
        self.process = subprocess.Popen(argv, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=self.errors, bufsize=0)
        try:
            self.send(b'\x01' + u32(3))
            kind, packet = self.receive()
            if kind != 2 or packet.integer() != 3:
                raise OSError('SFTP v3 is not supported by this server')
        except Exception:
            self.close()
            raise

    def close(self):
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.process.stdin.close()
        self.process.stdout.close()
        self.errors.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def read_exact(self, length):
        result = bytearray()
        deadline = time.monotonic() + 15
        while len(result) < length:
            if self.cancelled():
                raise OSError('Operation cancelled')
            if time.monotonic() > deadline:
                raise OSError('SFTP response timed out')
            if not select.select([self.process.stdout], [], [], .2)[0]:
                continue
            data = os.read(self.process.stdout.fileno(), length - len(result))
            if not data:
                self.errors.seek(0)
                raise OSError(self.errors.read(4096).decode(errors='replace').strip() or 'SFTP channel closed')
            result.extend(data)
        return bytes(result)

    def send(self, payload):
        data = memoryview(u32(len(payload)) + payload)
        deadline = time.monotonic() + 15
        while data:
            if self.cancelled() or time.monotonic() > deadline:
                raise OSError('SFTP operation cancelled or timed out')
            if select.select([], [self.process.stdin], [], .2)[1]:
                # Keep each pipe write bounded; the server may stop reading.
                written = os.write(self.process.stdin.fileno(), data[:4096])
                data = data[written:]

    def receive(self):
        size = struct.unpack('>I', self.read_exact(4))[0]
        if not 1 <= size <= 4 * 1024 * 1024:
            raise OSError('Invalid SFTP packet size')
        data = self.read_exact(size)
        return data[0], Packet(data[1:])

    def request(self, kind, payload=b'', eof=False):
        self.sequence += 1
        self.send(bytes([kind]) + u32(self.sequence) + payload)
        response, packet = self.receive()
        if packet.integer() != self.sequence:
            raise OSError('Invalid SFTP response ID')
        if response == 101:
            code = packet.integer()
            message = packet.text()
            if code == 1 and eof:
                return None
            if code:
                raise OSError(f'SFTP: {message} ({code})')
        return response, packet

    def expect(self, kind, payload, expected):
        response, packet = self.request(kind, payload)
        if response != expected:
            raise OSError('Unexpected SFTP response')
        return packet

    def realpath(self, path):
        packet = self.expect(16, string(path), 104)
        if packet.integer() != 1:
            raise OSError('Invalid SFTP path')
        return packet.string().decode('utf-8', 'surrogateescape')

    @contextmanager
    def handle(self, kind, payload):
        handle = self.expect(kind, payload, 102).string()
        try:
            yield handle
        finally:
            self.request(4, string(handle))

    def listdir(self, path):
        path = self.realpath(path)
        rows = []
        with self.handle(11, string(path)) as handle:
            while True:
                result = self.request(12, string(handle), eof=True)
                if result is None:
                    break
                kind, packet = result
                if kind != 104:
                    raise OSError('Invalid SFTP directory response')
                for _ in range(packet.integer()):
                    name = packet.string().decode('utf-8', 'surrogateescape')
                    packet.string()  # Human-readable longname is deliberately not parsed.
                    size, mode = packet.attrs()
                    if name not in ('.', '..') and '/' not in name:
                        child = posixpath.join(path, name)
                        if stat.S_ISLNK(mode):
                            try:
                                size, mode = self.expect(17, string(child), 105).attrs()
                            except OSError:
                                pass
                        rows.append((name, size, stat.S_ISDIR(mode), child))
                    if len(rows) > 100000:
                        raise OSError('Directory is too large')
        return path, sorted(rows, key=lambda r: (not r[2], r[0].casefold()))

    def download(self, remote, destination):
        # Exclusive creation protects existing local files; partial output is removed.
        with open(destination, 'xb') as out:
            try:
                with self.handle(3, string(remote) + u32(1) + u32(0)) as handle:
                    offset = 0
                    while True:
                        result = self.request(5, string(handle) + struct.pack('>Q', offset) + u32(32768), eof=True)
                        if result is None:
                            break
                        kind, packet = result
                        if kind != 103:
                            raise OSError('Invalid SFTP data response')
                        data = packet.string()
                        if not data:
                            raise OSError('Empty SFTP data response')
                        out.write(data)
                        offset += len(data)
            except Exception:
                Path(destination).unlink(missing_ok=True)
                raise

    def upload(self, source, remote):
        # WRITE|CREAT|EXCL, mode 0600. Never silently truncate an existing file.
        with open(source, 'rb') as inp:
            with self.handle(3, string(remote) + u32(2 | 8 | 32) + u32(4) + u32(0o600)) as handle:
                try:
                    offset = 0
                    while True:
                        data = inp.read(32768)
                        if not data:
                            break
                        self.request(6, string(handle) + struct.pack('>Q', offset) + string(data))
                        offset += len(data)
                except Exception:
                    try:
                        self.request(13, string(remote))
                    except OSError:
                        pass
                    raise
