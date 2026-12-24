"""Check signed Debian snapshot policy, live restoration, fallback URLs, and refresh verification."""
from datetime import datetime, timezone
import hashlib
import json
import lzma
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from build import debian_snapshot, refresh_debian_snapshot


class DebianSnapshotTests(unittest.TestCase):
    def test_validates_signed_snapshot_and_mutable_recorded_policies(self):
        snap = debian_snapshot.validate_debian_config({
            'suite': 'sid',
            'apt_policy': 'signed-snapshot',
            'snapshot': '20261224T083628Z',
        })
        self.assertTrue(snap.is_snapshot)
        self.assertEqual(snap.mirror, 'https://snapshot.debian.org/archive/debian/20261224T083628Z')
        self.assertEqual(snap.http_mirror, 'http://snapshot.debian.org/archive/debian/20261224T083628Z')
        self.assertIn('Acquire::Check-Valid-Until=false', snap.apt_options)
        self.assertIn('Acquire::Check-Valid-Until "false";', snap.apt_conf_text)

        live = debian_snapshot.validate_debian_config({
            'suite': 'sid',
            'apt_policy': 'mutable-recorded',
            'snapshot': None,
        })
        self.assertFalse(live.is_snapshot)
        self.assertEqual(live.mirror, debian_snapshot.LIVE_MIRROR)
        self.assertNotIn('Acquire::Check-Valid-Until=false', live.apt_options)
        self.assertNotIn('Check-Valid-Until', live.apt_conf_text)

    def test_rejects_unverified_or_malformed_snapshot_configs(self):
        invalid_cases = (
            {'suite': 'sid', 'apt_policy': 'snapshot', 'snapshot': 'unverified'},
            {'suite': 'sid', 'apt_policy': 'signed-snapshot', 'snapshot': None},
            {'suite': 'sid', 'apt_policy': 'signed-snapshot', 'snapshot': '20261224'},
            {'suite': 'sid', 'apt_policy': 'signed-snapshot', 'snapshot': '20260230T083628Z'},
            {'suite': 'sid', 'apt_policy': 'mutable-recorded', 'snapshot': '20261224T083628Z'},
            {'suite': 'trixie', 'apt_policy': 'signed-snapshot', 'snapshot': '20261224T083628Z'},
        )
        for cfg in invalid_cases:
            with self.subTest(cfg=cfg), self.assertRaises(ValueError):
                debian_snapshot.validate_debian_config(cfg)

    def test_configure_and_restore_live_sources_for_end_user_image(self):
        snap = debian_snapshot.validate_debian_config({
            'suite': 'sid',
            'apt_policy': 'signed-snapshot',
            'snapshot': '20261224T083628Z',
        })
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            debian_snapshot.configure_build_apt(root, snap, signed_by=True)
            sources = (root / 'etc/apt/sources.list').read_text()
            conf = root / debian_snapshot.BUILD_APT_CONF
            self.assertIn(snap.mirror, sources)
            self.assertIn('signed-by=/usr/share/keyrings/debian-archive-keyring.gpg', sources)
            self.assertTrue(conf.is_file())
            self.assertIn('Acquire::Check-Valid-Until "false";', conf.read_text())

            debian_snapshot.restore_live_sources(root)
            self.assertFalse(conf.exists())
            restored = (root / 'etc/apt/sources.list').read_text()
            self.assertEqual(
                restored,
                'deb https://deb.debian.org/debian sid main contrib\n'
                'deb-src https://deb.debian.org/debian sid main contrib\n',
            )

    def test_pool_fallback_urls_adds_snapshot_for_debian_pool(self):
        url = 'https://deb.debian.org/debian/pool/main/s/systemd/systemd-boot-efi_262.2-1_arm64.deb'
        urls = debian_snapshot.pool_fallback_urls(url, ROOT)
        self.assertEqual(urls[0], url)
        self.assertEqual(len(urls), 2)
        self.assertTrue(urls[1].startswith('https://snapshot.debian.org/archive/debian/'))
        self.assertTrue(urls[1].endswith('/pool/main/s/systemd/systemd-boot-efi_262.2-1_arm64.deb'))
        self.assertEqual(
            debian_snapshot.pool_fallback_urls('https://example.invalid/file.tar.xz', ROOT),
            ['https://example.invalid/file.tar.xz'],
        )

    def test_refresh_verify_snapshot_checks_gpg_hashes_and_packages(self):
        arm64_index = '\n'.join(
            f'Package: {name}\nArchitecture: arm64\nVersion: 1.0-1\n'
            for name in ('busybox-static', *refresh_debian_snapshot.REQUIRED_DESKTOP_PACKAGES)
        ) + '\n'
        all_index = 'Package: poppler-data\nArchitecture: all\nVersion: 1.0-1\n'
        arm64_xz = lzma.compress(arm64_index.encode())
        all_xz = lzma.compress(all_index.encode())
        release = (
            'Origin: Debian\nLabel: Debian\nSuite: unstable\nCodename: sid\n'
            'Date: Thu, 24 Dec 2026 08:15:53 UTC\n'
            'Valid-Until: Thu, 31 Dec 2026 08:15:53 UTC\n'
            'SHA256:\n'
            f' {hashlib.sha256(arm64_xz).hexdigest()} {len(arm64_xz)} main/binary-arm64/Packages.xz\n'
            f' {hashlib.sha256(all_xz).hexdigest()} {len(all_xz)} main/binary-all/Packages.xz\n'
        )

        def fake_fetch(url, **kwargs):
            if url.endswith('/InRelease'):
                return b'signed-inrelease'
            if url.endswith('main/binary-arm64/Packages.xz'):
                return arm64_xz
            if url.endswith('main/binary-all/Packages.xz'):
                return all_xz
            raise AssertionError(url)

        def fake_gpgv(command, **kwargs):
            Path(command[command.index('--output') + 1]).write_text(release)

        with tempfile.TemporaryDirectory() as folder:
            keyring = Path(folder) / 'debian-archive-keyring.gpg'
            keyring.write_bytes(b'keyring')
            with patch.object(refresh_debian_snapshot, 'fetch_bytes', side_effect=fake_fetch), \
                    patch.object(refresh_debian_snapshot.subprocess, 'run', side_effect=fake_gpgv):
                result = refresh_debian_snapshot.verify_snapshot(
                    '20261224T083628Z', keyring=keyring, bootstrap_packages=['busybox-static']
                )
                self.assertEqual(result['snapshot'], '20261224T083628Z')
                with self.assertRaisesRegex(ValueError, 'missing ARM64 bootstrap packages: libc6'):
                    refresh_debian_snapshot.verify_snapshot(
                        '20261224T083628Z', keyring=keyring, bootstrap_packages=['busybox-static', 'libc6']
                    )

    def test_refresh_apply_updates_release_json_idempotently(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'config').mkdir()
            policy = json.loads((ROOT / 'config/release.json').read_text())
            policy['debian']['apt_policy'] = 'mutable-recorded'
            policy['debian']['snapshot'] = None
            (root / 'config/release.json').write_text(json.dumps(policy, indent=2) + '\n')
            previous, changed = refresh_debian_snapshot.apply_snapshot('20261224T083628Z', root=root)
            self.assertIsNone(previous)
            self.assertTrue(changed)
            updated = json.loads((root / 'config/release.json').read_text())
            self.assertEqual(updated['debian']['apt_policy'], 'signed-snapshot')
            self.assertEqual(updated['debian']['snapshot'], '20261224T083628Z')
            previous, changed = refresh_debian_snapshot.apply_snapshot('20261224T083628Z', root=root)
            self.assertEqual(previous, '20261224T083628Z')
            self.assertFalse(changed)


if __name__ == '__main__':
    unittest.main()
