"""Check how Arch package builds stage remote sources outside the target root."""
import hashlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
import build_arch_package as builder


class SourceStagingTests(unittest.TestCase):
    def guest(self, output):
        def guest(args, **kwargs):
            return type('Result', (), {'stdout': output})()

        return guest

    def test_remote_sources_use_recipe_names_and_checksums(self):
        digest = 'a' * 64
        output = '\n'.join([
            'https://download.kde.org/stable/plasma/6.6.5/kwin-6.6.5.tar.xz\t' + digest,
            'https://download.kde.org/stable/plasma/6.6.5/kwin-6.6.5.tar.xz.sig\tSKIP',
            '0001-local.patch\tSKIP',
            'renamed.tar.xz::https://example.org/files/archive.tar.xz\t' + digest,
        ]) + '\n'
        self.assertEqual(builder.source_entries(self.guest(output), '/work'), [
            ('kwin-6.6.5.tar.xz',
             'https://download.kde.org/stable/plasma/6.6.5/kwin-6.6.5.tar.xz', digest),
            ('kwin-6.6.5.tar.xz.sig',
             'https://download.kde.org/stable/plasma/6.6.5/kwin-6.6.5.tar.xz.sig', None),
            ('renamed.tar.xz', 'https://example.org/files/archive.tar.xz', digest),
        ])

    def test_staging_skips_cached_files_and_downloads_the_rest(self):
        output = '\n'.join([
            'https://example.org/a.tar.xz\t' + 'b' * 64,
            'https://example.org/b.tar.xz\tSKIP',
        ]) + '\n'
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            (work / 'a.tar.xz').write_bytes(b'cached')
            downloads = []

            def download(url, target, checksum):
                downloads.append((url, target.name, checksum))
                target.write_bytes(b'fetched')

            with patch.object(builder, 'download_source', side_effect=download):
                builder.stage_sources(self.guest(output), '/work', work)
            self.assertEqual(downloads, [('https://example.org/b.tar.xz', 'b.tar.xz', None)])

    def test_download_verifies_the_expected_checksum(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'a.tar.xz'
            response = MagicMock()
            response.__enter__.return_value = io.BytesIO(b'payload')
            with patch.object(builder.urllib.request, 'urlopen', return_value=response):
                builder.download_source('https://example.org/a.tar.xz', target,
                                        hashlib.sha256(b'payload').hexdigest())
                self.assertEqual(target.read_bytes(), b'payload')
                with self.assertRaisesRegex(ValueError, 'checksum differs'):
                    builder.download_source('https://example.org/a.tar.xz', target, '0' * 64)
            self.assertFalse((Path(folder) / 'a.tar.xz.partial').exists())


if __name__ == '__main__':
    unittest.main()
