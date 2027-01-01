"""Unit tests for the shared BlueZ 5.88 Focus Pen overlay builder."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from build import distro_common


class DistroCommonBluezTests(unittest.TestCase):
    def test_pinned_constants_and_series_targets(self):
        self.assertEqual(distro_common.BLUEZ_VERSION, '5.88')
        self.assertEqual(len(distro_common.BLUEZ_SHA256), 64)
        self.assertIn('bluez-5.88.tar.xz', distro_common.BLUEZ_URL)
        series = json.loads((ROOT / distro_common.BLUEZ_SERIES_RELPATH).read_text(encoding='utf-8'))
        for target in ('debian-gnome', 'debian-kde', 'ubuntu-26.10', 'fedora-gnome',
                       'fedora-kde', 'nyarch-gnome', 'arch-kde', 'denial-os'):
            self.assertIn(target, series['targets'])
        files = [entry['file'] for entry in series['patches']]
        self.assertEqual(files, [
            '0001-hog-read-uncached-pnp-id.patch',
            '0002-mpris-proxy-handle-signals-in-main-loop.patch',
        ])

    def test_stage_bluez_source_rejects_sha_mismatch(self):
        with tempfile.TemporaryDirectory(prefix='bluez-sha-') as tmp:
            td = Path(tmp)
            archive = td / 'bluez-5.88.tar.xz'
            archive.write_bytes(b'not-the-tarball')
            with self.assertRaisesRegex(ValueError, 'SHA256 mismatch'):
                distro_common.stage_bluez_source(
                    archive, td / 'stage',
                    series_path=ROOT / distro_common.BLUEZ_SERIES_RELPATH,
                    run=lambda cmd: subprocess.run(cmd, check=True),
                )

    def test_verify_bluez_stage_enforces_0755_etc_bluetooth(self):
        with tempfile.TemporaryDirectory(prefix='bluez-stage-') as tmp:
            pkg = Path(tmp) / 'pkg'
            daemon = pkg / 'usr/libexec/bluetooth/bluetoothd'
            mpris = pkg / 'usr/bin/mpris-proxy'
            ctl = pkg / 'usr/bin/bluetoothctl'
            btmon = pkg / 'usr/bin/btmon'
            conf = pkg / 'etc/bluetooth'
            for binary in (daemon, mpris, ctl, btmon):
                binary.parent.mkdir(parents=True, exist_ok=True)
                binary.write_bytes(b'#!/bin/sh\n')
                binary.chmod(0o755)
            conf.mkdir(parents=True)
            for name in ('main.conf', 'input.conf', 'network.conf'):
                (conf / name).write_text('# cfg\n', encoding='utf-8')
            conf.chmod(0o555)
            try:
                with self.assertRaisesRegex(RuntimeError, '0755'):
                    distro_common.verify_bluez_stage(pkg, 'TestDistro')
                conf.chmod(0o755)
                self.assertEqual(distro_common.verify_bluez_stage(pkg, 'TestDistro'), (daemon, mpris))
                with self.assertRaisesRegex(RuntimeError, 'obexd'):
                    distro_common.verify_bluez_stage(pkg, 'TestDistro', full_stack=True,
                                                     libdir_relpath='usr/lib64')
                for extra in (
                    pkg / 'usr/libexec/bluetooth/obexd',
                    pkg / 'usr/lib/cups/backend/bluetooth',
                    pkg / 'usr/lib/udev/hid2hci',
                ):
                    extra.parent.mkdir(parents=True, exist_ok=True)
                    extra.write_bytes(b'#!/bin/sh\n')
                    extra.chmod(0o755)
                lib = pkg / 'usr/lib64/libbluetooth.so.3.19.15'
                lib.parent.mkdir(parents=True, exist_ok=True)
                lib.write_bytes(b'\x7fELF')
                self.assertEqual(
                    distro_common.verify_bluez_stage(pkg, 'TestDistro', full_stack=True,
                                                     libdir_relpath='usr/lib64'),
                    (daemon, mpris),
                )
                service = pkg / 'usr/lib/systemd/system/bluetooth.service'
                service.parent.mkdir(parents=True, exist_ok=True)
                service.write_text('ExecStart=/usr/libexec/bluetooth/bluetooth/bluetoothd\n',
                                   encoding='utf-8')
                with self.assertRaisesRegex(RuntimeError, 'bluetooth.service'):
                    distro_common.verify_bluez_stage(pkg, 'TestDistro', full_stack=True,
                                                     libdir_relpath='usr/lib64')
                service.write_text('ExecStart=/usr/libexec/bluetooth/bluetoothd\n',
                                   encoding='utf-8')
                self.assertEqual(
                    distro_common.verify_bluez_stage(pkg, 'TestDistro', full_stack=True,
                                                     libdir_relpath='usr/lib64'),
                    (daemon, mpris),
                )
            finally:
                conf.chmod(0o755)

    def test_build_bluez_overlay_invokes_configure_tests_and_stages(self):
        with tempfile.TemporaryDirectory(prefix='bluez-build-') as tmp:
            td = Path(tmp)
            rootfs = td / 'rootfs'
            stage = rootfs / 'tmp/bluez-build/src'
            pkg = rootfs / 'tmp/bluez-build/pkg'
            archive = td / 'bluez-5.88.tar.xz'
            archive.write_bytes(b'fake-archive')
            fake_sha = hashlib.sha256(b'fake-archive').hexdigest()
            calls = []
            deps_called = []

            def fake_run(cmd):
                calls.append(cmd)
                if cmd[0] == 'tar':
                    src = stage / 'bluez-5.88'
                    for rel in ('src', 'tools', 'client', 'monitor', 'profiles/input', 'profiles/network'):
                        (src / rel).mkdir(parents=True, exist_ok=True)
                    for bin_rel in ('src/bluetoothd', 'tools/mpris-proxy',
                                    'client/bluetoothctl', 'monitor/btmon'):
                        (src / bin_rel).write_bytes(b'\x7fELF')
                    for rel in ('src/main.conf', 'profiles/input/input.conf', 'profiles/network/network.conf',
                                'tools/mpris-proxy.service',
                                'src/org.bluez.service', 'src/bluetooth.conf'):
                        (src / rel).write_text('ok\n', encoding='utf-8')
                    (src / 'src/bluetooth.service').write_text(
                        'ExecStart=/usr/libexec/bluetooth/bluetoothd\n', encoding='utf-8')

            orig_sha = distro_common.BLUEZ_SHA256
            orig_stage = distro_common.stage_bluez_source

            def patched_stage(arch, sd, *, series_path, run):
                return orig_stage(arch, sd, series_path=series_path, run=run, expected_sha256=fake_sha)

            distro_common.stage_bluez_source = patched_stage
            try:
                distro_common.build_bluez_overlay(
                    rootfs, stage, pkg,
                    distro_label='Ubuntu',
                    libexecdir='/usr/libexec/bluetooth',
                    install_deps=lambda: deps_called.append(True),
                    run=fake_run,
                    archive=archive,
                    series_path=ROOT / distro_common.BLUEZ_SERIES_RELPATH,
                    run_tests=True,
                    libdir='/usr/lib/aarch64-linux-gnu',
                )
            finally:
                distro_common.stage_bluez_source = orig_stage
                self.assertEqual(distro_common.BLUEZ_SHA256, orig_sha)

            self.assertEqual(deps_called, [True])
            chroot_cmds = [c for c in calls if c[0] == 'chroot']
            self.assertEqual(len(chroot_cmds), 1)
            shell = chroot_cmds[0][-1]
            self.assertIn('--libexecdir=/usr/libexec ', shell)
            self.assertNotIn('--libexecdir=/usr/libexec/bluetooth', shell)
            self.assertIn('--libdir=/usr/lib/aarch64-linux-gnu', shell)
            self.assertIn('--enable-client', shell)
            self.assertIn('--enable-monitor', shell)
            self.assertIn('src/bluetoothd tools/mpris-proxy client/bluetoothctl monitor/btmon', shell)
            self.assertIn('unit/test-hog', shell)
            for rel in ('usr/libexec/bluetooth/bluetoothd', 'usr/bin/mpris-proxy',
                        'usr/bin/bluetoothctl', 'usr/bin/btmon',
                        'usr/lib/systemd/user/mpris-proxy.service'):
                self.assertTrue((pkg / rel).is_file(), rel)
            self.assertEqual((pkg / 'etc/bluetooth').stat().st_mode & 0o777, 0o755)

    def test_build_bluez_overlay_full_stack_relocates_cups_and_strips_dev(self):
        with tempfile.TemporaryDirectory(prefix='bluez-full-') as tmp:
            td = Path(tmp)
            rootfs = td / 'rootfs'
            stage = rootfs / 'tmp/fedora-bluez/src'
            pkg = rootfs / 'tmp/fedora-bluez/pkg'
            archive = td / 'bluez-5.88.tar.xz'
            archive.write_bytes(b'fake-archive')
            fake_sha = hashlib.sha256(b'fake-archive').hexdigest()
            calls = []

            def fake_run(cmd):
                calls.append(cmd)
                if cmd[0] == 'tar':
                    src = stage / 'bluez-5.88'
                    for rel in ('src', 'tools', 'profiles/input', 'profiles/network'):
                        (src / rel).mkdir(parents=True, exist_ok=True)
                    for rel in ('src/main.conf', 'profiles/input/input.conf', 'profiles/network/network.conf',
                                'tools/mpris-proxy.service',
                                'src/org.bluez.service', 'src/bluetooth.conf'):
                        (src / rel).write_text('ok\n', encoding='utf-8')
                    (src / 'src/bluetooth.service').write_text(
                        'ExecStart=/usr/libexec/bluetooth/bluetoothd\n', encoding='utf-8')
                elif cmd[0] == 'chroot':
                    for bin_rel in (
                        'usr/libexec/bluetooth/bluetoothd',
                        'usr/libexec/bluetooth/obexd',
                        'usr/bin/mpris-proxy',
                        'usr/bin/bluetoothctl',
                        'usr/bin/btmon',
                        'usr/lib64/cups/backend/bluetooth',
                        'usr/lib/udev/hid2hci',
                    ):
                        path = pkg / bin_rel
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_bytes(b'\x7fELF')
                        path.chmod(0o755)
                    lib = pkg / 'usr/lib64/libbluetooth.so.3.19.15'
                    lib.parent.mkdir(parents=True, exist_ok=True)
                    lib.write_bytes(b'\x7fELF')
                    (pkg / 'usr/lib64/libbluetooth.so.3').symlink_to('libbluetooth.so.3.19.15')
                    (pkg / 'usr/lib64/libbluetooth.so').symlink_to('libbluetooth.so.3.19.15')
                    (pkg / 'usr/lib64/libbluetooth.la').write_text('la\n', encoding='utf-8')
                    (pkg / 'usr/lib64/libbluetooth.a').write_bytes(b'a')
                    (pkg / 'usr/lib64/pkgconfig').mkdir(parents=True, exist_ok=True)
                    (pkg / 'usr/lib64/pkgconfig/bluez.pc').write_text('pc\n', encoding='utf-8')
                    (pkg / 'usr/include/bluetooth').mkdir(parents=True, exist_ok=True)
                    (pkg / 'usr/include/bluetooth/bluetooth.h').write_text('h\n', encoding='utf-8')

            orig_stage = distro_common.stage_bluez_source
            distro_common.stage_bluez_source = (
                lambda arch, sd, *, series_path, run: orig_stage(
                    arch, sd, series_path=series_path, run=run, expected_sha256=fake_sha)
            )
            try:
                distro_common.build_bluez_overlay(
                    rootfs, stage, pkg,
                    distro_label='Fedora',
                    libexecdir='/usr/libexec/bluetooth',
                    install_deps=lambda: None,
                    run=fake_run,
                    archive=archive,
                    series_path=ROOT / distro_common.BLUEZ_SERIES_RELPATH,
                    run_tests=True,
                    full_stack=True,
                    libdir='/usr/lib64',
                )
            finally:
                distro_common.stage_bluez_source = orig_stage

            shell = [c for c in calls if c[0] == 'chroot'][0][-1]
            self.assertIn('--libexecdir=/usr/libexec ', shell)
            self.assertNotIn('--libexecdir=/usr/libexec/bluetooth', shell)
            for flag in ('--enable-library', '--enable-client', '--enable-monitor', '--enable-tools',
                         '--enable-obex', '--enable-cups', '--enable-hid2hci',
                         '--with-udevdir=/usr/lib/udev', 'DESTDIR=/tmp/fedora-bluez/pkg make install'):
                self.assertIn(flag, shell)
            self.assertTrue((pkg / 'usr/lib/cups/backend/bluetooth').is_file())
            self.assertFalse((pkg / 'usr/lib64/cups').exists())
            self.assertFalse((pkg / 'usr/include').exists())
            self.assertFalse((pkg / 'usr/lib64/pkgconfig').exists())
            self.assertFalse((pkg / 'usr/lib64/libbluetooth.so').exists())
            self.assertFalse((pkg / 'usr/lib64/libbluetooth.la').exists())
            self.assertFalse((pkg / 'usr/lib64/libbluetooth.a').exists())
            self.assertTrue((pkg / 'usr/lib64/libbluetooth.so.3.19.15').is_file())
            self.assertTrue((pkg / 'usr/lib64/libbluetooth.so.3').is_symlink())
            self.assertEqual((pkg / 'etc/bluetooth').stat().st_mode & 0o777, 0o755)

    def test_ubuntu_and_fedora_builders_wire_bluez_overlay(self):
        ubuntu_src = (ROOT / 'tools/build_ubuntu_rootfs.py').read_text(encoding='utf-8')
        fedora_src = (ROOT / 'tools/build_fedora_rootfs.py').read_text(encoding='utf-8')
        for label, src in (('ubuntu', ubuntu_src), ('fedora', fedora_src)):
            self.assertIn('build_bluez_overlay', src, label)
            self.assertIn("'bluez'", src, label)
        self.assertEqual(ubuntu_src.count('build_ubuntu_bluez('), 3)
        self.assertEqual(fedora_src.count('build_fedora_bluez('), 3)
        self.assertIn('full_stack=True', fedora_src)
        self.assertIn('conflicts=bluez_replace_bounds', fedora_src)
        self.assertIn('obsoletes=bluez_replace_bounds', fedora_src)
        for subpkg in ('bluez-libs', 'bluez-obexd', 'bluez-cups', 'bluez-hid2hci'):
            self.assertIn(f"'{subpkg}'", fedora_src)
        fedora_cfg = json.loads((ROOT / 'config/fedora.json').read_text(encoding='utf-8'))
        self.assertEqual(fedora_cfg['overlay_versions']['bluez_version'], '5.88')
        self.assertEqual(fedora_cfg['overlay_versions']['bluez_epoch'], '1')


if __name__ == '__main__':
    unittest.main()
