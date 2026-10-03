"""Run inside a native or packaged GUI environment; fixture supplies config path."""
import json
import os
from pathlib import Path
from nordterm.app import Gtk, GLib, Window, Session, terminal_text

config = json.loads(Path(os.environ['NORDTERM_SSH_TEST_CONFIG']).read_text())
app = Gtk.Application(application_id='io.github.vimasterd.NordTerm.SSHRegression')
app.register(None)
window = Window(app)
session = Session(name='SSH regression', protocol='ssh', host='127.0.0.1',
                  user=config['user'], port=config['port'], key=config['key'])
cmd = session.command()
cmd = cmd[:-1] + ['-tt', '-o', 'BatchMode=yes', '-o', f'UserKnownHostsFile={config["known"]}',
                  '-o', 'StrictHostKeyChecking=yes', cmd[-1],
                  'test -t 0 && printf NORDTERM_REMOTE_PTY_OK; exit 7']
window.open_session(session, cmd)
page = window.tabs.get_nth_page(window.tabs.get_current_page())
state = window.terminals[page]
errors = []

def verify():
    try:
        text = terminal_text(state['term'])
        assert 'NORDTERM_REMOTE_PTY_OK' in text, repr(text)
        assert state['pid'] is None, repr(text)
        assert state['exit_code'] == 7, repr(text)
        assert '[Process exited: 7]' in text, repr(text)
        assert window.tabs.get_n_pages() == 2
        print('SSH VTE regression passed: authenticated remote PTY stays in tab; exit code 7')
    except Exception as exc:
        errors.append(exc)
    finally:
        window.destroy()
        Gtk.main_quit()
    return False
GLib.timeout_add_seconds(7, verify)
Gtk.main()
if errors:
    raise errors[0]
