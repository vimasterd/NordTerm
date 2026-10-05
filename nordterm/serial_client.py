"""Standalone, dependency-free Linux serial bridge executed by host Python."""
import argparse
import fcntl
import os
import select
import signal
import stat
import sys
import termios
import tty

BAUD_RATES = (50, 75, 110, 134, 150, 200, 300, 600, 1200, 1800, 2400, 4800, 9600,
              19200, 38400, 57600, 115200, 230400, 460800, 500000, 576000, 921600,
              1000000, 1152000, 1500000, 2000000, 2500000, 3000000, 3500000, 4000000)


def attributes(original, baud, data_bits, stop_bits, parity, flow):
    speed = getattr(termios, 'B' + str(baud), None)
    if speed is None or baud not in BAUD_RATES:
        raise ValueError('Unsupported baud rate')
    if data_bits not in (5, 6, 7, 8) or stop_bits not in (1, 2) or parity not in ('none', 'even', 'odd', 'mark', 'space') or flow not in ('none', 'hardware', 'software'):
        raise ValueError('Invalid serial settings')
    result = list(original)
    result[6] = list(original[6])
    result[0] = 0
    result[1] = 0
    result[2] = termios.CLOCAL | termios.CREAD | getattr(termios, 'CS' + str(data_bits))
    result[3] = 0
    result[4] = result[5] = speed
    result[6][termios.VMIN], result[6][termios.VTIME] = 1, 0
    if stop_bits == 2:
        result[2] |= termios.CSTOPB
    if parity != 'none':
        result[2] |= termios.PARENB
        result[0] |= termios.INPCK
        if parity in ('odd', 'mark'):
            result[2] |= termios.PARODD
        if parity in ('mark', 'space'):
            result[2] |= getattr(termios, 'CMSPAR', 0x40000000)
    if flow == 'hardware':
        result[2] |= termios.CRTSCTS
    elif flow == 'software':
        result[0] |= termios.IXON | termios.IXOFF
        result[6][termios.VSTART], result[6][termios.VSTOP] = b'\x11', b'\x13'
    return result


def bridge(device, baud, data_bits, stop_bits, parity, flow):
    fd = os.open(device, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    old_device = old_input = None
    try:
        if not stat.S_ISCHR(os.fstat(fd).st_mode):
            raise ValueError('Not a serial device')
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.ioctl(fd, termios.TIOCEXCL)
        old_device = termios.tcgetattr(fd)
        requested = attributes(old_device, baud, data_bits, stop_bits, parity, flow)
        termios.tcsetattr(fd, termios.TCSANOW, requested)
        actual = termios.tcgetattr(fd)
        mask = termios.CSIZE | termios.CSTOPB | termios.PARENB | termios.PARODD | termios.CRTSCTS | getattr(termios, 'CMSPAR', 0x40000000)
        if actual[2] & mask != requested[2] & mask or actual[4:6] != requested[4:6]:
            raise OSError('The device rejected the selected serial settings')
        if os.isatty(0):
            old_input = termios.tcgetattr(0)
            tty.setraw(0)
        outgoing = bytearray()
        incoming = bytearray()
        while True:
            readable = ([fd] if len(incoming) < 65536 else []) + ([0] if len(outgoing) < 65536 else [])
            writable = ([fd] if outgoing else []) + ([1] if incoming else [])
            ready, write_ready, _ = select.select(readable, writable, [])
            if 0 in ready:
                chunk = os.read(0, 4096)
                if not chunk:
                    break
                outgoing.extend(chunk)
            if fd in ready:
                chunk = os.read(fd, 4096)
                if not chunk:
                    raise OSError('Serial device disconnected')
                incoming.extend(chunk)
            if fd in write_ready:
                try:
                    del outgoing[:os.write(fd, outgoing)]
                except BlockingIOError:
                    pass
            if 1 in write_ready:
                del incoming[:os.write(1, incoming)]
    finally:
        if old_input is not None:
            try:
                termios.tcsetattr(0, termios.TCSANOW, old_input)
            except OSError:
                pass
        if old_device is not None:
            try:
                termios.tcsetattr(fd, termios.TCSANOW, old_device)
                fcntl.ioctl(fd, termios.TIOCNXCL)
            except OSError:
                pass
        os.close(fd)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('device')
    parser.add_argument('--baud', type=int, default=115200)
    parser.add_argument('--data-bits', type=int, default=8)
    parser.add_argument('--stop-bits', type=int, default=1)
    parser.add_argument('--parity', default='none')
    parser.add_argument('--flow', default='none')
    parser.add_argument('--language', default='en')
    args = parser.parse_args()
    def stop(*_):
        raise KeyboardInterrupt
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, stop)
    try:
        print(f'{args.device} · {args.baud} · {args.data_bits}/{args.parity}/{args.stop_bits} · {args.flow}', flush=True)
        bridge(args.device, args.baud, args.data_bits, args.stop_bits, args.parity, args.flow)
    except KeyboardInterrupt:
        pass
    except PermissionError:
        print(('Нет доступа к устройству. Проверьте права вашей учётной записи на ' if args.language == 'ru' else
               'Permission denied. Check your account permissions for ') + args.device, file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(('Ошибка Serial: ' if args.language == 'ru' else 'Serial error: ') + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
