"""Execute the actual resident Core entry with host-only service boundaries."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
WS = ROOT / 'upstream/Mu-Silicium'


class ProductCoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='piano-product-core-')
        cls.addClassCleanup(cls.temporary.cleanup)
        directory = Path(cls.temporary.name)
        cls.executable = directory / 'core'
        reset = Path('MdeModulePkg/Universal/ResetSystemRuntimeDxe')
        shutil.copytree(WS / 'Mu_Basecore' / reset, directory / reset)
        subprocess.run(['git', 'apply', '--include=' + str(reset / 'ResetSystem.c'),
                        ROOT / 'patches/firmware/mu-basecore.patch'], cwd=directory, check=True)
        mirror = directory / 'includes'
        mirror.mkdir()
        app = ROOT / 'uefi/core'
        for path in app.rglob('*.h'):
            # Core sources are grouped by subsystem; the generated module is flat.
            target = mirror / path.name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.symlink_to(path)
        (mirror / 'LateHandoff').symlink_to(ROOT / 'uefi/components/product-handoff', target_is_directory=True)
        (mirror / 'OsBoot').symlink_to(ROOT / 'uefi/components/os-boot', target_is_directory=True)
        (mirror / 'Components').mkdir()
        (mirror / 'Components/os-boot').symlink_to(ROOT / 'uefi/components/os-boot', target_is_directory=True)
        (mirror / 'uefi-app').symlink_to(app, target_is_directory=True)
        includes = [WS / 'Mu_Basecore/MdePkg/Include', WS / 'Mu_Basecore/MdePkg/Include/X64',
                    WS / 'Mu_Basecore/MdeModulePkg/Include',
                    WS / 'Silicon/Qualcomm/QcomPkg/Include', WS / 'Silicon/Silicium/SiliciumPkg/Include',
                    ROOT / 'uefi/components/guarded-read',
                    ROOT / 'uefi/components/product-handoff/Mu_Basecore/MdePkg/Include',
                    ROOT / 'uefi/components/nv', ROOT / 'uefi/components/reset',
                     ROOT / 'uefi/handoff/early-memory', ROOT / 'uefi/components/pogo-product',
                     ROOT / 'uefi/components/touch-product', mirror]
        includes += [ROOT / 'uefi/components/board-identity', ROOT / 'uefi/components/rtc',
                     ROOT / 'uefi/components/language',
                     ROOT / 'uefi/components/ext4']
        compiled = subprocess.run(
            ['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-misleading-indentation',
             '-fshort-wchar', '-ffunction-sections', '-fdata-sections', '-Wl,--gc-sections',
             '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
             '-isystem', str(directory / reset), '-isystem', str(WS / 'Mu_Basecore/MdePkg/Library/BaseLib'),
             *['-I' + str(path) for path in includes],
             str(ROOT / 'tests/native/PianoProductCoreTest.c'),
             str(ROOT / 'uefi/core/usb/PianoFastbootBoot.c'),
             str(ROOT / 'uefi/components/os-boot/PianoUkiImage.c'), '-o', str(cls.executable)],
            capture_output=True, text=True)
        if compiled.returncode:
            raise AssertionError(compiled.stdout + compiled.stderr)

    def run_case(self, name):
        result = subprocess.run([str(self.executable), name], capture_output=True, text=True,
                                env={**os.environ, 'ASAN_OPTIONS': 'detect_leaks=1'})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_standard_efi_requires_actual_active_uki_descendant(self):
        self.run_case('efi-admission')

    def test_loader_reset_exits_to_core_and_consumes_firmware_request_once(self):
        self.run_case('loader-reset')

    def test_failed_uki_reports_original_error_without_menu_retry(self):
        self.run_case('uki-load-failure')

    def test_boot_fallback_requires_clean_handoff_and_yields_to_usb(self):
        self.run_case('boot-fallback')

    def test_error_screen_keeps_usb_and_retires_owners_before_reset(self):
        self.run_case('error-diagnostics')

    def test_android_handoff_saves_nv_and_closes_filesystems_before_input_stop(self):
        self.run_case('android-quiesce')
