from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
POLICY = ROOT / 'linux/desktops/gnome/ambient-policy'


class GsdAmbientProfileTest(unittest.TestCase):
    def test_real_policy_low_light_and_recovery(self):
        if not shutil.which('cc') or not shutil.which('pkg-config'):
            self.skipTest('C compiler and GLib development files are required')
        flags = subprocess.run(['pkg-config', '--cflags', '--libs', 'glib-2.0'],
                               capture_output=True, text=True)
        if flags.returncode:
            self.skipTest('GLib development files are required')
        with tempfile.TemporaryDirectory(prefix='gsd-ambient-') as folder:
            work = Path(folder)
            source = ROOT / 'tests/native/GsdAmbientProfileTest.c'
            binary = work / 'policy'
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                            '-I', str(POLICY), str(source), '-o', str(binary),
                            *shlex.split(flags.stdout), '-lm'], check=True)
            subprocess.run([str(binary), str(POLICY / 'piano.ini')], check=True)


if __name__ == '__main__':
    unittest.main()
