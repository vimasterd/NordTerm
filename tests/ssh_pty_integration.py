"""Create isolated host sshd and run SSH-in-VTE probe, optionally inside an extracted AppImage.
Usage: python3 tests/ssh_pty_integration.py [path/to/extracted/AppRun]
The extracted test copy's launcher must execute tests/ssh_pty_probe.py.
"""
import getpass
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time

with tempfile.TemporaryDirectory(prefix='nordterm-pty-') as directory:
    root = Path(directory)
    for name in ('host', 'client'):
        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', str(root/name)], check=True)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    config = root / 'sshd_config'
    config.write_text(f'''Port {port}
ListenAddress 127.0.0.1
HostKey {root}/host
PidFile {root}/sshd.pid
AuthorizedKeysFile {root}/client.pub
StrictModes no
PasswordAuthentication no
KbdInteractiveAuthentication no
UsePAM no
AllowUsers {getpass.getuser()}
Subsystem sftp {'/nonexistent/nordterm-sftp' if os.environ.get('NORDTERM_TEST_NO_SFTP') else 'internal-sftp'}
''')
    pub = (root/'host.pub').read_text().split()
    known = root/'known_hosts'
    known.write_text(f'[127.0.0.1]:{port} {pub[0]} {pub[1]}\n')
    fixture = root/'fixture.json'
    fixture.write_text(json.dumps({'user':getpass.getuser(), 'port':port, 'key':str(root/'client'), 'known':str(known)}))
    daemon = subprocess.Popen([shutil.which('sshd') or '/usr/sbin/sshd', '-D', '-e', '-f', str(config)], stderr=subprocess.PIPE)
    try:
        for _ in range(80):
            if daemon.poll() is not None:
                raise RuntimeError(daemon.stderr.read().decode())
            try:
                with socket.create_connection(('127.0.0.1', port), timeout=.2):
                    break
            except OSError:
                time.sleep(.1)
        env = dict(os.environ, NORDTERM_SSH_TEST_CONFIG=str(fixture), GDK_BACKEND='x11', GTK_THEME='Adwaita', XDG_CONFIG_HOME=str(root/'app-config'))
        if len(sys.argv) > 1:
            argv = [sys.argv[1]]
        else:
            env['PYTHONPATH'] = str(Path(__file__).resolve().parents[1])
            argv = [sys.executable, str(Path(__file__).with_name('ssh_pty_probe.py').resolve())]
        subprocess.run(['xvfb-run', '-a', '-s', '-screen 0 1440x900x24', *argv], env=env, check=True, timeout=25, cwd='/tmp')
    finally:
        daemon.terminate()
        try:
            daemon.wait(timeout=5)
        except subprocess.TimeoutExpired:
            daemon.kill()
            daemon.wait()
