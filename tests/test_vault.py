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

    def test_change_master_password_and_local_unlock(self):
        from nordterm.vault import LocalUnlock
        with tempfile.TemporaryDirectory() as root:
            vault = MasterVault(Path(root) / 'vault.enc')
            unlock = LocalUnlock(vault.path, Path(root) / 'local')
            vault.unlock('first-master-password')
            vault.set('server', 'saved-password')
            unlock.remember(vault)
            reopened = MasterVault(vault.path)
            self.assertTrue(unlock.restore(reopened))
            self.assertEqual(reopened.get('server'), 'saved-password')
            before = vault.path.read_bytes()
            with self.assertRaises(ValueError):
                reopened.change_password('wrong-master', 'second-master-password')
            self.assertEqual(vault.path.read_bytes(), before)
            reopened.change_password('first-master-password', 'second-master-password')
            self.assertFalse(unlock.restore(MasterVault(vault.path)))
            unlock.remember(reopened)
            after = MasterVault(vault.path)
            self.assertTrue(unlock.restore(after))
            self.assertEqual(after.get('server'), 'saved-password')
            with self.assertRaises(ValueError):
                MasterVault(vault.path).unlock('first-master-password')
            copied = MasterVault(vault.path)
            copied.unlock('second-master-password')
            self.assertEqual(copied.get('server'), 'saved-password')
            unlock.forget()
            self.assertFalse(unlock.restore(MasterVault(vault.path)))
