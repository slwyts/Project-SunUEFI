"""Check the native FFmpeg source and package cache selection."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import build_arch_ffmpeg as ffmpeg


class ArchFFmpegTests(unittest.TestCase):
    def test_series_upgrades_the_installed_package(self):
        for package, upstream in (('2:8.1.2-7', '8.1.2'),
                                  ('2:9.0.1-4', '9.0.2'),
                                  ('2:9.0.2-5', '9.0.2'),
                                  ('2:9.1-1', '9.1')):
            with self.subTest(package=package):
                _, series = ffmpeg.source_series(package)
                self.assertEqual(series['upstream_version'], upstream)
        with self.assertRaisesRegex(ValueError, 'Port the BSP fixes'):
            ffmpeg.source_series('2:8.1.3-1')
        with self.assertRaisesRegex(ValueError, 'Port the BSP fixes'):
            ffmpeg.source_series('2:9.99-1')

    def test_ffmpeg_9_1_keeps_arch_chromium_symbol_and_reuses_codec_patches(self):
        def patches(package):
            series_path, series = ffmpeg.source_series(package)
            return {Path(row['path']).name: (series_path.parent / row['path']).resolve()
                    for row in series['series']}

        steam = patches('2:8.1.2-7')
        debian = patches('7:9.0.2-6')
        arch = patches('2:9.1-1')
        symbol_patch = '0001-avformat-first-dts-for-chromium.patch'
        buffer_backport = '0000-v4l2m2m-count-buffer-once.patch'
        self.assertEqual(arch.pop(symbol_patch), steam[symbol_patch])
        self.assertEqual(debian.pop(buffer_backport), steam[buffer_backport])
        # Only the Arch rebuild sees the rolling Vulkan-Headers 1.4.370.
        vulkan_headers_fix = '0011-avutil-vulkan-headers-1.4.370.patch'
        self.assertIn(vulkan_headers_fix, arch)
        arch.pop(vulkan_headers_fix)
        self.assertEqual(arch, debian)

    def test_recipe_preserves_qt_faststart_when_shipped(self):
        for shipped in (True, False):
            with self.subTest(shipped=shipped):
                recipe = ffmpeg.package_recipe('9.1', '2', '1.1', ['--enable-shared'], [],
                                               ['libavformat.so=63-64'], qt_faststart=shipped)
                subprocess.run(['bash', '-n'], input=recipe, text=True, check=True)
                self.assertEqual('make tools/qt-faststart\n' in recipe, shipped)
                self.assertEqual('$pkgdir/usr/bin/qt-faststart' in recipe, shipped)

    def test_cache_uses_the_target_package_dependencies_and_configuration(self):
        package = {
            'version': '2:8.1.2-7',
            'depends': ['libx265.so=216-64'],
            'provides': ['libavcodec.so=62-64'],
            'qt_faststart': True,
        }
        configuration = ['--enable-libx265', '--enable-shared']
        series_path, series = ffmpeg.source_series(package['version'])
        with tempfile.TemporaryDirectory() as temporary, \
                patch.object(ffmpeg.overlay_release, 'generation', return_value=None), \
                patch.object(ffmpeg, 'installed_package', return_value=package) as installed, \
                patch.object(ffmpeg, 'installed_options', return_value=configuration) as options:
            output = Path(temporary)
            archive = output / 'ffmpeg-2:8.1.2-7.1-aarch64.pkg.tar.zst'
            archive.write_bytes(b'unchanged package')
            recipe = ffmpeg.target_recipe(package, series, configuration)
            manifest = {'recipe_sha256': hashlib.sha256(recipe.encode()).hexdigest()}
            (output / 'manifest.json').write_text(json.dumps(manifest))
            record = {
                'upstream_version': series['upstream_version'],
                'local_revision': series['local_revision'],
                'archive_sha256': series['source']['sha256'],
                'patches': [
                    {'path': str((series_path.parent / row['path']).resolve().relative_to(ffmpeg.ROOT)),
                     'sha256': row['sha256']} for row in series['series']
                ],
                'package': archive.name,
                'package_sha256': ffmpeg.source.sha(archive),
                'target_package': package,
                'package_version': '2:8.1.2-7.1',
                'original_configuration': configuration,
            }
            (output / 'SOURCE.json').write_text(json.dumps(record))
            self.assertTrue(ffmpeg.is_current(output, output))
            changed = output / 'PKGBUILD.in'
            changed.write_text(ffmpeg.RECIPE.read_text().replace('  make\n', '  make check\n'))
            with patch.object(ffmpeg, 'RECIPE', changed):
                self.assertFalse(ffmpeg.is_current(output, output))
            installed.return_value = {**package, 'version': record['package_version']}
            self.assertTrue(ffmpeg.is_current(output, output))
            installed.return_value = {**package, 'depends': ['libx265.so=215-64']}
            self.assertFalse(ffmpeg.is_current(output, output))
            installed.return_value = {**package, 'version': '2:8.1.2-8'}
            self.assertFalse(ffmpeg.is_current(output, output))
            installed.return_value = {**package, 'qt_faststart': False}
            self.assertFalse(ffmpeg.is_current(output, output))
            installed.return_value = package
            options.return_value = ['--enable-shared']
            self.assertFalse(ffmpeg.is_current(output, output))


    def test_rebuilt_pkgrel_survives_the_distribution_pkgrel_reset(self):
        def rebuilt(package):
            _, series = ffmpeg.source_series(package)
            release = package.split(':')[-1].rsplit('-', 1)[1]
            major, _, rebuild = release.partition('.')
            return series['upstream_version'], ffmpeg.rebuilt_release(major, rebuild, series)

        def compare(left, right):
            return int(subprocess.check_output(['vercmp', left, right], text=True))

        with patch.dict(os.environ, {'SUNUEFI_OVERLAY_RELEASE': '49304061561.1'}):
            # Published rebuild of SteamOS 2:9.0.1-4 with the 9.0.2 series.
            version, release = rebuilt('2:9.0.1-4')
            published = '2:' + version + '-' + ffmpeg.overlay_release.pacman_release(release)
        with patch.dict(os.environ, {'SUNUEFI_OVERLAY_RELEASE': '50711611182.1'}):
            # SteamOS now ships 2:9.0.2-1, which restarted pkgrel at 1.
            version, release = rebuilt('2:9.0.2-1')
            current = '2:' + version + '-' + ffmpeg.overlay_release.pacman_release(release)
            # An installed release above the local revision is still followed.
            self.assertEqual(rebuilt('2:9.1-9')[1], '9.1')
        self.assertEqual(published, '2:9.0.2-7.2000000000493040615610000000001')
        self.assertEqual(current, '2:9.0.2-7.2000000000507116111820000000001')
        self.assertGreater(compare(current, published), 0)
        # The rebuild stays newer than the installed distribution package.
        self.assertGreater(compare(current, '2:9.0.2-1'), 0)
        # Without the floor the same rebuild fell back to 1.2 and was rejected.
        self.assertLess(compare('2:9.0.2-1.2000000000507116111820000000001',
                                '2:9.0.2-4.2000000000493040615610000000001'), 0)
        with self.assertRaisesRegex(ValueError, 'local revision'):
            ffmpeg.rebuilt_release('1', '', {'local_revision': 'local7'})

if __name__ == '__main__':
    unittest.main()
