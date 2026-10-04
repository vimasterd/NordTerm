"""Run with xvfb-run -a python3 tests/gui_smoke.py."""
import os
from pathlib import Path
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
config = tempfile.TemporaryDirectory()
os.environ['XDG_CONFIG_HOME'] = config.name
os.environ['SHELL'] = '/bin/sh'
from nordterm.app import Window, Gtk, GLib, Session, Vte, Gdk, terminal_text
app = Gtk.Application(application_id='io.github.vimasterd.NordTerm.Test')
app.register(None)
window = Window(app)
# A host must never be silently ignored by a Local profile.
original_form, original_error = window.form, window.error
form_errors = []
def invalid_local_form(title, fields):
    assert fields['Protocol'][0] == 'ssh'
    return {'Name': 'Remote', 'Protocol': 'local', 'Host / device': 'example.org',
            'User': 'alice', 'Port (0 = default)': '0', 'Identity file': '',
            'SSH gateway': '', 'X11 forwarding': 'No'}
window.form = invalid_local_form
window.error = lambda message: form_errors.append(str(message))
window.new_session()
assert form_errors and not window.sessions
window.form, window.error = original_form, original_error
# Keep the input test independent of slow/distribution-specific login scripts.
input_page = window.open_session(Session(name='Input test'), ['/bin/sh'])
interactive = window.terminals[input_page]
def type_command():
    interactive['term'].feed_child(b"printf 'NORDTERM_%s\\n' INPUT_OK\n")
    return False
GLib.timeout_add_seconds(1, type_command)
from nordterm.files import Browser, open_editor, Gio
files_root = Path(config.name) / 'files'
files_root.mkdir()
source = files_root / 'source.txt'
source.write_text('editable text')
browser = Browser(window, files_root.as_uri())
window.add_tab(browser, 'Files test')
browser.transfer(Gio.File.new_for_path(str(source)), Gio.File.new_for_path(str(files_root / 'copy.txt')))
open_editor(window, Gio.File.new_for_path(str(source)))
window.open_monitor()
assert window.monitor is not None
window.open_session(Session(name='Smoke'), ['/bin/sh', '-c', 'printf NORDTERM_PTY_OK; sleep 1'])
page = window.tabs.get_nth_page(window.tabs.get_current_page())
state = window.terminals[page]
errors = []
def verify():
    try:
        text = terminal_text(state['term'])
        assert 'NORDTERM_PTY_OK' in text, repr(text)
        assert state['pid'] is None, 'Child exit not observed'
        assert 'NORDTERM_INPUT_OK' in terminal_text(interactive['term']), repr(terminal_text(interactive['term']))
        assert not window.samples, 'Local host must not be monitored'
        assert not window.monitor_rows
        assert (files_root / 'copy.txt').read_text() == 'editable text'
        assert len(browser.model) == 2
        assert len(window.editors) == 1
        if os.environ.get('NORDTERM_SCREENSHOT'):
            window.tabs.set_current_page(window.tabs.page_num(window.monitor))
            while Gtk.events_pending():
                Gtk.main_iteration()
            pixbuf = Gdk.pixbuf_get_from_window(window.get_window(), 0, 0, window.get_allocated_width(), window.get_allocated_height())
            pixbuf.savev(os.environ['NORDTERM_SCREENSHOT'], 'png', [], [])
        print('GUI smoke: PTY output, process exit, tabs and monitoring passed')
    except Exception as exc:
        errors.append(exc)
    finally:
        window.destroy()
        Gtk.main_quit()
    return False
GLib.timeout_add_seconds(4, verify)
Gtk.main()
if errors:
    raise errors[0]
