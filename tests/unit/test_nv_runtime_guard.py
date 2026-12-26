import platform
from pathlib import Path
import sys,subprocess,tempfile,unittest
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'tools'))
HOST_PROCESSOR_BIND='AArch64' if platform.machine() in ('aarch64','arm64') else 'X64'
import prepare_nv_runtime_guard as guard
MARKER='  // The product has no persistent variable writer after ExitBootServices.'
INC=ROOT/'upstream/Mu-Silicium/Mu_Basecore/MdePkg/Include'
class RuntimeNvGuardTests(unittest.TestCase):
 def pinned_sources(self,root):
  # Pinned VariableRuntimeDxe sources, as the build's workspace checkout starts
  path=root/guard.FILE;path.parent.mkdir(parents=True);relative=guard.FILE[len(guard.BASE)+1:]
  path.write_bytes(subprocess.check_output(['git','-C',str(ROOT/guard.BASE),'show','HEAD:'+relative]))
  dxe=path.with_name('VariableDxe.c');dxe.write_bytes(subprocess.check_output(['git','-C',str(ROOT/guard.BASE),'show','HEAD:'+str(Path(relative).with_name('VariableDxe.c'))]))
  header=root/'uefi/components/nv/Include/Protocol/PianoNvFile.h';header.parent.mkdir(parents=True);header.write_bytes((ROOT/'uefi/components/nv/Include/Protocol/PianoNvFile.h').read_bytes())
  return path
 def compile_and_run(self, filename, *options):
  with tempfile.TemporaryDirectory(prefix='nv-guard-') as directory:
   source = ROOT / 'tests/native' / filename
   exe = Path(directory) / 'guard'
   subprocess.run(['cc','-std=gnu11','-fshort-wchar','-Wall','-Wextra','-Werror',
                   '-Wno-unused-parameter','-I'+str(INC),'-I'+str(INC/HOST_PROCESSOR_BIND),
                   '-I'+str(INC.parents[1]/'MdeModulePkg/Include'),
                   *options,str(source),'-o',str(exe)],check=True)
   subprocess.run([str(exe)],check=True)
 def test_exact_standard_entry_before_store_or_arguments(self):
  with tempfile.TemporaryDirectory() as directory:
   root = Path(directory)
   path = self.pinned_sources(root)
   guard.prepare(root, apply=True, check_pin=False)
   text = path.read_text()
   function = text.index('\nVariableServiceSetVariable (')
   begin = text.index(MARKER, function)
   end = text.index('  AuthFormat = ', function)
   self.assertLess(begin, end)
   (root / 'SetVariableGuard.inc').write_text(text[begin:end])
   self.compile_and_run('PianoNvRuntimeGuardTest.c', '-I'+directory)
 def test_file_snapshot_failures_freeze_only_when_safe(self):
  nv=ROOT/'uefi/components/nv'
  self.compile_and_run('PianoNvFileTest.c','-ffunction-sections','-fdata-sections','-Wl,--gc-sections',
    '-Wno-misleading-indentation','-I'+str(nv/'Include'),
    '-I'+str(ROOT/'uefi/core/storage'))
 def test_actual_runtime_properties_keep_variable_reads(self):
  self.compile_and_run('UnsupportedRealTimeClockLibTest.c')
 def test_pinned_and_idempotent(self):
  with tempfile.TemporaryDirectory()as d:
   root=Path(d);path=self.pinned_sources(root)
   first=guard.prepare(root,apply=True,check_pin=False);self.assertEqual(first,guard.prepare(root,apply=True,check_pin=False))
   text=path.read_text().replace('return EFI_UNSUPPORTED;\n  }\n\n  AuthFormat',
                                 'return EFI_SUCCESS;\n  }\n\n  AuthFormat',1);path.write_text(text)
   with self.assertRaises(ValueError):guard.prepare(root,apply=True,check_pin=False)
if __name__=='__main__':unittest.main()
