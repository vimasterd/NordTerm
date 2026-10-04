"""Asynchronous GIO local/SFTP file browser and remote text editor."""
from .i18n import tr
from .editor import source_view
import threading
from gi.repository import Gtk, Gio, GLib, Pango

def file_icon(name, folder):
    if folder:
        return Gio.ThemedIcon.new('folder')
    kind, _ = Gio.content_type_guess(name, None)
    return Gio.content_type_get_icon(kind)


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
        for label, callback in [('←', self.back), ('↑', self.up), ('Refresh', lambda: self.load(self.location.get_text())),
                                ('Upload', self.upload), ('Download', self.download)]:
            b = Gtk.Button(label=tr(label))
            b.connect('clicked', lambda _, cb=callback: cb())
            bar.pack_start(b, False, False, 0)
        self.pack_start(bar, False, False, 0)
        self.model = Gtk.ListStore(str, str, bool, str, Gio.Icon)
        self.view = Gtk.TreeView(model=self.model)
        for index, title in enumerate(('Name', 'Size')):
            column = Gtk.TreeViewColumn(tr(title))
            if index == 0:
                icon = Gtk.CellRendererPixbuf()
                column.pack_start(icon, False)
                column.add_attribute(icon, 'gicon', 4)
            cell = Gtk.CellRendererText()
            column.pack_start(cell, True)
            column.add_attribute(cell, 'text', index)
            self.view.append_column(column)
        self.view.connect('row-activated', self.activate)
        scroll = Gtk.ScrolledWindow()
        scroll.add(self.view)
        self.pack_start(scroll, True, True, 0)
        self.status = Gtk.Label(xalign=0)
        self.pack_start(self.status, False, False, 0)
        self.current = Gio.File.new_for_uri(uri)
        self.generation = 0
        self.history = []
        self.previous_uri = None
        self.load(uri)

    def back(self):
        if self.history:
            self.load(self.history[-1], backwards=True)

    def load(self, uri, mounted=False, backwards=False):
        self.generation += 1
        generation = self.generation
        self.current = Gio.File.new_for_uri(uri)
        self.location.set_text(uri)
        self.model.clear()
        self.status.set_text(tr('Loading…'))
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
                                self.load(uri, True, backwards)
                        except GLib.Error as err:
                            self.status.set_text(str(err))
                    file.mount_enclosing_volume(Gio.MountMountFlags.NONE, operation, self.cancel, mount_finished)
                else:
                    self.status.set_text(str(exc))
                return
            if backwards and self.history:
                self.history.pop()
            elif self.previous_uri and self.previous_uri != uri:
                self.history.append(self.previous_uri)
            self.previous_uri = uri
            def batch(source, result):
                try:
                    items = source.next_files_finish(result)
                    if self.cancel.is_cancelled() or generation != self.generation or not items:
                        source.close_async(GLib.PRIORITY_DEFAULT, None, None)
                        if generation == self.generation and not self.cancel.is_cancelled():
                            self.status.set_text(tr('{count} items').format(count=len(self.model)))
                        return
                    for info in items:
                        folder = info.get_file_type() == Gio.FileType.DIRECTORY
                        child = file.get_child(info.get_name())
                        self.model.append([info.get_name(), tr('Folder') if folder else f'{info.get_size():,} B', folder, child.get_uri(), file_icon(info.get_name(), folder)])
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
        self.status.set_text(tr('Transferring…'))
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
        dialog = Gtk.FileChooserDialog(title=tr('Upload file'), transient_for=self.window, action=Gtk.FileChooserAction.OPEN)
        dialog.add_buttons(tr('Cancel'), Gtk.ResponseType.CANCEL, tr('Upload'), Gtk.ResponseType.OK)
        if dialog.run() == Gtk.ResponseType.OK:
            source = Gio.File.new_for_path(dialog.get_filename())
            self.transfer(source, self.current.get_child(source.get_basename()))
        dialog.destroy()

    def download(self):
        model, it = self.view.get_selection().get_selected()
        if it is None:
            return
        if model[it][2]:
            self.status.set_text(tr('Select a file; directory transfer is not implemented'))
            return
        source = Gio.File.new_for_uri(model[it][3])
        dialog = Gtk.FileChooserDialog(title=tr('Download file'), transient_for=self.window, action=Gtk.FileChooserAction.SAVE)
        dialog.set_current_name(source.get_basename())
        dialog.add_buttons(tr('Cancel'), Gtk.ResponseType.CANCEL, tr('Download'), Gtk.ResponseType.OK)
        if dialog.run() == Gtk.ResponseType.OK:
            self.transfer(source, Gio.File.new_for_path(dialog.get_filename()))
        dialog.destroy()


