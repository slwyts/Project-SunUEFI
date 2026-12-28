"""Verify Ubuntu 26.10 (stonking) policy, APT sources, planning, and repo isolation."""
from functools import partial
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tools/repo'))
import build_ubuntu_rootfs as ubuntu
import publish as repo_publish


class UbuntuRootfsTests(unittest.TestCase):
    def test_package_download_can_read_the_guest_account_and_log_other_commands(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / 'build.log'
            run = partial(ubuntu._run, log=log)
            result = run(['getent', 'passwd', str(os.getuid())], capture_output=True, text=True)
            self.assertEqual(int(result.stdout.split(':')[2]), os.getuid())
            self.assertNotIn(result.stdout, log.read_text())
            run(['cat'], input_text='package output\n')
            self.assertIn('package output\n', log.read_text())

    def test_policy_selects_full_ubuntu_26_10_desktop_and_signed_sources(self):
        cfg = ubuntu.policy(ROOT)
        self.assertEqual(cfg['suite'], 'stonking')
        self.assertEqual(cfg['version'], '26.10')
        self.assertEqual(cfg['apt_repository']['name'], 'apt-ubuntu')
        self.assertEqual(cfg['apt_repository']['suite'], 'stonking')
        pkgs = set(cfg['desktop_packages'])
        self.assertTrue({
            'ubuntu-desktop', 'language-pack-zh-hans', 'language-pack-gnome-zh-hans',
            'fonts-noto-cjk', 'ibus-libpinyin', 'flatpak', 'gnome-software-plugin-flatpak',
            'epiphany-browser', 'tuned-ppd', 'fprintd', 'snapd', 'initramfs-tools',
        } <= pkgs)
        # Snap-transition stubs are excluded during chroot install without removing snapd.
        args = ubuntu.desktop_install_args(cfg)
        self.assertIn('--install-recommends', args)
        self.assertIn('ubuntu-desktop', args)
        self.assertIn('firefox-', args)
        self.assertIn('thunderbird-', args)
        self.assertIn('snapd', args)

    def test_sources_deb822_uses_signed_ports_and_isolated_apt_ubuntu_suite(self):
        cfg = ubuntu.policy(ROOT)
        src = ubuntu.ubuntu_sources_deb822(cfg)
        self.assertIn('URIs: https://ports.ubuntu.com/ubuntu-ports', src)
        self.assertIn('Suites: stonking stonking-updates stonking-security', src)
        self.assertIn('Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg', src)
        sun = ubuntu.sunuefi_ubuntu_sources(cfg)
        self.assertIn('URIs: https://sunuefi-repo.okassets.uk/apt-ubuntu', sun)
        self.assertIn('Suites: stonking', sun)
        self.assertIn('Signed-By: /usr/share/keyrings/sunuefi-archive-keyring.gpg', sun)
        self.assertEqual(repo_publish.APT_REPOSITORIES['apt-ubuntu'], 'stonking')

    def test_plan_dry_runs_both_packages_only_and_full_image_modes(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for rel in ('config', 'artifacts/kernels/release', 'build/kernel-worktrees/release-kernel',
                        'vendor/firmware/piano-touch', 'upstream/piano-sensors-current/piano-sensors'):
                (root / rel).mkdir(parents=True)
            (root / 'config/ubuntu.json').write_bytes((ROOT / 'config/ubuntu.json').read_bytes())
            (root / 'config/release.json').write_bytes((ROOT / 'config/release.json').read_bytes())
            (root / 'artifacts/kernels/release/manifest.json').write_text('{}')
            (root / 'build/kernel-worktrees/release-kernel/Makefile').write_text('x')
            (root / 'vendor/firmware/piano-touch/manifest.json').write_text('{}')

            pkg_out = root / 'artifacts/packages/overlays/ubuntu-26.10'
            rec_pkg = ubuntu.plan(
                root / 'artifacts/kernels/release',
                root / 'build/kernel-worktrees/release-kernel',
                root / 'build/distros/ubuntu-26.10-piano',
                root=root,
                packages_only=pkg_out,
            )
            self.assertEqual(rec_pkg['missing_inputs'], [])
            self.assertEqual(Path(rec_pkg['output']), root / 'build/distros/overlays/ubuntu-26.10')

            manifest = root / 'ubuntu-ov.json'
            manifest.write_text(json.dumps({
                'schema_version': 1, 'target': 'ubuntu-26.10', 'repo': 'apt-ubuntu',
                'packages': {'mesa_1_arm64.deb': {'name': 'mesa', 'version': '1', 'architecture': 'arm64', 'sha256': '0' * 64}},
            }))
            rec_img = ubuntu.plan(
                root / 'artifacts/kernels/release',
                root / 'build/kernel-worktrees/release-kernel',
                root / 'build/distros/ubuntu-26.10-piano',
                root=root,
                published_packages=manifest,
            )
            self.assertEqual(rec_img['missing_inputs'], [])
            self.assertEqual(rec_img['suite'], 'stonking')



    def test_bootstrap_uses_sha512_debootstrap_and_mirror_list(self):
        cfg = ubuntu.policy(ROOT)
        self.assertEqual(cfg['mirrors'][0], cfg['mirror'])
        self.assertGreaterEqual(len(cfg['mirrors']), 3)
        self.assertTrue((ROOT / 'vendor/debootstrap/functions').is_file())
        self.assertIn('SHA512:', (ROOT / 'vendor/debootstrap/functions').read_text())
        self.assertTrue((ROOT / 'vendor/debootstrap/scripts/debian-common').is_file())
        sources = ubuntu.ubuntu_sources_deb822(cfg)
        for mirror in cfg['mirrors']:
            self.assertIn(mirror, sources)

    def test_vendored_gutsy_mounts_proc_before_rust_coreutils_true(self):
        gutsy = (ROOT / 'vendor/debootstrap/scripts/gutsy').read_text()
        second_stage = gutsy.split('second_stage_install () {', 1)[1]
        self.assertLess(second_stage.index('\tsetup_proc\n'), second_stage.index('\tin_target /bin/true\n'))
        source = (ROOT / 'tools/build_ubuntu_rootfs.py').read_text()
        self.assertIn("vendored / 'scripts' / configured_script.name", source)
        self.assertIn("rootfs / 'debootstrap/debootstrap.log'", source)


UBUNTU_TOD_CONTROL = """Source: libfprint
Maintainer: Ubuntu Developers <ubuntu-devel-discuss@lists.ubuntu.com>
Build-Depends: debhelper-compat (= 13), meson

Package: libfprint-2-2
Architecture: any
Depends: ${misc:Depends}, ${shlibs:Depends}
Description: shared libraries

Package: libfprint-2-dev
Architecture: any
Depends: libfprint-2-2 (= ${binary:Version}),
         ${misc:Depends}
Description: development headers

Package: libfprint-2-tod1
Architecture: any
Depends: ${misc:Depends}, ${shlibs:Depends}
Description: TOD drivers shared libraries

Package: libfprint-2-tod-dev
Architecture: any
Depends: libfprint-2-tod1 (= ${binary:Version}),
         libfprint-2-dev (= ${binary:Version})
Description: TOD development headers

Package: libfprint-2-tests
Architecture: any
Depends: libfprint-2-2 (= ${binary:Version})
Description: installed tests
"""


class UbuntuLibfprintTodTests(unittest.TestCase):
    """Ubuntu's libfprint is the downstream TOD fork; SunUEFI builds upstream libfprint."""

    def _recipe(self, folder, control=UBUNTU_TOD_CONTROL):
        src = Path(folder) / 'libfprint-src'
        (src / 'debian').mkdir(parents=True)
        (src / 'libfprint').mkdir()
        (src / 'debian/control').write_text(control)
        (src / 'debian/libfprint-2-2.install').write_text(
            'usr/lib/${DEB_HOST_MULTIARCH}/libfprint-[0-9].so.*\n')
        (src / 'debian/libfprint-2-2.symbols').write_text(
            'libfprint-2.so.2 libfprint-2-2 #MINVER#\n'
            ' fp_context_new@LIBFPRINT_2.0.0 1:1.90.1\n'
            ' fp_device_get_type@LIBFPRINT_2.0.0 1:1.90.1\n'
            ' fp_device_type_get_type@LIBFPRINT_2.0.0 1:1.90.1\n'
            ' fp_sdcp_device_get_type@LIBFPRINT_2.0.0 1:1.95.0+tod1\n')
        (src / 'debian/libfprint-2-tod1.install').write_text(
            'usr/lib/${DEB_HOST_MULTIARCH}/libfprint-[0-9]-tod.so.*\n')
        (src / 'debian/libfprint-2-tod1.symbols').write_text(
            'libfprint-2-tod.so.1 libfprint-2-tod1 #MINVER#\n')
        (src / 'debian/libfprint-2-tod-dev.install').write_text(
            'usr/include/libfprint-[0-9]/tod-[0-9]/*\n')
        (src / 'debian/rules').write_text(
            '#!/usr/bin/make -f\nexport DPKG_GENSYMBOLS_CHECK_LEVEL = 2\n%:\n\tdh $@\n')
        (src / 'libfprint/fp-context.c').write_text('FpContext *fp_context_new (void);\n')
        (src / 'libfprint/fp-device.h').write_text(
            'G_DECLARE_DERIVABLE_TYPE (FpDevice, fp_device, FP, DEVICE, GObject)\n'
            'typedef enum {\n  FP_DEVICE_TYPE_USB,\n} FpDeviceType;\n')
        return src

    def test_ubuntu_libfprint_recipe_drops_tod_packages_and_tod_only_symbols(self):
        with tempfile.TemporaryDirectory() as folder:
            src = self._recipe(folder)
            result = ubuntu.adapt_ubuntu_libfprint_recipe(src)
            self.assertEqual(result['removed_packages'], ['libfprint-2-tod-dev', 'libfprint-2-tod1'])
            self.assertEqual(result['dropped_symbols'], ['fp_sdcp_device_get_type'])
            debian = src / 'debian'
            control = (debian / 'control').read_text()
            packages = [line.split(':', 1)[1].strip() for line in control.splitlines()
                        if line.startswith('Package:')]
            self.assertEqual(packages, ['libfprint-2-2', 'libfprint-2-dev', 'libfprint-2-tests'])
            self.assertNotIn('tod', control)
            self.assertIn('Maintainer: Ubuntu Developers', control)
            self.assertEqual(sorted(p.name for p in debian.glob('*tod*')), [])
            symbols = (debian / 'libfprint-2-2.symbols').read_text()
            for kept in ('fp_context_new@', 'fp_device_get_type@', 'fp_device_type_get_type@'):
                self.assertIn(kept, symbols)
            self.assertNotIn('fp_sdcp_device_get_type', symbols)
            self.assertTrue((debian / 'libfprint-2-2.install').is_file())
            # Idempotent: a second pass changes nothing.
            before = {p.name: p.read_bytes() for p in debian.iterdir() if p.is_file()}
            self.assertEqual(ubuntu.adapt_ubuntu_libfprint_recipe(src),
                             {'removed_packages': [], 'dropped_symbols': []})
            self.assertEqual(before, {p.name: p.read_bytes() for p in debian.iterdir() if p.is_file()})

    def test_ubuntu_libfprint_recipe_without_tod_is_left_alone(self):
        plain = UBUNTU_TOD_CONTROL.split('\n\nPackage: libfprint-2-tod1')[0] + (
            '\n\nPackage: libfprint-2-tests\nArchitecture: any\nDescription: installed tests\n')
        with tempfile.TemporaryDirectory() as folder:
            src = self._recipe(folder, plain)
            for name in ('libfprint-2-tod1.install', 'libfprint-2-tod1.symbols',
                         'libfprint-2-tod-dev.install'):
                (src / 'debian' / name).unlink()
            (src / 'debian/libfprint-2-2.symbols').write_text(
                'libfprint-2.so.2 libfprint-2-2 #MINVER#\n fp_context_new@LIBFPRINT_2.0.0 1:1.90.1\n')
            before = (src / 'debian/control').read_text()
            self.assertEqual(ubuntu.adapt_ubuntu_libfprint_recipe(src)['removed_packages'], [])
            self.assertEqual((src / 'debian/control').read_text(), before)

    def test_ubuntu_fingerprint_build_adapts_recipe_before_packaging(self):
        import inspect
        source = inspect.getsource(ubuntu.build_ubuntu_fingerprint)
        self.assertIn('adapt_ubuntu_libfprint_recipe(src)', source)
        self.assertLess(source.index("shutil.copytree(stage / 'recipe/debian', src / 'debian')"),
                        source.index('adapt_ubuntu_libfprint_recipe(src)'))
        self.assertLess(source.index('adapt_ubuntu_libfprint_recipe(src)'),
                        source.index('dpkg-buildpackage'))
        # Never pin or downgrade the distro libfprint to dodge the TOD packaging.
        self.assertIn('apt-get source --download-only libfprint', source)
        self.assertNotIn('snapshot.debian.org', source)


    def test_guest_apt_command_never_double_prepends_apt_get(self):
        import ast
        cfg = ubuntu.policy(ROOT)
        args = ubuntu.desktop_install_args(cfg)
        self.assertEqual(args[0], 'install')
        self.assertNotIn('apt-get', args)
        cmd = ubuntu.guest_apt_command('/tmp/rootfs', args)
        self.assertEqual(cmd.count('apt-get'), 1)
        self.assertEqual(cmd[cmd.index('apt-get') + 9], 'install')
        with self.assertRaisesRegex(ValueError, 'leading apt-get'):
            ubuntu.guest_apt_command('/tmp/rootfs', ['apt-get', 'install', '-y', 'curl'])
        with self.assertRaisesRegex(ValueError, 'leading apt-get'):
            ubuntu.guest_apt_command('/tmp/rootfs', [])
        tree = ast.parse((ROOT / 'tools/build_ubuntu_rootfs.py').read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == '_guest_apt':
                if len(node.args) >= 2 and isinstance(node.args[1], (ast.List, ast.Tuple)) and node.args[1].elts:
                    first = node.args[1].elts[0]
                    if isinstance(first, ast.Constant):
                        self.assertNotEqual(first.value, 'apt-get',
                                            f'_guest_apt at line {node.lineno} must not prepend apt-get')


if __name__ == '__main__':
    unittest.main()
