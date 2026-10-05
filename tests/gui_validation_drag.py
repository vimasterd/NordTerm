import os
from pathlib import Path
import sys,tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
root=tempfile.TemporaryDirectory();os.environ['XDG_CONFIG_HOME']=root.name
from nordterm.app import Gtk,GLib,Window,Session
from nordterm.session_drag import move
app=Gtk.Application(application_id='io.github.vimasterd.NordTerm.ValidationTest');app.register(None)
w=Window(app);failures=[];stage=[0];opened=[]
w.open_session=lambda s:opened.append(s)
def drive():
 try:
  d=next(d for d in Gtk.Window.list_toplevels() if isinstance(d,Gtk.Dialog) and d.get_visible())
  grid=d.get_content_area().get_children()[0]
  entries=[c for c in grid.get_children() if isinstance(c,Gtk.Entry)]
  name=next(c for c in entries if grid.child_get_property(c,'top-attach')==0)
  host=next(c for c in grid.get_children() if isinstance(c,Gtk.Box)).get_children()[0]
  if stage[0]==0:
   assert not name.get_style_context().has_class('invalid-field')
   host.set_text('127.0.0.1');d.response(Gtk.ResponseType.OK);stage[0]=1
  else:
   assert name.get_style_context().has_class('invalid-field')
   assert host.get_text()=='127.0.0.1' and d.get_visible()
   name.set_text('Test');d.response(Gtk.ResponseType.OK);return False
 except Exception as exc:
  failures.append(exc)
  for d in Gtk.Window.list_toplevels():
   if isinstance(d,Gtk.Dialog):d.response(Gtk.ResponseType.CANCEL)
  return False
 return True
GLib.timeout_add(150,drive)
w.new_session()
assert not failures,failures
assert opened and w.sessions[0].name=='Test'
w.sessions=[Session('Alpha'),Session('Beta'),Session('Gamma')];w.persist();w.refresh()
a,b,c=w.sessions
assert move(w,c.uid,a.uid,False)
assert [s.name for s in w.store.load()]==['Gamma','Alpha','Beta']
w.refresh('Alpha');assert move(w,b.uid,a.uid,False)
assert [s.name for s in w.store.load()]==['Gamma','Beta','Alpha']
assert len(w.session_list.get_children())==1
w.destroy()
print('Validation stays inline after OK; session order persists with filtering')
