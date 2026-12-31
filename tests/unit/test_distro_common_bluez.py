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
            conf = pkg / 'etc/bluetooth'
            daemon.parent.mkdir(parents=True)
            mpris.parent.mkdir(parents=True)
            conf.mkdir(parents=True)
            daemon.write_bytes(b'#!/bin/sh\n')
            daemon.chmod(0o755)
            mpris.write_bytes(b'#!/bin/sh\n')
            mpris.chmod(0o755)
            for name in ('main.conf', 'input.conf', 'network.conf'):
                (conf / name).write_text('# cfg\n', encoding='utf-8')
            conf.chmod(0o555)
            try:
                with self.assertRaisesRegex(RuntimeError, '0755'):
                    distro_common.verify_bluez_stage(pkg, 'TestDistro')
                conf.chmod(0o755)
                self.assertEqual(distro_common.verify_bluez_stage(pkg, 'TestDistro'), (daemon, mpris))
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
                    for rel in ('src', 'tools', 'profiles/input', 'profiles/network'):
                        (src / rel).mkdir(parents=True, exist_ok=True)
                    (src / 'src/bluetoothd').write_bytes(b'\x7fELF')
                    (src / 'tools/mpris-proxy').write_bytes(b'\x7fELF')
                    for rel in ('src/main.conf', 'profiles/input/input.conf', 'profiles/network/network.conf',
                                'src/bluetooth.service', 'src/org.bluez.service', 'src/bluetooth.conf'):
                        (src / rel).write_text('ok\n', encoding='utf-8')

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
                )
            finally:
                distro_common.stage_bluez_source = orig_stage
                self.assertEqual(distro_common.BLUEZ_SHA256, orig_sha)

            self.assertEqual(deps_called, [True])
            chroot_cmds = [c for c in calls if c[0] == 'chroot']
            self.assertEqual(len(chroot_cmds), 1)
            shell = chroot_cmds[0][-1]
            self.assertIn('--libexecdir=/usr/libexec/bluetooth', shell)
            self.assertIn('src/bluetoothd tools/mpris-proxy', shell)
            self.assertIn('unit/test-hog', shell)
            self.assertTrue((pkg / 'usr/libexec/bluetooth/bluetoothd').is_file())
            self.assertTrue((pkg / 'usr/bin/mpris-proxy').is_file())
            self.assertEqual((pkg / 'etc/bluetooth').stat().st_mode & 0o777, 0o755)

    def test_ubuntu_and_fedora_builders_wire_bluez_overlay(self):
        ubuntu_src = (ROOT / 'tools/build_ubuntu_rootfs.py').read_text(encoding='utf-8')
        fedora_src = (ROOT / 'tools/build_fedora_rootfs.py').read_text(encoding='utf-8')
        for label, src in (('ubuntu', ubuntu_src), ('fedora', fedora_src)):
            self.assertIn('build_bluez_overlay', src, label)
            self.assertIn("'bluez'", src, label)
        self.assertEqual(ubuntu_src.count('build_ubuntu_bluez('), 3)
        self.assertEqual(fedora_src.count('build_fedora_bluez('), 3)
        fedora_cfg = json.loads((ROOT / 'config/fedora.json').read_text(encoding='utf-8'))
        self.assertEqual(fedora_cfg['overlay_versions']['bluez_version'], '5.88')
        self.assertEqual(fedora_cfg['overlay_versions']['bluez_epoch'], '1')


if __name__ == '__main__':
    unittest.main()
