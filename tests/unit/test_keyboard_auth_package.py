"""Verify Xiaomi keyboard MiAuth packaging metadata, layout, and host C unit tests."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from package import keyboard_auth


class KeyboardAuthPackageTests(unittest.TestCase):
    def test_configuration_comes_from_verified_bsp_manifest(self):
        cfg = keyboard_auth.configuration()
        self.assertEqual(
            set(cfg),
            {
                'usr/lib/udev/rules.d/74-xiaomi-keyboard-auth.rules',
                'usr/lib/systemd/system/xiaomi-keyboard-auth.service',
            },
        )
        rules_data, rules_mode = cfg['usr/lib/udev/rules.d/74-xiaomi-keyboard-auth.rules']
        self.assertEqual(rules_mode, 0o644)
        self.assertIn(b'KERNEL=="nanosic_auth"', rules_data)
        self.assertIn(b'KERNEL=="tee0"', rules_data)

        unit_data, unit_mode = cfg['usr/lib/systemd/system/xiaomi-keyboard-auth.service']
        self.assertEqual(unit_mode, 0o644)
        self.assertIn(b'ExecStart=/usr/libexec/xiaomi-keyboard-auth', unit_data)

    def test_release_policy_and_filenames(self):
        policy = keyboard_auth.policy()
        self.assertIn('version', policy)
        self.assertIn('revision', policy)
        self.assertIsInstance(policy['source_date_epoch'], int)
        self.assertEqual(
            keyboard_auth.filename('debian', '1.0-1'),
            'xiaomi-keyboard-auth_1.0-1_arm64.deb',
        )
        self.assertEqual(
            keyboard_auth.filename('pacman', '1.0-1'),
            'xiaomi-keyboard-auth-1.0-1-aarch64.pkg.tar.zst',
        )

    def test_native_c_unit_tests_pass(self):
        src_dir = ROOT / 'linux/userspace/keyboard-auth'
        test_src = ROOT / 'tests/native/test_xiaomi_keyboard_auth.c'
        with tempfile.TemporaryDirectory(prefix='sunuefi-kbd-auth-test-') as tmp:
            binary = Path(tmp) / 'test_xiaomi_keyboard_auth'
            subprocess.run([
                'cc', '-O2', '-Wall', '-Wextra', '-Werror', '-std=c11', '-D_GNU_SOURCE', '-pthread',
                str(test_src),
                str(src_dir / 'qcomtee.c'),
                str(src_dir / 'mdt_elf.c'),
                str(src_dir / 'miauth.c'),
                '-pthread', '-o', str(binary),
            ], check=True)
            result = subprocess.run([str(binary)], capture_output=True, text=True, check=True)
            self.assertIn('PASS', result.stdout)


if __name__ == '__main__':
    unittest.main()
