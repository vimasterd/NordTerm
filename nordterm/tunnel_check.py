"""Read-only checks of the endpoint on the correct side of an SSH tunnel."""
import json
import shlex
import socket
from .remote import run_remote
from .i18n import tr


def check_destination(service):
    tunnel = service.tunnel
    host, port = tunnel['destination'], int(tunnel['destination_port'])
    if tunnel['kind'] == 'D':
        return tr('SOCKS destinations are chosen by the client application.')
    if tunnel['kind'] == 'R':
        try:
            with socket.create_connection((host, port), timeout=5):
                return tr('Destination accepts TCP connections') + f': {host}:{port}'
        except OSError as exc:
            return tr('Destination is unavailable') + f': {host}:{port}\n{exc}'
    # These commands run on the SSH server, where -L destinations are resolved.
    code = '''import socket,sys
try:
 s=socket.create_connection((sys.argv[1],int(sys.argv[2])),5)
 print('TCP_OK',s.getpeername());s.close()
except OSError as e:
 print('TCP_FAILED',e)
'''
    bash = 'exec 3<>/dev/tcp/"$1"/"$2"'
    script = ('if command -v python3 >/dev/null 2>&1; then python3 -c ' + shlex.quote(code) + ' ' +
              shlex.quote(host) + ' ' + str(port) +
              '; elif command -v bash >/dev/null 2>&1 && command -v timeout >/dev/null 2>&1; then ' +
              'if timeout 6 bash -c ' + shlex.quote(bash) + ' nordterm ' + shlex.quote(host) + ' ' + str(port) +
              '; then echo TCP_OK; else echo TCP_FAILED; fi; else echo TCP_CHECK_UNAVAILABLE; fi; ' +
              "if command -v ss >/dev/null 2>&1; then ss -H -ltn 'sport = :" + str(port) + "'; fi")
    output = run_remote(service.session, 'sh -c ' + shlex.quote(script), service.connection)
    if isinstance(output, bytes):
        output = output.decode(errors='replace')
    if 'TCP_OK' in output:
        return tr('Destination accepts TCP connections') + f': {host}:{port}\n' + tr('Keep the original HTTP/HTTPS scheme and panel path in your browser.') + '\n' + output
    return (tr('Destination is unavailable') + f': {host}:{port}\n' +
            tr('The address is resolved on the SSH server. Check the panel port, IPv4/IPv6 binding and Docker port publishing. NordTerm does not change server settings.') + '\n' + output)
