"""Bundled RDP binary discovery and secret-safe argument encoding."""
import os
from pathlib import Path

def client_path():
    roots = [Path(os.environ['APPDIR']) / 'usr'] if os.environ.get('APPDIR') else []
    roots += [Path('/app'), Path(__file__).resolve().parents[1] / 'build/rdp/usr']
    for root in roots:
        for name in ('xfreerdp', 'xfreerdp3'):
            path = root / 'bin' / name
            if path.is_file() and os.access(path, os.X_OK):
                return path
    raise ValueError('The bundled RDP client is missing. Reinstall NordTerm.')


def arguments(session, parent, width, height, password):
    session.validate()
    if any(c in password for c in '\r\n\x00') or len(password.encode()) > 512:
        raise ValueError('RDP password must be at most 512 bytes without line breaks')
    host = session.host
    if ':' in host and not host.startswith('['):
        host = '[' + host + ']'
    args = [f'/v:{host}:{session.port}', f'/u:{session.user}', f'/p:{password}',
            f'/parent-window:{int(parent)}', f'/size:{max(320,width)}x{max(240,height)}',
            '/dynamic-resolution', '-decorations', '+grab-keyboard',
            '-toggle-fullscreen', '/log-level:WARN', '/timeout:15000',
            '+clipboard' if session.rdp_clipboard else '-clipboard']
    if session.domain:
        args.append('/d:' + session.domain)
    if session.rdp_printers:
        args.append('/printer')
    # Line-separated arguments go through an inherited anonymous pipe, never argv or a file.
    return ('\n'.join(args) + '\n').encode()


