"""Round-trip real SimpleInit settings with a host UEFI variable service."""
from pathlib import Path
import platform
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class SimpleInitConfigTests(unittest.TestCase):
    def test_menu_settings(self):
        include = ROOT / 'upstream/Mu-Silicium/Mu_Basecore/MdePkg/Include'
        arch = 'AArch64' if platform.machine() in ('aarch64', 'arm64') else 'X64'
        source = ROOT / 'upstream/simple-init'
        with tempfile.TemporaryDirectory() as out:
            executable = Path(out) / 'config'
            subprocess.run([
                'cc', '-std=gnu11', '-fshort-wchar', '-DNO_MSABI_VA_FUNCS', '-DPIANO_PRODUCT_GUI_PUMP=1',
                '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter', '-fsanitize=address,undefined',
                '-fno-pie', '-no-pie', '-ffunction-sections', '-fdata-sections', '-Wl,--gc-sections',
                '-I' + str(include), '-I' + str(include / arch),
                '-I' + str(source / 'include'), '-I' + str(source / 'src/confd'),
                *[source / 'src' / name for name in ('confd/file_conf.c', 'confd/store.c',
                                                      'lib/list.c', 'lib/strings.c')],
                'uefi/components/simple-init/piano_config.c', 'tests/native/PianoSimpleInitConfigTest.c',
                '-o', executable,
            ], cwd=ROOT, check=True, timeout=60)
            subprocess.run([executable], cwd=ROOT, check=True, timeout=10)
