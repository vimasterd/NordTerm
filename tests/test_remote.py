import tempfile
import unittest
from pathlib import Path
from nordterm.core import Session, Store
from nordterm.monitoring import RemoteSampler
from nordterm.remote import Packet, string, u32


def snapshot(total=100, idle=50, received=1000, sent=2000, uptime=10):
    return f'''__CPU__
cpu {total-idle} 0 0 {idle} 0 0 0 0 100 0
__MEM__
MemTotal: 1000 kB
MemAvailable: 400 kB
__NET__
Inter-| Receive | Transmit
 lo: 9999 0 0 0 0 0 0 0 9999 0 0 0 0 0 0 0
 eth0: {received} 0 0 0 0 0 0 0 {sent} 0 0 0 0 0 0 0
__DISK__
Filesystem 1024-blocks Used Available Capacity Mounted on
/dev/test 1000 300 700 30% /
__TIME__
{uptime} 0
'''


class RemoteTests(unittest.TestCase):
    def test_remote_deltas_and_no_initial_fake_zero(self):
        sampler = RemoteSampler()
        first = sampler.parse(snapshot())
        self.assertIsNone(first['cpu'])
        self.assertIsNone(first['download'])
        self.assertEqual(first['memory'], 60)
        self.assertEqual(first['disk'], 30)
        second = sampler.parse(snapshot(200, 75, 3000, 6000, 12))
        self.assertEqual(second['cpu'], 75)
        self.assertEqual(second['download'], 1000)
        self.assertEqual(second['upload'], 2000)

    def test_missing_router_metrics_and_reboot_do_not_invent_values(self):
        sampler = RemoteSampler()
        self.assertTrue(all(v is None for v in sampler.parse('RouterOS unsupported').values()))
        sampler.parse(snapshot())
        reset = sampler.parse(snapshot(50, 30, 100, 100, 1))
        self.assertIsNone(reset['cpu'])
        self.assertIsNone(reset['upload'])

    def test_profiles_remember_monitoring_and_stable_identity(self):
        with tempfile.TemporaryDirectory() as root:
            store = Store(root)
            profile = Session('test', 'ssh', 'localhost', monitoring=True)
            store.save([profile])
            loaded = store.load()[0]
            self.assertEqual(loaded.uid, profile.uid)
            self.assertTrue(loaded.monitoring)

    def test_tunnel_endpoints_and_types(self):
        session = Session(protocol='ssh', host='server')
        self.assertIn('192.168.1.2:8080:localhost:80', session.tunnel('L', 8080, 'localhost', 80, '192.168.1.2'))
        self.assertIn('[::1]:8080:localhost:80', session.tunnel('R', 8080, 'localhost', 80, '::1'))
        self.assertIn('127.0.0.1:8080:[::1]:80', session.tunnel('L', 8080, '::1', 80))
        self.assertIn('127.0.0.1:1080', session.tunnel('D', 1080, '', 0))
        self.assertIn('127.0.0.1:8080:127.0.0.1:21968', session.tunnel('L', 8080, '127.0.0.1:21968', 5901))
        self.assertIn('127.0.0.1:8080:127.0.0.1:21968', session.tunnel('L', 8080, 'https://127.0.0.1:21968/panel', 5901))
        for bind in ('-x', 'host; touch /tmp/bad', ''):
            with self.assertRaises(ValueError):
                session.tunnel('L', 8080, 'localhost', 80, bind)

    def test_sftp_length_bounds_and_non_shell_path_encoding(self):
        name = 'file with spaces;$(false)\nРусский'
        self.assertEqual(Packet(string(name)).text(), name)
        with self.assertRaises(OSError):
            Packet(u32(100) + b'x').string()
