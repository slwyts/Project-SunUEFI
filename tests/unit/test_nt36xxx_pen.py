"""Exercise the kernel pen parser and integer maths, not hardware behaviour."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
NATIVE = ROOT / 'tests/native/input'
PATCH = ROOT / 'patches/linux/7.3/0532-LOCAL-input-nt36532e-pen.patch'
SOURCE = Path('drivers/input/touchscreen/nt36532e')
CALIBRATION = ROOT / 'linux/bsp/common/usr/share/piano/pen/calibration'


@unittest.skipUnless(shutil.which('cc') and shutil.which('git') and shutil.which('make'),
                     'C compiler, Git and make required')
class Nt36xxxPenTests(unittest.TestCase):
    def test_real_calibration_and_integer_boundaries(self):
        with tempfile.TemporaryDirectory(prefix='nt36xxx-pen-') as directory:
            work = Path(directory)
            subprocess.run(['git', 'apply', '-p1',
                            '--include=' + str(SOURCE / 'nt36xxx-pen.c'),
                            '--include=' + str(SOURCE / 'nt36xxx-pen.h'),
                            str(PATCH)], cwd=work, check=True, capture_output=True)
            executable = work / 'pen-test'
            subprocess.run(['make', '-s', '-f', NATIVE / 'Makefile', executable.name],
                           cwd=work, check=True)
            subprocess.run([str(executable), str(CALIBRATION / 'piano-boe.ini'),
                            str(CALIBRATION / 'piano-csot.ini')], check=True, capture_output=True)


if __name__ == '__main__':
    unittest.main()
