"""Verify UniXNU payload boot chain and rebootless AndroidBoot wiring."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
import prepare_product as product
from product_ui_fixture import simpleinit_source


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

    def test_product_always_includes_android_boot_and_gates_unixnu(self):
        for suffix, prefix in (('dsc', ''), ('fdf', 'INF ')):
            with self.subTest(suffix=suffix):
                source = (ROOT / product.PLATFORM / ('pianoProduct.' + suffix)).read_text()
                before, conditional = source.split('!ifdef UNIXNU')
                enabled, after = conditional.split('!endif', 1)
                always = (before + after).splitlines()
                android = '  ' + prefix + 'pianoProductPkg/Applications/AndroidBoot/AndroidBoot.inf'
                self.assertEqual(always.count(android), 1)
                self.assertNotIn(android, enabled)
                for module in ('pianoProductPkg/Drivers/PianoPayloadDxe/PianoPayloadDxe.inf',
                               'UniXNUPkg/Application/UniXNU/UniXNU.inf',
                               'DarwinBootPkg/Driver/DarwinBoot.inf'):
                    entry = '  ' + prefix + module
                    self.assertEqual(enabled.splitlines().count(entry), 1)
                    self.assertNotIn(entry, always)
                if suffix == 'dsc':
                    self.assertIn('UniXNULib|UniXNUPkg/Library/UniXNULib/UniXNULib.inf', enabled)

    def test_platform_dsc_fdf_gate_unixnu_cleanly(self):
        for pkg in ('piano', 'pianoProbe'):
            dsc = (ROOT / f'uefi/platforms/{pkg}Pkg/{pkg}.dsc').read_text()
            fdf = (ROOT / f'uefi/platforms/{pkg}Pkg/{pkg}.fdf').read_text()
            self.assertIn('!ifdef UNIXNU', dsc)
            self.assertIn('UniXNUPkg/Library/UniXNULib/UniXNULib.inf', dsc)
            self.assertIn('!ifdef UNIXNU', fdf)
            self.assertIn('DarwinBootPkg/Driver/DarwinBoot.inf', fdf)

    def test_android_boot_validates_current_records_and_exits_before_jump(self):
        ws = ROOT / 'upstream/Mu-Silicium'
        includes = [ws / 'Mu_Basecore/MdePkg/Include', ws / 'Mu_Basecore/MdePkg/Include/X64',
                    ws / 'Silicon/Qualcomm/QcomPkg/Include', ROOT / 'uefi/components/android-boot/Include']
        with tempfile.TemporaryDirectory(prefix='android-boot-') as directory:
            executable = Path(directory) / 'android-boot'
            subprocess.run(
                ['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                 '-fshort-wchar', '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                 *['-I' + str(path) for path in includes],
                 ROOT / 'tests/native/AndroidBootTest.c', '-o', executable], check=True)
            subprocess.run([executable], check=True)

    def test_android_jump_enters_kernel_with_physical_addresses_and_timer_off(self):
        tools = ('clang', 'aarch64-linux-gnu-ld', 'qemu-system-aarch64')
        for name in tools:
            if not shutil.which(name):
                self.skipTest(f'{name} unavailable')
        with tempfile.TemporaryDirectory(prefix='android-jump-') as directory:
            out = Path(directory)
            sources = (ROOT / 'tests/native/AndroidBootJumpTest.S',
                       ROOT / 'uefi/components/android-boot/Applications/AndroidBoot/AndroidBootJump.S')
            objects = [out / source.with_suffix('.o').name for source in sources]
            for source, obj in zip(sources, objects):
                subprocess.run(['clang', '--target=aarch64-linux-gnu', '-c', source, '-o', obj], check=True)
            image = out / 'jump.elf'
            subprocess.run(['aarch64-linux-gnu-ld', '-Ttext=0x40080000', *objects, '-o', image], check=True)
            for cpu in ('cortex-a57', 'max'):
                with self.subTest(cpu=cpu):
                    result = subprocess.run(
                        ['qemu-system-aarch64', '-machine', 'virt', '-cpu', cpu, '-m', '128M',
                         '-nographic', '-nodefaults', '-serial', 'none', '-monitor', 'none',
                         '-no-reboot', '-semihosting-config', 'enable=on,target=native', '-kernel', image],
                        check=True, timeout=10, capture_output=True, text=True)
                    self.assertIn('PASS AndroidBootJump', result.stdout + result.stderr)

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

    def test_simpleinit_menu_launches_android_boot_from_fv(self):
        cfg = (ROOT / 'config/simpleinit.static.uefi.cfg').read_text()
        self.assertIn('boot.configs.android {', cfg)
        block = cfg.split('boot.configs.android {', 1)[1].split('}', 1)[0]
        self.assertIn('desc = "Boot Android"', block)
        self.assertIn('order = 45', block)
        self.assertIn('boot.default = "linux"', cfg)
        self.assertNotIn('boot.default = "android"', cfg)
        ui = simpleinit_source('src/gui/interface/core/bootmenu.c')
        self.assertIn('strcmp(bi->cfg.ident,"android")==0?PIANO_PRODUCT_ACTION_ANDROID_BOOT', ui)
        core = (ROOT / 'uefi/core/product/PianoProductCore.c').read_text()
        self.assertIn('mAndroidBootGuid={0x2f6c1a4e,0x8b3d,0x4c57,{0xa1,0xe9,0x6d,0x0b,0x7f,0x3c,0x5a,0x21}}', core)
        self.assertIn('PianoFvApplicationRun(Image,&mAndroidBootGuid', core)
        runtime = (ROOT / 'uefi/core/Protocol/PianoProductRuntime.h').read_text()
        self.assertIn('#define PIANO_PRODUCT_ACTION_ANDROID_BOOT 13U', runtime)


if __name__ == '__main__':
    unittest.main()
