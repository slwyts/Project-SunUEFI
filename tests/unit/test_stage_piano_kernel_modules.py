"""Real sealed module identity and derived-root boundary checks, no device."""
from pathlib import Path
import sys
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools'))
import stage_piano_kernel_modules as stage


class KernelModuleStageTests(unittest.TestCase):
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
