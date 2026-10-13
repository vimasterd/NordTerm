"""Connect to the disposable xrdp fixture with the real embedded FreeRDP."""
import os
from pathlib import Path
import sys,tempfile,time,subprocess,threading,re
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
root=tempfile.TemporaryDirectory();os.environ['XDG_CONFIG_HOME']=root.name
from nordterm.app import Gtk,GLib,Gdk,Window,Session
from nordterm.auth import credential_key
from nordterm.rdp import Desktop
import nordterm.rdp as rdp_module
original_arguments=rdp_module.arguments
def instrumented_arguments(*args):
 return original_arguments(*args).replace(b'/log-level:WARN',b'/log-level:INFO')
rdp_module.arguments=instrumented_arguments
Desktop.trust=lambda *_:'T'  # Only the fixture's self-signed certificate.
app=Gtk.Application(application_id='io.github.vimasterd.NordTerm.RdpTest');app.register(None)
w=Window(app)
sharing=os.environ.get('NORDTERM_TEST_SHARE','1')=='1'
s=Session('RDP fixture','rdp','127.0.0.1',user='nordtermrdp',port=3399,rdp_printers=sharing,rdp_clipboard=sharing)
w.auth.passwords[credential_key(s)]='NordTerm-fixture-42'
Path('/out/rdp-printers.log').unlink(missing_ok=True)
Path('/tmp/nordterm-rdp-key-test').unlink(missing_ok=True)
os.environ['LD_PRELOAD']='/out/rdp-cups-trace.so'
page=w.open_session(s)
start=time.monotonic();errors=[]
def check():
 try:
  if page.socket.get_plug_window():
   assert page.process and page.process.poll() is None
   cmd=Path('/proc')/str(page.process.pid)/'cmdline'
   assert b'NordTerm-fixture-42' not in cmd.read_bytes()
   print('RDP embedded window attached',page.socket.get_plug_window().get_xid(),flush=True)
   GLib.timeout_add_seconds(3,resources);return False
  if time.monotonic()-start<45 and page.running:return True
  raise AssertionError(page.status.get_text()+'\n'+page.log)
 except Exception as exc:errors.append(exc);finish();return False
def resources():
 try:
  assert page.process and page.process.poll() is None, page.log
  local=Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
  local.set_text('NORDTERM_LOCAL_CLIP',-1)
  xid=str(page.socket.get_plug_window().get_xid())
  subprocess.run(['xdotool','windowfocus',str(w.get_window().get_xid()),'mousemove','--window',xid,'100','100'],check=True)
  # Let GTK deliver enter/focus events; no direct focus or synthetic send to the RDP child.
  GLib.timeout_add(500,keyboard)
 except Exception as exc:errors.append(exc);finish()
 return False
def keyboard():
 try:
  local=Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
  subprocess.run(['xdotool','type','--clearmodifiers','printf NORDTERM_KEYS > /tmp/nordterm-rdp-key-test'],check=True)
  subprocess.run(['xdotool','key','Return'],check=True)
  w.toggle_sidebar()
  assert not w.sidebar.get_visible()
  w.toggle_rdp_fullscreen(page)
  assert not w.toolbar.get_visible() and not w.tabs.get_show_tabs()
  w.toggle_rdp_fullscreen(page)
  assert not w.sidebar.get_visible() and w.tabs.get_show_tabs()
  w.toggle_sidebar()
  assert w.sidebar.get_visible()
  w.resize(1300,850)
  def remote():
   try:
    logs=list(Path('/home/nordtermrdp').glob('.xorgxrdp.*.log'))
    display=':'+max(logs,key=lambda p:p.stat().st_mtime).name.split('.')[2]
    for attempt in range(30):
     resolution=subprocess.check_output(['runuser','-u','nordtermrdp','--','env','DISPLAY='+display,'XAUTHORITY=/home/nordtermrdp/.Xauthority','xrandr','--current'],text=True)
     match=re.search(r'current (\d+) x (\d+)',resolution)
     if match and tuple(map(int,match.groups()))==target_size[0]:break
     time.sleep(.2)
    else:raise AssertionError('Remote resolution did not follow viewport: '+resolution+' expected '+str(target_size))
    print('Remote desktop resolution follows viewport:',target_size[0],flush=True)
    command=['runuser','-u','nordtermrdp','--','env','DISPLAY='+display,'XAUTHORITY=/home/nordtermrdp/.Xauthority','xclip','-selection','clipboard']
    if sharing:
     received=subprocess.check_output(command+['-o'],timeout=10)
     assert received==b'NORDTERM_LOCAL_CLIP',received
    subprocess.run(command+['-i'],input=b'NORDTERM_REMOTE_CLIP',stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5,check=True)
    assert Path('/tmp/nordterm-rdp-key-test').read_text()=='NORDTERM_KEYS'
    def request():
     def got(clipboard,text,data):
      if text!=('NORDTERM_REMOTE_CLIP' if sharing else 'NORDTERM_LOCAL_CLIP'):errors.append(AssertionError(repr(text)))
      else:print('RDP keyboard, resize and clipboard policy passed: sharing='+str(sharing),flush=True)
      finish()
     local.request_text(got,None)
     return False
    GLib.idle_add(request)
   except Exception as exc:
    errors.append(exc);GLib.idle_add(finish)
  target_size=[]
  def resized():
   target_size.append((page.socket.get_allocated_width()//2*2,page.socket.get_allocated_height()//2*2))
   threading.Thread(target=remote,daemon=True).start()
   return False
  GLib.timeout_add(1000,resized)
 except Exception as exc:errors.append(exc);finish()
 return False
def finish():
 if not errors:
  try:
   trace=Path('/out/rdp-printers.log')
   if sharing: assert 'NordTerm-Test-Printer' in trace.read_text()
   else: assert not trace.exists() or not trace.read_text()
   print('CUPS printer policy passed: sharing='+str(sharing),flush=True)
  except Exception as exc: errors.append(exc)
 if not errors and (not page.process or page.process.poll() is not None):
  errors.append(AssertionError('Connection did not remain active: '+page.log))
 Path('/out/rdp-client.log').write_text(page.log)
 pixbuf=Gdk.pixbuf_get_from_window(w.get_window(),0,0,w.get_allocated_width(),w.get_allocated_height())
 pixbuf.savev('/out/rdp-screen.png','png',[],[])
 w.destroy();Gtk.main_quit();return False
GLib.timeout_add(250,check);Gtk.main()
if errors:raise errors[0]
print('RDP: real connection embedded in tab; password absent from process argv')
