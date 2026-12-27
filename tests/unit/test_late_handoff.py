import sys
from pathlib import Path
from firmware_patch_fixture import stage_patched_sources
import importlib.util,os,subprocess,tempfile,unittest,re,shutil,sys
from core_source import core_include_flags
ROOT=Path(__file__).resolve().parents[2];BASE=ROOT/'upstream/Mu-Silicium/Mu_Basecore'
TOOLCHAIN=Path(os.environ.get('SUNUEFI_TOOLCHAIN_ROOT',ROOT/'build/host-tools/usr'))
sys.path.insert(0,str(ROOT/'tools'))
spec=importlib.util.spec_from_file_location('late_prepare',ROOT/'tools/prepare_product_handoff.py');prepare=importlib.util.module_from_spec(spec);spec.loader.exec_module(prepare)
def function(text,name):
 matches=re.finditer(r'(?m)^(?:STATIC\s+)?(?:EFI_STATUS\s+(?:EFIAPI\s+)?|BOOLEAN\s+|UINTN\s+|EFI_LOADED_IMAGE_PROTOCOL\s*\*\s*)'+name+r'\s*\(',text)
 m=next((m for m in matches if ';'not in text[m.start():text.index('{',m.start())]),None)
 if not m:raise ValueError(name)
 at=text.index('{',m.start());end=at+1;depth=1
 while depth:depth+=(text[end]=='{')-(text[end]=='}');end+=1
 return text[m.start():end]
