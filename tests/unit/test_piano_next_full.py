"""Canonical Next source/config/actual-module checks; no Image rebuild/device."""
from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
import build_piano_next_full as next_full

CANDIDATE = ROOT / 'artifacts/kernels/next-full/498569101e34'


class PianoNextFullTests(unittest.TestCase):
    def test_next_uses_the_release_defconfig(self):
        name = next_full.full.DEFCONFIG
        self.assertEqual(next_full.input_hashes()[name], next_full.sha(ROOT / name))

    def require_candidate(self):
        if not (next_full.WORK / '.git').exists() or not (CANDIDATE / 'manifest.json').exists():
            self.skipTest('needs the Next kernel worktree and its build from tools/build_piano_next_full.py')

    def test_actual_canonical_source_and_complete_config(self):
        self.require_candidate()
        proof = next_full.source_proof()
        self.assertEqual(proof['source_commit'], next_full.COMMIT)
        self.assertEqual(len(proof['canonical_device_patch_commits']), 17)
        self.assertEqual(len(proof['upstream_generic_patches_omitted']), 8)
        config = (CANDIDATE / 'config').read_text()
        next_full.full.validate_boot_config(next_full.full.config_values(config))

    def test_actual_sealed_candidate_readonly_recheck(self):
        self.require_candidate()
        before = next_full.sha(CANDIDATE / 'manifest.json')
        result = next_full.check_candidate(CANDIDATE)
        self.assertGreaterEqual(result['module_summary']['count'], len(next_full.REQUIRED_MODULES))
        self.assertTrue(result['module_summary']['complete_modules_dep_verified'])
        self.assertTrue(result['module_summary']['all_modinfo_dependencies_resolved'])
        self.assertEqual(before, next_full.sha(CANDIDATE / 'manifest.json'))

    def test_real_git_rejects_hidden_flags_changed_bytes_and_lineage(self):
        with tempfile.TemporaryDirectory(prefix='next-source-') as directory:
            work = Path(directory)
            name = 'Makefile'
            (work / name).write_text('VERSION = 7\n')
            def git(*args):
                return subprocess.check_output(['git', '-C', str(work), *args], text=True, stderr=subprocess.STDOUT).strip()
            git('init', '-q');git('add', name)
            git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture')
            commit = git('rev-parse', 'HEAD')
            with patch.object(next_full, 'COMMIT', commit), patch.object(next_full, 'OFFICIAL_BASE', commit), patch.object(next_full, 'UPSTREAM_OMITTED', {}):
                next_full.source_proof(work, commit)
                git('update-index', '--assume-unchanged', name)
                with self.assertRaisesRegex(ValueError, 'Hidden Git'):
                    next_full.source_proof(work, commit)
                git('update-index', '--no-assume-unchanged', name)
                (work / name).write_text((work / name).read_text() + '\n# drift\n')
                with self.assertRaisesRegex(ValueError, 'dirty'):
                    next_full.source_proof(work, commit)
                git('restore', name)
                (work / 'new').write_text('reviewed future extension')
                git('add', 'new');git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'descendant')
                descendant = git('rev-parse', 'HEAD')
                next_full.source_proof(work, descendant)
                disconnected = git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit-tree', 'HEAD^{tree}', '-m', 'unrelated')
                git('checkout', '--detach', disconnected)
                with self.assertRaisesRegex(ValueError, 'descend'):
                    next_full.source_proof(work, disconnected)

    def test_real_module_dependency_and_depmod_failures(self):
        self.require_candidate()
        state = json.loads((CANDIDATE / 'manifest.json').read_text())
        library = CANDIDATE / 'modules/lib/modules' / state['kernel_release']
        chosen = next(row for row in state['modules'] if row['depends'])
        source = CANDIDATE / 'modules' / chosen['path']
        with tempfile.TemporaryDirectory(prefix='next-module-') as directory:
            folder = Path(directory);targetlib = folder / 'lib/modules' / state['kernel_release']
            target = targetlib / source.relative_to(library)
            target.parent.mkdir(parents=True);shutil.copyfile(source, target)
            (targetlib / 'modules.dep').write_text(str(target.relative_to(targetlib)) + ':\n')
            with self.assertRaisesRegex(ValueError, 'modinfo module dependency'):
                next_full.validate_modules(folder, state['kernel_release'], required=())
            independent = next(row for row in state['modules'] if not row['depends'])
            target.unlink();source = CANDIDATE / 'modules' / independent['path']
            target = targetlib / source.relative_to(library);target.parent.mkdir(parents=True, exist_ok=True);shutil.copyfile(source, target)
            (targetlib / 'modules.dep').write_text(str(target.relative_to(targetlib)) + ': kernel/missing.ko\n')
            with self.assertRaisesRegex(ValueError, 'modules.dep dependency'):
                next_full.validate_modules(folder, state['kernel_release'], required=())
            (targetlib / 'modules.dep').write_text('')
            with self.assertRaisesRegex(ValueError, 'Incomplete modules.dep'):
                next_full.validate_modules(folder, state['kernel_release'], required=())
            (targetlib / 'modules.dep').write_text(str(target.relative_to(targetlib)) + ':\n')
            with self.assertRaisesRegex(ValueError, 'Required hardware modules'):
                next_full.validate_modules(folder, state['kernel_release'])

    def test_existing_artifact_and_input_tool_drift_rejected(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(next_full, 'ROOT', Path(directory)):
            artifacts = Path(directory) / 'artifacts/kernels/next-full/existing'
            artifacts.mkdir(parents=True)
            with self.assertRaisesRegex(ValueError, 'exists'):
                next_full.reserve_paths(Path(directory) / 'build/kernel-worktrees/next',
                                        Path(directory) / 'build/kernels/next-full/out', artifacts)
        with tempfile.TemporaryDirectory(prefix='next-input-') as directory:
            tool = Path(directory) / 'tool';tool.write_bytes(b'known tool')
            tools = {'paths': {'tool': str(tool)}, 'sha256': {'tool': next_full.sha(tool)}}
            inputs = next_full.input_hashes()
            next_full.check_hashes(inputs, tools)
            tool.write_bytes(b'drift')
            with self.assertRaisesRegex(ValueError, 'tool drifted'):
                next_full.check_hashes(inputs, tools)
        with self.assertRaisesRegex(ValueError, 'input drifted'):
            next_full.check_hashes({'config/release.json': '0' * 64}, {'paths': {}, 'sha256': {}})


if __name__ == '__main__':
    unittest.main()
