import os
from pathlib import Path
import pty
import select
import subprocess
import tempfile
import termios
import time
import unittest
from nordterm.core import Session, Store
from nordterm.serial_client import attributes

class SerialTests(unittest.TestCase):
    def test_settings_roundtrip_and_command(self):
        profile = Session('UART', 'serial', '/dev/ttyUSB0', baud=57600, data_bits=7, stop_bits=2, parity='even', flow_control='hardware')
        with tempfile.TemporaryDirectory() as root:
            store = Store(root)
            store.save([profile])
            self.assertEqual(store.load()[0], profile)
        command = profile.command()
        for pair in [('--baud','57600'),('--data-bits','7'),('--stop-bits','2'),('--parity','even'),('--flow','hardware')]:
            self.assertEqual(command[command.index(pair[0]) + 1], pair[1])
        with self.assertRaises(ValueError):
            Session(protocol='serial', host='/dev/ttyUSB0', data_bits=9).command()

    def test_line_parameters(self):
        master, slave = pty.openpty()
        try:
            original = termios.tcgetattr(slave)
            result = attributes(original, 57600, 7, 2, 'even', 'hardware')
            self.assertEqual(result[2] & termios.CSIZE, termios.CS7)
            self.assertTrue(result[2] & termios.PARENB)
            self.assertFalse(result[2] & termios.PARODD)
            self.assertTrue(result[2] & termios.CSTOPB)
            self.assertTrue(result[2] & termios.CRTSCTS)
            self.assertEqual(result[4:6], [termios.B57600] * 2)
            software = attributes(original, 9600, 8, 1, 'none', 'software')
            self.assertTrue(software[0] & termios.IXON)
            self.assertTrue(software[0] & termios.IXOFF)
            self.assertFalse(software[2] & termios.CRTSCTS)
        finally:
            os.close(master); os.close(slave)

    def test_virtual_serial_bidirectional_and_restore(self):
        master, slave = pty.openpty()
        original = termios.tcgetattr(slave)
        profile = Session('PTY device', 'serial', os.ttyname(slave), baud=9600)
        process = subprocess.Popen(profile.command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        def read_until(fd, marker):
            data = bytearray()
            deadline = time.monotonic() + 5
            while marker not in data and time.monotonic() < deadline:
                if select.select([fd], [], [], .2)[0]:
                    chunk = os.read(fd, 4096)
                    if not chunk: break
                    data.extend(chunk)
            self.assertIn(marker, data)
        try:
            read_until(process.stdout.fileno(), b'9600')
            deadline = time.monotonic() + 5
            while termios.tcgetattr(slave)[4] != termios.B9600 and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertEqual(termios.tcgetattr(slave)[4], termios.B9600)
            process.stdin.write(b'FROM_TERMINAL\r\x03'); process.stdin.flush()
            read_until(master, b'FROM_TERMINAL\r\x03')
            os.write(master, b'FROM_DEVICE\r\n')
            read_until(process.stdout.fileno(), b'FROM_DEVICE\r\n')
            process.terminate(); process.wait(timeout=5)
            self.assertEqual(termios.tcgetattr(slave), original)
        finally:
            if process.poll() is None: process.kill(); process.wait()
            process.stdin.close(); process.stdout.close(); process.stderr.close()
            os.close(master); os.close(slave)
