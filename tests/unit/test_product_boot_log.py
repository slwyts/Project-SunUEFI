"""Execute the actual native product boot log renderer, no device operations."""
import platform
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
HOST_PROCESSOR_BIND = 'AArch64' if platform.machine() in ('aarch64', 'arm64') else 'X64'
TOOLCHAIN = Path(os.environ.get('SUNUEFI_TOOLCHAIN_ROOT', ROOT / 'build/host-tools/usr'))
INC = ROOT / 'upstream/Mu-Silicium/Mu_Basecore/MdePkg/Include'
SOURCE = ROOT / 'uefi/core/product/PianoProductBootLog.c'
CORE = ROOT / 'uefi/core/product/PianoProductCore.c'
SPLASH = ROOT / 'uefi/components/product-support/Library/ProductBootManagerLib/ProductSplash.c'
sys.path.insert(0, str(ROOT / 'tools'))
import prepare_product_console as console


class ProductBootLogTests(unittest.TestCase):
    def glyphs(self, directory):
        root = Path(directory)
        shutil.copytree(ROOT / console.SOURCE, root / console.SOURCE)
        shutil.copytree(SOURCE.parent, root / SOURCE.parent.relative_to(ROOT))
        for name in console.STRINGS:
            path = root / console.PKG / name
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / console.PKG / name, path)
        (root / console.CONSOLE).mkdir(parents=True, exist_ok=True)
        try:
            console.prepare(root, apply=True)
        except ImportError as error:
            self.skipTest('freetype-py unavailable: ' + str(error))
        except ValueError as error:
            if not str(error).startswith('Install fonts-noto-cjk'):
                raise
            self.skipTest(str(error))
        return root / console.CONSOLE

    def test_actual_pixels_status_elapsed_and_failure_fences(self):
        output = ROOT / 'build/previews/product-splash'
        output.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='piano-bootlog-') as directory:
            executable = Path(directory) / 'bootlog'
            generated = self.glyphs(Path(directory) / 'console')
            header = (generated / 'PianoChineseGlyphs.h').read_text()
            for ch in '正在准备启动：身份':
                self.assertIn(f'{{0x{ord(ch):04x},EFI_GLYPH_WIDE,', header, ch)
            subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                '-Wno-misleading-indentation', '-fshort-wchar', '-fsanitize=address,undefined',
                '-fno-pie', '-no-pie', '-I' + str(INC), '-I' + str(INC / HOST_PROCESSOR_BIND),'-I'+str(generated),
                str(ROOT / 'tests/native/PianoProductBootLogTest.c'), str(SOURCE), str(SPLASH),
                '-o', str(executable)], check=True)
            run = subprocess.run([str(executable), str(output / 'product-bootlog-3200x2136.ppm')],
                capture_output=True, text=True, env={**os.environ, 'ASAN_OPTIONS': 'detect_leaks=1'})
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            print(run.stdout.strip())
            subprocess.run([str(TOOLCHAIN/'bin/clang'),
                '--target=aarch64-windows-msvc', '-ffreestanding', '-fshort-wchar',
                '-fsyntax-only', '-Wall', '-Wextra', '-Werror', '-I' + str(INC),
                '-I' + str(INC / 'AArch64'),'-I'+str(generated),str(SOURCE)], check=True)

    def test_messages_are_english_with_a_chinese_translation(self):
        source = SOURCE.read_text(encoding='utf-8')
        entries = re.findall(r'\{L"([^"]+)",\n   L"([^"]+)"\},', source)
        translations = dict(entries)
        self.assertEqual(len(entries), len(translations))
        used = set(re.findall(r'L"([^"]+)"', CORE.read_text(encoding='utf-8')))
        used |= set(re.findall(r'MessageText\(L"([^"]+)"', source))
        self.assertEqual(used, set(translations))
        for english, chinese in entries:
            with self.subTest(message=english):
                self.assertRegex(english, r'^[A-Za-z0-9 :,]+$')
                self.assertRegex(chinese, '[一-鿿]')


if __name__ == '__main__':
    unittest.main()
