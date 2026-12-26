"""Actual runtime compilation and exact kernel/stage refusal, no live root edit."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools'))
import build_piano_runtime_helpers as runtime


class PianoRuntimeBuilderTests(unittest.TestCase):
    def test_actual_canonical_compile_help_topology_and_module(self):
        if not(ROOT/'build/distros/piano-runtime-build/usr/lib/aarch64-linux-gnu/libc.a').exists():self.skipTest('Verified native ARM64 sysroot not prepared')
        if not(ROOT/'build/kernels/full-integration/Module.symvers').exists():self.skipTest('Full candidate kernel not built')
        with tempfile.TemporaryDirectory(prefix='runtime-build-test-',dir=ROOT/'build')as directory:
            output=Path(directory)/'bundle';args=runtime.parser().parse_args(['--output',str(output)])
            manifest=runtime.build(args);self.assertTrue(runtime.CAMERA_RUNTIME_PATHS <= manifest['runtime_files'].keys());self.assertFalse(manifest['hardware_verified'])
            self.assertEqual(manifest['kernel']['release'],runtime.DEFAULT_RELEASE)
            for name in runtime.PUBLIC_SOURCES:self.assertTrue(runtime.verify_elf(output/name)['static_no_pt_interp'])
            module=output/'v4l2loopback/v4l2loopback.ko'
            info=runtime.v4l2loopback.module_info(module,runtime.DEFAULT_RELEASE)
            self.assertEqual(info['vermagic'].split()[0],runtime.DEFAULT_RELEASE)
            with self.assertRaisesRegex(ValueError,'preserve prior'):runtime.build(args)
            destination=Path(directory)/'unused-stage'
            with self.assertRaisesRegex(ValueError,'derived'):runtime.stage(output,destination)

    def test_actual_kernel_release_mismatch(self):
        source=ROOT/'build/kernel-worktrees/piano-full-integration';build=ROOT/'build/kernels/full-integration'
        if not(build/'Module.symvers').exists():self.skipTest('Full candidate kernel not built')
        with self.assertRaisesRegex(ValueError,'release differs'):runtime.kernel_identity(build,source,runtime.UAPI_COMMIT,'7.2.6-wrong')
        identity=runtime.kernel_identity(build,source,runtime.UAPI_COMMIT,runtime.DEFAULT_RELEASE);self.assertEqual(identity['commit'],runtime.UAPI_COMMIT)

    def test_helper_help_and_invalid_arguments(self):
        public = ROOT / 'upstream/debian-piano-current'
        if not all((public / source).is_file() for source, _, _ in runtime.PUBLIC_SOURCES.values()):
            self.skipTest('Runtime sources not prepared')
        if not all(shutil.which(cmd) for cmd in ('make', 'cc', 'g++')):
            self.skipTest('Native build tools unavailable')
        with tempfile.TemporaryDirectory(prefix='runtime-helpers-') as directory:
            output = Path(directory)
            pen = ROOT / 'linux/userspace/pen'
            archive = output / 'pen-core/libpiano-pen-core.a'
            subprocess.run(['make', '-C', pen, 'OUT=' + str(archive.parent), archive], check=True)
            touch, _ = runtime.derive_touch_source(public, output)
            pd = public / runtime.PUBLIC_SOURCES['piano-pd-locator'][0]
            subprocess.run(['make', '-C', runtime.HELPER_SOURCE, 'OUT=' + str(output),
                            'PEN_INCLUDE=' + str(pen), 'TOUCH_SOURCE=' + str(touch),
                            'PD_SOURCE=' + str(pd)], check=True)
            for name in runtime.PUBLIC_SOURCES:
                with self.subTest(name=name):
                    help_result = subprocess.run([output / name, '--help'], capture_output=True,
                                                 text=True, timeout=5, check=True)
                    self.assertIn(name, help_result.stdout)
                    invalid = subprocess.run([output / name, '--invalid'], capture_output=True,
                                             text=True, timeout=5)
                    self.assertEqual(invalid.returncode, 2)
                    self.assertTrue(invalid.stderr)


if __name__=='__main__':unittest.main()
