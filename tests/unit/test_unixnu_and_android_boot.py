"""Verify UniXNU payload boot chain and rebootless AndroidBoot wiring."""
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
import prepare_product as product


class UnixnuAndAndroidBootTests(unittest.TestCase):
    def test_component_files_exist(self):
        required = (
            'uefi/components/unixnu/Include/PianoUnixnuHandoff.h',
            'uefi/components/unixnu/BootShim/BootShim.S',
            'uefi/components/unixnu/BootShim/Makefile',
            'uefi/components/unixnu/Drivers/PianoPayloadDxe/PianoPayloadDxe.c',
            'uefi/components/unixnu/Drivers/PianoPayloadDxe/PianoPayloadDxe.inf',
            'uefi/components/unixnu/Patches/sec-entry-arg.patch',
            'uefi/components/android-boot/Include/PianoAndroidHandoff.h',
            'uefi/components/android-boot/Applications/AndroidBoot/AndroidBoot.c',
            'uefi/components/android-boot/Applications/AndroidBoot/AndroidBootJump.S',
            'uefi/components/android-boot/Applications/AndroidBoot/AndroidBoot.inf',
            'docs/devel/boot/unixnu-and-android-boot.md',
        )
        for rel in required:
            self.assertTrue((ROOT / rel).is_file(), rel)

    def test_prepare_product_wires_android_boot_and_conditional_unixnu(self):
        self.assertEqual(product.ANDROID_BOOT_MODULE, 'Applications/AndroidBoot/AndroidBoot.inf')
        self.assertEqual(product.UNIXNU_PAYLOAD_MODULE, 'Drivers/PianoPayloadDxe/PianoPayloadDxe.inf')
        source = (ROOT / 'tools/prepare_product.py').read_text()
        self.assertIn('!ifdef UNIXNU', source)
        self.assertIn('UniXNUPkg/Application/UniXNU/UniXNU.inf', source)
        self.assertIn('DarwinBootPkg/Driver/DarwinBoot.inf', source)
        self.assertIn('ANDROID_BOOT_MODULE', source)

    def test_platform_dsc_fdf_gate_unixnu_cleanly(self):
        for pkg in ('piano', 'pianoProbe'):
            dsc = (ROOT / f'uefi/platforms/{pkg}Pkg/{pkg}.dsc').read_text()
            fdf = (ROOT / f'uefi/platforms/{pkg}Pkg/{pkg}.fdf').read_text()
            self.assertIn('!ifdef UNIXNU', dsc)
            self.assertIn('UniXNUPkg/Library/UniXNULib/UniXNULib.inf', dsc)
            self.assertIn('!ifdef UNIXNU', fdf)
            self.assertIn('DarwinBootPkg/Driver/DarwinBoot.inf', fdf)

    def test_android_boot_quiesces_touch_smmu_and_tz(self):
        c_src = (ROOT / 'uefi/components/android-boot/Applications/AndroidBoot/AndroidBoot.c').read_text()
        h_src = (ROOT / 'uefi/components/android-boot/Include/PianoAndroidHandoff.h').read_text()
        self.assertIn('PIANO_TOUCH_SMMU_SID_GPI1', h_src)
        self.assertIn('0x00B6U', h_src)
        self.assertIn('0x00A3U', h_src)
        self.assertIn('QuiesceProductHardware', c_src)
        self.assertIn('QuiesceTouchSmmuStreams', c_src)
        self.assertIn('ReleaseTrustZone', c_src)
        self.assertIn('RestoreSmmu', c_src)
        self.assertIn('AndroidBootJump', c_src)

    def test_payload_dxe_supports_hob_and_sunuefi_handoff(self):
        c_src = (ROOT / 'uefi/components/unixnu/Drivers/PianoPayloadDxe/PianoPayloadDxe.c').read_text()
        self.assertIn('GetFirstGuidHob', c_src)
        self.assertIn('PIANO_UNIXNU_HANDOFF_BASE', c_src)
        self.assertIn('linux,initrd-start', c_src)
        self.assertIn('linux,initrd-end', c_src)

    def test_build_stage0_syntax_and_unixnu_gate(self):
        script = ROOT / 'tools/build_stage0.sh'
        res = subprocess.run(['bash', '-n', str(script)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        text = script.read_text()
        self.assertIn('UNIXNU', text)
        self.assertIn('uefi/components/unixnu/BootShim', text)
        self.assertIn('EMBEDDED_PAYLOAD_SIZE', text)


    def test_bootselect_writes_stock_android_entry(self):
        entry = (ROOT / 'uefi/handoff/bootselect/Entry.S').read_text()
        recovery = entry.split('.Lrecovery:', 1)[1].split('.Lrestore:', 1)[0]
        self.assertIn('SUNUEFI-ANDRv1', entry)
        self.assertIn('.Landroid_magic', recovery)
        self.assertIn('movz x21, #0xf180', recovery)
        self.assertIn('ldr w8, [x20, #44]', recovery)
        self.assertIn('sbfx x8, x8, #0, #26', recovery)
        self.assertIn('add x4, x19, #4', recovery)
        self.assertIn('str x4, [x21, #32]', recovery)
        self.assertIn('str x19, [x21, #24]', recovery)
        self.assertIn('str x22, [x21, #40]', recovery)
        self.assertIn('mov x1, #56', recovery)
        self.assertIn('bl PianoBootSelectCleanPoC', recovery)
        self.assertIn('movz x3, #0xf100', recovery)
        self.assertIn('movk x3, #0xa7ff, lsl #16', recovery)

    def test_android_boot_does_not_jump_to_patched_image_base(self):
        source = (ROOT / 'uefi/components/android-boot/Applications/AndroidBoot/AndroidBoot.c').read_text()
        self.assertNotIn('*EntryOut = Embed->ImageBase', source)
        self.assertNotIn('*EntryOut = Embed->ImageBase;', source)
        self.assertIn('SUNUEFI-ANDRv1 is missing', source)
        self.assertIn('SunAndr->Entry == SunAndr->Base + 4', source)

    def test_simpleinit_menu_launches_android_boot_from_fv(self):
        cfg = (ROOT / 'config/simpleinit.static.uefi.cfg').read_text()
        self.assertIn('boot.configs.android {', cfg)
        block = cfg.split('boot.configs.android {', 1)[1].split('}', 1)[0]
        self.assertIn('desc = "Boot Android"', block)
        self.assertIn('order = 45', block)
        self.assertIn('boot.default = "linux"', cfg)
        self.assertNotIn('boot.default = "android"', cfg)
        ui = (ROOT / 'tools/prepare_product_ui.py').read_text()
        self.assertIn('strcmp(bi->cfg.ident,"android")==0?PIANO_PRODUCT_ACTION_ANDROID_BOOT', ui)
        policy = (ROOT / 'uefi/core/boot/PianoBootPolicy.c').read_text()
        self.assertIn('mAndroidBootGuid={0x2f6c1a4e,0x8b3d,0x4c57,{0xa1,0xe9,0x6d,0x0b,0x7f,0x3c,0x5a,0x21}}', policy)
        self.assertIn('Action==PIANO_PRODUCT_ACTION_ANDROID_BOOT?&mAndroidBootGuid', policy)
        runtime = (ROOT / 'uefi/core/Protocol/PianoProductRuntime.h').read_text()
        self.assertIn('#define PIANO_PRODUCT_ACTION_ANDROID_BOOT 13U', runtime)


if __name__ == '__main__':
    unittest.main()
