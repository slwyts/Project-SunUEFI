"""Official distribution boot splash without changing the shared startup command line."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT / 'tools'))
from desktop import boot_splash

BOOT = (PROJECT / 'linux/userspace/disk-bootstrap').read_text()
RELEASE = json.loads((PROJECT / 'config/release.json').read_text())


class BootSplashTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def plymouth(self, daemon='usr/bin/plymouthd'):
        path = self.root / daemon
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('#!/bin/sh\n')
        path.chmod(0o755)

    def test_each_official_splash_records_its_distribution_option(self):
        expected = {
            'ubuntu-26.10': 'splash',
            'fedora-gnome': 'rhgb',
            'fedora-kde': 'rhgb',
            'debian-gnome': 'splash',
            'debian-kde': 'splash',
            'nyarch-gnome': 'splash',
            'steamos': 'loglevel=3 quiet splash plymouth.ignore-serial-consoles',
        }
        self.assertEqual(boot_splash.SPLASH, expected)
        for image, argument in expected.items():
            with self.subTest(image=image):
                root = self.root / image
                uses_mkinitcpio = image in ('nyarch-gnome', 'steamos')
                boot_splash.configure(root, image, mkinitcpio=uses_mkinitcpio)
                self.assertEqual((root / boot_splash.MARKER).read_text(), argument + '\n')
                cmdline = (root / boot_splash.KERNEL_CMDLINE).read_text().split()
                extra = argument.split()
                self.assertEqual(cmdline[-len(extra):], extra)
                self.assertEqual(cmdline[:2], ['root=LABEL=PIANOROOT', 'rw'])
                self.assertNotIn('rdinit=/pianoinit', cmdline)
                self.assertFalse(any(value.startswith('piano.root=') for value in cmdline))
                self.assertEqual(sum(value.startswith('loglevel=') for value in cmdline), 1)
                dropin = root / boot_splash.MKINITCPIO_DROPIN
                self.assertEqual(dropin.is_file(), uses_mkinitcpio)

    def test_images_without_an_official_splash_are_rejected(self):
        for image in ('arch-kde', 'denial-os'):
            with self.subTest(image=image), self.assertRaisesRegex(ValueError, 'No official boot splash'):
                boot_splash.configure(self.root / image, image)
            self.assertFalse((self.root / image / boot_splash.MARKER).exists())

    def test_installed_command_line_matches_the_boot_package_default(self):
        boot = (PROJECT / 'tools/package/boot.py').read_text()
        self.assertIn("['root=LABEL=PIANOROOT', 'rw', *arguments]", boot)
        arguments = [value for value in RELEASE['kernel']['command_line'].split()
                     if value not in ('ro', 'rw') and
                     not value.startswith(('rdinit=', 'piano.root=', 'root='))]
        expected = ' '.join(dict.fromkeys(['root=LABEL=PIANOROOT', 'rw', *arguments]))
        self.assertEqual(boot_splash.installed_command_line(), expected)
        shared = RELEASE['kernel']['command_line'].split()
        self.assertNotIn('splash', shared)
        self.assertNotIn('rhgb', shared)

    def test_missing_plymouth_or_theme_fails_the_image_build(self):
        with self.assertRaisesRegex(ValueError, 'Plymouth is not installed'):
            boot_splash.require_plymouth(self.root, 'bgrt')
        self.plymouth('usr/sbin/plymouthd')
        with self.assertRaisesRegex(ValueError, 'Plymouth theme is missing: bgrt'):
            boot_splash.require_plymouth(self.root, 'bgrt')
        theme = self.root / 'usr/share/plymouth/themes/bgrt/bgrt.plymouth'
        theme.parent.mkdir(parents=True)
        theme.write_text('[Plymouth Theme]\n')
        boot_splash.require_plymouth(self.root, 'bgrt')

    def test_debian_kde_installs_the_official_plymouth_packages(self):
        catalog = json.loads((PROJECT / 'linux/desktops/catalog.json').read_text())
        added = catalog['debian_sid']['kde']['add']
        for package in ('desktop-base', 'plymouth', 'plymouth-label'):
            self.assertIn(package, added)

    def test_only_nyarch_and_steamos_among_arch_images_configure_the_splash(self):
        source = (PROJECT / 'tools/stage_arch_piano.py').read_text()
        self.assertIn("boot_splash.configure(root, 'nyarch-gnome', mkinitcpio=True)", source)
        self.assertIn("boot_splash.require_plymouth(root, 'holo')", source)
        self.assertIn("boot_splash.configure(root, 'steamos', mkinitcpio=True)", source)
        self.assertEqual(source.count('boot_splash.configure'), 2)
        self.assertIn('themes/nyarch-logo', source)

    def test_steamos_plymouth_recipes_use_official_valve_sources_and_holo_theme(self):
        from build import overlay_packages, overlay_release

        self.assertEqual(
            overlay_packages.STEAMOS_PLYMOUTH_RECIPES,
            ('holo-plymouth-themes', 'plymouth', 'holo-plymouth-config'),
        )
        sources_script = PROJECT / 'tools/package/pkgbuild-sources.sh'
        for name in overlay_packages.STEAMOS_PLYMOUTH_RECIPES:
            folder = PROJECT / 'linux/bsp/steamos' / name
            pkgbuild = folder / 'PKGBUILD'
            text = pkgbuild.read_text()
            with self.subTest(recipe=name):
                result = subprocess.run(
                    ['bash', str(sources_script), str(folder)],
                    capture_output=True, text=True, check=True,
                )
                lines = result.stdout.strip().splitlines()
                self.assertEqual(len(lines), 1)
                url, checksum = lines[0].split('\t')
                self.assertTrue(
                    url.startswith('https://steamdeck-packages.steamos.cloud/archlinux-mirror/sources/holo-main/'),
                    url,
                )
                self.assertRegex(checksum, r'^[0-9a-f]{64}$')
                # Rewriting pkgrel for overlay publication must not alter the source URL.
                rewritten_dir = self.root / ('rewritten-' + name)
                rewritten_dir.mkdir()
                old_env = os.environ.get(overlay_release.ENVIRONMENT)
                os.environ[overlay_release.ENVIRONMENT] = '12345.1'
                try:
                    (rewritten_dir / 'PKGBUILD').write_text(overlay_release.pacman_recipe(text))
                finally:
                    if old_env is None:
                        os.environ.pop(overlay_release.ENVIRONMENT, None)
                    else:
                        os.environ[overlay_release.ENVIRONMENT] = old_env
                rewritten = subprocess.run(
                    ['bash', str(sources_script), str(rewritten_dir)],
                    capture_output=True, text=True, check=True,
                ).stdout.strip()
                self.assertEqual(rewritten, lines[0])
        plymouth_recipe = (PROJECT / 'linux/bsp/steamos/plymouth/PKGBUILD').read_text()
        self.assertIn("arch=('aarch64')", plymouth_recipe)
        self.assertIn('0001-script-Add-System-script-plugin.patch', plymouth_recipe)
        self.assertIn('Theme=holo', plymouth_recipe)
        self.assertIn('adwaita-fonts', plymouth_recipe)
        self.assertNotIn('cantarell-fonts', plymouth_recipe)
        self.assertIn('plymouth-deactivate.service', plymouth_recipe)
        self.assertIn('STEAMOS_PLYMOUTH_RECIPES', (PROJECT / 'tools/build_steamos_rootfs.py').read_text())

    def splash_block(self):
        start = BOOT.index('# Images whose distribution shows a boot splash')
        end = BOOT.index('if [ -f /etc/piano/boot-task-snapshot ]')
        return BOOT[start:end]

    def run_bootstrap(self, marker=None, daemon=None, plymouth_status=0):
        work = Path(tempfile.mkdtemp(dir=self.root))
        sysroot = work / 'sysroot'
        (sysroot / 'etc/sunuefi').mkdir(parents=True)
        if marker is not None:
            (sysroot / 'etc/sunuefi/boot-splash').write_text(marker)
        if daemon is not None:
            path = sysroot / daemon
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('#!/bin/sh\n')
            path.chmod(0o755)
        log = work / 'chroot.log'
        script = work / 'run.sh'
        block = self.splash_block().replace('/sysroot', str(sysroot))
        script.write_text(
            '#!/bin/sh\n'
            'log() { printf "%s\\n" "$*"; }\n'
            'chroot() { printf "%s\\n" "$*" >> "$CHROOT_LOG"; '
            'case "$*" in *plymouthd*) return "$PLYMOUTH_STATUS";; esac; return 0; }\n'
            + block +
            'printf "continued\\n"\n')
        result = subprocess.run(
            ['sh', str(script)],
            env={**os.environ, 'CHROOT_LOG': str(log), 'PLYMOUTH_STATUS': str(plymouth_status)},
            capture_output=True, text=True)
        calls = log.read_text().splitlines() if log.exists() else []
        return result, calls

    def test_bootstrap_starts_the_root_plymouth_with_the_recorded_option(self):
        for option in ('rhgb', 'loglevel=3 quiet splash plymouth.ignore-serial-consoles'):
            with self.subTest(option=option):
                result, calls = self.run_bootstrap(option + '\n', 'usr/bin/plymouthd')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('continued', result.stdout)
                self.assertEqual(len(calls), 2, calls)
                self.assertIn('--kernel-command-line=' + option, calls[0])
                self.assertIn('/usr/bin/plymouthd', calls[0])
                self.assertIn('show-splash', calls[1])

    def test_bootstrap_leaves_images_without_a_marker_unchanged(self):
        result, calls = self.run_bootstrap()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, [])
        self.assertEqual(result.stdout, 'continued\n')

    def test_bootstrap_continues_when_the_splash_cannot_start(self):
        result, calls = self.run_bootstrap('splash\n', 'usr/sbin/plymouthd', plymouth_status=1)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Boot splash could not start', result.stdout)
        self.assertIn('continued', result.stdout)
        self.assertEqual(len(calls), 1)

    def test_bootstrap_continues_when_plymouth_is_missing(self):
        result, calls = self.run_bootstrap('splash\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Boot splash is configured but Plymouth is missing', result.stdout)
        self.assertEqual(calls, [])
        self.assertIn('continued', result.stdout)

    def test_mkinitcpio_dropin_adds_plymouth_after_udev(self):
        hooks = self.root / 'hooks'
        hooks.mkdir()
        (hooks / 'plymouth').write_text('')
        dropin = boot_splash.MKINITCPIO_SPLASH.replace(
            '/usr/lib/initcpio/hooks/plymouth', str(hooks / 'plymouth'))
        script = self.root / 'mkinitcpio.conf'
        script.write_text(
            'HOOKS=(base udev plymouth autodetect modconf block filesystems)\n'
            + dropin +
            'printf "%s\\n" "${HOOKS[*]}"\n')
        result = subprocess.run(['bash', str(script)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'base udev plymouth autodetect modconf block filesystems')


if __name__ == '__main__':
    unittest.main()
