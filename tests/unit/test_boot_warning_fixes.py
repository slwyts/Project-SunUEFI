"""Regression tests for boot-warning fixes across Arch, SteamOS, and Fedora."""
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]


class BootWarningFixesTest(unittest.TestCase):
    def test_fastrpc_strips_inline_systemd_comments(self):
        text = (ROOT / 'linux/bsp/arch/fastrpc/PKGBUILD').read_text(encoding='utf-8')
        self.assertIn('RestartPreventExitStatus=', text)
        self.assertIn('adsprpcd*.service', text)
        self.assertIn('sed -i', text)

    def test_bluez_config_dir_mode_matches_systemd_unit(self):
        text = (ROOT / 'linux/bsp/arch/bluez-sunuefi/PKGBUILD').read_text(encoding='utf-8')
        self.assertIn('chmod 755 "$pkgdir/etc/bluetooth"', text)
        self.assertNotIn('chmod 555 "$pkgdir/etc/bluetooth"', text)

    def test_wireless_regdb_included_in_arch_steamos_and_fedora(self):
        arch = json.loads((ROOT / 'linux/rootfs/arch.json').read_text(encoding='utf-8'))
        steamos = json.loads((ROOT / 'config/steamos.json').read_text(encoding='utf-8'))
        fedora = json.loads((ROOT / 'config/fedora.json').read_text(encoding='utf-8'))
        self.assertIn('wireless-regdb', arch['base_packages'])
        self.assertIn('wireless-regdb', steamos['desktop_packages'])
        self.assertIn('wireless-regdb', fedora['common_packages'])


if __name__ == '__main__':
    unittest.main()
