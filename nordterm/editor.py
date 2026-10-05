"""Shared native source editor for local and remote text files."""
import os
import gi

gi.require_version('GtkSource', '4')
from gi.repository import GtkSource, Gio, Gtk, Gdk
from pathlib import Path
from .i18n import tr


def source_view(path, readonly=False):
    buffer = GtkSource.Buffer()
    manager = GtkSource.LanguageManager.get_default()
    # AppImage's language definitions live inside the mounted image.
    appdir = os.environ.get('APPDIR')
    if appdir:
        directory = os.path.join(appdir, 'usr/share/gtksourceview-4/language-specs')
        if directory not in manager.get_search_path():
            manager.set_search_path([directory, *manager.get_search_path()])
    mime, _ = Gio.content_type_guess(path, None)
    language = manager.guess_language(path, mime)
    if language:
        buffer.set_language(language)
    buffer.set_highlight_syntax(True)
    view = GtkSource.View.new_with_buffer(buffer)
    view.set_monospace(True)
    view.set_editable(not readonly)
    view.set_show_line_numbers(True)
    schemes = GtkSource.StyleSchemeManager.get_default()
    directory = str(Path(__file__).parent / 'styles')
    if directory not in schemes.get_search_path():
        schemes.prepend_search_path(directory)
    buffer.set_style_scheme(schemes.get_scheme('nordterm'))
    view.set_highlight_current_line(False)
    view.set_tab_width(4)
    view.set_auto_indent(True)
    return view


