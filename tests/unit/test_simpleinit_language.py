"""SimpleInit takes its language from PlatformLang and labels are English gettext IDs."""
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
import prepare_gui_profile
import prepare_product_ui
import prepare_simpleinit
BASE = ROOT / 'upstream/Mu-Silicium/Mu_Basecore'
CATALOG = ROOT / 'uefi/components/simple-init/zh_CN.po'
CJK = re.compile('[　-〿一-鿿＀-￯]')


def product_msgids():
    text = CATALOG.read_text(encoding='utf-8')
    return dict(re.findall(r'(?m)^msgid "(.+)"\nmsgstr "(.+)"$', text))


def product_labels():
    labels = re.findall(r'(?m)^\s*desc = "(.*)"$', (ROOT / 'config/simpleinit.static.uefi.cfg').read_text(encoding='utf-8'))
    menu = (ROOT / 'uefi/components/simple-init/piano_bootmenu.c').read_text(encoding='utf-8')
    labels += re.findall(r'msgbox_alert\("([^"]+)"\)', menu)
    labels += re.findall(r'filepicker_create\(\w+, "([^"]+)"\)', menu)
    hooks = (ROOT / 'tools/prepare_product_ui.py').read_text(encoding='utf-8')
    labels += re.findall(r"msgbox_alert\(\"([^\"]+)\"\)", hooks)
    labels += re.findall(r"'\"([^\"]+)\",\s+ms_dir,\s+ms_boot'\)$", hooks, re.M)
    return labels


class SimpleInitLanguageTests(unittest.TestCase):
    def test_product_labels_are_english_ids_with_chinese_translations(self):
        labels = product_labels()
        translations = product_msgids()
        self.assertIn('Boot Windows', labels)
        self.assertIn('Restart failed, please try again.', labels)
        # A product name and an earlier English-only Shell diagnostic.
        untranslated = {'UEFI Shell', 'product navigation request failed'}
        for label in labels:
            with self.subTest(label=label):
                self.assertIsNone(CJK.search(label))
                if label not in untranslated:
                    self.assertTrue(CJK.search(translations.get(label, '')), 'missing zh_CN translation')
        self.assertNotRegex((ROOT / 'config/simpleinit.static.uefi.cfg').read_text(encoding='utf-8'),
                            r'(?m)^language\s*=')

    @unittest.skipUnless(shutil.which('msgcat') and shutil.which('msgfmt'), 'gettext tools missing')
    def test_product_catalog_takes_precedence_over_upstream(self):
        upstream = ROOT / 'upstream/simple-init/po/zh_CN.po'
        if not upstream.is_file():
            self.skipTest('simple-init checkout missing')
        merged = subprocess.run(['msgcat', '--use-first', str(CATALOG), str(upstream)],
                                check=True, capture_output=True).stdout.decode()
        self.assertIn('msgid "Boot Linux"\nmsgstr "启动 Linux"\n', merged)
        self.assertNotIn('msgstr "启动Linux"', merged)
        self.assertIn('msgid "Language"\nmsgstr "语言"\n', merged)
        subprocess.run(['msgfmt', '-o', os.devnull, '-'], input=merged.encode(), check=True)

    def test_platform_lang_selects_catalog(self):
        include = BASE / 'MdePkg/Include'
        arch = 'AArch64' if platform.machine() in ('aarch64', 'arm64') else 'X64'
        with tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR')) as folder:
            executable = Path(folder) / 'language'
            subprocess.run(['cc', '-std=gnu11', '-fshort-wchar', '-DNO_MSABI_VA_FUNCS',
                            '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined',
                            '-I' + str(include), '-I' + str(include / arch),
                            str(ROOT / 'tests/native/PianoSimpleInitLanguageTest.c'),
                            '-o', str(executable)], check=True, timeout=60)
            subprocess.run([str(executable)], check=True, timeout=10,
                           env={**os.environ, 'UBSAN_OPTIONS': 'halt_on_error=1'})

    def test_simplified_chinese_stays_the_product_default(self):
        self.assertIn('PcdUefiVariableDefaultPlatformLang|"zh-CN"\n', prepare_gui_profile.SETUP_DSC_ADDITIONS)

    def test_patched_main_reads_platform_lang(self):
        names = ('src/main/uefimain.c', 'src/main/SimpleInitMain.inf')
        source = ROOT / 'upstream/simple-init'
        with tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR')) as folder:
            si = Path(folder)
            for name in names:
                (si / name).parent.mkdir(parents=True, exist_ok=True)
                (si / name).write_bytes(subprocess.check_output(['git', '-C', str(source), 'show', 'HEAD:' + name]))
            subprocess.run(['git', 'apply', *('--include=' + name for name in names),
                            str(ROOT / 'patches/firmware/simple-init.patch')], cwd=si, check=True)
            prepare_simpleinit.prepare_language(ROOT, si)
            first = {name: (si / name).read_text() for name in names}
            prepare_simpleinit.prepare_language(ROOT, si)
            self.assertEqual(first, {name: (si / name).read_text() for name in names})
            main, inf = first[names[0]], first[names[1]]
            self.assertEqual(main.count('extern const char*piano_platform_language(void);'), 1)
            begin = main.index('_("Initializing I18N locale...")')
            block = main[begin:main.index('lang_init_locale();', begin)]
            self.assertIn('\tlang_set(piano_platform_language());\n#else\n', block)
            self.assertIn('  piano_language.c\n', inf)
            self.assertTrue((si / 'src/main/piano_language.c').is_file())

    def test_boot_manager_dialogs_translate_the_label(self):
        source = subprocess.check_output(['git', '-C', str(ROOT / 'upstream/simple-init'), 'show',
                                          'HEAD:src/gui/interface/bootmgr/bootmgr.c'], text=True)
        for relative, old, new in prepare_product_ui.HOOKS:
            if relative.endswith('/bootmgr.c'):
                source = prepare_product_ui.transform(source, old, new, relative)
        self.assertEqual(source.count('?_(sel->cfg.desc):'), 2)
        self.assertNotIn('?sel->cfg.desc:', source)


if __name__ == '__main__':
    unittest.main()
