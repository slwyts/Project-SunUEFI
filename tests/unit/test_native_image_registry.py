"""Actual native loader records only returned successful image handles."""
import platform
from pathlib import Path
import subprocess
import tempfile
import unittest
from core_source import core_source

ROOT = Path(__file__).resolve().parents[2]
HOST_PROCESSOR_BIND = 'AArch64' if platform.machine() in ('aarch64', 'arm64') else 'X64'
INC = ROOT / 'upstream/Mu-Silicium/Mu_Basecore/MdePkg/Include'

class NativeImageRegistryTests(unittest.TestCase):
    def test_actual_loader_registry_and_reentrant_lookup(self):
        with tempfile.TemporaryDirectory(prefix='native-images-') as td:
            d = Path(td)
            for name in ('NativeProbe.c', 'PianoNativeImages.h'):
                (d / name).symlink_to(core_source(name, ROOT))
            (d / 'NativeProbeTable.h').symlink_to(ROOT / 'tests/native/PianoNativeImageRegistryTable.h')
            exe = d / 'registry'
            result = subprocess.run(['cc', '-std=gnu11', '-fshort-wchar', '-Wall', '-Wextra', '-Werror',
                '-Wno-misleading-indentation', '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                '-I'+str(INC), '-I'+str(INC/HOST_PROCESSOR_BIND), '-I'+str(d),
                str(ROOT / 'tests/native/PianoNativeImageRegistryTest.c'), '-o', str(exe)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
            subprocess.run([str(exe)], check=True)

if __name__ == '__main__':
    unittest.main()
