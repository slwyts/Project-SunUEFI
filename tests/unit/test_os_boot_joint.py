import platform
from pathlib import Path
import os,subprocess,tempfile,unittest
ROOT=Path(__file__).resolve().parents[2];BASE=ROOT/'upstream/Mu-Silicium/Mu_Basecore'
HOST_PROCESSOR_BIND='AArch64' if platform.machine() in ('aarch64','arm64') else 'X64'
class OsBootJointTests(unittest.TestCase):
 def test_actual_file_source_linux_session_sha_libfdt(self):
  inc=BASE/'MdePkg/Include';crypto=BASE/'CryptoPkg/Include';fdt=BASE/'MdePkg/Library/BaseFdtLib/libfdt/libfdt'
  sources=[ROOT/'tests/native/PianoOsBootJointTest.c',ROOT/'tests/native/PianoLinuxFdtHost.c',ROOT/'uefi/components/os-boot/PianoBootFileSource.c',ROOT/'uefi/components/os-boot/PianoLinuxEfiSession.c',ROOT/'uefi/components/os-boot/PianoCpuInput.c',ROOT/'uefi/core/display/PianoPanelSelection.c',ROOT/'uefi/core/usb/PianoFastbootBoot.c',ROOT/'uefi/core/product/PianoProductBootObjects.c']
  with tempfile.TemporaryDirectory(prefix='osboot-joint-')as d:
   # Host build takes the non-AArch64 branches, EL1 DAIF access traps at EL0
   exe=Path(d)/'joint';cmd=['cc','-U__aarch64__','-std=gnu11','-ffunction-sections','-fdata-sections','-Wl,--gc-sections','-DNO_MSABI_VA_FUNCS','-fshort-wchar','-g','-Wall','-Wextra','-Werror','-Wno-unused-parameter','-Wno-misleading-indentation','-Wno-deprecated-declarations','-fsanitize=address,undefined','-fno-pie','-no-pie','-I'+str(inc),'-I'+str(inc/HOST_PROCESSOR_BIND),'-I'+str(crypto),'-I'+str(ROOT/'upstream/Mu-Silicium/Silicon/Silicium/SiliciumPkg/Include'),'-I'+str(ROOT/'uefi/handoff/early-memory'),'-I'+str(fdt),*map(str,sources)]
   cmd += [str(fdt/name)for name in('fdt.c','fdt_ro.c','fdt_rw.c','fdt_wip.c','fdt_sw.c','fdt_check.c','fdt_empty_tree.c')]+['-lcrypto','-o',str(exe)]
   cmd += ['-I'+str(ROOT/'uefi/components/board-identity'),str(ROOT/'uefi/components/board-identity/PianoBluetoothAddress.c'),
           '-I'+str(ROOT/'upstream/Mu-Silicium/Silicon/Qualcomm/QcomPkg/Include'),
           str(ROOT/'uefi/components/board-identity/PianoFactoryNvmem.c'),
           str(ROOT/'uefi/components/board-identity/PianoSpeakerCalibration.c'),
           str(ROOT/'uefi/components/board-identity/PianoWifiAddress.c'),
           '-I'+str(ROOT/'uefi/components/rtc'),str(ROOT/'uefi/components/rtc/PianoRtcOffset.c')]
   build=subprocess.run(cmd,capture_output=True,text=True);self.assertEqual(build.returncode,0,build.stdout+build.stderr)
   for case in range(5):
    run=subprocess.run([str(exe),str(case)],capture_output=True,text=True,env={**os.environ,'ASAN_OPTIONS':'detect_leaks=1'});self.assertEqual(run.returncode,0,f'case{case}\n'+run.stdout+run.stderr)
if __name__=='__main__':unittest.main()
