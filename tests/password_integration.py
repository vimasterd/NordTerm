"""Requires prepared nordterm-auth-test container (openssh-server, host networking).
Only modifies this disposable container; never changes host account passwords.
Optional argument: packaged probe launcher.
"""
import http.server
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time

CONTAINER = 'nordterm-auth-test'
def port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]
with tempfile.TemporaryDirectory(prefix='nordterm-password-') as directory:
    root = Path(directory)
    ssh_port, forward_port = port(), port()
    subprocess.run(['podman', 'exec', CONTAINER, 'sh', '-c', 'mkdir -p /run/sshd; id nordtermtest >/dev/null 2>&1 || useradd -m -s /bin/sh nordtermtest'], check=True)
    subprocess.run(['podman', 'exec', '-i', CONTAINER, 'chpasswd'], input=b'nordtermtest:NordTerm-test-only-2026\n', check=True)
    config = f'''Port {ssh_port}
ListenAddress 127.0.0.1
HostKey /etc/ssh/ssh_host_ed25519_key
PidFile /tmp/nordterm-auth-sshd.pid
PasswordAuthentication yes
PubkeyAuthentication no
KbdInteractiveAuthentication no
UsePAM no
AllowUsers nordtermtest
AllowTcpForwarding yes
Subsystem sftp internal-sftp
'''
    subprocess.run(['podman', 'exec', '-i', CONTAINER, 'sh', '-c', 'cat > /tmp/nordterm-auth-sshd.conf'], input=config.encode(), check=True)
    pub = subprocess.check_output(['podman', 'exec', CONTAINER, 'cat', '/etc/ssh/ssh_host_ed25519_key.pub']).decode().split()
    known = root / 'known_hosts'
    known.write_text(f'[127.0.0.1]:{ssh_port} {pub[0]} {pub[1]}\n')
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'TUNNEL_PASSWORD_OK')
        def log_message(self, *_):
            pass
    http = http.server.HTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    fixture = root / 'fixture.json'
    fixture.write_text(json.dumps(dict(port=ssh_port, forward_port=forward_port, http_port=http.server_port, known=str(known), bad_forward=port(), bad_destination=port())))
    daemon = subprocess.Popen(['podman', 'exec', CONTAINER, '/usr/sbin/sshd', '-D', '-e', '-f', '/tmp/nordterm-auth-sshd.conf'], stderr=subprocess.PIPE)
    try:
        for _ in range(80):
            if daemon.poll() is not None:
                raise RuntimeError(daemon.stderr.read().decode())
            try:
                with socket.create_connection(('127.0.0.1', ssh_port), timeout=.2):
                    break
            except OSError:
                time.sleep(.1)
        env = dict(os.environ, NORDTERM_PASSWORD_FIXTURE=str(fixture), XDG_CONFIG_HOME=str(root/'config'),
                   PYTHONPATH=str(Path(__file__).resolve().parents[1]), GTK_THEME='Adwaita', GDK_BACKEND='x11')
        argv = [sys.argv[1]] if len(sys.argv) > 1 else [sys.executable, str(Path(__file__).with_name('password_probe.py'))]
        subprocess.run(['xvfb-run', '-a', '-s', '-screen 0 1440x900x24', *argv], env=env, check=True, timeout=50)
    finally:
        subprocess.run(['podman', 'exec', CONTAINER, 'sh', '-c', 'test ! -f /tmp/nordterm-auth-sshd.pid || kill "$(cat /tmp/nordterm-auth-sshd.pid)"'], check=False, stderr=subprocess.DEVNULL)
        try:
            daemon.wait(timeout=5)
        except subprocess.TimeoutExpired:
            daemon.terminate()
            daemon.wait(timeout=5)
        http.shutdown()
        http.server_close()
