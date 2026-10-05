"""Small standalone Telnet terminal: RFC 854, TTYPE and NAWS negotiation."""
import os
import select
import signal
import socket
import struct
import sys
import termios
import tty

IAC, DONT, DO, WONT, WILL, SB, SE = 255, 254, 253, 252, 251, 250, 240
BINARY, ECHO, SGA, TTYPE, NAWS = 0, 1, 3, 24, 31

class Protocol:
    def __init__(self, send, size=lambda: (80, 24)):
        self.send, self.size = send, size
        self.local, self.remote = set(), set()
        self.state, self.command, self.sub = 'data', None, bytearray()
        self.cr = False

    def resize(self):
        if NAWS in self.local:
            cols, rows = self.size()
            self.send(bytes([IAC, SB, NAWS]) + struct.pack('!HH', min(cols, 65535), min(rows, 65535)).replace(b'\xff', b'\xff\xff') + bytes([IAC, SE]))

    def negotiate(self, command, option):
        local = command in (DO, DONT)
        enabled = self.local if local else self.remote
        accept = option in ((BINARY, SGA, TTYPE, NAWS) if local else (BINARY, ECHO, SGA))
        positive, negative = (WILL, WONT) if local else (DO, DONT)
        if command in (DO, WILL):
            if accept and option not in enabled:
                enabled.add(option)
                self.send(bytes([IAC, positive, option]))
                if local and option == NAWS:
                    self.resize()
            elif not accept:
                self.send(bytes([IAC, negative, option]))
        elif option in enabled:
            enabled.remove(option)
            self.send(bytes([IAC, negative, option]))

    def feed(self, data):
        output = bytearray()
        for byte in data:
            if self.state == 'data':
                if byte == IAC:
                    self.state = 'iac'
                else:
                    if not (self.cr and byte == 0 and BINARY not in self.remote):
                        output.append(byte)
                    self.cr = byte == 13
            elif self.state == 'iac':
                if byte == IAC:
                    output.append(byte); self.state = 'data'; self.cr = False
                elif byte in (DO, DONT, WILL, WONT):
                    self.command = byte; self.state = 'option'
                elif byte == SB:
                    self.sub.clear(); self.state = 'sub'
                else:
                    self.state = 'data'
            elif self.state == 'option':
                self.negotiate(self.command, byte); self.state = 'data'
            elif self.state == 'sub':
                if byte == IAC:
                    self.state = 'sub_iac'
                elif len(self.sub) < 4096:
                    self.sub.append(byte)
            elif self.state == 'sub_iac':
                if byte == SE:
                    if self.sub == bytes([TTYPE, 1]) and TTYPE in self.local:
                        self.send(bytes([IAC, SB, TTYPE, 0]) + b'xterm-256color' + bytes([IAC, SE]))
                    self.state = 'data'
                else:
                    if byte == IAC and len(self.sub) < 4096:
                        self.sub.append(byte)
                    self.state = 'sub'
        return bytes(output)

    def encode(self, data):
        if BINARY not in self.local:
            data = data.replace(b'\r\n', b'\n').replace(b'\r', b'\n').replace(b'\n', b'\r\n')
        return data.replace(b'\xff', b'\xff\xff')


def main():
    saved = None
    def stop(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGHUP, stop)
    try:
        with socket.create_connection((sys.argv[1].strip('[]'), int(sys.argv[2])), timeout=15) as connection:
            connection.settimeout(15)
            def size():
                try:
                    return os.get_terminal_size(0)
                except OSError:
                    return (80, 24)
            protocol = Protocol(connection.sendall, size)
            resized = [False]
            signal.signal(signal.SIGWINCH, lambda *_: resized.__setitem__(0, True))
            if os.isatty(0):
                saved = termios.tcgetattr(0)
                tty.setraw(0)
            while True:
                if resized[0]:
                    resized[0] = False; protocol.resize()
                ready, _, _ = select.select([connection, 0], [], [], 1)
                if connection in ready:
                    data = connection.recv(65536)
                    if not data:
                        break
                    sys.stdout.buffer.write(protocol.feed(data)); sys.stdout.buffer.flush()
                if 0 in ready:
                    data = os.read(0, 4096)
                    if not data:
                        break
                    connection.sendall(protocol.encode(data))
                    if ECHO not in protocol.remote:
                        sys.stdout.buffer.write(data.replace(b'\r', b'\r\n')); sys.stdout.buffer.flush()
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError) as exc:
        print('\r\nTelnet: ' + str(exc), file=sys.stderr)
        return 1
    finally:
        if saved is not None:
            try:
                termios.tcsetattr(0, termios.TCSANOW, saved)
            except OSError:
                pass
    return 0

if __name__ == '__main__':
    sys.exit(main())
