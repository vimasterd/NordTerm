import tempfile
import unittest
from nordterm.core import Session, Store, ENABLED_PROTOCOLS
from nordterm.rdp_config import arguments
from nordterm.form_validation import errors
from nordterm.auth import credential_key

class RdpTests(unittest.TestCase):
    def test_profile_and_resources(self):
        s=Session('Windows','rdp','server',user='alice',port=3389,domain='LAB',rdp_clipboard=False,rdp_printers=True)
        self.assertIn('rdp',ENABLED_PROTOCOLS)
        with tempfile.TemporaryDirectory() as root:
            store=Store(root);store.save([s]);self.assertEqual(store.load()[0],s)
        data=arguments(s,1234,1000,600,'secret').decode().splitlines()
        self.assertIn('/parent-window:1234',data)
        self.assertIn('/dynamic-resolution',data)
        self.assertNotIn('/smart-sizing',data)
        self.assertIn('/d:LAB',data)
        self.assertIn('-clipboard',data)
        self.assertIn('/printer',data)
        self.assertNotIn('/cert:ignore',data)
        s.rdp_printers=False;s.rdp_clipboard=True;s.host='::1'
        data=arguments(s,1234,1000,600,'secret').decode().splitlines()
        self.assertIn('/v:[::1]:3389',data)
        self.assertNotIn('/printer',data)
        self.assertIn('+clipboard',data)
    def test_credentials_bound_to_protocol_domain(self):
        s=Session('Windows','rdp','server',user='alice',port=3389)
        key=credential_key(s);s.domain='LAB';self.assertNotEqual(credential_key(s),key)
        s.domain='';s.protocol='ssh';self.assertNotEqual(credential_key(s),key)
    def test_validation(self):
        s=Session('Windows','rdp','server',user='alice',port=3389)
        with self.assertRaises(ValueError):arguments(s,1,800,600,'abc\n/cert:ignore')
        s.user=''
        with self.assertRaises(ValueError):s.validate()
        data={'Name':'Windows','Protocol':'rdp','Host / device':'server','User':'','Port':'3389','Domain':''}
        self.assertEqual(errors('New session',data),{'User':'This field is required'})
