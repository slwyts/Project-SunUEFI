"""Actual unified product lifecycle manager, no device I/O."""
import platform
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[2]
HOST_PROCESSOR_BIND='AArch64' if platform.machine() in ('aarch64','arm64') else 'X64'
TOOLCHAIN=Path(os.environ.get('SUNUEFI_TOOLCHAIN_ROOT',ROOT/'build/host-tools/usr'))
INC=ROOT/'upstream/Mu-Silicium/Mu_Basecore/MdePkg/Include'
class ProductOwnersTests(unittest.TestCase):
    def test_actual_raw_linux_payload_budget(self):
        source=(ROOT/'uefi/core/boot/PianoRawLinuxBoot.c').read_text()
        start=source.index('STATIC EFI_STATUS Parse(')
        parse=source[start:source.index('\nSTATIC EFI_STATUS Ready(',start)]
        limits='\n'.join(line for line in source.splitlines() if line.startswith('#define RAW_'))
        with tempfile.TemporaryDirectory(prefix='piano-raw-budget-') as directory:
            native = ROOT / 'tests/native/PianoRawLinuxBudgetTest.c'
            binary = Path(directory) / 'budget'
            (Path(directory) / 'PianoRawLinuxParser.inc').write_text(limits + '\n' + parse)
            subprocess.run(['cc','-std=gnu11','-fshort-wchar','-Wall','-Wextra','-Werror',
                '-fsanitize=address,undefined','-fno-pie','-no-pie','-I'+str(INC),'-I'+str(INC/HOST_PROCESSOR_BIND),
                '-I'+directory, '-I'+str(ROOT/'uefi/core/usb'), '-I'+str(ROOT/'uefi/core/boot'),
                str(native),str(ROOT/'uefi/core/usb/PianoFastbootBoot.c'),'-o',str(binary)],check=True)
            subprocess.run([str(binary)],check=True)
    def test_actual_raw_linux_clean_ledger(self):
        # Compile the production CPU-only handoff predicate with the actual
        # owner manager; ARM entry/MMIO and image copying are outside this test.
        source=(ROOT/'uefi/core/boot/PianoRawLinuxBoot.c').read_text()
        def function(text, name):
            start=text.index(name+'(');start=text.rfind('\n',0,start)+1;body=text.index('{',start)
            end=body+1;depth=1
            while depth:
                depth+=(text[end]=='{')-(text[end]=='}');end+=1
            return text[start:end]
        end = 'STATIC RAW_STATE mRaw;'
        state = source[source.index('typedef struct {'):source.index(end) + len(end)]
        functions = ('Clean', 'SameImage', 'SameExitImage', 'PianoRawLinuxPrepared')
        predicates = '\n'.join(function(source, name) for name in functions)
        with tempfile.TemporaryDirectory(prefix='piano-raw-owners-') as directory:
            native = ROOT / 'tests/native/PianoRawLinuxHandoffTest.c'
            binary = Path(directory) / 'raw-clean'
            (Path(directory) / 'PianoRawLinuxPredicates.inc').write_text(state + '\n' + predicates)
            subprocess.run(['cc','-std=gnu11','-fshort-wchar','-Wall','-Wextra','-Werror','-Wno-unused-parameter','-Wno-misleading-indentation',
                '-fsanitize=address,undefined','-fno-pie','-no-pie','-I',str(INC),'-I',str(INC/HOST_PROCESSOR_BIND),'-I'+str(ROOT/'uefi/components/nv'),'-I'+str(ROOT/'uefi/components/ext4'),
                '-I'+directory, '-I'+str(ROOT/'uefi/core/usb'), '-I'+str(ROOT/'uefi/core/boot'), str(native),'-o',str(binary)],check=True)
            subprocess.run([str(binary)],check=True)
    def test_actual_source_order_and_retained_cases(self):
        with tempfile.TemporaryDirectory(prefix='piano-product-owners-') as directory:
            binary=Path(directory)/'owners'
            subprocess.run(['cc','-std=gnu11','-fshort-wchar','-Wall','-Wextra','-Werror','-Wno-unused-parameter','-fsanitize=address,undefined','-fno-pie','-no-pie','-I',str(INC),'-I',str(INC/HOST_PROCESSOR_BIND),'-I'+str(ROOT/'uefi/components/nv'),'-I'+str(ROOT/'uefi/components/ext4'),str(ROOT/'tests/native/PianoProductOwnersTest.c'),'-o',str(binary)],check=True)
            subprocess.run([str(binary)],check=True)
    def test_actual_source_aarch64(self):
        subprocess.run([str(TOOLCHAIN/'bin/clang'),'--target=aarch64-windows-msvc','-ffreestanding','-fshort-wchar','-fsyntax-only','-Wall','-Wextra','-Werror','-Wno-unused-parameter','-I',str(INC),'-I',str(INC/'AArch64'),'-I'+str(ROOT/'uefi/components/nv'),'-I'+str(ROOT/'uefi/components/ext4'),str(ROOT/'uefi/core/product/PianoProductOwners.c')],check=True)
    def test_actual_raw_linux_aarch64(self):
        with tempfile.TemporaryDirectory(prefix='piano-raw-syntax-') as directory:
            staged=Path(directory);headers=staged/'Components/os-boot';headers.mkdir(parents=True)
            for header in (ROOT/'uefi/components/os-boot').glob('*.h'):
                (headers/header.name).write_bytes(header.read_bytes())
            (staged/'core').symlink_to(ROOT/'uefi/core',target_is_directory=True)
            subprocess.run([str(TOOLCHAIN/'bin/clang'),'--target=aarch64-windows-msvc','-ffreestanding',
                '-fshort-wchar','-fsyntax-only','-Wall','-Wextra','-Werror','-Wno-unused-parameter','-Wno-misleading-indentation',
                '-I'+str(INC),'-I'+str(INC/'AArch64'),'-I'+str(INC.parents[1]/'CryptoPkg/Include'),
                '-I'+str(ROOT/'upstream/Mu-Silicium/Silicon/Silicium/SiliciumPkg/Include'),'-I'+str(staged),
                '-I'+str(ROOT/'uefi/handoff/early-memory'),
                '-I'+str(ROOT/'uefi/components/board-identity'),'-I'+str(ROOT/'uefi/components/rtc'),
                str(ROOT/'uefi/core/boot/PianoRawLinuxBoot.c')],check=True)
if __name__=='__main__':unittest.main()
