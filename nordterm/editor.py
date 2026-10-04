"""Shared native source editor for local and remote text files."""
import os
import gi

gi.require_version('GtkSource', '4')
from gi.repository import GtkSource, Gio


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
    view.set_highlight_current_line(not readonly)
    view.set_tab_width(4)
    view.set_auto_indent(True)
    return view
