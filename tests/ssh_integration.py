"""Isolated localhost SSH/SFTP/tunnel test; requires sshd, ssh, sftp and ssh-keygen."""
import getpass
import http.server
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nordterm.core import Session
from nordterm.remote import Connection, SFTP
from nordterm.sshfiles import SSHFiles, RemoteFiles
from nordterm.monitoring import RemoteSampler

def port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]

def wait_port(number, process):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError('Server exited: ' + process.stderr.read().decode())
        try:
            with socket.create_connection(('127.0.0.1', number), timeout=.2):
                return
        except OSError:
            time.sleep(.1)
    raise RuntimeError('Server did not become ready')

with tempfile.TemporaryDirectory(prefix='nordterm-ssh-') as directory:
    root = Path(directory)
    for name in ('host', 'client'):
        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', str(root / name)], check=True)
    ssh_port, tunnel_port = port(), port()
    config = root / 'sshd_config'
    config.write_text(f'''Port {ssh_port}
ListenAddress 127.0.0.1
HostKey {root}/host
PidFile {root}/sshd.pid
AuthorizedKeysFile {root}/client.pub
StrictModes no
PasswordAuthentication no
KbdInteractiveAuthentication no
UsePAM no
AllowUsers {getpass.getuser()}
AllowTcpForwarding yes
Subsystem sftp internal-sftp
''')
    pub = (root / 'host.pub').read_text().split()
    known = root / 'known_hosts'
    known.write_text(f'[127.0.0.1]:{ssh_port} {pub[0]} {pub[1]}\n')
    daemon = subprocess.Popen([shutil.which('sshd') or '/usr/sbin/sshd', '-D', '-e', '-f', str(config)], stderr=subprocess.PIPE)
    tunnel = None
    master = None
    connection = None
    server = None
    try:
        wait_port(ssh_port, daemon)
        session = Session(protocol='ssh', host='127.0.0.1', user=getpass.getuser(), port=ssh_port, key=str(root/'client'))
        def trusted(cmd):
            return cmd[:-1] + ['-o', f'UserKnownHostsFile={known}', '-o', 'StrictHostKeyChecking=yes', '-o', 'BatchMode=yes', cmd[-1]]
        output = subprocess.check_output(trusted(session.command()) + ['printf NORDTERM_SSH_OK'], timeout=10)
        assert output == b'NORDTERM_SSH_OK', output
        source, target = root / 'source.txt', root / 'target.txt'
        source.write_text('NORDTERM_SFTP_OK')
        session.protocol = 'sftp'
        subprocess.run(trusted(session.command()), input=f'put {source} {target}\nbye\n'.encode(), check=True, timeout=10, stdout=subprocess.PIPE)
        assert target.read_text() == source.read_text()
        session.protocol = 'ssh'
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'NORDTERM_TUNNEL_OK')
            def log_message(self, *args):
                pass
        server = http.server.HTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        tunnel = subprocess.Popen(trusted(session.tunnel('L', tunnel_port, '127.0.0.1', server.server_port)), stderr=subprocess.PIPE)
        wait_port(tunnel_port, tunnel)
        import urllib.request
        assert urllib.request.urlopen(f'http://127.0.0.1:{tunnel_port}', timeout=5).read() == b'NORDTERM_TUNNEL_OK'
        connection = Connection(session)
        master = subprocess.Popen(trusted(connection.master()) + ['sleep 60'], stderr=subprocess.PIPE)
        deadline = time.monotonic() + 8
        while not connection.ready and time.monotonic() < deadline:
            if master.poll() is not None:
                raise RuntimeError(master.stderr.read().decode())
            time.sleep(.1)
        assert connection.ready
        with SFTP(connection) as sftp:
            remote = str(root / 'spaces ;$(echo bad) Русский.txt')
            sftp.upload(source, remote)
            path, rows = sftp.listdir(str(root))
            assert any(row[0] == Path(remote).name for row in rows), rows
            downloaded = root / 'downloaded.txt'
            sftp.download(remote, downloaded)
            assert downloaded.read_bytes() == source.read_bytes()
            for operation in (lambda: sftp.upload(source, remote), lambda: sftp.download(remote, downloaded)):
                try:
                    operation()
                except OSError:
                    pass
                else:
                    raise AssertionError('Must not overwrite existing files')
        fallback = SSHFiles(connection)
        tricky = str(root / 'SSH spaces ;$(false) Русский\n.txt')
        fallback.upload(source, tricky)
        directory, files = fallback.listdir(str(root))
        assert any(row[0] == Path(tricky).name for row in files), files
        fallback.download(tricky, root / 'ssh-downloaded.txt')
        content, token = fallback.read(tricky)
        assert content == source.read_bytes()
        new_token = fallback.save(tricky, b'edited remotely', token)
        assert Path(tricky).read_bytes() == b'edited remotely'
        Path(tricky).write_bytes(b'external change')
        try:
            fallback.save(tricky, b'must not overwrite', new_token)
        except OSError:
            pass
        else:
            raise AssertionError('Remote editor overwrote a concurrent edit')
        assert Path(tricky).read_bytes() == b'external change'
        print('SSH fallback: list, upload/download, remote edit and conflict protection passed')
        sampler = RemoteSampler()
        first = sampler.sample(session, connection)
        assert first['available'] and first['memory'] is not None, first
        time.sleep(.2)
        second = sampler.sample(session, connection)
        assert second['cpu'] is not None and second['disk'] is not None, second
        master.terminate()
        master.wait(timeout=5)
        try:
            with SFTP(connection):
                raise AssertionError('Must not reconnect without control master')
        except OSError:
            pass
        print('Remote backend: SFTP list/upload/download, literal paths, overwrite protection, shared SSH, remote metrics passed')
        print('SSH integration: verified host key, key authentication, SFTP upload and local tunnel passed')
    finally:
        for process in (master, tunnel, daemon):
            if process:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        if connection:
            connection.close()
        if server:
            server.shutdown()
            server.server_close()
