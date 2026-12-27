"""Check signed-archive sid recipe selection without installing packages."""
from pathlib import Path
import shutil
import sys
import subprocess
import tempfile
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from build import debian_snapshot
import prepare_debian_desktop as desktop
from desktop.power_migration import RETIRED_OVERLAY


class PrepareDebianDesktopTests(unittest.TestCase):
    def test_release_kde_replaces_only_generated_qt_scaling_with_output_scaling(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            sessions = root / 'usr/share/wayland-sessions'
            sessions.mkdir(parents=True)
            (sessions / 'plasma.desktop').write_text('[Desktop Entry]\n')
            generated = []
            for home in ('etc/skel', 'home/piano'):
                scale = root / home / '.config/plasma-workspace/env/sunuefi-scale.sh'
                scale.parent.mkdir(parents=True)
                scale.write_text('export QT_SCALE_FACTOR="${QT_SCALE_FACTOR:-2}"\n')
                generated.append(scale)
            custom = generated[1].with_name('user-scale.sh')
            custom.write_text('export QT_SCALE_FACTOR=1.5\n')
            desktop.configure(root, Mock())
            self.assertTrue(all(not path.exists() for path in generated))
            self.assertEqual(custom.read_text(), 'export QT_SCALE_FACTOR=1.5\n')
            self.assertIn('Session=plasma.desktop', (root / 'etc/sddm.conf.d/10-sunuefi.conf').read_text())
            greeter = (root / 'etc/sddm.conf.d/20-native-wayland.conf').read_text()
            self.assertIn('DisplayServer=wayland', greeter)
            self.assertIn('Current=breeze', greeter)
            self.assertTrue((root / 'home/piano/.config/kwinoutputconfig.json').is_file())

    def public_recipe(self, folder):
        source = ROOT / 'upstream/debian-piano-current'
        script = source / 'scripts/build-rootfs.sh'
        if not script.is_file():
            self.skipTest('Pinned Debian source not fetched')
        public = folder / 'public'
        (public / 'scripts').mkdir(parents=True)
        shutil.copy2(script, public / 'scripts/build-rootfs.sh')
        shutil.copytree(source / 'rootfs', public / 'rootfs', symlinks=True)
        return public

    def test_kde_uses_its_native_input_method_with_xwayland_fallback(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            session = root / 'usr/share/wayland-sessions/plasma.desktop'
            session.parent.mkdir(parents=True)
            session.touch()
            autostart = root / 'etc/xdg/autostart/sunuefi-fcitx5.desktop'
            autostart.parent.mkdir(parents=True)
            autostart.touch()

            desktop.configure(root, Mock())

            kwin = (root / 'home/piano/.config/kwinrc').read_text().splitlines()
            self.assertIn('InputMethod=/usr/share/applications/org.fcitx.Fcitx5.desktop', kwin)
            self.assertFalse(autostart.exists())
            settings = (root / 'etc/environment.d/60-sunuefi-input-method.conf').read_text().splitlines()
            self.assertCountEqual(settings, [
                'QT_IM_MODULES=wayland;fcitx', 'QT_IM_MODULE=fcitx', 'XMODIFIERS=@im=fcitx',
            ])

    def test_kde_selects_its_packages_without_copying_packaged_profiles(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            public = self.public_recipe(folder)
            packages = ['chromium', 'pipewire-audio', 'gnome-shell', 'tuned', 'tuned-ppd']
            (public / 'rootfs/packages.txt').write_text('\n'.join(packages) + '\n')
            relative = 'usr/lib/tuned/profiles/piano-balanced/tuned.conf'
            profile = public / 'rootfs/overlay' / relative
            profile.parent.mkdir(parents=True, exist_ok=True)
            profile.write_text('upstream configuration\n')

            archive = debian_snapshot.load_debian_config()
            recipe = desktop.prepare(public, folder / 'derived', 'kde', archive)
            selected = (recipe / 'rootfs/packages.txt').read_text().splitlines()
            self.assertNotIn('gnome-shell', selected)
            self.assertTrue({'tuned', 'tuned-ppd'}.issubset(selected))
            self.assertTrue({'kde-standard', 'kinfocenter', 'sddm-theme-breeze'}.issubset(selected))
            self.assertNotIn('gnome-snapshot', selected)
            self.assertIn('powerdevil', selected)
            self.assertIn('pipewire-audio', selected)
            self.assertIn('fcitx5-frontend-gtk4', selected)
            self.assertIn('xdg-desktop-portal-gtk', selected)
            self.assertFalse((recipe / 'rootfs/overlay' / relative).exists())
            gnome = desktop.prepare(public, folder / 'gnome-derived', 'gnome', archive)
            self.assertFalse((gnome / 'rootfs/overlay' / relative).exists())
            self.assertEqual((public / 'rootfs/packages.txt').read_text().splitlines(), packages)
            self.assertEqual(profile.read_text(), 'upstream configuration\n')

    def test_desktops_derive_sid_without_a_stable_abi_or_mesa_pin(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            public = self.public_recipe(folder)
            original = (public / 'scripts/build-rootfs.sh').read_bytes()
            (public / 'rootfs/packages.txt').write_text(
                'gnome-shell\ngnome-terminal\ngnome-system-monitor\n'
                'pipewire-audio\nlibavcodec61\nfirefox-esr\nqbootctl\n')
            archive = debian_snapshot.load_debian_config()
            for name in desktop.DESKTOPS:
                recipe = desktop.prepare(public, folder / name, name, archive)
                script = recipe / 'scripts/build-rootfs.sh'
                text = script.read_text()
                self.assertNotIn('trixie', text)
                self.assertNotIn('MESA_DIR', text)
                self.assertIn('apt-get install -y --install-recommends "${PKGS[@]}"', text)
                subprocess.run(['bash', '-n', script], check=True)
                invalid = subprocess.run(['bash', script, '--suite', 'trixie'], capture_output=True, text=True)
                self.assertNotEqual(invalid.returncode, 0)
                self.assertIn('supports sid only', invalid.stderr)
                # Stop before any privileged operations while exercising the actual desktop selection.
                trace = subprocess.run(['bash', '-x', script, '--suite', 'sid', '--desktop', name,
                                        '--mirror', archive.mirror], capture_output=True, text=True)
                self.assertIn('--output is required', trace.stderr)
                self.assertIn('DISPLAY_MANAGER=' + ('gdm3' if name == 'gnome' else 'sddm'), trace.stderr)
                selected = (recipe / 'rootfs/packages.txt').read_text().splitlines()
                self.assertTrue({'chromium', 'ffmpeg', 'mesa-vulkan-drivers'}.issubset(selected))
                self.assertEqual('gnome-snapshot' in selected, name != 'kde')
                self.assertEqual('gnome' in selected, name == 'gnome')
                self.assertTrue({'gnome-terminal', 'gnome-system-monitor'}.isdisjoint(selected))
                self.assertTrue({'libavcodec61', 'qbootctl', 'firefox-esr'}.isdisjoint(selected))
                self.assertEqual(selected.count('pipewire-audio'), 1)
                self.assertFalse((recipe / 'rootfs/packages-backports.txt').exists())
            self.assertEqual((public / 'scripts/build-rootfs.sh').read_bytes(), original)

    def test_both_recipes_leave_packaged_files_and_service_activation_to_the_package(self):
        public = ROOT / 'upstream/debian-piano-current'
        upstream = public / 'rootfs/overlay'
        if not upstream.is_dir():
            self.skipTest('Pinned Debian source not fetched')
        packaged = desktop.packaged_overlay_paths()
        excluded = packaged | RETIRED_OVERLAY
        upstream_paths = {name for name in packaged
                          if (upstream / name).is_file() or (upstream / name).is_symlink()}
        self.assertTrue(upstream_paths)
        self.assertTrue(any((upstream / path).is_symlink() for path in upstream_paths))
        with tempfile.TemporaryDirectory() as folder:
            for name in ('gnome', 'kde'):
                recipe = desktop.prepare(public, Path(folder) / name, name, debian_snapshot.load_debian_config())
                for relative in excluded:
                    path = recipe / 'rootfs/overlay' / relative
                    self.assertFalse(path.exists() or path.is_symlink(), relative)
                script = recipe / 'scripts/build-rootfs.sh'
                enabled, = [line.split('systemctl enable ', 1)[1].split()
                            for line in script.read_text().splitlines() if 'systemctl enable ' in line]
                self.assertTrue({'piano-usb', 'piano-touch', 'piano-camera', 'piano-camerad'}.isdisjoint(enabled))
                self.assertTrue({'NetworkManager', 'bluetooth'}.issubset(enabled))
                masked, = [line.split('systemctl mask ', 1)[1].split()
                           for line in script.read_text().splitlines() if 'systemctl mask ' in line]
                self.assertCountEqual(masked, ('hibernate.target', 'hybrid-sleep.target',
                                              'suspend-then-hibernate.target'))
                self.assertFalse((recipe / 'rootfs/overlay/usr/lib/systemd/system/piano-camerad.service').exists())
                subprocess.run(['bash', '-n', script], check=True)
        self.assertTrue(all((upstream / path).is_file() or (upstream / path).is_symlink()
                            for path in upstream_paths))

    def test_bootstrap_and_desktop_use_the_same_signed_archive(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            public = self.public_recipe(folder)
            scripts = set()
            for policy in ({'suite': 'sid', 'apt_policy': 'mutable-recorded'},
                           {'suite': 'sid', 'apt_policy': 'signed-snapshot', 'snapshot': '20260101T000000Z'}):
                archive = debian_snapshot.validate_debian_config(policy)
                for name in desktop.DESKTOPS:
                    recipe = desktop.prepare(public, folder / archive.apt_policy / name, name, archive)
                    scripts.add((recipe / 'scripts/build-rootfs.sh').read_bytes())
                    bootstrap = recipe / 'bootstrap'
                    apt = bootstrap / 'etc/apt'
                    self.assertEqual((apt / 'sources.list.d/bootstrap.list').read_text(),
                                     f'deb {archive.http_mirror} sid main\n')
                    self.assertEqual((apt / 'sources.list').read_text().splitlines(),
                                     [f'deb {archive.mirror} sid main contrib',
                                      f'deb-src {archive.mirror} sid main contrib'])
                    conf = (bootstrap / debian_snapshot.BUILD_APT_CONF).read_text()
                    self.assertEqual('Acquire::Check-Valid-Until "false";' in conf, archive.is_snapshot)
                    self.assertEqual(subprocess.run([bootstrap / 'policy-rc.d']).returncode, 101)
            self.assertEqual(len(scripts), 1)

    def test_source_drift_rejects_mixed_suite_output(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            public = self.public_recipe(folder)
            script = public / 'scripts/build-rootfs.sh'
            with script.open('a') as stream:
                stream.write("echo 'deb https://deb.debian.org/debian trixie main'\n")
            with self.assertRaisesRegex(ValueError, 'Stable-only'):
                desktop.prepare(public, folder / 'derived', 'gnome', debian_snapshot.load_debian_config())


if __name__ == '__main__':
    unittest.main()
