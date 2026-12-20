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


if __name__ == '__main__':
    unittest.main()
