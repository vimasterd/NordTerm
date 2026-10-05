"""Real TCP Telnet fixture through the VTE session and packaged host helper."""
import os,socket,threading,tempfile,time,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
root=tempfile.TemporaryDirectory();os.environ['XDG_CONFIG_HOME']=root.name
from nordterm.app import Gtk,GLib,Window,Session,terminal_text
listener=socket.socket();listener.bind(('127.0.0.1',0));listener.listen()
errors=[];received=[]
def serve():
 try:
  with listener.accept()[0] as connection:
   connection.settimeout(10);connection.sendall(b'\xff\xfb\x01login: ')
   data=b''
   while b'admin\r\n' not in data:data+=connection.recv(1024)
   received.append(data);connection.sendall(b'WELCOME_TELNET\r\n')
 except Exception as exc:errors.append(exc)
 finally:listener.close()
threading.Thread(target=serve,daemon=True).start()
app=Gtk.Application(application_id='io.github.vimasterd.NordTerm.TelnetTest');app.register(None)
w=Window(app)
page=w.open_session(Session('Telnet','telnet','127.0.0.1',port=listener.getsockname()[1]));state=w.terminals[page]
start=time.monotonic();sent=[False]
def check():
 text=terminal_text(state['term'])
 if 'login:' in text and not sent[0]:
  state['term'].feed_child(b'admin\r');sent[0]=True
 if 'WELCOME_TELNET' in text:
  assert received and not errors,errors
  print('Telnet VTE: negotiation, login input and server output passed')
 elif time.monotonic()-start<15:
  return True
 else:errors.append(AssertionError(text))
 w.destroy();Gtk.main_quit();return False
GLib.timeout_add(100,check);Gtk.main()
if errors:raise errors[0]
