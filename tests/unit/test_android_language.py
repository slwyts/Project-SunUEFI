"""The Android boot helper writes the firmware language and the firmware imports it."""
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'upstream/Mu-Silicium/Mu_Basecore'
COMMON = ROOT / 'android/module/common.sh'
SIMPLIFIED_CHINESE = ('zh', 'zh-CN', 'zh-cn', 'zh_CN', 'zh-SG', 'zh-Hans', 'zh-Hans-CN', 'zh_Hans_CN', 'zh-CN-u-mu-celsius')
OTHER_LANGUAGES = ('en-US', 'en-GB', 'fr-FR', 'ja-JP', 'zh-TW', 'zh-HK', 'zh-Hant-TW')


class AndroidLanguageTests(unittest.TestCase):
    def save(self, persist, locale, before=''):
        return subprocess.run(['sh', '-c', '. "$1"; ' + before + ' piano_save_language "$2"', 'test',
                               str(COMMON), str(persist)], env={**os.environ, 'PIANO_LANG': locale},
                              text=True, capture_output=True)

    def test_firmware_imports_each_android_change_once(self):
        include = BASE / 'MdePkg/Include'
        arch = 'AArch64' if platform.machine() in ('aarch64', 'arm64') else 'X64'
        with tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR')) as folder:
            executable = Path(folder) / 'language'
            subprocess.run(['cc', '-std=gnu11', '-fshort-wchar', '-DNO_MSABI_VA_FUNCS',
                            '-Wall', '-Wextra', '-Werror', '-Wno-misleading-indentation',
                            '-fsanitize=address,undefined',
                            '-I' + str(include), '-I' + str(include / arch),
                            '-I' + str(ROOT / 'uefi/components/board-identity'),
                            str(ROOT / 'tests/native/PianoAndroidLanguageTest.c'),
                            '-o', str(executable)], check=True, timeout=60)
            subprocess.run([str(executable)], check=True, timeout=10,
                           env={**os.environ, 'UBSAN_OPTIONS': 'halt_on_error=1'})

    def test_saved_file_is_the_five_byte_tag(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR')) as folder:
            persist = Path(folder)
            for tag, locales in (('zh-CN', SIMPLIFIED_CHINESE), ('en-US', OTHER_LANGUAGES)):
                for locale in locales:
                    with self.subTest(locale=locale):
                        result = self.save(persist, locale)
                        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, '', ''))
                        self.assertEqual((persist / 'sunuefi/android-language').read_bytes(), tag.encode())
                        self.assertEqual([path.name for path in (persist / 'sunuefi').iterdir()], ['android-language'])

    def test_failed_write_keeps_the_previous_language(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR')) as folder:
            persist = Path(folder)
            self.save(persist, 'zh-CN')
            self.assertNotEqual(self.save(persist, 'fr-FR', 'sync() { return 1; };').returncode, 0)
            self.assertEqual((persist / 'sunuefi/android-language').read_bytes(), b'zh-CN')
            self.assertEqual([path.name for path in (persist / 'sunuefi').iterdir()], ['android-language'])

    @unittest.skipUnless(shutil.which('node'), 'Node needed for the WebUI language rule')
    def test_webui_uses_the_same_rule(self):
        source = (ROOT / 'android/module/webroot/main.js').read_text(encoding='utf-8')
        script = ('Object.defineProperty(globalThis, "navigator", {value: {language: process.argv[1]}});\n'
                  + source + '\nprocess.stdout.write(language);')
        for expected, locales in (('zh', SIMPLIFIED_CHINESE), ('en', OTHER_LANGUAGES)):
            for locale in locales:
                with self.subTest(locale=locale):
                    result = subprocess.run(['node', '-e', script, locale], text=True, capture_output=True)
                    self.assertEqual((result.stdout, result.stderr), (expected, ''))
        missing = ('Object.defineProperty(globalThis, "navigator", {value: {}});\n'
                   + source + '\nprocess.stdout.write(language);')
        result = subprocess.run(['node', '-e', missing], text=True, capture_output=True)
        self.assertEqual((result.stdout, result.stderr), ('zh', ''))


if __name__ == '__main__':
    unittest.main()
