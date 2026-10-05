"""Theme-independent selectors with bounded, scrollable popovers."""
from gi.repository import Gtk, GObject, Pango


class ChoiceButton(Gtk.MenuButton):
    __gsignals__ = {'changed': (GObject.SignalFlags.RUN_FIRST, None, ())}

    def __init__(self):
        super().__init__()
        self.items = []
        self.active_id = None
        self.caption = Gtk.Label(xalign=0, max_width_chars=32, ellipsize=Pango.EllipsizeMode.END)
        line = Gtk.Box(spacing=12)
        line.pack_start(self.caption, True, True, 0)
        line.pack_end(Gtk.Image.new_from_icon_name('pan-down-symbolic', Gtk.IconSize.MENU), False, False, 0)
        self.add(line)
        line.show_all()
        self.popup = Gtk.Popover.new(self)
        self.rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.rows.connect('row-activated', self.choose)
        self.scroll = Gtk.ScrolledWindow()
        self.scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scroll.set_min_content_width(240)
        self.scroll.add(self.rows)
        self.popup.add(self.scroll)
        self.set_popover(self.popup)

    def append(self, identity, label, enabled=True):
        self.items.append((identity, label))
        row = Gtk.ListBoxRow()
        row.identity = identity
        row.set_sensitive(enabled)
        row.set_activatable(enabled)
        row.set_selectable(enabled)
        text = Gtk.Label(label=label, xalign=0, margin=10, max_width_chars=60, ellipsize=Pango.EllipsizeMode.END)
        text.set_tooltip_text(label)
        row.add(text)
        self.rows.add(row)
        self.scroll.set_size_request(360, min(320, 40 * len(self.items) + 4))
        self.popup.show_all()
        self.popup.hide()

    def choose(self, _, row):
        if not row.get_sensitive():
            return
        self.set_active_id(row.identity)
        self.popup.popdown()

    def set_active_id(self, identity):
        for index, (key, label) in enumerate(self.items):
            if key == identity:
                changed = self.active_id != identity
                self.active_id = identity
                self.caption.set_text(label)
                self.rows.select_row(self.rows.get_row_at_index(index))
                if changed:
                    self.emit('changed')
                return True
        return False

    def get_active_id(self):
        return self.active_id

    def set_active(self, index):
        if self.items and 0 <= index < len(self.items):
            self.set_active_id(self.items[index][0])
