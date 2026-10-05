import os
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
root = tempfile.TemporaryDirectory()
os.environ['XDG_CONFIG_HOME'] = root.name
os.environ['XDG_DATA_HOME'] = str(Path(root.name) / 'data')
import gi
gi.require_version('Gtk','3.0')
from gi.repository import Gtk, Gdk, GLib
from nordterm.editor import source_view, editor_widget
from nordterm.widgets import ChoiceButton
view = source_view('test.py')
pane = editor_widget(view)
buffer = view.get_buffer()
window = Gtk.Window()
box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
window.add(box)
choice = ChoiceButton()
for key in ('one', 'two', 'three'):
    choice.append(key, key)
choice.set_active_id('two')
assert choice.get_active_id() == 'two'
box.pack_start(choice, False, False, 0)
box.pack_start(pane, True, True, 0)
window.set_default_size(900, 600)
window.show_all()
assert buffer.get_style_scheme().get_id() == 'nordterm'
assert not view.get_highlight_current_line()
buffer.set_text('alpha beta\nalpha beta\nalpha beta')
pane.show_search(True)
pane.query.set_text('alpha')
buffer.place_cursor(buffer.get_start_iter())
assert pane.find()
pane.replacement.set_text('omega')
pane.replace_all()
assert buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), True).count('omega') == 3
buffer.set_text('abc\nabc\nabc')
buffer.place_cursor(buffer.get_iter_at_offset(1))
pane.add_cursor(1); pane.add_cursor(1)
assert len(pane.marks) == 3
pane.edit_cursors('X')
assert buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), True) == 'aXbc\naXbc\naXbc'
pane.edit_cursors(backwards=True)
assert buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), True) == 'abc\nabc\nabc'
pane.clear_cursors()
buffer.undo()
assert buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), True) == 'aXbc\naXbc\naXbc'
choice.popup.popup()
while Gtk.events_pending(): Gtk.main_iteration()
assert choice.scroll.get_allocated_height() >= 100
assert choice.scroll.get_allocated_width() >= 350
assert pane.query.get_visible()
assert all(widget.get_visible() for widget in pane.bar.get_children())
GLib.timeout_add(500, lambda: (Gtk.main_quit(), False)[-1])
Gtk.main()
if os.environ.get('NORDTERM_SCREENSHOT'):
    picture=Gdk.pixbuf_get_from_window(window.get_window(),0,0,window.get_allocated_width(),window.get_allocated_height())
    picture.savev(os.environ['NORDTERM_SCREENSHOT'],'png',[],[])
window.destroy()
print('Muted editor, search/replace, multiple cursors/undo and bounded selector passed')