def open_editor(window, file):
    def info_done(source, result):
        try:
            info = source.query_info_finish(result)
            if info.get_size() > 2 * 1024 * 1024:
                return window.error(tr('Editor limit is 2 MiB'))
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
        view = source_view(source.get_basename())
        buf = view.get_buffer()
        buf.set_text(text)
        buf.set_modified(False)
        window.editors[page] = buf
        state = {'etag': etag}
        save = Gtk.Button(label=tr('Save'))
        status = Gtk.Label(label=source.get_parse_name(), xalign=0)
        def write(_):
            content = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)
            save.set_sensitive(False)
            view.set_editable(False)
            def saved(file, result):
                try:
                    ok, state['etag'] = file.replace_contents_finish(result)
                    buf.set_modified(False)
                    status.set_text(tr('Saved') + ' · ' + source.get_parse_name())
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


class RemoteBrowser(Gtk.Box):
    """SFTP sidebar using the authenticated terminal's control connection."""
    def __init__(self, window, connection):
        from .i18n import tr
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=5, margin=6)
        self.window, self.connection = window, connection
        self.closed, self.busy = False, False
        self.current = '.'
        self.history = []
        from .sshfiles import RemoteFiles
        self.backend = RemoteFiles(connection)
        self.connect('destroy', self.destroyed)
        self.pack_start(Gtk.Label(label=tr('Server files'), xalign=0), False, False, 0)
        self.location = Gtk.Entry(text=tr('.'), width_chars=22)
        self.location.connect('activate', lambda _: self.load(self.location.get_text()))
        self.pack_start(self.location, False, False, 0)
        bar = Gtk.Box(spacing=4)
        import posixpath
        for label, tooltip, callback in [('←', 'Back', self.back), ('↑', 'Parent folder', lambda: self.load(posixpath.dirname(self.current))),
                                         ('⟳', 'Refresh', lambda: self.load(self.current)),
                                         ('⇧', 'Upload', self.upload), ('⇩', 'Download', self.download),
                                         ('◉', 'View file', lambda: self.edit_file(True)), ('✎', 'Edit file', self.edit_file)]:
            widget = Gtk.Button(label=label)
            widget.get_style_context().add_class('nordterm-file-action')
            widget.set_tooltip_text(tr(tooltip))
            widget.connect('clicked', lambda _, cb=callback: cb())
            bar.pack_start(widget, False, False, 0)
        self.pack_start(bar, False, False, 0)
        self.model = Gtk.ListStore(str, str, bool, str, Gio.Icon)
        self.view = Gtk.TreeView(model=self.model)
        for index, title in enumerate(('Name', 'Size')):
            renderer = Gtk.CellRendererText()
            column = Gtk.TreeViewColumn(tr(title))
            if index == 0:
                icon = Gtk.CellRendererPixbuf()
                column.pack_start(icon, False)
                column.add_attribute(icon, 'gicon', 4)
            column.pack_start(renderer, True)
            column.add_attribute(renderer, 'text', index)
            if index == 0:
                renderer.set_property('ellipsize', Pango.EllipsizeMode.END)
                column.set_sizing(Gtk.TreeViewColumnSizing.FIXED)
                column.set_fixed_width(140)
                column.set_expand(True)
            column.set_resizable(True)
            self.view.append_column(column)
        self.view.connect('row-activated', self.activate)
        scroll = Gtk.ScrolledWindow()
        scroll.set_min_content_width(160)
        scroll.add(self.view)
        self.pack_start(scroll, True, True, 0)
        self.status = Gtk.Label(label=tr('Waiting for SSH login…'), xalign=0, wrap=True)
        self.status.set_max_width_chars(28)
        self.pack_start(self.status, False, False, 0)
        self.started = False

    def destroyed(self, *_):
        self.closed = True

    def connected(self):
        if not self.started and self.connection.ready:
            self.started = True
            self.load('.')

    def work(self, operation, done, editor=False):
        from .remote import SFTP
        from .i18n import tr
        if self.busy:
            return
        if not self.connection.ready:
            self.status.set_text(tr('Connect to the server in the terminal first'))
            return
        self.busy = True
        self.status.set_text(tr('Working…'))
        def run():
            try:
                from .sshfiles import SSHFiles
                transport = SSHFiles(self.connection, lambda: self.closed) if editor else self.backend.open(lambda: self.closed)
                with transport as sftp:
                    result, error = operation(sftp), None
            except Exception as exc:
                result, error = None, str(exc)
            def finish():
                self.busy = False
                if not self.closed:
                    if error:
                        self.status.set_text(tr('File operation failed') + ': ' + error)
                        self.status.set_tooltip_text(error)
                    else:
                        done(result)
                return False
            GLib.idle_add(finish)
        threading.Thread(target=run, daemon=True).start()

    def back(self):
        if self.history and not self.busy:
            self.load(self.history[-1], backwards=True)

    def load(self, path, backwards=False):
        from .i18n import tr
        def loaded(result):
            current, rows = result
            if backwards:
                self.history.pop()
            elif current != self.current and self.current != '.':
                self.history.append(self.current)
            self.current = current
            self.location.set_text(self.current)
            self.model.clear()
            for name, size, folder, remote in rows:
                self.model.append([name.encode('utf-8', 'replace').decode(), tr('Folder') if folder else f'{size:,} B', folder, remote, file_icon(name, folder)])
            self.status.set_text(tr('{count} items').format(count=len(rows)) + (' · SSH' if self.backend.fallback else ' · SFTP'))
        self.work(lambda sftp: sftp.listdir(path), loaded)

    def activate(self, _, path, column):
        row = self.model[path]
        if row[2]:
            self.load(row[3])
        else:
            self.edit_file()

    def edit_file(self, readonly=False):
        model, it = self.view.get_selection().get_selected()
        if it is None or model[it][2]:
            return
        remote = model[it][3]
        self.work(lambda files: files.read(remote),
                  lambda result: remote_editor(self.window, self.connection, remote, result, readonly), editor=True)

    def upload(self):
        from .i18n import tr
        from pathlib import Path
        import posixpath
        dialog = Gtk.FileChooserDialog(title=tr('Upload file'), transient_for=self.window, action=Gtk.FileChooserAction.OPEN)
        dialog.add_buttons(tr('Cancel'), Gtk.ResponseType.CANCEL, tr('Upload'), Gtk.ResponseType.OK)
        if dialog.run() == Gtk.ResponseType.OK:
            source = dialog.get_filename()
            destination = posixpath.join(self.current, Path(source).name)
            self.work(lambda sftp: sftp.upload(source, destination), lambda _: self.load(self.current))
        dialog.destroy()

    def download(self):
        from .i18n import tr
        import posixpath
        model, it = self.view.get_selection().get_selected()
        if it is None:
            return
        if model[it][2]:
            self.status.set_text(tr('Select a file; directory transfer is not implemented'))
            return
        remote = model[it][3]
        dialog = Gtk.FileChooserDialog(title=tr('Download file'), transient_for=self.window, action=Gtk.FileChooserAction.SAVE)
        dialog.set_current_name(posixpath.basename(remote))
        dialog.add_buttons(tr('Cancel'), Gtk.ResponseType.CANCEL, tr('Download'), Gtk.ResponseType.OK)
        if dialog.run() == Gtk.ResponseType.OK:
            destination = dialog.get_filename()
            self.work(lambda sftp: sftp.download(remote, destination),
                      lambda _: self.status.set_text(tr('Downloaded') + ': ' + destination))
        dialog.destroy()


