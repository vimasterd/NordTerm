import json
from pathlib import Path
import tempfile
import unittest
from nordterm.auth import credential_key, HELPER
from nordterm.background import authenticated_launch
from nordterm.core import Session, Store
from unittest.mock import patch


class AuthTests(unittest.TestCase):
    def test_credential_bound_to_endpoint_not_just_profile_name(self):
        from dataclasses import replace
        session = Session('test', 'ssh', 'one', 'user')
        self.assertEqual(credential_key(session), credential_key(replace(session, name='renamed')))
        for change in ({'host': 'two'}, {'user': 'other'}, {'port': 2222}, {'gateway': 'jump'}):
            self.assertNotEqual(credential_key(session), credential_key(replace(session, **change)))

    def test_profile_stores_only_keyring_flag(self):
        with tempfile.TemporaryDirectory() as root:
            store = Store(root)
            store.save([Session('test', 'ssh', 'example', save_password=True)])
            content = json.loads(store.path.read_text())[0]
            self.assertIs(content['save_password'], True)
            self.assertNotIn('password', content)

    def test_flatpak_forwards_askpass_instead_of_overriding_it(self):
        auth = {'SSH_ASKPASS_REQUIRE': 'force', 'SSH_ASKPASS': '/home/test/helper',
                'NORDTERM_ASKPASS_TOKEN': 'capability', 'NORDTERM_ASKPASS_SOCKET': '/home/test/socket'}
        with patch('nordterm.background.prepare_launch', return_value=(['/usr/bin/flatpak-spawn', '--host', '--env=SSH_ASKPASS_REQUIRE=never', 'ssh', 'server'], {})):
            argv, env = authenticated_launch(['ssh', 'server'], auth)
        self.assertIn('--env=SSH_ASKPASS_REQUIRE=force', argv)
        self.assertNotIn('--env=SSH_ASKPASS_REQUIRE=never', argv)
        self.assertEqual(env['SSH_ASKPASS_REQUIRE'], 'force')
        self.assertNotIn('password', HELPER.lower())
