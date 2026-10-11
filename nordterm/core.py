"""Validated session commands, private persistence and Linux resource sampling."""
from dataclasses import dataclass, asdict, field
import uuid
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

PROTOCOLS = ('local', 'ssh', 'sftp', 'ftp', 'telnet', 'rlogin', 'rsh', 'serial', 'rdp', 'vnc', 'xdmcp')
ENABLED_PROTOCOLS = ('local', 'telnet', 'ssh', 'serial', 'rdp')

def tunnel_endpoint(address, port):
    """Accept a host, host:port or pasted web URL without treating IPv4:port as IPv6."""
    import ipaddress
    from urllib.parse import urlsplit
    address = address.strip()
    if '://' in address:
        parsed = urlsplit(address)
        if parsed.scheme not in ('http', 'https') or parsed.username or parsed.password:
            raise ValueError('Invalid destination')
        address, port = parsed.hostname or '', parsed.port or (443 if parsed.scheme == 'https' else 80)
    elif address.startswith('['):
        parsed = urlsplit('//' + address)
        address, port = parsed.hostname or '', parsed.port or port
    elif address.count(':') == 1:
        address, port = address.rsplit(':', 1)
    if address.lower() == 'localhost':
        address = '127.0.0.1'
    if ':' in address:
        ipaddress.IPv6Address(address)
    elif not re.fullmatch(r'[a-zA-Z0-9_.-]+', address) or address.startswith('-'):
        raise ValueError('Invalid destination')
    if not 1 <= int(port) <= 65535:
        raise ValueError('Invalid destination')
    return address, int(port)


@dataclass
class Session:
    name: str = 'Local terminal'
    protocol: str = 'local'
    host: str = ''
    user: str = ''
    port: int = 22
    key: str = ''
    gateway: str = ''
    x11: bool = False
    baud: int = 115200
    monitoring: bool = False
    save_password: bool = False
    uid: str = field(default_factory=lambda: uuid.uuid4().hex)
    data_bits: int = 8
    stop_bits: int = 1
    parity: str = 'none'
    flow_control: str = 'none'
    domain: str = ''
    rdp_clipboard: bool = True
    rdp_printers: bool = False

    def validate(self):
        if self.protocol not in PROTOCOLS:
            raise ValueError('Unknown protocol')
        if not self.name.strip():
            raise ValueError('Session name is required')
        if not 1 <= int(self.port) <= 65535:
            raise ValueError('Port must be between 1 and 65535')
        for value in (self.host, '' if self.protocol == 'rdp' else self.user, self.gateway):
            if value and (value.startswith('-') or not re.fullmatch(r'[a-zA-Z0-9_@.:[\]/%+~-]+', value)):
                raise ValueError('Invalid host, username or gateway')
        if self.protocol != 'local' and not self.host:
            raise ValueError('Host or device is required')
        if self.protocol == 'rdp':
            if not self.user.strip():
                raise ValueError('User is required')
            if any(c in self.user + self.domain for c in '\r\n\x00') or len(self.user + self.domain) > 1024:
                raise ValueError('Invalid RDP user or domain')
        if self.protocol == 'serial':
            from .serial_client import BAUD_RATES
            if not self.host.startswith('/dev/'):
                raise ValueError('Serial device must be under /dev/')
            if int(self.baud) not in BAUD_RATES:
                raise ValueError('Unsupported baud rate')
            if int(self.data_bits) not in (5, 6, 7, 8) or int(self.stop_bits) not in (1, 2) or self.parity not in ('none', 'even', 'odd', 'mark', 'space') or self.flow_control not in ('none', 'hardware', 'software'):
                raise ValueError('Invalid serial settings')
        if self.gateway and self.protocol not in ('ssh', 'sftp'):
            raise ValueError('Gateway currently supported only for SSH/SFTP')

    def command(self):
        self.validate()
        if self.protocol not in ENABLED_PROTOCOLS:
            raise ValueError('This protocol is planned for a future version')
        target = f'{self.user}@{self.host}' if self.user else self.host
        opts = []
        if self.key:
            opts += ['-i', os.path.expanduser(self.key)]
        if self.gateway:
            opts += ['-J', self.gateway]
        if self.protocol == 'local':
            return [os.environ.get('SHELL', '/bin/bash'), '-l']
        if self.protocol == 'ssh':
            return ['ssh', '-p', str(self.port), *opts, *(['-X'] if self.x11 else []), target]
        if self.protocol == 'sftp':
            return ['sftp', '-P', str(self.port), *opts, target]
        if self.protocol == 'ftp':
            return ['ftp', self.host, str(self.port)]
        if self.protocol == 'telnet':
            return ['/usr/bin/python3', str(Path(__file__).with_name('telnet_client.py')), self.host, str(self.port)]
        if self.protocol in ('rlogin', 'rsh'):
            return [self.protocol, *(['-l', self.user] if self.user else []), self.host]
        if self.protocol == 'serial':
            from .i18n import LANGUAGE
            return ['/usr/bin/python3', str(Path(__file__).with_name('serial_client.py')), self.host,
                    '--baud', str(self.baud), '--data-bits', str(self.data_bits), '--stop-bits', str(self.stop_bits),
                    '--parity', self.parity, '--flow', self.flow_control, '--language', LANGUAGE]
        if self.protocol == 'rdp':
            raise ValueError('RDP sessions open in the embedded desktop view')
        if self.protocol == 'vnc':
            return ['vncviewer', f'{self.host}::{self.port}']
        return ['Xephyr', ':20', '-query', self.host, '-screen', '1280x800', '-once']

    def tunnel(self, kind, bind_port, destination, destination_port, bind_address="127.0.0.1"):
        if self.protocol != 'ssh':
            raise ValueError('Select an SSH session for tunnels')
        bind_address, bind_port = tunnel_endpoint(bind_address, bind_port)
        if kind != 'D':
            destination, destination_port = tunnel_endpoint(destination, destination_port)
        if kind not in ('L', 'R', 'D') or not 1 <= int(bind_port) <= 65535:
            raise ValueError('Invalid tunnel type or listening port')
        if kind != 'D':
            if (not re.fullmatch(r'[a-zA-Z0-9_.:\[\]%-]+', destination) or destination.startswith('-')
                    or not 1 <= int(destination_port) <= 65535):
                raise ValueError('Invalid destination')
        if not re.fullmatch(r'[a-zA-Z0-9_.:\[\]-]+', bind_address) or bind_address.startswith('-'):
            raise ValueError('Invalid listening address')
        if ':' in bind_address and not bind_address.startswith('['):
            bind_address = '[' + bind_address + ']'
        spec = f'{bind_address}:{int(bind_port)}'
        if kind != 'D':
            if ':' in destination and not destination.startswith('['):
                destination = '[' + destination + ']'
            spec += f':{destination}:{int(destination_port)}'
        cmd = self.command()
        return cmd[:-1] + ['-N', '-o', 'ExitOnForwardFailure=yes', f'-{kind}', spec, cmd[-1]]

