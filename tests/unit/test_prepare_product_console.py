"""Check Setup translations with the same HII parser used during the build."""
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

from firmware_patch_fixture import ROOT, stage_patched_sources
import prepare_product_console as console


class ProductConsoleTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        shutil.copytree(ROOT / console.SOURCE, self.root / console.SOURCE)
        stage_patched_sources(self.root, [str(console.PKG / name) for name in console.STRINGS])

    def test_setup_languages_and_keyboard_shortcuts(self):
        # The display engine compares the first CHAR16 of these tokens with key input.
        shortcuts = ('CONFIRM_OPTION_YES', 'CONFIRM_OPTION_NO', 'CONFIRM_OPTION_OK',
                     'CONFIRM_OPTION_CANCEL', 'DISCARD_OR_JUMP_DISCARD', 'DISCARD_OR_JUMP_JUMP',
                     'DISCARD_OR_CHECK_CHECK')
        sys.path.insert(0, str(ROOT / console.PKG.parent / 'BaseTools/Source/Python'))
        try:
            from AutoGen.UniClassObject import UniFileClassObject
            from Common.Misc import PathClass
        finally:
            sys.path.pop(0)
        console.translations(self.root, apply=True)
        for name in console.STRINGS:
            source = self.root / console.PKG / name
            strings = UniFileClassObject([PathClass(str(source))]).OrderedStringList
            zh = {item.StringName: item for item in strings['zh-CN'][2:]}
            en = {item.StringName: item for item in strings['en-US'][2:]}
            self.assertEqual(zh.keys(), en.keys(), name)
            for key, value in zh.items():
                self.assertFalse(value.UseOtherLangDef, key)
                self.assertFalse(en[key].UseOtherLangDef, key)
                if key in shortcuts:
                    self.assertEqual(value.StringValue[0], en[key].StringValue[0], key)
            if source.name == 'FormDisplayStr.uni':
                self.assertIn('找不到设置页面', zh['STATUS_BROWSER_FORM_NOT_FOUND'].StringValue)

    def test_missing_chinese_message_is_an_error(self):
        path = self.root / console.SOURCE / 'zh-CN/FormDisplayStr.uni'
        token = 'STATUS_BROWSER_FORM_NOT_FOUND'
        path.write_text(''.join(line for line in path.read_text().splitlines(True) if token not in line))
        with self.assertRaisesRegex(ValueError, token):
            console.translations(self.root, apply=True)
