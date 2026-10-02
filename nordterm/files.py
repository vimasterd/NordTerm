"""Asynchronous GIO local/SFTP file browser and remote text editor."""
import threading
from gi.repository import Gtk, Gio, GLib

ATTRS = 'standard::name,standard::type,standard::size'

class Browser(Gtk.Box):
    def __init__(self, window, uri):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=8)
        self.window = window
        self.cancel = Gio.Cancellable()
        self.connect('destroy', lambda _: self.cancel.cancel())
        self.location = Gtk.Entry(text=uri)
        self.location.connect('activate', lambda _: self.load(self.location.get_text()))
        bar = Gtk.Box(spacing=5)
        bar.pack_start(self.location, True, True, 0)
        for label, callback in [('↑', self.up), ('Refresh', lambda: self.load(self.location.get_text())),
                                ('Upload', self.upload), ('Download', self.download)]:
            b = Gtk.Button(label=label)
            b.connect('clicked', lambda _, cb=callback: cb())
            bar.pack_start(b, False, False, 0)
        self.pack_start(bar, False, False, 0)
        self.model = Gtk.ListStore(str, str, bool, str)
        self.view = Gtk.TreeView(model=self.model)
        for index, title in enumerate(('Name', 'Size')):
            self.view.append_column(Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=index))
        self.view.connect('row-activated', self.activate)
        scroll = Gtk.ScrolledWindow()
        scroll.add(self.view)
        self.pack_start(scroll, True, True, 0)
        self.status = Gtk.Label(xalign=0)
        self.pack_start(self.status, False, False, 0)
        self.current = Gio.File.new_for_uri(uri)
        self.generation = 0
        self.load(uri)

    def load(self, uri, mounted=False):
        self.generation += 1
        generation = self.generation
        self.current = Gio.File.new_for_uri(uri)
        self.location.set_text(uri)
        self.model.clear()
        self.status.set_text('Loading…')
        def enumerated(file, result):
            if self.cancel.is_cancelled() or generation != self.generation:
                return
            try:
                enumerator = file.enumerate_children_finish(result)
            except GLib.Error as exc:
                if exc.matches(Gio.io_error_quark(), Gio.IOErrorEnum.NOT_MOUNTED) and not mounted:
                    operation = Gtk.MountOperation(parent=self.window)
                    def mount_finished(source, res):
                        try:
                            source.mount_enclosing_volume_finish(res)
                            if not self.cancel.is_cancelled():
                                self.load(uri, True)
                        except GLib.Error as err:
                            self.status.set_text(str(err))
                    file.mount_enclosing_volume(Gio.MountMountFlags.NONE, operation, self.cancel, mount_finished)
                else:
                    self.status.set_text(str(exc))
                return
            def batch(source, result):
                try:
                    items = source.next_files_finish(result)
                    if self.cancel.is_cancelled() or generation != self.generation or not items:
                        source.close_async(GLib.PRIORITY_DEFAULT, None, None)
                        if generation == self.generation and not self.cancel.is_cancelled():
                            self.status.set_text(f'{len(self.model)} items · double-click a file to edit')
                        return
                    for info in items:
                        folder = info.get_file_type() == Gio.FileType.DIRECTORY
                        child = file.get_child(info.get_name())
                        self.model.append([info.get_name(), 'Folder' if folder else f'{info.get_size():,} B', folder, child.get_uri()])
                    source.next_files_async(100, GLib.PRIORITY_DEFAULT, self.cancel, batch)
                except GLib.Error as exc:
                    if not self.cancel.is_cancelled():
                        self.status.set_text(str(exc))
            enumerator.next_files_async(100, GLib.PRIORITY_DEFAULT, self.cancel, batch)
        self.current.enumerate_children_async(ATTRS, Gio.FileQueryInfoFlags.NONE, GLib.PRIORITY_DEFAULT, self.cancel, enumerated)

    def up(self):
        parent = self.current.get_parent()
        if parent:
            self.load(parent.get_uri())

    def activate(self, _, path, column):
        row = self.model[path]
        if row[2]:
            self.load(row[3])
        else:
            open_editor(self.window, Gio.File.new_for_uri(row[3]))

    def transfer(self, source, destination):
        self.status.set_text('Transferring…')
        def work():
            try:
                source.copy(destination, Gio.FileCopyFlags.NONE, self.cancel, None, None)
                error = None
            except GLib.Error as exc:
                error = str(exc)
            def done():
                if not self.cancel.is_cancelled():
                    if error:
                        self.status.set_text(error)
                    else:
                        self.load(self.current.get_uri())
                return False
            GLib.idle_add(done)
        threading.Thread(target=work, daemon=True).start()

    def upload(self):
        dialog = Gtk.FileChooserDialog(title='Upload file', transient_for=self.window, action=Gtk.FileChooserAction.OPEN)
        dialog.add_buttons('Cancel', Gtk.ResponseType.CANCEL, 'Upload', Gtk.ResponseType.OK)
        if dialog.run() == Gtk.ResponseType.OK:
            source = Gio.File.new_for_path(dialog.get_filename())
            self.transfer(source, self.current.get_child(source.get_basename()))
        dialog.destroy()

    def download(self):
        model, it = self.view.get_selection().get_selected()
        if it is None:
            return
        if model[it][2]:
            self.status.set_text('Select a file; directory transfer is not implemented')
            return
        source = Gio.File.new_for_uri(model[it][3])
        dialog = Gtk.FileChooserDialog(title='Download file', transient_for=self.window, action=Gtk.FileChooserAction.SAVE)
        dialog.set_current_name(source.get_basename())
        dialog.add_buttons('Cancel', Gtk.ResponseType.CANCEL, 'Download', Gtk.ResponseType.OK)
        if dialog.run() == Gtk.ResponseType.OK:
            self.transfer(source, Gio.File.new_for_path(dialog.get_filename()))
        dialog.destroy()