class Store:
    def __init__(self, root=None):
        self.root = Path(root or Path(os.environ.get('XDG_CONFIG_HOME', Path.home() / '.config')) / 'nordterm')
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = self.root / 'sessions.json'

    def load(self):
        if not self.path.exists():
            return []
        data = json.loads(self.path.read_text())
        # 0.1.0 defaulted the creation form to Local and silently ignored host/user.
        # A legacy Local profile with a host describes a remote connection.
        # Normalize in memory; preserve the original file until an explicit save.
        sessions = [Session(**dict(s, protocol='ssh'))
                    if s.get('protocol') == 'local' and s.get('host') else Session(**s)
                    for s in data]
        for session in sessions:
            session.validate()
        return sessions

    def save(self, sessions):
        for session in sessions:
            session.validate()
        fd, tmp = tempfile.mkstemp(dir=self.root)
        try:
            with os.fdopen(fd, 'w') as out:
                json.dump([asdict(s) for s in sessions], out, indent=2)
                out.flush()
                os.fsync(out.fileno())
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

class Sampler:
    def __init__(self):
        self.previous = None

    def sample(self):
        cpu = [int(v) for v in Path('/proc/stat').read_text().splitlines()[0].split()[1:9]]
        total, idle = sum(cpu), cpu[3] + cpu[4]
        usage = 0.0
        if self.previous:
            dt, di = total - self.previous[0], idle - self.previous[1]
            usage = 100 * (dt - di) / dt if dt else 0.0
        self.previous = total, idle
        mem = {line.split(':')[0]: int(line.split()[1]) for line in Path('/proc/meminfo').read_text().splitlines()}
        disk = shutil.disk_usage(Path.home())
        return {'cpu': usage, 'memory': 100 * (1 - mem['MemAvailable'] / mem['MemTotal']),
                'memory_text': f"{(mem['MemTotal']-mem['MemAvailable'])/1048576:.1f} / {mem['MemTotal']/1048576:.1f} GiB",
                'disk': disk.used / disk.total * 100, 'load': os.getloadavg(),
                'disk_text': f'{disk.used/2**30:.1f} / {disk.total/2**30:.1f} GiB'}
