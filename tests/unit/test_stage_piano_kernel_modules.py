"""Real sealed module identity and derived-root boundary checks, no device."""
from pathlib import Path
import sys
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools'))
import stage_piano_kernel_modules as stage


class KernelModuleStageTests(unittest.TestCase):
    def test_copied_modules_keep_release_bytes_and_drop_host_links(self):
        with tempfile.TemporaryDirectory() as directory:
            kernel = Path(directory)
            source = kernel / 'modules/lib/modules/test'
            source.mkdir(parents=True)
            module = source / 'driver.ko'
            module.write_bytes(b'stripped module')
            index = source / 'modules.dep'
            index.write_text('driver.ko:\n')
            for name in ('build', 'source'):
                (source / name).symlink_to(kernel)
            manifest = {
                'kernel_release': 'test',
                'modules': [{'path': 'lib/modules/test/driver.ko', 'sha256': stage.sha(module)}],
                'module_summary': {'index_sha256': {'lib/modules/test/modules.dep': stage.sha(index)}},
            }
            target = kernel / 'image/usr/lib/modules/test'
            stage.copy_modules(kernel, manifest, target)
            self.assertEqual(set(target.iterdir()), {target / 'driver.ko', target / 'modules.dep'})
            self.assertEqual((target / 'driver.ko').read_bytes(), module.read_bytes())
            index.write_text('')
            with self.assertRaisesRegex(ValueError, 'module index differs'):
                stage.copy_modules(kernel, manifest, kernel / 'bad-index')
            module.write_bytes(b'different module')
            with self.assertRaisesRegex(ValueError, 'module hash differs'):
                stage.copy_modules(kernel, manifest, kernel / 'bad-module')

    def test_release_image_dtb_and_modules_match_the_manifest(self):
        artifact = ROOT / 'artifacts/kernels/release'
        if not (artifact / 'board.dtb').is_file():
            self.skipTest('Build the Piano kernel and DTB with ./build.sh linux')
        metadata, digest = stage.inspect(artifact)
        self.assertEqual(metadata['dtb']['sha256'], stage.sha(artifact / 'board.dtb'))
        self.assertEqual(metadata['module_summary']['count'], len(metadata['modules']))
        self.assertEqual(digest, stage.sha(artifact / 'manifest.json'))

    def test_original_base_and_symlink_destinations_are_rejected_before_write(self):
        with self.assertRaisesRegex(ValueError,'derived workspace'):
            stage.stage(ROOT/'artifacts/distros/debian13-arm64-v1/rootfs',ROOT/'artifacts/kernels/release')
        with tempfile.TemporaryDirectory(dir=ROOT/'build',prefix='module-stage-')as temporary:
            root=Path(temporary);(root/'usr').symlink_to('/usr')
            with self.assertRaisesRegex(ValueError,'symlink'):
                stage.safe_target(root,Path('usr/lib/modules'))
            self.assertEqual(list(root.iterdir()),[root/'usr'])


if __name__=='__main__':unittest.main()