def open_editor(window, file):
    def info_done(source, result):
        try:
            info = source.query_info_finish(result)
            if info.get_size() > 2 * 1024 * 1024:
                return window.error('Editor limit is 2 MiB')
            source.load_contents_async(None, loaded)
        except GLib.Error as exc:
            window.error(exc)
    def loaded(source, result):
        try:
            ok, contents, etag = source.load_contents_finish(result)
            if len(contents) > 2 * 1024 * 1024:
                raise ValueError('Editor limit is 2 MiB')
            text = contents.decode('utf-8')
        except (GLib.Error, UnicodeError, ValueError) as exc:
            return window.error(exc)
        if window.closed:
            return
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        view = Gtk.TextView(monospace=True)
        buf = view.get_buffer()
        buf.set_text(text)
        buf.set_modified(False)
        window.editors[page] = buf
        state = {'etag': etag}
        save = Gtk.Button(label='Save')
        status = Gtk.Label(label=source.get_parse_name(), xalign=0)
        def write(_):
            content = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)
            save.set_sensitive(False)
            view.set_editable(False)
            def saved(file, result):
                try:
                    ok, state['etag'] = file.replace_contents_finish(result)
                    buf.set_modified(False)
                    status.set_text('Saved · ' + source.get_parse_name())
                except GLib.Error as exc:
                    status.set_text(str(exc))
                save.set_sensitive(True)
                view.set_editable(True)
            source.replace_contents_async(content.encode(), state['etag'], False, Gio.FileCreateFlags.NONE, None, saved)
        save.connect('clicked', write)
        page.pack_start(save, False, False, 0)
        scroll = Gtk.ScrolledWindow()
        scroll.add(view)
        page.pack_start(scroll, True, True, 0)
        page.pack_end(status, False, False, 4)
        window.add_tab(page, source.get_basename())
    file.query_info_async('standard::size', Gio.FileQueryInfoFlags.NONE, GLib.PRIORITY_DEFAULT, None, info_done)