class EditorPane(Gtk.Box):
    def __init__(self, view):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.view, self.buffer = view, view.get_buffer()
        self.marks = []
        self.cursor_tag = self.buffer.create_tag(None, background='#5e6980', foreground='#eceff4')
        self.search_settings = GtkSource.SearchSettings()
        self.search_settings.set_wrap_around(True)
        self.search = GtkSource.SearchContext.new(self.buffer, self.search_settings)
        self.bar = Gtk.Box(spacing=5, margin=6)
        self.query = Gtk.SearchEntry(placeholder_text=tr('Find'))
        self.replacement = Gtk.Entry(placeholder_text=tr('Replace with'))
        self.message = Gtk.Label()
        self.query.connect('search-changed', lambda _: self.search_settings.set_search_text(self.query.get_text() or None))
        self.query.connect('activate', lambda _: self.find())
        self.query.connect('stop-search', lambda _: self.hide_search())
        self.bar.pack_start(self.query, True, True, 0)
        self.bar.pack_start(self.replacement, True, True, 0)
        self.replace_widgets = [self.replacement]
        for label, callback in [('Previous', lambda: self.find(True)), ('Next', self.find),
                                ('Replace', self.replace_one), ('Replace all', self.replace_all), ('×', self.hide_search)]:
            control = Gtk.Button(label=tr(label))
            control.connect('clicked', lambda _, callback=callback: callback())
            self.bar.pack_start(control, False, False, 0)
            if label.startswith('Replace'):
                self.replace_widgets.append(control)
        self.pack_start(self.bar, False, False, 0)
        self.pack_start(self.message, False, False, 0)
        self.bar.set_no_show_all(True)
        scroll = Gtk.ScrolledWindow()
        scroll.add(view)
        self.pack_start(scroll, True, True, 0)
        self.view.connect('key-press-event', self.keypress)
        self.connect('key-press-event', self.keypress)
        self.view.connect('button-press-event', lambda *_: self.clear_cursors())

    def show_search(self, replace=False):
        self.bar.set_no_show_all(False)
        self.bar.show_all()
        self.bar.set_no_show_all(True)
        self.bar.show()
        for widget in self.replace_widgets:
            widget.set_visible(replace and self.view.get_editable())
        selection = self.buffer.get_selection_bounds()
        if selection:
            text = self.buffer.get_text(*selection, True)
            if '\n' not in text:
                self.query.set_text(text)
                self.search_settings.set_search_text(text)
        self.query.grab_focus()

    def hide_search(self):
        self.bar.hide()
        self.search_settings.set_search_text(None)
        self.message.set_text('')
        self.view.grab_focus()

    def find(self, backwards=False):
        self.search_settings.set_search_text(self.query.get_text() or None)
        bounds = self.buffer.get_selection_bounds()
        start = bounds[0 if backwards else 1] if bounds else self.buffer.get_iter_at_mark(self.buffer.get_insert())
        found, begin, end, wrapped = self.search.backward(start) if backwards else self.search.forward(start)
        if found:
            self.buffer.select_range(begin, end)
            self.view.scroll_to_iter(begin, .1, False, 0, 0)
            self.message.set_text('')
        else:
            self.message.set_text(tr('No matches'))
        return found

    def replace_one(self):
        if not self.view.get_editable():
            return
        bounds = self.buffer.get_selection_bounds()
        if not bounds or self.buffer.get_text(*bounds, True) != self.query.get_text():
            if not self.find():
                return
            bounds = self.buffer.get_selection_bounds()
        self.search.replace(*bounds, self.replacement.get_text(), -1)
        self.find()

    def replace_all(self):
        if not self.view.get_editable():
            return
        self.search_settings.set_search_text(self.query.get_text() or None)
        count = self.search.replace_all(self.replacement.get_text(), -1)
        self.message.set_text(tr('Replaced: {count}').format(count=count))

    def clear_cursors(self):
        for mark in self.marks:
            self.buffer.delete_mark(mark)
        self.marks.clear()
        self.message.set_text('')
        self.buffer.remove_tag(self.cursor_tag, self.buffer.get_start_iter(), self.buffer.get_end_iter())
        return False

    def paint_cursors(self):
        self.buffer.remove_tag(self.cursor_tag, self.buffer.get_start_iter(), self.buffer.get_end_iter())
        for mark in self.marks[1:]:
            start = self.buffer.get_iter_at_mark(mark)
            end = start.copy()
            end.forward_char()
            self.buffer.apply_tag(self.cursor_tag, start, end)
        self.message.set_text(tr('Cursors: {count} · Esc to finish').format(count=len(self.marks)))

    def add_cursor(self, direction):
        if not self.view.get_editable():
            return
        if not self.marks:
            point = self.buffer.get_iter_at_mark(self.buffer.get_insert())
            self.marks.append(self.buffer.create_mark(None, point, False))
        point = self.buffer.get_iter_at_mark(self.marks[-1])
        line, column = point.get_line() + direction, point.get_line_offset()
        if not 0 <= line < self.buffer.get_line_count():
            return
        point = self.buffer.get_iter_at_line(line)
        end = point.copy()
        end.forward_to_line_end()
        point.forward_chars(min(column, end.get_line_offset()))
        if any(self.buffer.get_iter_at_mark(m).get_offset() == point.get_offset() for m in self.marks):
            return
        self.marks.append(self.buffer.create_mark(None, point, False))
        self.paint_cursors()

    def edit_cursors(self, text=None, backwards=False):
        if not self.view.get_editable() or not self.marks:
            return
        self.buffer.begin_user_action()
        seen = set()
        for mark in sorted(self.marks, key=lambda m: self.buffer.get_iter_at_mark(m).get_offset(), reverse=True):
            point = self.buffer.get_iter_at_mark(mark)
            if point.get_offset() in seen:
                continue
            seen.add(point.get_offset())
            if text is not None:
                self.buffer.insert(point, text)
            else:
                end = point.copy()
                if backwards:
                    point.backward_char()
                else:
                    end.forward_char()
                self.buffer.delete(point, end)
        self.buffer.end_user_action()
        self.buffer.place_cursor(self.buffer.get_iter_at_mark(self.marks[0]))
        self.paint_cursors()

    def keypress(self, _, event):
        ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
        alt = bool(event.state & Gdk.ModifierType.MOD1_MASK)
        shift = bool(event.state & Gdk.ModifierType.SHIFT_MASK)
        if ctrl and event.keyval in (Gdk.KEY_f, Gdk.KEY_F, Gdk.KEY_r, Gdk.KEY_R):
            self.clear_cursors()
            self.show_search(event.keyval in (Gdk.KEY_r, Gdk.KEY_R))
            return True
        if alt and (shift or ctrl) and event.keyval in (Gdk.KEY_Up, Gdk.KEY_Down):
            self.add_cursor(-1 if event.keyval == Gdk.KEY_Up else 1)
            return True
        if event.keyval == Gdk.KEY_Escape:
            self.clear_cursors()
            self.hide_search()
            return True
        if not self.marks:
            return False
        if ctrl and event.keyval in (Gdk.KEY_z, Gdk.KEY_Z, Gdk.KEY_y, Gdk.KEY_Y):
            self.clear_cursors()
            return False
        if ctrl and event.keyval in (Gdk.KEY_v, Gdk.KEY_V):
            clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
            clipboard.request_text(lambda _, text, data: self.edit_cursors(text) if text is not None else None, None)
            return True
        if not ctrl and not alt:
            if event.keyval in (Gdk.KEY_BackSpace, Gdk.KEY_Delete):
                self.edit_cursors(backwards=event.keyval == Gdk.KEY_BackSpace)
                return True
            if event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_Tab):
                self.edit_cursors('\n' if event.keyval != Gdk.KEY_Tab else '    ')
                return True
            if event.string and event.string.isprintable():
                self.edit_cursors(event.string)
                return True
        self.clear_cursors()
        return False


def editor_widget(view):
    pane = EditorPane(view)
    view.editor_pane = pane
    return pane
