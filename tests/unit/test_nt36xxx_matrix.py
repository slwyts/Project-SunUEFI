"""Compile and exercise the kernel's real integer THP decoder under sanitizers."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
NATIVE = ROOT / 'tests/native/input'
PATCH = ROOT / 'patches/linux/7.3/0499-LOCAL-input-nt36532e-matrix.patch'
SOURCE = Path('drivers/input/touchscreen/nt36532e')


class Nt36xxxMatrixTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reason = None
        if not shutil.which('cc') or not shutil.which('make'):
            cls.reason = 'Host C compiler or make unavailable'
            return
        cls.workspace = tempfile.TemporaryDirectory(prefix='nt36xxx-matrix-')
        folder = Path(cls.workspace.name)
        subprocess.run(['git', 'apply', '--no-index',
                        '--include=' + str(SOURCE / 'nt36xxx-matrix.c'),
                        '--include=' + str(SOURCE / 'nt36xxx-matrix.h'), str(PATCH)],
                       cwd=folder, check=True)
        subprocess.run(['git', 'apply', '--no-index', '--unidiff-zero',
                        NATIVE / 'Nt36xxxMatrixTest.patch'],
                       cwd=folder / SOURCE, check=True)
        cls.binary = folder / 'matrix-test'
        subprocess.run(['make', '-s', '-f', NATIVE / 'Makefile', cls.binary.name],
                       cwd=folder, check=True)

    @classmethod
    def tearDownClass(cls):
        if not cls.reason:
            cls.workspace.cleanup()

    def run_case(self, case):
        if self.reason:
            self.skipTest(self.reason)
        # The core allocates nothing; leak tracing requires ptrace permissions
        # on some hosts, while address/undefined checks work without them.
        env = dict(os.environ, ASAN_OPTIONS='detect_leaks=0:abort_on_error=1',
                   UBSAN_OPTIONS='halt_on_error=1:print_stacktrace=1')
        subprocess.run([str(self.binary), case], env=env, check=True, timeout=10)

    def test_malformed_payloads_cannot_seed_reference_or_overrun_buffers(self):
        self.run_case('validation')

    def test_capacity_and_geometry_bounds(self):
        self.run_case('capacity')

    def test_type_probe_reference_learning_and_epoch_reset(self):
        self.run_case('reference')

    def test_row_and_column_interference_preserves_local_touch(self):
        self.run_case('interference')

    def test_single_touch_adjacent_fingers_and_idle_release(self):
        self.run_case('contacts')

    def test_palm_threshold_and_separate_finger(self):
        self.run_case('palms')

    def test_quiet_range_49_skips_filter_but_50_preserves_contact_results(self):
        self.run_case('quiet-boundary')

    def test_quiet_signed_drift_truncates_toward_zero(self):
        self.run_case('quiet-drift')


if __name__ == '__main__':
    unittest.main()
