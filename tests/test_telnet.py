import socket
import subprocess
import threading
import unittest
from nordterm.core import Session
from nordterm.telnet_client import Protocol
from nordterm.form_validation import errors

class TelnetTests(unittest.TestCase):
    def test_fragmented_negotiation_and_data(self):
        replies=[]
        p=Protocol(replies.append, lambda:(100,40))
        output=b''.join(p.feed(bytes([b])) for b in b'hello\xff\xfb\x01\xff\xfd\x18\xff\xfa\x18\x01\xff\xf0\xff\xfd\x1f\xff\xfb\x63\r\x00!\xff\xff')
        self.assertEqual(output,b'hello\r!\xff')
        self.assertIn(b'\xff\xfd\x01',replies)
        self.assertIn(b'\xff\xfe\x63',replies)
        self.assertIn(b'\xff\xfa\x18\x00xterm-256color\xff\xf0',replies)
        self.assertIn(b'\xff\xfa\x1f\x00d\x00(\xff\xf0',replies)
        count=len(replies);p.feed(b'\xff\xfb\x01');self.assertEqual(len(replies),count)
        self.assertEqual(p.encode(b'hello\r\xff'),b'hello\r\n\xff\xff')
    def test_real_connection_without_system_telnet(self):
        listener=socket.socket();listener.bind(('127.0.0.1',0));listener.listen()
        received=[]
        def server():
            with listener.accept()[0] as connection:
                connection.settimeout(5)
                connection.sendall(b'\xff\xfb\x01login: ')
                data=b''
                while b'admin\r\n' not in data or b'\xff\xfd\x01' not in data:
                    data+=connection.recv(1024)
                received.append(data)
                connection.sendall(b'WELCOME\r\n')
        thread=threading.Thread(target=server);thread.start()
        command=Session('Test','telnet','127.0.0.1',port=listener.getsockname()[1]).command()
        process=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        try:
            process.stdin.write(b'admin\r');process.stdin.flush()
            process.wait(timeout=10)
            self.assertEqual(process.returncode,0,process.stderr.read())
            self.assertIn(b'WELCOME',process.stdout.read())
            thread.join(5);self.assertFalse(thread.is_alive());self.assertIn(b'admin\r\n',received[0])
        finally:
            if process.poll() is None:process.kill();process.wait()
            for stream in (process.stdin,process.stdout,process.stderr):stream.close()
            listener.close()
    def test_required_fields(self):
        data={'Name':'','Protocol':'ssh','Host / device':'','Port':'0','User':'','SSH gateway':''}
        self.assertEqual(set(errors('New session',data)),{'Name','Host / device','Port'})
        data.update({'Name':'Local','Protocol':'local'})
        self.assertFalse(errors('New session',data))
