"""SimpleInit takes its language from PlatformLang and labels are English gettext IDs."""
import os
from pathlib import Path
from firmware_patch_fixture import stage_patched_sources
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from product_ui_fixture import simpleinit_source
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
    bootmenu = simpleinit_source('src/gui/interface/core/bootmenu.c')
    labels += re.findall(r'msgbox_alert\("([^"]+)"\)', bootmenu)
    efi_path = simpleinit_source('src/boot/efi_path.c')
    labels += re.findall(r'"([^"]+)",\s+ms_dir,\s+ms_boot', efi_path)
    probe = (ROOT / 'uefi/components/simple-init/piano_boot_probe.c').read_text(encoding='utf-8')
    labels += re.findall(r'\.title\s*=\s*"([^"]+)"', probe)
    return labels


class SimpleInitLanguageTests(unittest.TestCase):
    def test_product_labels_are_english_ids_with_chinese_translations(self):
        labels = product_labels()
        translations = product_msgids()
        self.assertIn('Boot Windows', labels)
        self.assertIn('Boot macOS', labels)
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
        self.assertIn('PcdUefiVariableDefaultPlatformLang|"zh-CN"\n', (ROOT / 'uefi/platforms/pianoProductPkg/Setup.dsc.inc').read_text())

    def test_patched_main_reads_platform_lang(self):
        names = ('src/main/uefimain.c', 'src/main/SimpleInitMain.inf')
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            si = root / prepare_simpleinit.SI
            stage_patched_sources(root, [prepare_simpleinit.SI + name for name in prepare_simpleinit.PATCHED_SOURCES])
            for source, destination in prepare_simpleinit.LOCAL_SOURCES.items():
                (root / source).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / source, root / source)
                (si / destination).parent.mkdir(parents=True, exist_ok=True)
            prepare_simpleinit.stage_sources(root, si)
            first = {name: (si / name).read_text() for name in names}
            main, inf = first[names[0]], first[names[1]]
            self.assertEqual(main.count('extern const char*piano_platform_language(void);'), 1)
            begin = main.index('_("Initializing I18N locale...")')
            block = main[begin:main.index('lang_init_locale();', begin)]
            self.assertIn('\tlang_set(piano_platform_language());\n#else\n', block)
            self.assertIn('  piano_language.c\n', inf)
            self.assertTrue((si / 'src/main/piano_language.c').is_file())

    def test_boot_manager_dialogs_translate_the_label(self):
        source = simpleinit_source('src/gui/interface/bootmgr/bootmgr.c')
        self.assertEqual(source.count('?_(sel->cfg.desc):'), 2)
        self.assertNotIn('?sel->cfg.desc:', source)


if __name__ == '__main__':
    unittest.main()
