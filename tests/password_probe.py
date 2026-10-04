"""Password-authenticated background services; fixture provides an isolated sshd."""
import json
import os
from pathlib import Path
import time
import urllib.request
from nordterm.app import Gtk, Gio, GLib, Window, Session
from nordterm.monitoring import sampling_key
from nordterm.sshfiles import SSHFiles

config = json.loads(Path(os.environ['NORDTERM_PASSWORD_FIXTURE']).read_text())
app = Gtk.Application(application_id='io.github.vimasterd.NordTerm.PasswordTest', flags=Gio.ApplicationFlags.NON_UNIQUE)
app.register(None)
window = Window(app)
window.error = lambda message: errors.append(str(message))
session = Session('Password resource', 'ssh', '127.0.0.1', 'nordtermtest', config['port'], monitoring=True, save_password=True)
original_command = session.command
def trusted():
    cmd = original_command()
    return cmd[:-1] + ['-o', 'StrictHostKeyChecking=yes', '-o', 'UserKnownHostsFile=' + config['known'], cmd[-1]]
session.command = trusted
lookups = []
def password_lookup(profile):
    lookups.append(profile.uid)
    return 'NordTerm-test-only-2026'
window.auth.vault.get = password_lookup
window.auth.prompt = lambda *_: (_ for _ in ()).throw(AssertionError('Unexpected interactive prompt'))
window.sessions = [session]
window.refresh()
window.open_monitor()
window.new_tunnel()
manager = window.tunnel_page
manager.tunnels = [dict(id='test-tunnel', name='HTTP', session=session.uid, kind='L', bind='127.0.0.1',
                        port=config['forward_port'], destination='127.0.0.1', destination_port=config['http_port'])]
manager.tunnels.append(dict(id='bad-tunnel', name='Refused destination', session=session.uid, kind='L', bind='127.0.0.1',
                            port=config['bad_forward'], destination='127.0.0.1', destination_port=config['bad_destination']))
manager.refresh()
manager.view.get_selection().select_path(0)
count = window.tabs.get_n_pages()
manager.start()
manager.view.get_selection().select_path(1)
manager.start()
assert window.tabs.get_n_pages() == count, 'Tunnel created a terminal tab'
page = window.open_session(session)
errors = []
closed_at = [None]
started_at = time.monotonic()
def close_terminal():
    try:
        assert window.terminals[page]['connection'].ready, 'Saved password did not authenticate terminal'
        window.stop(page)
        window.tabs.remove_page(window.tabs.page_num(page))
        page.destroy()
        closed_at[0] = time.monotonic()
        try:
            urllib.request.urlopen('http://127.0.0.1:' + str(config['bad_forward']), timeout=2)
        except OSError:
            pass
        window.tabs.set_current_page(window.tabs.page_num(window.monitor))
    except Exception as exc:
        errors.append(str(exc))
    return False
GLib.timeout_add_seconds(6, close_terminal)

def verify():
    elapsed = time.monotonic() - started_at
    sample = window.samples.get(sampling_key(session), {})
    if elapsed < 16 or (elapsed < 35 and (not closed_at[0] or sample.get('data', {}).get('cpu') is None)):
        return True
    try:
        service = window.tunnel_states['test-tunnel']
        assert service.ready, service.error
        assert urllib.request.urlopen('http://127.0.0.1:' + str(config['forward_port']), timeout=3).read() == b'TUNNEL_PASSWORD_OK'
        bad = window.tunnel_states['bad-tunnel']
        assert 'Connection refused' in bad.error, bad.error
        assert str(config['bad_destination']) in bad.status, bad.status
        from nordterm.tunnel_check import check_destination
        assert 'TCP_OK' in check_destination(service)
        assert 'TCP_FAILED' in check_destination(bad)
        key = sampling_key(session)
        assert window.monitor_services[key].ready, window.monitor_services[key].error
        assert window.samples[key]['last'] > closed_at[0], 'No sample after SSH terminal closed'
        assert window.samples[key]['data']['cpu'] is not None, window.samples[key]['data']
        assert lookups and len(lookups) >= 3, lookups
        assert not any(state['session'].protocol == 'ssh' for state in window.terminals.values())
        assert not errors, errors
        if os.environ.get('NORDTERM_SCREENSHOT'):
            from gi.repository import Gdk
            pixbuf = Gdk.pixbuf_get_from_window(window.get_window(), 0, 0, window.get_allocated_width(), window.get_allocated_height())
            pixbuf.savev(os.environ['NORDTERM_SCREENSHOT'], 'png', [], [])
        print('Password SSH: saved credential delivery, tunnel without terminal, HTTP forwarding and monitoring after terminal close passed')
    except Exception as exc:
        errors.append(str(exc))
    finally:
        window.destroy()
        Gtk.main_quit()
    return False
GLib.timeout_add_seconds(1, verify)
Gtk.main()
if errors:
    raise AssertionError(errors)
