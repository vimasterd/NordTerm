"""Supervised SSH services, independent of terminal tabs."""
from collections import deque
import os
import signal
import subprocess
import threading
import time
from .remote import Connection
from .launch import prepare_launch
from .i18n import tr


def authenticated_launch(command, auth_env):
    argv, env = prepare_launch(command)
    env.update(auth_env)
    # flatpak-spawn otherwise forces SSH_ASKPASS_REQUIRE=never on the host.
    if argv[0].endswith('/flatpak-spawn'):
        argv = [argv[0], *[v for v in argv[1:] if not v.startswith('--env=SSH_ASKPASS_REQUIRE=')]]
        argv[1:1] = [f'--env={key}={value}' for key, value in auth_env.items()]
    return argv, env


class BackgroundSSH:
    def __init__(self, session, broker, interactive=False, tunnel=None):
        self.session, self.broker, self.tunnel = session, broker, tunnel
        self.connection = Connection(session)
        self.auth_env = broker.register(session, interactive)
        self.lines = deque(maxlen=12)
        self.started = time.monotonic()
        self.stopped = False
        command = session.tunnel(tunnel['kind'], tunnel['port'], tunnel['destination'],
                                 tunnel['destination_port'], tunnel['bind']) if tunnel else session.command()
        command = ['ssh', '-o', 'ControlMaster=yes', '-o', 'ControlPersist=no',
                   '-o', 'ControlPath=' + self.connection.socket, '-o', 'ConnectTimeout=10',
                   '-o', 'ServerAliveInterval=15', '-o', 'ServerAliveCountMax=2',
                   '-o', 'NumberOfPasswordPrompts=2', '-N', '-T', *command[1:]]
        argv, env = authenticated_launch(command, self.auth_env)
        try:
            self.process = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                            stderr=subprocess.PIPE, start_new_session=True)
        except Exception:
            broker.revoke(self.auth_env)
            self.connection.close()
            raise
        threading.Thread(target=self.read_errors, daemon=True).start()

    def read_errors(self):
        pending = b''
        try:
            while True:
                chunk = os.read(self.process.stderr.fileno(), 4096)
                if not chunk:
                    break
                pending = (pending + chunk)[-16384:]
                while b'\n' in pending:
                    line, pending = pending.split(b'\n', 1)
                    self.lines.append(line.decode(errors='replace'))
            if pending:
                self.lines.append(pending.decode(errors='replace'))
        finally:
            self.process.stderr.close()
            self.broker.revoke(self.auth_env)

    @property
    def ready(self):
        return not self.stopped and self.process.poll() is None and self.connection.ready

    @property
    def error(self):
        return '\n'.join(tuple(self.lines))

    @property
    def status(self):
        if self.stopped:
            return tr('Stopped')
        if 'connect failed: Connection refused' in self.error and self.tunnel:
            t = self.tunnel
            return tr('Destination refused connection: {host}:{port}').format(host=t['destination'], port=t['destination_port'])
        if self.process.poll() is not None:
            return tr('Connection failed') + f' ({self.process.returncode})'
        if self.ready:
            return tr('SSH connected') if self.tunnel else tr('Running')
        return tr('Connecting…')

    def stop(self):
        self.stopped = True
        self.broker.revoke(self.auth_env)
        if self.process.poll() is None:
            try:
                os.killpg(self.process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        self.connection.close()
        def reap():
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(self.process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                self.process.wait()
        threading.Thread(target=reap, daemon=True).start()
