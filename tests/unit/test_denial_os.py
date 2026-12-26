"""Verify official Denial OS configuration, repository ordering and Arch KDE parity."""
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from build import denial
import build_nyarch_rootfs as arch_rootfs


class DenialOsTests(unittest.TestCase):
    def test_policy_enforces_signed_https_repos_and_hardware_protection(self):
        data = denial.policy(ROOT)
        self.assertEqual(data['signing_key']['fingerprint'], denial.FINGERPRINT)
        self.assertTrue((ROOT / data['signing_key']['file']).is_file())
        repos = {row['name']: row for row in data['repositories']}
        self.assertEqual(set(repos), {'denial', 'denial-phone', 'denial-featured'})
        for row in repos.values():
            self.assertEqual(row['sig_level'], 'Required TrustedOnly')
            self.assertTrue(row['server'].startswith('https://packages.denialwm.org/'))
        # Full official Denial OS core + app suite, never minimal.
        self.assertTrue({'denial', 'denial-flutter-engine', 'denial-plugin-manager'} <= set(data['core_packages']))
        self.assertTrue({
            'denial-app-camera', 'denial-app-files', 'denial-app-gallery',
            'denial-app-packages', 'vector5', 'denial-sounds',
        } <= set(data['phonewave_packages']))
        # Conflicting phone-only hardware forks stay ignored so [sunuefi] owns Piano hardware.
        ignored = set(data['protected_hardware_ignorepkg'])
        self.assertTrue({
            'mesa-denial', 'ffmpeg-denial', 'bluez-denial',
            'libfprint-phonewave', 'phonewave-image', 'phonewave-system',
        } <= ignored)
        self.assertTrue(ignored.isdisjoint(data['core_packages']))
        self.assertTrue(ignored.isdisjoint(data['phonewave_packages']))

    def test_pacman_configuration_keeps_sunuefi_above_denial_and_arch(self):
        base = (
            '[options]\nArchitecture = aarch64\nSigLevel = Required DatabaseOptional\n\n'
            'Include = /etc/pacman.d/sunuefi.conf\n'
            '[core]\nServer = https://example.invalid/$repo/os/$arch\n'
        )
        configured = denial.pacman_configuration(base)
        self.assertEqual(denial.pacman_configuration(configured), configured)
        lines = configured.splitlines()
        sunuefi_idx = lines.index('Include = /etc/pacman.d/sunuefi.conf')
        denial_idx = lines.index(denial.PACMAN_INCLUDE)
        core_idx = lines.index('[core]')
        self.assertLess(sunuefi_idx, denial_idx)
        self.assertLess(denial_idx, core_idx)
        self.assertTrue(any(line.startswith('IgnorePkg = mesa-denial ') for line in lines))

    def test_configure_session_sets_piano_gpu_and_sddm_wayland_autologin(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / 'usr/share/wayland-sessions').mkdir(parents=True)
            (root / 'usr/share/wayland-sessions/denial.desktop').write_text(
                '[Desktop Entry]\nName=Denial\nExec=/usr/bin/denial-session\n')
            (root / 'usr/share/applications').mkdir(parents=True)
            (root / 'usr/share/applications/vector5.desktop').write_text('[Desktop Entry]\n')
            (root / 'etc/denial').mkdir(parents=True)
            (root / 'etc/denial/session.conf').write_text('# stock\n')

            def put(r, name, text):
                p = r / name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(text)

            denial.configure_session(root, put)
            session_conf = (root / 'etc/denial/session.conf').read_text()
            self.assertIn('DENIAL_SHELL_PROFILE=mobile', session_conf)
            self.assertIn('DENIAL_RENDER_DEVICE=/dev/dri/by-path/platform-3d00000.gpu-render', session_conf)
            sddm = (root / 'etc/sddm.conf.d/10-sunuefi.conf').read_text()
            self.assertIn('Session=denial.desktop', sddm)
            self.assertIn('User=piano', sddm)
            mime = (root / 'etc/xdg/denial-mimeapps.list').read_text()
            self.assertIn('text/html=vector5.desktop;', mime)

    def test_arch_kde_and_denial_os_share_sunuefi_overlays_appropriately(self):
        self.assertEqual(arch_rootfs.DESKTOP_TARGETS['kde'], ('arch-kde', 'kde'))
        self.assertEqual(arch_rootfs.DESKTOP_TARGETS['denial-os'], ('denial-os', 'denial'))
        self.assertIn('plasma_camera', arch_rootfs.SHARED_OVERLAYS)
        self.assertNotIn('plasma_camera', arch_rootfs.DENIAL_OS_OVERLAYS)
        self.assertIn('mesa', arch_rootfs.DENIAL_OS_OVERLAYS)
        self.assertIn('libfprint', arch_rootfs.DENIAL_OS_OVERLAYS)


if __name__ == '__main__':
    unittest.main()
