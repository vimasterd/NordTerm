"""Field-level validation; the dialog remains open until values are valid."""
import re
from .core import tunnel_endpoint

def errors(title, data):
    result = {}
    def required(key):
        if not str(data.get(key, '')).strip():
            result[key] = 'This field is required'
    def port(key):
        required(key)
        if key not in result:
            try:
                if not 1 <= int(data[key]) <= 65535:
                    raise ValueError()
            except ValueError:
                result[key] = 'Port must be between 1 and 65535'
    if title in ('New session', 'Edit session'):
        required('Name')
        protocol = data['Protocol']
        if protocol != 'local':
            required('Host / device')
        if protocol in ('ssh', 'telnet', 'rdp'):
            port('Port')
        for key in (('Host / device', 'User', 'SSH gateway') if protocol == 'ssh' else ('Host / device',) if protocol != 'local' else ()):
            value = data[key].strip()
            if value and (value.startswith('-') or not re.fullmatch(r'[a-zA-Z0-9_@.:[\]/%+~-]+', value)):
                result[key] = 'Invalid host, username or gateway'
        if protocol == 'rdp':
            required('User')
            for key in ('User', 'Domain'):
                if any(c in str(data.get(key, '')) for c in '\r\n\x00'):
                    result[key] = 'Invalid RDP user or domain'
        if protocol == 'serial' and data['Host / device'].strip() and not data['Host / device'].strip().startswith('/dev/'):
            result['Host / device'] = 'Serial device must be under /dev/'
    elif title == 'SSH tunnel':
        required('Name')
        for address, number in [('Listening address', 'Listening port')] + ([] if data['Type'] == 'SOCKS proxy' else [('Destination address', 'Destination port')]):
            required(address); port(number)
            if address not in result and number not in result:
                try:
                    tunnel_endpoint(data[address], data[number])
                except (ValueError, TypeError):
                    result[address] = 'Invalid destination'
    elif title == 'Network tools' and data.get('Tool') != 'ss':
        required('Host')
    elif title == 'Run a command macro in current terminal':
        required('Commands (use ; to separate)')
    return result
