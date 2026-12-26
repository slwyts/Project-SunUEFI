"""Real child/Rail/GCC/Reader/Guard combination; ARM and EFI are boundaries."""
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
class NonGdscJointTests(unittest.TestCase):
 def test_real_child_rail_primary_reader_guard_and_observe(self):
  inv=vendor.load(ROOT)['native_drivers']
  with tempfile.TemporaryDirectory(prefix='non-gdsc-joint-')as directory:
   d = Path(directory)
   write_clock_fixture(d)
   exe=d/'joint';args=['cc','-std=gnu11','-fshort-wchar','-Wall','-Wextra','-Werror','-Wno-unused-function','-Wno-misleading-indentation','-Wno-implicit-fallthrough','-g','-DPIANO_DISPLAY_CLOCK_HOST_TEST=1','-DPIANO_NON_GDSC_CLOCK_HOST_TEST=1','-DNO_MSABI_VA_FUNCS','-D_PCD_GET_MODE_32_PcdMaximumAsciiStringLength=0','-D_PCD_GET_MODE_32_PcdMaximumUnicodeStringLength=0','-fsanitize=undefined','-fno-sanitize-recover=all','-fno-pie','-no-pie']
   for p in (BASE/'MdePkg/Include',BASE/'MdePkg/Include'/HOST_PROCESSOR_BIND,BASE/'CryptoPkg/Include',ROOT/'upstream/Mu-Silicium/Silicon/Qualcomm/QcomPkg/Include',ROOT/'uefi/components/guarded-read',*core_include_dirs(ROOT),ROOT/'uefi/components/display-rail',d):args+=['-I',str(p)]
   args +=[str(ROOT/'tests/native/PianoDisplayNonGdscJointTest.c'),str(ROOT/'uefi/core/display/PianoDisplayClockLease.c'),str(ROOT/'uefi/core/display/PianoDisplayClockRead.c'),str(ROOT/'uefi/core/display/PianoDisplayClockObserve.c'),str(ROOT/'uefi/components/display-rail/PianoDisplayNonGdscClock.c'),str(ROOT/'uefi/components/display-rail/PianoDisplayRailObserve.c'),str(BASE/'MdePkg/Library/BasePrintLib/PrintLib.c'),str(BASE/'MdePkg/Library/BasePrintLib/PrintLibInternal.c'),'-lcrypto','-o',str(exe)]
   p=subprocess.run(args,capture_output=True,text=True);self.assertEqual(p.returncode,0,p.stdout+p.stderr)
   # Same ClockDxe bytes that prepare_product stages from the vendor bundle
   clock=Path(directory)/'ClockDxe.efi';clock.write_bytes(derive(inv['ClockDxe']['pe_path'].read_bytes())[0])
   p=subprocess.run([str(exe),str(clock),str(inv['NpaDxe']['pe_path']),str(inv['VcsDxe']['pe_path'])],capture_output=True,text=True,env={**os.environ,'UBSAN_OPTIONS':'halt_on_error=1:print_stacktrace=1'});self.assertEqual(p.returncode,0,p.stdout+p.stderr);print(p.stdout.strip())
if __name__=='__main__':unittest.main()