class LateHandoffTests(unittest.TestCase):
 def test_actual_standard_device_tree_fixup(self):
  inc=BASE/'MdePkg/Include';fdt=BASE/'MdePkg/Library/BaseFdtLib/libfdt/libfdt'
  with tempfile.TemporaryDirectory(prefix='piano-dt-fixup-')as directory:
   exe=Path(directory)/'fixup'
   command=['cc','-std=gnu11','-fshort-wchar','-Wall','-Wextra','-Werror','-Wno-misleading-indentation',
    '-ffunction-sections','-fdata-sections','-Wl,--gc-sections','-fsanitize=address,undefined','-fno-pie','-no-pie',
    '-I'+str(inc),'-I'+str(inc/'X64'),*core_include_flags(ROOT),'-I'+str(ROOT/'uefi/handoff/early-memory'),'-I'+str(fdt),
     '-I'+str(ROOT/'upstream/Mu-Silicium/Silicon/Silicium/SiliciumPkg/Include'),
     '-I'+str(ROOT/'upstream/Mu-Silicium/Silicon/Qualcomm/QcomPkg/Include'),
     '-I'+str(BASE/'CryptoPkg/Include'),
     '-I'+str(ROOT/'uefi/components/board-identity'),
    str(ROOT/'tests/native/PianoDeviceTreeFixupTest.c'),str(ROOT/'tests/native/PianoLinuxFdtHost.c'),
     str(ROOT/'uefi/core/display/PianoPanelSelection.c'),str(ROOT/'uefi/components/product-handoff/PianoDeviceTreeFixup.c'),
     str(ROOT/'uefi/components/board-identity/PianoBluetoothAddress.c'),
     str(ROOT/'uefi/components/board-identity/PianoFactoryNvmem.c'),
     str(ROOT/'uefi/components/board-identity/PianoSpeakerCalibration.c'),
     str(ROOT/'uefi/components/board-identity/PianoWifiAddress.c'),
     '-I'+str(ROOT/'uefi/components/rtc'),str(ROOT/'uefi/components/rtc/PianoRtcOffset.c')]
   command +=[str(fdt/name)for name in ('fdt.c','fdt_ro.c','fdt_rw.c','fdt_wip.c','fdt_sw.c','fdt_check.c','fdt_empty_tree.c')]
   subprocess.run(command+['-o',str(exe)],check=True,timeout=60)
   subprocess.run([str(exe)],check=True,timeout=60)
 def patched_core(self):
  directory = tempfile.TemporaryDirectory()
  self.addCleanup(directory.cleanup)
  root = Path(directory.name)
  stage_patched_sources(root, prepare.CORE)
  return root, prepare.verify_core(root)
 def test_installed_footer_comments_keep_exact_hooks(self):
  root, originals = self.patched_core()
  footers=(' \t\n\n','\n// Build annotation.\n','\n/* Build annotation. */\n','\n/* Build annotation.\n   No executable content. */\n\t')
  for newline in ('\n','\r\n'):
   for footer in footers:
    with self.subTest(newline=newline,footer=footer):
     for name,data in originals.items():
      path = root / name
      text=data.decode().replace('\r\n','\n').rstrip(' \t\n')+footer
      path.write_bytes(text.replace('\n',newline).encode())
     installed = prepare.verify_core(root)
     dxe = installed[prepare.CORE[0]].decode()
     hook = 'PianoProductBeforeExitBootServices ('
     self.assertEqual(dxe.count(hook), 1)
     self.assertLess(dxe.index(hook), dxe.index('// Notify other drivers of their last chance to use boot services'))
 def test_footer_cannot_hide_code_or_preprocessor_continuations(self):
  root, originals = self.patched_core()
  selected = prepare.CORE[0]
  tails=('\n/* first */\nVOID Evil (VOID) {}\n/* last */\n',
    '\n/* note */ VOID Evil (VOID) {}\n','\n/* unclosed\n','\n*/\n',
    '\nVOID Evil (VOID) {} // note\n','\n// note \\\n','\n// note ??/\n','\r// note\n')
  for tail in tails:
   with self.subTest(tail=tail):
    (root/selected).write_bytes(originals[selected]+tail.encode())
    with self.assertRaises(ValueError):prepare.verify_core(root)
 def test_native_boundaries_and_installed_hook_tampering_still_fail(self):
  root, installed = self.patched_core()
  dxe, image, memory = prepare.CORE
  for name, marker in (
    (dxe, '// Notify other drivers of their last chance to use boot services'),
    (dxe, '#include "DxeMain.h"'),
    (dxe, 'PianoProductBeforeExitBootServices ('),
    (dxe, 'MapKey, CorePianoCurrentMemoryMapKey ()'),
    (dxe, 'PianoProductExitBootServicesResult (Status, MapKey != CorePianoCurrentMemoryMapKey ())'),
    (image, 'CorePianoCurrentImageInfo ('),
    (memory, 'CorePianoCurrentMemoryMapKey ('),
  ):
   with self.subTest(marker=marker):
    text = installed[name].decode()
    self.assertIn(marker, text)
    for changed in (text.replace(marker, '', 1), text.replace(marker, marker*2, 1),
                    text.replace(marker, '', 1) + marker):
     (root/name).write_bytes(changed.encode())
     with self.assertRaises(ValueError):prepare.verify_core(root)
    (root/name).write_bytes(installed[name])
 def test_temporary_exact_stage_idempotence_and_drift(self):
  before={name:(ROOT/name).read_bytes()for name in prepare.CORE}
  with tempfile.TemporaryDirectory(prefix='piano-late-stage-')as directory:
   root=Path(directory);shutil.copytree(ROOT/'uefi/components/product-handoff',root/'uefi/components/product-handoff')
   stage_patched_sources(root, (*prepare.CORE, *prepare.BINDINGS))
   desired=prepare.prepare(root,apply=False);applied=prepare.prepare(root,apply=True)
   self.assertFalse(desired['product_provider_bound'])
   self.assertEqual(desired['files'],applied['files']);self.assertEqual(applied,prepare.prepare(root,apply=True))
   path=root/(prepare.BASE+'MdeModulePkg/Core/Dxe/DxeMain/DxeMain.c')
   path.write_text(path.read_text().replace('PianoProductBeforeExitBootServices','ChangedProductBeforeExitBootServices'))
   with self.assertRaises((ValueError,subprocess.CalledProcessError)):prepare.prepare(root,apply=True)
  self.assertEqual(before,{name:(ROOT/name).read_bytes()for name in prepare.CORE})
 def test_actual_native_core_provider_and_owner_retirement(self):
  root, installed = self.patched_core()
  dxe, image, memory = (installed[name].decode().replace('\r\n','\n') for name in prepare.CORE)
  actual='\n\n'.join((function(image,'CorePianoCurrentImageInfo'),
                      function(memory,'CorePianoCurrentMemoryMapKey'),
                      function(memory,'CoreTerminateMemoryMap'),function(dxe,'CoreExitBootServices')))
  inc=BASE/'MdePkg/Include';shared=ROOT/'uefi/components/product-handoff/Mu_Basecore/MdePkg/Include'
  with tempfile.TemporaryDirectory(prefix='piano-late-ebs-')as directory:
   p=Path(directory);(p/'PianoActualNativeExit.h').write_text(actual)
   linux=(ROOT/'uefi/components/os-boot/PianoLinuxEfiSession.c').read_text()
   (p/'PianoActualInitrdCopy.h').write_text(function(linux,'Overlap')+'\n'+function(linux,'LoadInitrd'))
   exe=p/'late';command=['cc','-std=gnu11','-DNO_MSABI_VA_FUNCS','-DPIANO_PRODUCT_NATIVE_LATE=1','-fshort-wchar','-Wall','-Wextra','-Werror',
     '-Wno-unused-parameter','-Wno-misleading-indentation','-g','-fsanitize=address,undefined','-fno-pie','-no-pie',
      '-I'+str(inc),'-I'+str(inc/'X64'),'-I'+str(shared),*core_include_flags(ROOT),'-I'+str(ROOT/'uefi/components/nv'),'-I'+str(ROOT/'uefi/components/ext4'),'-I'+str(ROOT/'tests/native'),'-I'+str(p),
     '-Wno-deprecated-declarations','-I'+str(BASE/'CryptoPkg/Include'),
     str(ROOT/'tests/native/PianoLateHandoffTest.c'),str(ROOT/'uefi/components/product-handoff/PianoLateHandoff.c'),
     str(ROOT/'uefi/components/product-handoff/Mu_Basecore/MdePkg/Library/PianoProductExitLib/PianoProductExitLib.c'),
     str(ROOT/'uefi/components/os-boot/PianoCpuInput.c'),'-lcrypto','-o',str(exe)]
   subprocess.run(command,check=True,timeout=60)
   for case in (*range(30),40,41,*range(50,74)):subprocess.run([str(exe),str(case)],check=True,timeout=60)
   native=p/'native-launch';joint=list(command)
   joint[joint.index(str(ROOT/'tests/native/PianoLateHandoffTest.c'))]=str(ROOT/'tests/native/PianoNativeLaunchTest.c')
   joint[joint.index('-o')+1]=str(native)
   joint.insert(joint.index('-o'),str(ROOT/'uefi/core/usb/PianoFastbootLaunch.c'))
   joint.insert(joint.index('-o'),str(ROOT/'uefi/core/usb/PianoFastbootBoot.c'))
   subprocess.run(joint,check=True,timeout=60)
   for case in range(20,28):subprocess.run([str(native),str(case)],check=True,timeout=60)
   linux=p/'native-linux';combined=list(joint)
   combined[combined.index(str(ROOT/'tests/native/PianoNativeLaunchTest.c'))]=str(ROOT/'tests/native/PianoNativeLinuxSessionTest.c')
   fdt=BASE/'MdePkg/Library/BaseFdtLib/libfdt/libfdt'
   combined +=['-I'+str(ROOT/'uefi/handoff/early-memory'),'-I'+str(fdt),'-I'+str(ROOT/'upstream/Mu-Silicium/Silicon/Silicium/SiliciumPkg/Include')]
   combined +=['-I'+str(ROOT/'uefi/components/board-identity'),
      '-I'+str(ROOT/'upstream/Mu-Silicium/Silicon/Qualcomm/QcomPkg/Include'),
      str(ROOT/'uefi/components/board-identity/PianoBluetoothAddress.c'),
      str(ROOT/'uefi/components/board-identity/PianoFactoryNvmem.c'),
      str(ROOT/'uefi/components/board-identity/PianoSpeakerCalibration.c'),
      str(ROOT/'uefi/components/board-identity/PianoWifiAddress.c'),
      '-I'+str(ROOT/'uefi/components/rtc'),str(ROOT/'uefi/components/rtc/PianoRtcOffset.c')]
   combined +=['-ffunction-sections','-fdata-sections','-Wl,--gc-sections',str(ROOT/'uefi/core/product/PianoProductBootObjects.c'),str(ROOT/'uefi/components/os-boot/PianoLinuxEfiSession.c'),str(ROOT/'uefi/core/display/PianoPanelSelection.c'),str(ROOT/'tests/native/PianoLinuxFdtHost.c')]
   combined +=[str(fdt/name)for name in ('fdt.c','fdt_ro.c','fdt_rw.c','fdt_wip.c','fdt_sw.c','fdt_check.c','fdt_empty_tree.c')]
   combined[combined.index('-o')+1]=str(linux)
   subprocess.run(combined,check=True,timeout=60)
   for case in range(30,38):subprocess.run([str(linux),str(case)],check=True,timeout=60)
 def test_actual_aarch64_sources_and_no_current_mu_mutation(self):
  before={name:(ROOT/name).read_bytes()for name in prepare.CORE}
  inc=BASE/'MdePkg/Include';shared=ROOT/'uefi/components/product-handoff/Mu_Basecore/MdePkg/Include'
  for name in ('PianoLateHandoff.c','PianoDeviceTreeFixup.c','Mu_Basecore/MdePkg/Library/PianoProductExitLib/PianoProductExitLib.c','Mu_Basecore/MdePkg/Library/PianoProductExitLibNull/PianoProductExitLibNull.c'):
   subprocess.run([str(TOOLCHAIN/'bin/clang'),'--target=aarch64-windows-msvc','-ffreestanding',
     '-fshort-wchar','-fsyntax-only','-Wall','-Wextra','-Werror','-I'+str(inc),'-I'+str(inc/'AArch64'),
      '-I'+str(shared),*core_include_flags(ROOT),'-I'+str(ROOT/'uefi/handoff/early-memory'),
      '-I'+str(ROOT/'uefi/components/board-identity'),
      '-I'+str(ROOT/'uefi/components/rtc'),
     '-I'+str(ROOT/'upstream/Mu-Silicium/Silicon/Silicium/SiliciumPkg/Include'),str(ROOT/'uefi/components/product-handoff'/name)],check=True)
  self.assertEqual(before,{name:(ROOT/name).read_bytes()for name in prepare.CORE})
if __name__=='__main__':unittest.main()
