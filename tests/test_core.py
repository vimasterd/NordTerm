import os
import json
from pathlib import Path
import tempfile
import unittest
from nordterm.core import Session, Store, Sampler

class CoreTests(unittest.TestCase):
    def test_shell_injection_rejected(self):
        for host in ('-oProxyCommand=evil', 'host; touch /tmp/oops', '$(id)', 'foo\nbar'):
            with self.subTest(host=host), self.assertRaises(ValueError):
                Session(protocol='ssh', host=host).command()

    def test_ssh_options_and_identity_are_separate_arguments(self):
        s = Session(protocol='ssh', host='server', user='alice', port=2222,
                    key='/tmp/my key', gateway='jump', x11=True)
        self.assertEqual(s.command(), ['ssh','-p','2222','-i','/tmp/my key','-J','jump','-X','alice@server'])

    def test_tunnels_bind_loopback_and_fail_on_bind_error(self):
        s = Session(protocol='ssh', host='host')
        cmd = s.tunnel('L', 8080, 'db', 5432)
        self.assertIn('127.0.0.1:8080:db:5432', cmd)
        self.assertIn('ExitOnForwardFailure=yes', cmd)
        self.assertEqual(s.tunnel('D', 1080, '', 0)[-2], '127.0.0.1:1080')
        with self.assertRaises(ValueError):
            s.tunnel('L', 0, 'db', 5432)

    def test_storage_private_and_roundtrips(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            items = [Session(name='Production', protocol='ssh', host='example.org')]
            store.save(items)
            self.assertEqual(store.load(), items)
            self.assertEqual(store.path.stat().st_mode & 0o777, 0o600)
            self.assertNotIn('"password":', store.path.read_text())
            self.assertIs(store.load()[0].save_password, False)

    def test_invalid_save_preserves_original(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            store.save([Session()])
            original = store.path.read_bytes()
            with self.assertRaises(ValueError):
                store.save([Session(protocol='ssh', host='-evil')])
            self.assertEqual(store.path.read_bytes(), original)

    def test_legacy_remote_profile_is_not_opened_as_local_shell(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            legacy = [{'name': 'VPS', 'protocol': 'local', 'host': 'example.org', 'user': 'alice'},
                      {'name': 'Local', 'protocol': 'local'}]
            store.path.write_text(json.dumps(legacy))
            original = store.path.read_bytes()
            remote, local = store.load()
            self.assertEqual(remote.protocol, 'ssh')
            self.assertEqual(remote.command()[-1], 'alice@example.org')
            self.assertEqual(local.protocol, 'local')
            self.assertEqual(store.path.read_bytes(), original)

    def test_resource_values(self):
        sampler = Sampler()
        sampler.sample()
        data = sampler.sample()
        for key in ('cpu', 'memory', 'disk'):
            self.assertTrue(0 <= data[key] <= 100, data)

    def test_protocols(self):
        for protocol in ('ssh','telnet'):
            self.assertTrue(Session(protocol=protocol, host='localhost').command())
        for protocol in ('sftp', 'ftp', 'rlogin', 'rsh', 'rdp', 'vnc', 'xdmcp'):
            with self.assertRaises(ValueError):
                Session(protocol=protocol, host='localhost').command()
        with self.assertRaises(ValueError):
            Session(protocol='serial', host='/tmp/tty').command()
        with self.assertRaises(ValueError):
            Session(protocol='rdp', host='server', gateway='jump').command()

if __name__ == '__main__':
    unittest.main()
