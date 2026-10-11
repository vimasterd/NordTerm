"""Certificate trust requires an explicit UI response; cancellation never accepts."""
import os,tempfile,threading,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
root=tempfile.TemporaryDirectory();os.environ['XDG_CONFIG_HOME']=root.name
from nordterm.app import Gtk,GLib,Window,Session
import nordterm.rdp as rdp
rdp.client_path=lambda:Path('/bin/true')
app=Gtk.Application(application_id='io.github.vimasterd.NordTerm.CertificateTest');app.register(None)
w=Window(app);page=rdp.Desktop(w,Session('Cert','rdp','test.invalid',user='alice',port=3389))
w.desktops.add(page);w.add_tab(page,'Certificate test')
answers=[];stage=[0];errors=[]
def ask():
 answers.append(page.trust(page.generation,'Fixture certificate\nThumbprint: AA:BB'))
 GLib.idle_add(lambda:(Gtk.main_quit(),False)[1])
def respond():
 dialog=page.dialog
 if not dialog:return True
 try:
  if stage[0]==0:
   remember=next(c for c in dialog.get_message_area().get_children() if isinstance(c,Gtk.CheckButton))
   assert not remember.get_active()
   dialog.response(Gtk.ResponseType.OK)
  else:dialog.response(Gtk.ResponseType.CANCEL)
 except Exception as exc:
  errors.append(exc);dialog.response(Gtk.ResponseType.CANCEL)
 return False
for i in range(2):
 stage[0]=i;threading.Thread(target=ask,daemon=True).start();GLib.timeout_add(100,respond);Gtk.main()
assert not errors,errors
assert answers==['T','N'],answers
w.destroy()
print('RDP certificate: explicit temporary trust and cancellation passed')
