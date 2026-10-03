"""Measure this GTK process with one idle terminal and empty monitoring tab."""
import os
import sys
import time
import tempfile
config = tempfile.TemporaryDirectory()
os.environ["XDG_CONFIG_HOME"] = config.name
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nordterm.app import Gtk, GLib, Window
app = Gtk.Application(application_id='io.github.vimasterd.NordTerm.Benchmark')
app.register(None)
w = Window(app)
w.open_monitor()
start_cpu = time.process_time()
start_wall = time.monotonic()
def finish():
    cpu = 100 * (time.process_time() - start_cpu) / (time.monotonic() - start_wall)
    status = dict(line.split(':', 1) for line in Path('/proc/self/status').read_text().splitlines() if ':' in line)
    print(f'Application RSS: {status["VmRSS"].strip()}; average CPU over 15 s: {cpu:.2f}% of one core')
    w.destroy()
    Gtk.main_quit()
    return False
def start():
    global start_cpu, start_wall
    start_cpu = time.process_time()
    start_wall = time.monotonic()
    GLib.timeout_add_seconds(15, finish)
    return False
GLib.timeout_add_seconds(5, start)
Gtk.main()
