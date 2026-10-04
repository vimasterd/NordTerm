import json
import tempfile
import unittest
from pathlib import Path
from nordterm.vault import MasterVault


class MasterVaultTests(unittest.TestCase):
    def test_roundtrip_permissions_and_wrong_password(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'passwords.enc'
            vault = MasterVault(path)
            vault.unlock('test-master-password')
            vault.set('connection', 'unique-secret-Ш')
            self.assertNotIn('unique-secret', path.read_text())
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            vault.clear()
            with self.assertRaisesRegex(ValueError, 'locked'):
                vault.get('connection')
            before = path.read_bytes()
            with self.assertRaisesRegex(ValueError, 'Wrong master'):
                vault.unlock('wrong-password')
            self.assertEqual(before, path.read_bytes())
            vault.unlock('test-master-password')
            self.assertEqual(vault.get('connection'), 'unique-secret-Ш')
            vault.delete('connection')
            self.assertIsNone(vault.get('connection'))

    def test_tampering_is_rejected_without_overwrite(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'passwords.enc'
            vault = MasterVault(path)
            vault.unlock('test-master-password')
            document = json.loads(path.read_text())
            document['data'] = ('A' if document['data'][0] != 'A' else 'B') + document['data'][1:]
            path.write_text(json.dumps(document))
            before = path.read_bytes()
            with self.assertRaisesRegex(ValueError, 'damaged'):
                vault.set('x', 'password')
            self.assertEqual(path.read_bytes(), before)

    def test_short_initial_password_does_not_create_file(self):
        with tempfile.TemporaryDirectory() as root:
            vault = MasterVault(Path(root) / 'passwords.enc')
            with self.assertRaises(ValueError):
                vault.unlock('short')
            self.assertFalse(vault.path.exists())
