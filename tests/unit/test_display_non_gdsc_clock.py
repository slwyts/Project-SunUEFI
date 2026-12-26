import sys
import platform
from pathlib import Path
import os,subprocess,tempfile,unittest
from test_display_clock_pipeline import write_clock_fixture
ROOT=Path(__file__).resolve().parents[2];BASE=ROOT/'upstream/Mu-Silicium/Mu_Basecore'
sys.path.insert(0,str(ROOT/'tools'))
import piano_vendor_inputs as vendor
from piano_inherited_clock import derive
from core_source import core_include_dirs
HOST_PROCESSOR_BIND='AArch64' if platform.machine() in ('aarch64','arm64') else 'X64'
TOOLCHAIN=Path(os.environ.get('SUNUEFI_TOOLCHAIN_ROOT',ROOT/'build/host-tools/usr'))
class NonGdscClockTests(unittest.TestCase):
 def includes(self,arch):
  return (BASE/'MdePkg/Include',BASE/'MdePkg/Include'/arch,BASE/'CryptoPkg/Include',ROOT/'upstream/Mu-Silicium/Silicon/Qualcomm/QcomPkg/Include',ROOT/'uefi/components/guarded-read',*core_include_dirs(ROOT),ROOT/'uefi/components/display-rail')
 def test_actual_owner_primary_lease_reader_and_guard(self):
  with tempfile.TemporaryDirectory(prefix='non-gdsc-owner-')as directory:
   d = Path(directory)
   write_clock_fixture(d)
   cmd=['cc','-std=gnu11','-fshort-wchar','-Wall','-Wextra','-Werror','-Wno-unused-function','-Wno-misleading-indentation','-g','-DPIANO_DISPLAY_CLOCK_HOST_TEST=1','-DPIANO_NON_GDSC_CLOCK_HOST_TEST=1','-fsanitize=undefined','-fno-sanitize-recover=all','-fno-pie','-no-pie']
   for p in (*self.includes(HOST_PROCESSOR_BIND),d):cmd+=['-I',str(p)]
   cmd +=[str(ROOT/'tests/native/PianoDisplayNonGdscClockTest.c'),str(ROOT/'uefi/core/display/PianoDisplayClockRead.c'),str(ROOT/'uefi/core/display/PianoDisplayClockLease.c'),str(ROOT/'uefi/components/display-rail/PianoDisplayNonGdscClock.c'),'-lcrypto','-o',str(d/'owner')]
   p=subprocess.run(cmd,capture_output=True,text=True);self.assertEqual(p.returncode,0,p.stdout+p.stderr)
   # Same ClockDxe bytes that prepare_product stages from the vendor bundle
   clock=Path(directory)/'ClockDxe.efi';clock.write_bytes(derive(vendor.load(ROOT)['native_drivers']['ClockDxe']['pe_path'].read_bytes())[0])
   p=subprocess.run([str(d/'owner'),str(clock)],capture_output=True,text=True,env={**os.environ,'UBSAN_OPTIONS':'halt_on_error=1'});self.assertEqual(p.returncode,0,p.stdout+p.stderr);print(p.stdout.strip())
 def test_actual_aarch64_owner(self):
  env=os.environ.copy();env['LD_LIBRARY_PATH']=str(TOOLCHAIN/'lib');args=[str(TOOLCHAIN/'bin/clang'),'--target=aarch64-windows-msvc','-ffreestanding','-fshort-wchar','-fsyntax-only','-Wall','-Wextra','-Werror','-Wno-misleading-indentation']
  for p in self.includes('AArch64'):args+=['-I',str(p)]
  subprocess.run(args+[str(ROOT/'uefi/components/display-rail/PianoDisplayNonGdscClock.c')],env=env,check=True)
if __name__=='__main__':unittest.main()
