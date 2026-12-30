"""Ensure all libfprint builders extract piano-goodix where meson.build checks."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]


class FingerprintBuilderPathsTests(unittest.TestCase):
    def test_builders_match_patch_backend_path(self):
        patch = (ROOT / 'patches/libfprint/1.94.100/0002-build-goodix-backend-from-source.patch').read_text()
        match = re.search(r"fs\.exists\('(libfprint/drivers/[^']+)/piano-goodix\.c'\)", patch)
        self.assertIsNotNone(match, 'Could not find piano-goodix fs.exists() path in libfprint patch')
        expected_dir = match.group(1)

        builders = (
            'tools/build/distro_common.py',
            'linux/bsp/arch/libfprint/PKGBUILD.in',
            'tools/desktop/build_fingerprint_packages.py',
        )
        for rel in builders:
            text = (ROOT / rel).read_text()
            with self.subTest(builder=rel):
                self.assertIn(expected_dir, text)
                self.assertNotIn('piano_goodix_backend', text)
        for rel in ('tools/build_ubuntu_rootfs.py', 'tools/build_fedora_rootfs.py'):
            text = (ROOT / rel).read_text()
            with self.subTest(builder=rel):
                self.assertIn('extract_goodix_driver', text)
                self.assertIn('verify_goodix_driver', text)
                self.assertNotIn('piano_goodix_backend', text)


if __name__ == '__main__':
    unittest.main()
