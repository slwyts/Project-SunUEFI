"""Unit tests for the Linux USB FunctionFS ADB daemon (piano-adbd.py)."""
import importlib.util
from pathlib import Path
import queue
import socket
import struct
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    'piano_adbd', ROOT / 'linux/bsp/common/usr/lib/piano/piano-adbd.py'
)
adbd = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(adbd)


class MemoryTransport:
    def __init__(self):
        self.out_q = queue.Queue()

    def write_packet(self, command, arg0, arg1, data=b''):
        self.out_q.put((command, arg0, arg1, data))

    def recv(self, timeout=3.0):
        return self.out_q.get(timeout=timeout)


class PianoAdbdTests(unittest.TestCase):
    def test_functionfs_v2_descriptors_and_strings_match_kernel_uapi(self):
        desc = adbd.build_ffs_descriptors()
        magic, length, flags, fs_cnt, hs_cnt, ss_cnt, os_cnt = struct.unpack_from('<7I', desc, 0)
        self.assertEqual(magic, adbd.FUNCTIONFS_DESCRIPTORS_MAGIC_V2)
        self.assertEqual(length, len(desc))
        self.assertEqual(flags, 1 | 2 | 4 | 8)
        self.assertEqual((fs_cnt, hs_cnt, ss_cnt, os_cnt), (3, 3, 5, 2))
        # Verify MS OS Extended Compat ID descriptor (wIndex=0x0004) followed by
        # Extended Properties descriptor (wIndex=0x0005, DeviceInterfaceGUID).
        # Linux FunctionFS expects UTF-8 strings and converts to UTF-16LE in composite.c.
        prop_name = b'DeviceInterfaceGUID\x00'
        prop_data = b'{F72FE0D4-CBCB-407D-8814-9ED673D0DD6B}\x00'
        prop_len = 11 + 10 + len(prop_name) + 4 + len(prop_data)
        os_off = len(desc) - 35 - prop_len
        intf, dw_len, bcd, w_idx, count, res = struct.unpack_from('<BIHHBB', desc, os_off)
        self.assertEqual((intf, dw_len, bcd, w_idx, count, res), (0, 35, 0x0100, 0x0004, 1, 0))
        self.assertEqual(desc[os_off + 11 + 2:os_off + 11 + 10], b'WINUSB\x00\x00')
        p_off = os_off + 35
        p_intf, p_dw_len, p_bcd, p_w_idx, p_cnt = struct.unpack_from('<BIHHH', desc, p_off)
        self.assertEqual((p_intf, p_dw_len, p_bcd, p_w_idx, p_cnt), (0, prop_len, 0x0100, 0x0005, 1))
        p_size, p_type, p_name_len = struct.unpack_from('<IIH', desc, p_off + 11)
        self.assertEqual((p_size, p_type, p_name_len), (prop_len - 11, 1, len(prop_name)))
        self.assertIn(prop_name, desc[p_off + 11:])
        self.assertIn(prop_data, desc[p_off + 11:])

        strings = adbd.build_ffs_strings()
        smagic, slen, scount, lcount = struct.unpack_from('<4I', strings, 0)
        self.assertEqual((smagic, slen, scount, lcount),
                         (adbd.FUNCTIONFS_STRINGS_MAGIC, len(strings), 1, 1))
        lang = struct.unpack_from('<H', strings, 16)[0]
        self.assertEqual(lang, 0x0409)
        self.assertIn(b'ADB Interface\x00', strings[18:])

    def test_cnxn_and_exec_command(self):
        tr = MemoryTransport()
        srv = adbd.AdbServer(tr, allow_reboot=False)
        srv.handle_packet(adbd.A_CNXN, adbd.A_VERSION, 65536, b'host::\x00')
        cmd, ver, maxdata, banner = tr.recv()
        self.assertEqual((cmd, ver, maxdata), (adbd.A_CNXN, adbd.A_VERSION, 65536))
        self.assertIn(b'ro.product.device=piano', banner)

        srv.handle_packet(adbd.A_OPEN, 7, 0, b'exec:printf hello-piano\x00')
        cmd, lid, rid, _ = tr.recv()
        self.assertEqual((cmd, rid), (adbd.A_OKAY, 7))
        collected = bytearray()
        while True:
            cmd, a0, a1, data = tr.recv()
            if cmd == adbd.A_WRTE:
                collected.extend(data)
            elif cmd == adbd.A_CLSE:
                break
        self.assertEqual(bytes(collected), b'hello-piano')

    def test_sync_send_stat_list_and_recv(self):
        tr = MemoryTransport()
        srv = adbd.AdbServer(tr, allow_reboot=False)
        srv.handle_packet(adbd.A_CNXN, adbd.A_VERSION, 65536, b'host::\x00')
        tr.recv()

        srv.handle_packet(adbd.A_OPEN, 11, 0, b'sync:\x00')
        cmd, lid, rid, _ = tr.recv()
        self.assertEqual((cmd, rid), (adbd.A_OKAY, 11))

        def send_sync(payload):
            srv.handle_packet(adbd.A_WRTE, 11, lid, payload)
            # Drain replies until the A_OKAY for this A_WRTE arrives.
            out = bytearray()
            while True:
                c, _, _, d = tr.recv()
                if c == adbd.A_WRTE:
                    out.extend(d)
                elif c == adbd.A_OKAY:
                    break
            return bytes(out)

        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'sub' / 'hello.bin'
            spec = f'{target},420'.encode()  # 0o644 = 420
            payload = b'SunUEFI ADB Sync Test!' * 500
            reply = send_sync(
                b'SEND' + struct.pack('<I', len(spec)) + spec
                + b'DATA' + struct.pack('<I', len(payload)) + payload
                + b'DONE' + struct.pack('<I', 1700000000)
            )
            self.assertEqual(reply, b'OKAY\x00\x00\x00\x00')
            self.assertEqual(target.read_bytes(), payload)

            raw_path = str(target).encode()
            stat_reply = send_sync(b'STAT' + struct.pack('<I', len(raw_path)) + raw_path)
            self.assertEqual(stat_reply[:4], b'STAT')
            mode, size, mtime = struct.unpack_from('<III', stat_reply, 4)
            self.assertEqual((mode & 0o777, size, mtime), (0o644, len(payload), 1700000000))

            recv_reply = send_sync(b'RECV' + struct.pack('<I', len(raw_path)) + raw_path)
            self.assertEqual(recv_reply[:4], b'DATA')
            rlen = struct.unpack_from('<I', recv_reply, 4)[0]
            self.assertEqual(recv_reply[8:8 + rlen], payload)
            self.assertEqual(recv_reply[8 + rlen:16 + rlen], b'DONE\x00\x00\x00\x00')

            dir_bytes = str(target.parent).encode()
            list_reply = send_sync(b'LIST' + struct.pack('<I', len(dir_bytes)) + dir_bytes)
            self.assertIn(b'hello.bin', list_reply)
            self.assertTrue(list_reply.endswith(b'DONE' + b'\x00' * 16))

        srv.handle_packet(adbd.A_CLSE, 11, lid, b'')

    def test_tcp_port_forwarding(self):
        echo = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        echo.bind(('127.0.0.1', 0))
        port = echo.getsockname()[1]
        echo.listen(1)

        def serve_one():
            conn, _ = echo.accept()
            data = conn.recv(64)
            conn.sendall(b'ECHO:' + data)
            conn.close()
            echo.close()

        t = threading.Thread(target=serve_one, daemon=True)
        t.start()

        tr = MemoryTransport()
        srv = adbd.AdbServer(tr, allow_reboot=False)
        srv.handle_packet(adbd.A_OPEN, 21, 0, f'tcp:{port}\x00'.encode())
        cmd, lid, rid, _ = tr.recv()
        self.assertEqual((cmd, rid), (adbd.A_OKAY, 21))
        srv.handle_packet(adbd.A_WRTE, 21, lid, b'ping')
        got = bytearray()
        while True:
            cmd, _, _, d = tr.recv()
            if cmd == adbd.A_WRTE:
                got.extend(d)
            elif cmd == adbd.A_CLSE:
                break
        self.assertEqual(bytes(got), b'ECHO:ping')
        t.join(timeout=2)


if __name__ == '__main__':
    unittest.main()