def remote_editor(window, connection, path, result, readonly=False):
    from .sshfiles import SSHFiles
    from .i18n import tr
    import posixpath
    content, digest = result
    page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
    view = source_view(path, readonly)
    buffer = view.get_buffer()
    buffer.set_text(content.decode('utf-8'))
    buffer.set_modified(False)
    window.editors[page] = buffer
    state = {'digest': digest, 'closed': False}
    page.connect('destroy', lambda *_: state.update(closed=True))
    bar = Gtk.Box(spacing=8, margin=6)
    save = Gtk.Button(label=tr('Save to server'))
    save.set_sensitive(not readonly)
    status = Gtk.Label(label=path, xalign=0, selectable=True)
    def write(_):
        data = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), True).encode()
        save.set_sensitive(False)
        view.set_editable(False)
        status.set_text(tr('Saving…'))
        def work():
            try:
                new_digest, error = SSHFiles(connection).save(path, data, state['digest']), None
            except Exception as exc:
                new_digest, error = None, str(exc)
            def done():
                if state['closed'] or window.closed:
                    return False
                if error:
                    status.set_text(tr(error))
                else:
                    state['digest'] = new_digest
                    buffer.set_modified(False)
                    status.set_text(tr('Saved') + ' · ' + path)
                save.set_sensitive(True)
                view.set_editable(True)
                return False
            GLib.idle_add(done)
        threading.Thread(target=work, daemon=True).start()
    save.connect('clicked', write)
    bar.pack_start(save, False, False, 0)
    bar.pack_start(status, True, True, 0)
    page.pack_start(bar, False, False, 0)
    scroll = Gtk.ScrolledWindow()
    scroll.add(view)
    page.pack_start(scroll, True, True, 0)
    window.add_tab(page, (tr('View file') if readonly else tr('Edit file')) + ' · ' + posixpath.basename(path))
    return page
