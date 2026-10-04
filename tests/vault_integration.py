"""Run under an isolated Secret Service; creates then deletes one test credential."""
import uuid
import tempfile
from nordterm.auth import Vault
from nordterm.core import Session, Store
vault = Vault()
profile = Session('NordTerm integration ' + uuid.uuid4().hex, 'ssh', 'test.invalid')
secret = 'test-only-' + uuid.uuid4().hex
try:
    assert vault.get(profile) is None
    vault.set(profile, secret)
    assert vault.get(profile) == secret
    with tempfile.TemporaryDirectory() as root:
        profile.save_password = True
        store = Store(root)
        store.save([profile])
        reloaded = store.load()[0]
        assert vault.get(reloaded) == secret
        assert secret not in store.path.read_text()
    vault.set(profile, secret + '-updated')
    assert vault.get(profile) == secret + '-updated'
finally:
    vault.delete(profile)
assert vault.get(profile) is None
print('Secret Service: store, retrieve, update, delete passed')
