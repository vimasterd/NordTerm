"""Run inside a native or packaged GUI environment; fixture supplies config path."""
import json
import os
from pathlib import Path
from nordterm.i18n import tr
from nordterm.monitoring import sampling_key
from nordterm.app import Gtk, Gio, GLib, Window, Session, terminal_text

config = json.loads(Path(os.environ['NORDTERM_SSH_TEST_CONFIG']).read_text())
app = Gtk.Application(application_id='io.github.vimasterd.NordTerm.SSHRegression', flags=Gio.ApplicationFlags.NON_UNIQUE)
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
# Exercise the real automatic SSH connection path, not just a custom command.
automatic = Session(name='Automatic files and metrics', protocol='ssh', host='127.0.0.1',
                    user=config['user'], port=config['port'], key=config['key'], monitoring=True)
original_command = automatic.command
def trusted_command():
    command = original_command()
    return command[:-1] + ['-o', f'UserKnownHostsFile={config["known"]}',
                           '-o', 'StrictHostKeyChecking=yes', '-o', 'BatchMode=yes', command[-1]]
automatic.command = trusted_command
unselected = Session(name='Must not poll', protocol='ssh', host='not-a-real-host.invalid')
window.sessions = [automatic, unselected]
window.open_monitor()
auto_page = window.open_session(automatic)
auto_state = window.terminals[auto_page]
browser = auto_state['browser']
root = Path(config['known']).parent
source = root / 'gui-source.txt'
source.write_text('GUI SFTP transfer')
remote = str(root / 'gui-upload.txt')
download = root / 'gui-download.txt'
transfer = {'started': False, 'done': False, 'editor_started': False, 'saved': False}
def transfer_when_ready():
    if not auto_state['connection'].ready or not browser.started or browser.busy:
        return True
    assert browser.model, 'Automatic SFTP directory listing is empty'
    transfer['started'] = True
    def downloaded(_):
        transfer['done'] = True
        browser.load(str(root))
    def uploaded(_):
        browser.work(lambda sftp: sftp.download(remote, download),
                     downloaded)
    browser.work(lambda sftp: sftp.upload(source, remote), uploaded)
    return False
GLib.timeout_add_seconds(1, transfer_when_ready)

def exercise_editor():
    if not transfer['done'] or browser.busy:
        return True
    if not transfer['editor_started']:
        for row in browser.model:
            if row[3] == remote:
                browser.view.get_selection().select_iter(row.iter)
                browser.activate(browser.view, row.path, None)
                transfer['editor_started'] = True
                return True
        return True
    if not window.editors:
        return True
    editor_page, buffer = next(iter(window.editors.items()))
    if not transfer.get('save_requested'):
        buffer.set_text('Saved from NordTerm editor')
        save_button = editor_page.get_children()[0].get_children()[0]
        save_button.clicked()
        transfer['save_requested'] = True
        return True
    if buffer.get_modified():
        return True
    transfer['saved'] = True
    window.tabs.set_current_page(window.tabs.page_num(auto_page))
    return False
GLib.timeout_add(150, exercise_editor)

errors = []


def verify():
    try:
        text = terminal_text(state['term'])
        assert 'NORDTERM_REMOTE_PTY_OK' in text, repr(text)
        assert state['pid'] is None, repr(text)
        assert state['exit_code'] == 7, repr(text)
        assert '[' + tr('Process exited: {code}').format(code=7) + ']' in text, repr(text)
        assert window.tabs.get_n_pages() == 5
        assert auto_state['connection'].ready
        assert transfer['saved'], transfer
        assert Path(remote).read_text() == 'Saved from NordTerm editor'
        assert transfer['done'] and download.read_text() == 'GUI SFTP transfer', transfer
        assert sampling_key(automatic) in window.samples
        assert sampling_key(unselected) not in window.samples, 'Unselected resources must not be polled'
        metrics = window.samples[sampling_key(automatic)]['data']
        assert metrics['memory'] is not None and metrics['cpu'] is not None, metrics
        assert 'CPU' in window.status.get_text(), window.status.get_text()
        assert browser.started and browser.model
        if os.environ.get('NORDTERM_SCREENSHOT'):
            from gi.repository import Gdk
            pixbuf = Gdk.pixbuf_get_from_window(window.get_window(), 0, 0, window.get_allocated_width(), window.get_allocated_height())
            pixbuf.savev(os.environ['NORDTERM_SCREENSHOT'], 'png', [], [])
        print('Automatic SSH UI: SFTP sidebar, upload/download, server status and selected-only monitoring passed')
        print('SSH VTE regression passed: authenticated remote PTY stays in tab; exit code 7')
    except Exception as exc:
        errors.append(exc)
    finally:
        window.destroy()
        Gtk.main_quit()
    return False
GLib.timeout_add_seconds(14, verify)
Gtk.main()
if errors:
    raise errors[0]
