"""Verify legacy UNIXNU=1 removal and rebootless AndroidBoot wiring."""
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
import prepare_product as product


class LegacyUnixnuRemovalAndAndroidBootTests(unittest.TestCase):
    def test_legacy_unixnu_embedded_chain_removed(self):
        self.assertFalse((ROOT / 'uefi/components/unixnu').exists())
        for rel in (
            'uefi/platforms/pianoProductPkg/pianoProduct.dsc',
            'uefi/platforms/pianoProductPkg/pianoProduct.fdf',
            'uefi/platforms/pianoPkg/piano.dsc',
            'uefi/platforms/pianoPkg/piano.fdf',
            'uefi/platforms/pianoProbePkg/pianoProbe.dsc',
            'uefi/platforms/pianoProbePkg/pianoProbe.fdf',
        ):
            text = (ROOT / rel).read_text()
            self.assertNotIn('!ifdef UNIXNU', text, rel)
            self.assertNotIn('PianoPayloadDxe', text, rel)
            self.assertNotIn('UniXNUPkg', text, rel)
        stage0 = (ROOT / 'tools/build_stage0.sh').read_text()
        self.assertNotIn('UNIXNU', stage0)
        self.assertNotIn('EMBEDDED_PAYLOAD_SIZE', stage0)
        res = subprocess.run(['bash', '-n', str(ROOT / 'tools/build_stage0.sh')], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        prep = (ROOT / 'tools/prepare_product.py').read_text()
        self.assertNotIn('PianoPayloadDxe', prep)
        self.assertNotIn('PianoUnixnuHandoff', prep)

    def test_android_boot_component_files_exist(self):
        required = (
            'uefi/components/android-boot/Include/PianoAndroidHandoff.h',
            'uefi/components/android-boot/Applications/AndroidBoot/AndroidBoot.c',
            'uefi/components/android-boot/Applications/AndroidBoot/AndroidBootJump.S',
            'uefi/components/android-boot/Applications/AndroidBoot/AndroidBoot.inf',
            'docs/devel/boot/unixnu-and-android-boot.md',
        )
        for rel in required:
            self.assertTrue((ROOT / rel).is_file(), rel)

    def test_product_always_includes_android_boot(self):
        for suffix, prefix in (('dsc', ''), ('fdf', 'INF ')):
            with self.subTest(suffix=suffix):
                source = (ROOT / product.PLATFORM / ('pianoProduct.' + suffix)).read_text()
                android = '  ' + prefix + 'pianoProductPkg/Applications/AndroidBoot/AndroidBoot.inf'
                self.assertEqual(source.splitlines().count(android), 1)

    def test_android_boot_supports_sunuefi_and_visor_handoff(self):
        c_src = (ROOT / 'uefi/components/android-boot/Applications/AndroidBoot/AndroidBoot.c').read_text()
        for symbol in (
            'PIANO_SUNUEFI_ANDROID_BASE',
            'PIANO_SUNUEFI_EMBED_BASE',
            'PIANO_VISOR_HANDOFF_BASE',
            'PIANO_VISOR_SMMU_BASE',
            'PIANO_TOUCH_SMMU_SID_GPI1',
            'PIANO_TOUCH_SMMU_SID_QUP1_ALT',
            'QuiesceTouchSmmuStreams',
            'RestoreSmmu',
            'ReleaseTrustZone',
            'AndroidBootJump',
        ):
            self.assertIn(symbol, c_src)

    def test_android_boot_jump_compiles_for_aarch64(self):
        cc = shutil.which('aarch64-linux-gnu-gcc') or shutil.which('clang')
        if not cc:
            self.skipTest('no aarch64 assembler available')
        src = ROOT / 'uefi/components/android-boot/Applications/AndroidBoot/AndroidBootJump.S'
        cmd = [cc, '-c', str(src), '-o', '/dev/null']
        if Path(cc).name == 'clang':
            cmd[1:1] = ['-target', 'aarch64-linux-gnu']
        res = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_simpleinit_and_core_wire_android_boot_entry(self):
        cfg = (ROOT / 'config/simpleinit.static.uefi.cfg').read_text()
        self.assertIn('boot.configs.android', cfg)
        self.assertIn('desc = "Boot Android"', cfg)
        core = (ROOT / 'uefi/core/product/PianoProductCore.c').read_text()
        self.assertIn('mAndroidBootGuid={0x2f6c1a4e,0x8b3d,0x4c57,{0xa1,0xe9,0x6d,0x0b,0x7f,0x3c,0x5a,0x21}}', core)
        self.assertIn('PianoFvApplicationRun(Image,&mAndroidBootGuid', core)
        runtime = (ROOT / 'uefi/core/Protocol/PianoProductRuntime.h').read_text()
        self.assertIn('#define PIANO_PRODUCT_ACTION_ANDROID_BOOT 13U', runtime)


if __name__ == '__main__':
    unittest.main()
