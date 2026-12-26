"""Actual combined clock pipeline; only machine/EFI/native ARM boundaries mocked."""
import sys
import platform
from pathlib import Path
import os,re,subprocess,tempfile,unittest
from piano_mu_map_fixture import write_mu_map_fixture
ROOT=Path(__file__).resolve().parents[2];BASE=ROOT/'upstream/Mu-Silicium/Mu_Basecore'
sys.path.insert(0,str(ROOT/'tools'))
import piano_vendor_inputs as vendor
from piano_inherited_clock import derive
from core_source import core_include_dirs
HOST_PROCESSOR_BIND='AArch64' if platform.machine() in ('aarch64','arm64') else 'X64'
def function(text,name):
 match=re.search(r'(?:STATIC\s+)?(?:VOID|BOOLEAN|EFI_STATUS)\s+'+re.escape(name)+r'\s*\([^)]*\)\s*\{',text)
 if not match:raise AssertionError('missing actual Root function '+name)
 pos=match.end();depth=1
 while depth:
  if text[pos]=='{':depth+=1
  elif text[pos]=='}':depth-=1
  pos+=1
 return text[match.start():pos]
def object_comparison(text):
 # Compile the actual private type/helper verbatim to poison representation
 # padding explicitly, without copying the comparison implementation.
 match=re.search(r'typedef struct \{PIANO_DISPLAY_CLOCK_READ_ROLE Role;UINT64 Base,Bytes,Anchor;\} DCR_OBJECT;',text)
 if not match:raise AssertionError('missing actual bounded-object type')
 return match.group()+'\n'+function(text,'DcrSameObject')+'\n'

def write_clock_fixture(directory, *, observe=False):
    """Extract the driver functions that run against the native test services."""
    owner = (ROOT / 'uefi/core/display/PianoProductDisplayOwner.c').read_text()
    names = ['ReadAlive', 'LeaseAlive', 'ReadGcc', 'PianoProductDisplayOwnerRetained', 'CopyAcquire']
    if observe:
        names.append('PianoProductDisplayClockObserve')
    (directory / 'ActualDisplayGcc.h').write_text('\n'.join(function(owner, name) for name in names))
    reader = (ROOT / 'uefi/core/display/PianoDisplayClockRead.c').read_text()
    (directory / 'ActualClockObjectComparison.h').write_text(object_comparison(reader))
    write_mu_map_fixture(ROOT, directory)


class DisplayClockPipelineTests(unittest.TestCase):
 def test_actual_combined_native_clock_reader_and_guard_pipeline(self):
  with tempfile.TemporaryDirectory(prefix='display-clock-pipeline-')as directory:
   d = Path(directory)
   write_clock_fixture(d)
   # Actual Lease directly dereferences the native protocol and actual Reader
   # enforces the original low heap. ASAN reserves that x64 address-space gap;
   # use UBSAN here without weakening either source's real address contract.
   # Separate actual Lease/Reader/Guard tests retain their ASAN coverage.
   exe=d/'pipeline';cmd=['cc','-std=gnu11','-fshort-wchar','-Wall','-Wextra','-Werror','-Wno-misleading-indentation','-g','-DPIANO_DISPLAY_CLOCK_HOST_TEST=1','-fsanitize=undefined','-fno-sanitize-recover=all','-fno-pie','-no-pie']
   for p in (BASE/'MdePkg/Include',BASE/'MdePkg/Include'/HOST_PROCESSOR_BIND,BASE/'CryptoPkg/Include',ROOT/'upstream/Mu-Silicium/Silicon/Qualcomm/QcomPkg/Include',ROOT/'uefi/components/guarded-read',*core_include_dirs(ROOT),d):cmd+=['-I',str(p)]
   cmd+=[str(ROOT/'tests/native/PianoDisplayClockPipelineTest.c'),str(ROOT/'uefi/core/display/PianoDisplayClockRead.c'),str(ROOT/'uefi/core/display/PianoDisplayClockLease.c'),'-lcrypto','-o',str(exe)]
   p=subprocess.run(cmd,capture_output=True,text=True);self.assertEqual(p.returncode,0,p.stdout+p.stderr)
   # Same ClockDxe bytes that prepare_product stages from the vendor bundle
   clock=Path(directory)/'ClockDxe.efi';clock.write_bytes(derive(vendor.load(ROOT)['native_drivers']['ClockDxe']['pe_path'].read_bytes())[0])
   p=subprocess.run([str(exe),str(clock)],capture_output=True,text=True,env={**os.environ,'UBSAN_OPTIONS':'halt_on_error=1:print_stacktrace=1'});self.assertEqual(p.returncode,0,p.stdout+p.stderr);print(p.stdout.strip())
if __name__=='__main__':unittest.main()
