"""Check CPU model reporting in the patched kernel."""
from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from fdt import read_fdt

MODEL = 'Qualcomm Snapdragon 8 Elite Mobile Platform'
RECORD = ROOT / 'build/release/source-manifest.json'
SOURCE = (Path(json.loads(RECORD.read_text())['worktree']) / 'arch/arm64/kernel/cpuinfo.c'
          if RECORD.is_file() else ROOT / 'build/release/arch/arm64/kernel/cpuinfo.c')
BOARD = ROOT / 'artifacts/kernels/release/board.dtb'


class PianoCpuModelTests(unittest.TestCase):
    @unittest.skipUnless(BOARD.is_file(), 'Build the Piano DTB with ./build.sh linux')
    def test_kernel_dtb_has_the_model_for_all_eight_cores(self):
        tree = read_fdt(BOARD.read_bytes())['tree']
        models = [props.get('model') for props in tree.values() if props.get('device_type') == b'cpu\0']
        self.assertEqual(models, [MODEL.encode() + b'\0'] * 8)

    @unittest.skipUnless(SOURCE.is_file() and shutil.which('cc'), 'CPU source/native compiler unavailable')
    def test_actual_cpuinfo_patch_model_and_original_fallbacks(self):
        with tempfile.TemporaryDirectory(prefix='piano-cpuinfo-') as temporary:
            folder = Path(temporary)
            text = SOURCE.read_text()
            # Build the kernel helper unchanged against the host stubs.
            start = text.index('static void cpuinfo_show_model(')
            end = text.index('static int c_show(', start)
            (folder / 'cpuinfo-model.inc').write_text(text[start:end])
            harness = ROOT / 'tests/native/PianoCpuModelTest.c'
            binary = folder / 'cpuinfo'
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-I', folder,
                            harness, '-o', binary], check=True)
            for name, compat, expected in (
                (MODEL, '0', 'model name\t: ' + MODEL + '\n'),
                (MODEL, '1', 'model name\t: ' + MODEL + '\n'),
                ('no-model', '0', ''), ('no-node', '0', ''),
                ('no-model', '1', 'model name\t: ARMv8 Processor rev 7 (v8l)\n'),
                ('no-node', '1', 'model name\t: ARMv8 Processor rev 7 (v8l)\n'),
            ):
                with self.subTest(name=name, compat=compat):
                    result = subprocess.run([str(binary), name, compat], check=True, capture_output=True, text=True)
                    self.assertEqual(result.stdout, expected)

if __name__ == '__main__':
    unittest.main()
