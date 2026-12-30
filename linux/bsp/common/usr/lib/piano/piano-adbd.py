#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Lightweight Linux USB FunctionFS ADB daemon for Project SunUEFI (Piano).

Exposes standard ADB v1 services (shell, exec, sync push/pull/stat/list,
tcp port forwarding, reboot) over /dev/usb-ffs/adb alongside USB NCM.
"""
import argparse
import errno
import fcntl
import os
import pty
import select
import signal
import socket
import struct
import subprocess
import sys
import termios
import threading
import time
from pathlib import Path

# ADB protocol constants
A_SYNC = 0x434E5953
A_CNXN = 0x4E584E43
A_AUTH = 0x48545541
A_OPEN = 0x4E45504F
A_OKAY = 0x59414B4F
A_CLSE = 0x45534C43
A_WRTE = 0x45545257

A_VERSION = 0x01000001
MAX_PAYLOAD = 256 * 1024
SYNC_MAX_DATA = 64 * 1024
ADB_HEADER_FMT = '<6I'
ADB_HEADER_LEN = 24

# Linux FunctionFS v2 constants (include/uapi/linux/usb/functionfs.h)
FUNCTIONFS_DESCRIPTORS_MAGIC_V2 = 3
FUNCTIONFS_STRINGS_MAGIC = 2
FUNCTIONFS_HAS_FS_DESC = 1
FUNCTIONFS_HAS_HS_DESC = 2
FUNCTIONFS_HAS_SS_DESC = 4
FUNCTIONFS_HAS_MS_OS_DESC = 8

USB_DT_INTERFACE = 0x04
USB_DT_ENDPOINT = 0x05
USB_DT_SS_ENDPOINT_COMP = 0x30
USB_ENDPOINT_XFER_BULK = 0x02

ADB_CLASS = 0xFF
ADB_SUBCLASS = 0x42
ADB_PROTOCOL = 0x01


def build_ffs_descriptors():
    """Build FunctionFS v2 FS/HS/SS + WinUSB MS OS descriptors for ADB."""
    intf = struct.pack('<BBBBBBBBB', 9, USB_DT_INTERFACE, 0, 0, 2,
                       ADB_CLASS, ADB_SUBCLASS, ADB_PROTOCOL, 1)
    # Bulk OUT (0x01) and Bulk IN (0x82); kernel assigns physical endpoint numbers.
    fs_out = struct.pack('<BBBBHB', 7, USB_DT_ENDPOINT, 0x01, USB_ENDPOINT_XFER_BULK, 64, 0)
    fs_in = struct.pack('<BBBBHB', 7, USB_DT_ENDPOINT, 0x82, USB_ENDPOINT_XFER_BULK, 64, 0)
    hs_out = struct.pack('<BBBBHB', 7, USB_DT_ENDPOINT, 0x01, USB_ENDPOINT_XFER_BULK, 512, 0)
    hs_in = struct.pack('<BBBBHB', 7, USB_DT_ENDPOINT, 0x82, USB_ENDPOINT_XFER_BULK, 512, 0)
    ss_out = struct.pack('<BBBBHB', 7, USB_DT_ENDPOINT, 0x01, USB_ENDPOINT_XFER_BULK, 1024, 0)
    ss_in = struct.pack('<BBBBHB', 7, USB_DT_ENDPOINT, 0x82, USB_ENDPOINT_XFER_BULK, 1024, 0)
    ss_comp = struct.pack('<BBBBH', 6, USB_DT_SS_ENDPOINT_COMP, 15, 0, 0)

    fs_descs = intf + fs_out + fs_in
    hs_descs = intf + hs_out + hs_in
    ss_descs = intf + ss_out + ss_comp + ss_in + ss_comp

    # MS OS 1.0 Extended Compat ID descriptor (WINUSB) matching linux/usb/functionfs.h:
    # struct usb_os_desc_header (11B): interface(u8), dwLength(le32), bcdVersion(le16=0x0100),
    # wIndex(le16=0x0004), bCount(u8=1), Reserved(u8=0), followed by usb_ext_compat_desc (24B).
    os_compat = struct.pack('<BB8s8s6s', 0, 1, b'WINUSB\x00\x00', b'\x00' * 8, b'\x00' * 6)
    os_compat_hdr = struct.pack('<BIHHBB', 0, 11 + len(os_compat), 0x0100, 0x0004, 1, 0)

    # MS OS 1.0 Extended Properties descriptor (wIndex=0x0005) advertising the
    # standard Android ADB DeviceInterfaceGUIDs so Windows adb.exe discovers the
    # WinUSB-bound interface automatically with zero manual INF installation.
    # Linux FunctionFS passes bPropertyName and bPropertyData as UTF-8 bytes to
    # composite.c fill_ext_prop(), which converts them to UTF-16LE via utf8s_to_utf16s().
    prop_name = b'DeviceInterfaceGUID\x00'
    prop_data = b'{F72FE0D4-CBCB-407D-8814-9ED673D0DD6B}\x00'
    prop_size = 4 + 4 + 2 + len(prop_name) + 4 + len(prop_data)
    os_prop = (struct.pack('<IIH', prop_size, 1, len(prop_name)) + prop_name
               + struct.pack('<I', len(prop_data)) + prop_data)
    os_prop_hdr = struct.pack('<BIHHH', 0, 11 + len(os_prop), 0x0100, 0x0005, 1)

    os_descs = os_compat_hdr + os_compat + os_prop_hdr + os_prop

    flags = (FUNCTIONFS_HAS_FS_DESC | FUNCTIONFS_HAS_HS_DESC
             | FUNCTIONFS_HAS_SS_DESC | FUNCTIONFS_HAS_MS_OS_DESC)
    header = struct.pack('<7I',
                         FUNCTIONFS_DESCRIPTORS_MAGIC_V2,
                         0,  # total length filled below
                         flags,
                         3,  # fs_count
                         3,  # hs_count
                         5,  # ss_count
                         2)  # os_count
    body = fs_descs + hs_descs + ss_descs + os_descs
    total = len(header) + len(body)
    return struct.pack('<7I', FUNCTIONFS_DESCRIPTORS_MAGIC_V2, total, flags, 3, 3, 5, 2) + body


def build_ffs_strings(label=b'ADB Interface'):
    """Build FunctionFS strings table (en-US, 1 interface string)."""
    payload = struct.pack('<H', 0x0409) + label + b'\x00'
    total = 16 + len(payload)
    return struct.pack('<4I', FUNCTIONFS_STRINGS_MAGIC, total, 1, 1) + payload


def adb_checksum(data):
    return sum(data) & 0xFFFFFFFF


def pack_packet(command, arg0, arg1, data=b''):
    header = struct.pack(ADB_HEADER_FMT, command, arg0, arg1, len(data),
                         adb_checksum(data), command ^ 0xFFFFFFFF)
    return header, data


def read_exact(fd, size):
    buf = bytearray()
    while len(buf) < size:
        chunk = os.read(fd, size - len(buf))
        if not chunk:
            raise EOFError('USB endpoint closed')
        buf.extend(chunk)
    return bytes(buf)


def write_all(fd, data):
    view = memoryview(data)
    written = 0
    while written < len(view):
        n = os.write(fd, view[written:])
        if n <= 0:
            raise OSError(errno.EIO, 'Short write to USB endpoint')
        written += n


class FfsTransport:
    """Blocking read/write transport over FunctionFS ep1 (OUT) and ep2 (IN)."""

    def __init__(self, ffs_dir):
        self.ffs_dir = Path(ffs_dir)
        self.ep0 = None
        self.ep_out = None
        self.ep_in = None
        self._write_lock = threading.Lock()

    def setup(self):
        self.ep0 = os.open(str(self.ffs_dir / 'ep0'), os.O_RDWR)
        write_all(self.ep0, build_ffs_descriptors())
        write_all(self.ep0, build_ffs_strings())

    def open_endpoints(self):
        self.close_endpoints()
        self.ep_out = os.open(str(self.ffs_dir / 'ep1'), os.O_RDONLY)
        self.ep_in = os.open(str(self.ffs_dir / 'ep2'), os.O_WRONLY)

    def close_endpoints(self):
        for attr in ('ep_out', 'ep_in'):
            fd = getattr(self, attr)
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
                setattr(self, attr, None)

    def close(self):
        self.close_endpoints()
        if self.ep0 is not None:
            try:
                os.close(self.ep0)
            except OSError:
                pass
            self.ep0 = None

    def read_packet(self):
        header = read_exact(self.ep_out, ADB_HEADER_LEN)
        command, arg0, arg1, length, csum, magic = struct.unpack(ADB_HEADER_FMT, header)
        if magic != (command ^ 0xFFFFFFFF) or length > MAX_PAYLOAD:
            raise ValueError(f'Malformed ADB packet header: cmd={command:#x} len={length}')
        data = read_exact(self.ep_out, length) if length else b''
        return command, arg0, arg1, data

    def write_packet(self, command, arg0, arg1, data=b''):
        header, payload = pack_packet(command, arg0, arg1, data)
        with self._write_lock:
            write_all(self.ep_in, header)
            if payload:
                write_all(self.ep_in, payload)


class LocalStream:
    """Base class for a local ADB stream bound to a remote host stream ID."""

    def __init__(self, server, local_id, remote_id):
        self.server = server
        self.local_id = local_id
        self.remote_id = remote_id
        self.closed = False
        self._lock = threading.Lock()

    def send(self, data):
        if self.closed or not data:
            return
        max_chunk = min(self.server.max_data, MAX_PAYLOAD)
        for off in range(0, len(data), max_chunk):
            if self.closed:
                return
            self.server.send_packet(A_WRTE, self.local_id, self.remote_id,
                                    data[off:off + max_chunk])

    def write_from_host(self, data):
        pass

    def close(self, notify_host=True):
        with self._lock:
            if self.closed:
                return
            self.closed = True
        self.cleanup()
        self.server.drop_stream(self.local_id)
        if notify_host:
            try:
                self.server.send_packet(A_CLSE, self.local_id, self.remote_id)
            except OSError:
                pass

    def cleanup(self):
        pass


class ShellStream(LocalStream):
    """Interactive PTY or non-interactive command execution stream."""

    def __init__(self, server, local_id, remote_id, command, use_pty=True):
        super().__init__(server, local_id, remote_id)
        self.use_pty = use_pty
        self.master_fd = None
        self.proc = None
        self._start(command)

    def _start(self, command):
        shell = '/bin/bash' if os.path.exists('/bin/bash') else '/bin/sh'
        argv = [shell, '-c', command] if command else [shell, '-l']
        env = dict(os.environ)
        env.setdefault('TERM', 'xterm-256color')
        env.setdefault('HOME', '/root')
        env.setdefault('PATH', '/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin')
        if self.use_pty:
            master, slave = pty.openpty()
            self.master_fd = master
            try:
                self.proc = subprocess.Popen(
                    argv, stdin=slave, stdout=slave, stderr=slave,
                    env=env, start_new_session=True, close_fds=True,
                )
            finally:
                os.close(slave)
            threading.Thread(target=self._pump_fd, args=(master,), daemon=True).start()
        else:
            self.proc = subprocess.Popen(
                argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, env=env, start_new_session=True,
            )
            threading.Thread(target=self._pump_pipe, args=(self.proc.stdout,), daemon=True).start()

    def _pump_fd(self, fd):
        try:
            while not self.closed:
                rlist, _, _ = select.select([fd], [], [], 0.25)
                if not rlist:
                    if self.proc.poll() is not None:
                        break
                    continue
                try:
                    data = os.read(fd, 16384)
                except OSError as exc:
                    if exc.errno == errno.EIO:
                        break
                    raise
                if not data:
                    break
                self.send(data)
        except OSError:
            pass
        finally:
            self.close(notify_host=True)

    def _pump_pipe(self, stream):
        try:
            while not self.closed:
                data = stream.read1(16384) if hasattr(stream, 'read1') else stream.read(16384)
                if not data:
                    break
                self.send(data)
        except OSError:
            pass
        finally:
            self.close(notify_host=True)

    def write_from_host(self, data):
        if self.closed or not data:
            return
        try:
            if self.master_fd is not None:
                write_all(self.master_fd, data)
            elif self.proc and self.proc.stdin:
                self.proc.stdin.write(data)
                self.proc.stdin.flush()
        except OSError:
            self.close(notify_host=True)

    def cleanup(self):
        if self.master_fd is not None:
            try:
                os.close(self.master_fd)
            except OSError:
                pass
            self.master_fd = None
        if self.proc is not None:
            if self.proc.stdin:
                try:
                    self.proc.stdin.close()
                except OSError:
                    pass
            if self.proc.poll() is None:
                try:
                    self.proc.terminate()
                    self.proc.wait(timeout=1.0)
                except Exception:
                    try:
                        self.proc.kill()
                    except OSError:
                        pass
            self.proc = None


class TcpStream(LocalStream):
    """TCP loopback forwarding stream (adb forward tcp:X tcp:Y)."""

    def __init__(self, server, local_id, remote_id, port):
        super().__init__(server, local_id, remote_id)
        self.sock = socket.create_connection(('127.0.0.1', port), timeout=5.0)
        self.sock.settimeout(None)
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        try:
            while not self.closed:
                data = self.sock.recv(16384)
                if not data:
                    break
                self.send(data)
        except OSError:
            pass
        finally:
            self.close(notify_host=True)

    def write_from_host(self, data):
        if self.closed or not data:
            return
        try:
            self.sock.sendall(data)
        except OSError:
            self.close(notify_host=True)

    def cleanup(self):
        try:
            self.sock.close()
        except OSError:
            pass


class SyncStream(LocalStream):
    """ADB sync: file transfer service (STAT, LIST, RECV, SEND, QUIT)."""

    def __init__(self, server, local_id, remote_id):
        super().__init__(server, local_id, remote_id)
        self._buf = bytearray()
        self._send_file = None
        self._send_path = None
        self._send_mode = 0o644

    def _fail(self, message):
        msg = message.encode('utf-8', errors='replace')[:256]
        self.send(b'FAIL' + struct.pack('<I', len(msg)) + msg)

    def _okay(self):
        self.send(b'OKAY' + struct.pack('<I', 0))

    def _consume(self, n):
        data = bytes(self._buf[:n])
        del self._buf[:n]
        return data

    def write_from_host(self, data):
        if self.closed:
            return
        self._buf.extend(data)
        self._process()

    def _process(self):
        while not self.closed:
            if self._send_file is not None:
                if len(self._buf) < 8:
                    return
                tag = bytes(self._buf[:4])
                arg = struct.unpack_from('<I', self._buf, 4)[0]
                if tag == b'DATA':
                    if len(self._buf) < 8 + arg:
                        return
                    self._consume(8)
                    chunk = self._consume(arg)
                    try:
                        self._send_file.write(chunk)
                    except OSError as exc:
                        self._abort_send()
                        self._fail(str(exc))
                    continue
                if tag == b'DONE':
                    self._consume(8)
                    mtime = arg
                    path = self._send_path
                    mode = self._send_mode
                    try:
                        self._send_file.close()
                        self._send_file = None
                        self._send_path = None
                        if path:
                            os.chmod(path, mode & 0o7777)
                            if mtime:
                                os.utime(path, (mtime, mtime))
                        self._okay()
                    except OSError as exc:
                        self._fail(str(exc))
                    continue
                self._abort_send()
                self._fail(f'Unexpected sync tag during SEND: {tag!r}')
                return

            if len(self._buf) < 8:
                return
            tag = bytes(self._buf[:4])
            length = struct.unpack_from('<I', self._buf, 4)[0]
            if tag == b'QUIT':
                self._consume(8)
                self.close(notify_host=True)
                return
            if length > 4096:
                self._consume(8)
                self._fail('Path too long')
                return
            if len(self._buf) < 8 + length:
                return
            self._consume(8)
            raw_arg = self._consume(length).decode('utf-8', errors='surrogateescape')
            if tag == b'STAT':
                self._handle_stat(raw_arg)
            elif tag == b'LIST':
                self._handle_list(raw_arg)
            elif tag == b'RECV':
                self._handle_recv(raw_arg)
            elif tag == b'SEND':
                self._handle_send(raw_arg)
            else:
                self._fail(f'Unsupported sync request: {tag!r}')

    def _handle_stat(self, path):
        try:
            st = os.lstat(path)
            self.send(b'STAT' + struct.pack('<III', st.st_mode & 0xFFFFFFFF,
                                            st.st_size & 0xFFFFFFFF,
                                            int(st.st_mtime) & 0xFFFFFFFF))
        except OSError:
            self.send(b'STAT' + struct.pack('<III', 0, 0, 0))

    def _handle_list(self, path):
        try:
            for entry in os.scandir(path):
                try:
                    st = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                name = entry.name.encode('utf-8', errors='surrogateescape')
                self.send(b'DENT' + struct.pack('<IIII', st.st_mode & 0xFFFFFFFF,
                                                st.st_size & 0xFFFFFFFF,
                                                int(st.st_mtime) & 0xFFFFFFFF,
                                                len(name)) + name)
        except OSError:
            pass
        self.send(b'DONE' + struct.pack('<IIII', 0, 0, 0, 0))

    def _handle_recv(self, path):
        try:
            with open(path, 'rb') as fp:
                while not self.closed:
                    chunk = fp.read(SYNC_MAX_DATA)
                    if not chunk:
                        break
                    self.send(b'DATA' + struct.pack('<I', len(chunk)) + chunk)
            self.send(b'DONE' + struct.pack('<I', 0))
        except OSError as exc:
            self._fail(str(exc))

    def _handle_send(self, spec):
        path, mode = spec, 0o644
        if ',' in spec:
            head, tail = spec.rsplit(',', 1)
            try:
                mode = int(tail, 10)
                path = head
            except ValueError:
                pass
        try:
            parent = os.path.dirname(path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            self._send_file = open(path, 'wb')
            self._send_path = path
            self._send_mode = mode
        except OSError as exc:
            self._abort_send()
            self._fail(str(exc))

    def _abort_send(self):
        if self._send_file is not None:
            try:
                self._send_file.close()
            except OSError:
                pass
            self._send_file = None
            self._send_path = None

    def cleanup(self):
        self._abort_send()


class AdbServer:
    """ADB v1 protocol multiplexer over any read_packet/write_packet transport."""

    def __init__(self, transport, banner=None, allow_reboot=True):
        self.transport = transport
        self.banner = banner or (
            b'device::ro.product.name=piano;'
            b'ro.product.model=Xiaomi_Pad_8_Pro;'
            b'ro.product.device=piano\x00'
        )
        self.allow_reboot = allow_reboot
        self.max_data = MAX_PAYLOAD
        self._streams = {}
        self._next_id = 1
        self._lock = threading.Lock()

    def send_packet(self, command, arg0, arg1, data=b''):
        self.transport.write_packet(command, arg0, arg1, data)

    def drop_stream(self, local_id):
        with self._lock:
            self._streams.pop(local_id, None)

    def close_all_streams(self):
        with self._lock:
            streams = list(self._streams.values())
            self._streams.clear()
        for stream in streams:
            stream.close(notify_host=False)

    def _alloc_id(self):
        with self._lock:
            lid = self._next_id
            self._next_id += 1
            return lid

    def handle_packet(self, command, arg0, arg1, data):
        if command == A_CNXN:
            self.max_data = min(arg1 or MAX_PAYLOAD, MAX_PAYLOAD)
            self.close_all_streams()
            self.send_packet(A_CNXN, A_VERSION, self.max_data, self.banner)
            return
        if command == A_OPEN:
            remote_id = arg0
            dest = data.rstrip(b'\x00').decode('utf-8', errors='replace')
            self._open_service(remote_id, dest)
            return
        if command == A_WRTE:
            remote_id, local_id = arg0, arg1
            with self._lock:
                stream = self._streams.get(local_id)
            if stream is not None and not stream.closed:
                stream.write_from_host(data)
                self.send_packet(A_OKAY, local_id, remote_id)
            else:
                self.send_packet(A_CLSE, local_id, remote_id)
            return
        if command == A_CLSE:
            local_id = arg1
            with self._lock:
                stream = self._streams.get(local_id)
            if stream is not None:
                stream.close(notify_host=False)
            return
        if command == A_OKAY:
            return

    def _open_service(self, remote_id, dest):
        local_id = self._alloc_id()
        stream = None
        try:
            if dest == 'sync:':
                stream = SyncStream(self, local_id, remote_id)
            elif dest.startswith('shell:'):
                cmd = dest[6:]
                stream = ShellStream(self, local_id, remote_id, cmd, use_pty=(cmd == ''))
            elif dest.startswith('exec:'):
                stream = ShellStream(self, local_id, remote_id, dest[5:], use_pty=False)
            elif dest.startswith('tcp:'):
                port = int(dest[4:])
                if not (1 <= port <= 65535):
                    raise ValueError('Invalid TCP port')
                stream = TcpStream(self, local_id, remote_id, port)
            elif dest.startswith('reboot:'):
                target = dest[7:]
                self.send_packet(A_OKAY, local_id, remote_id)
                self.send_packet(A_CLSE, local_id, remote_id)
                if self.allow_reboot:
                    self._trigger_reboot(target)
                return
            else:
                self.send_packet(A_CLSE, 0, remote_id)
                return
        except Exception:
            self.send_packet(A_CLSE, 0, remote_id)
            return
        with self._lock:
            self._streams[local_id] = stream
        self.send_packet(A_OKAY, local_id, remote_id)

    @staticmethod
    def _trigger_reboot(target):
        if target == 'bootloader':
            cmd = ['systemctl', 'reboot', '--firmware-setup']
        else:
            cmd = ['systemctl', 'reboot']
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def serve_forever(self):
        while True:
            command, arg0, arg1, data = self.transport.read_packet()
            self.handle_packet(command, arg0, arg1, data)


def run_daemon(ffs_dir, ready_file=None):
    stop = False

    def handle_signal(_sig, _frame):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)

    transport = FfsTransport(ffs_dir)
    transport.setup()
    if ready_file:
        Path(ready_file).write_text('ready\n')
    server = AdbServer(transport)
    try:
        while not stop:
            try:
                transport.open_endpoints()
                server.serve_forever()
            except (EOFError, OSError, ValueError):
                server.close_all_streams()
                transport.close_endpoints()
                if not stop:
                    time.sleep(0.3)
    finally:
        server.close_all_streams()
        transport.close()
        if ready_file:
            Path(ready_file).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ffs', default='/dev/usb-ffs/adb',
                        help='Mounted FunctionFS directory')
    parser.add_argument('--ready-file',
                        help='Optional file created once FunctionFS descriptors are written')
    args = parser.parse_args()
    run_daemon(args.ffs, args.ready_file)


if __name__ == '__main__':
    main()
