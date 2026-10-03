"""Low frequency, bounded remote sampling. Never reads this machine's /proc."""
import socket
import time
from .remote import run_remote

# One remote process per sample; no tools need to be installed on the server.
SCRIPT = """LC_ALL=C; export LC_ALL
printf '\\n__CPU__\\n'; head -n 1 /proc/stat 2>/dev/null
printf '\\n__MEM__\\n'; cat /proc/meminfo 2>/dev/null
printf '\\n__NET__\\n'; cat /proc/net/dev 2>/dev/null
printf '\\n__DISK__\\n'; df -Pk / 2>/dev/null
printf '\\n__TIME__\\n'; cat /proc/uptime 2>/dev/null
"""


class RemoteSampler:
    def __init__(self):
        self.previous = None

    def parse(self, output):
        parts, key = {}, None
        for line in output.splitlines():
            if line.startswith('__') and line.endswith('__'):
                key = line
                parts[key] = []
            elif key:
                parts[key].append(line)
        result = dict(cpu=None, memory=None, disk=None, download=None, upload=None)
        cpu = net = uptime = None
        try:
            values = list(map(int, parts['__CPU__'][0].split()[1:9]))
            if len(values) < 4:
                raise ValueError('Missing CPU counters')
            cpu = sum(values), values[3] + (values[4] if len(values) > 4 else 0)
        except (KeyError, ValueError, IndexError):
            pass
        try:
            mem = {line.split(':')[0]: int(line.split()[1]) for line in parts['__MEM__'] if ':' in line}
            available = mem.get('MemAvailable', sum(mem.get(k, 0) for k in ('MemFree', 'Buffers', 'Cached')))
            result['memory'] = max(0, min(100, 100 * (1 - available / mem['MemTotal'])))
        except (KeyError, ValueError, IndexError, ZeroDivisionError):
            pass
        try:
            interfaces = {}
            for line in parts['__NET__']:
                if ':' not in line:
                    continue
                iface, counters = line.split(':', 1)
                if iface.strip() != 'lo':
                    fields = counters.split()
                    interfaces[iface.strip()] = int(fields[0]), int(fields[8])
            if interfaces:
                net = interfaces
        except (KeyError, ValueError, IndexError):
            pass
        try:
            disk = next(line.split() for line in reversed(parts['__DISK__']) if line.strip())
            result['disk'] = max(0, min(100, float(disk[-2].rstrip('%'))))
        except (KeyError, ValueError, IndexError, StopIteration):
            pass
        try:
            uptime = float(parts['__TIME__'][0].split()[0])
        except (KeyError, ValueError, IndexError):
            pass
        previous = self.previous
        if previous and uptime is not None and previous[2] is not None and uptime > previous[2]:
            if cpu and previous[0]:
                dt, di = cpu[0] - previous[0][0], cpu[1] - previous[0][1]
                if dt > 0 and 0 <= di <= dt:
                    result['cpu'] = 100 * (dt - di) / dt
            if net and previous[1] and net.keys() == previous[1].keys():
                diffs = [(values[0] - previous[1][iface][0], values[1] - previous[1][iface][1])
                         for iface, values in net.items()]
                if all(min(pair) >= 0 for pair in diffs):
                    elapsed = uptime - previous[2]
                    result['download'] = sum(pair[0] for pair in diffs) / elapsed
                    result['upload'] = sum(pair[1] for pair in diffs) / elapsed
        self.previous = cpu, net, uptime
        return result

    def sample(self, session, connection=None):
        started = time.monotonic()
        if session.protocol == 'ssh':
            try:
                output = run_remote(session, SCRIPT, connection)
                result = self.parse(output)
                result.update(available=True, error='', latency=(time.monotonic() - started) * 1000)
                return result
            except (OSError, ValueError, TimeoutError) as exc:
                error = str(exc)
            except Exception as exc:
                error = str(exc)
        else:
            error = 'Metrics require SSH'
        self.previous = None
        try:
            with socket.create_connection((session.host.strip('[]'), session.port), timeout=3):
                available = True
        except (OSError, ValueError):
            available = False
        return dict(available=available, error=error, cpu=None, memory=None, disk=None,
                    download=None, upload=None, latency=(time.monotonic() - started) * 1000)


def metric_text(data, tr=lambda s: s):
    percent = lambda key: '—' if data.get(key) is None else f'{data[key]:.0f}%'
    rate = lambda key: '—' if data.get(key) is None else f'{data[key] / 1024:.1f} KiB/s'
    return (f"CPU {percent('cpu')}  ·  {tr('Memory')} {percent('memory')}  ·  "
            f"{tr('Disk /')} {percent('disk')}  ·  ↓ {rate('download')}  ·  ↑ {rate('upload')}")


def sampling_key(session):
    # Editing a saved profile must not redirect an already-open terminal's metrics.
    return (session.uid, session.protocol, session.host, session.user, session.port, session.key, session.gateway)
