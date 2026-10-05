"""Internal session drag and drop, persisted independently of filtering."""
from gi.repository import Gtk, Gdk

TARGET = 'application/x-nordterm-session'

def move(window, source_uid, target_uid, after):
    original = window.sessions[:]
    source = next((s for s in original if s.uid == source_uid), None)
    target = next((s for s in original if s.uid == target_uid), None)
    if source is None or target is None or source is target:
        return False
    updated = [s for s in original if s is not source]
    updated.insert(updated.index(target) + int(after), source)
    window.sessions = updated
    try:
        window.persist()
    except (OSError, ValueError) as exc:
        window.sessions = original
        window.error(exc)
        return False
    window.refresh()
    for row in window.session_list.get_children():
        if row.session.uid == source_uid:
            window.session_list.select_row(row)
    return True

def configure_list(window):
    view = window.session_list
    gesture = Gtk.GestureDrag.new(view)
    gesture.set_button(1)
    gesture.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
    window.session_drag = gesture
    state = {}
    def begin(_, x, y):
        row = view.get_row_at_y(int(y))
        state.clear()
        state.update(source=row.session.uid if row else None, x=x, y=y, moved=False, target=None)
    def update(g, dx, dy):
        if not state.get('source') or (not state['moved'] and abs(dx)+abs(dy)<8):
            return
        state['moved'] = True
        g.set_state(Gtk.EventSequenceState.CLAIMED)
        target = view.get_row_at_y(int(state['y']+dy))
        if state.get('target'):
            state['target'].get_style_context().remove_class('drag-target')
        state['target'] = target
        if target:
            target.get_style_context().add_class('drag-target')
    def end(g, dx, dy):
        target = state.get('target')
        if target:
            target.get_style_context().remove_class('drag-target')
        if not state.get('moved'):
            return
        if target is None and view.get_children():
            target = view.get_children()[0 if state['y']+dy<0 else -1]
        if target:
            move(window, state['source'], target.session.uid,
                 state['y']+dy >= target.get_allocation().y+target.get_allocated_height()/2)
        state.clear()
    gesture.connect('drag-begin', begin)
    gesture.connect('drag-update', update)
    gesture.connect('drag-end', end)
    css = Gtk.CssProvider()
    css.load_from_data(b'row.drag-target { box-shadow: inset 0 -2px #81a1c1; background-color: alpha(#81a1c1,0.15); }')
    Gtk.StyleContext.add_provider_for_screen(view.get_screen(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
