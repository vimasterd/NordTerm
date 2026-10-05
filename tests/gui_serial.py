"""Exercise the real serial session through VTE and the host launch helper."""
import os
from pathlib import Path
import pty
import select
import sys
import tempfile
import time
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
config = tempfile.TemporaryDirectory()
os.environ['XDG_CONFIG_HOME'] = config.name
from nordterm.app import Window, Gtk, GLib, Session, terminal_text
master, slave = pty.openpty()
app = Gtk.Application(application_id='io.github.vimasterd.NordTerm.SerialTest')
app.register(None)
window = Window(app)
page = window.open_session(Session('Serial test', 'serial', os.ttyname(slave), baud=9600))
state = window.terminals[page]
started = time.monotonic()
sent = False
received = b''
errors = []
def verify():
    global sent, received
    try:
        text = terminal_text(state['term'])
        if '9600' in text and not sent:
            os.write(master, b'DEVICE_TO_VTE\r\n')
            state['term'].feed_child(b'VTE_TO_DEVICE\r')
            sent = True
        if select.select([master], [], [], 0)[0]:
            received += os.read(master, 4096)
        if b'VTE_TO_DEVICE\r' in received and 'DEVICE_TO_VTE' in text:
            print('Serial GUI: real session, host helper and bidirectional VTE data passed')
        elif time.monotonic() - started < 15:
            return True
        else:
            raise AssertionError((text, received))
    except Exception as exc:
        errors.append(exc)
    window.destroy()
    Gtk.main_quit()
    return False
GLib.timeout_add(100, verify)
Gtk.main()
os.close(master)
os.close(slave)
if errors:
    raise errors[0]
