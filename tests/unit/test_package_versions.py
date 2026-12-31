"""Fixed-version native packages must raise their version when build inputs change."""
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))

import check_package_versions as versions


def commit_exists(ref):
    return subprocess.run(['git', '-C', ROOT, 'rev-parse', '--verify', '--quiet', ref + '^{commit}'],
                          stdout=subprocess.DEVNULL).returncode == 0


class PackageVersionTests(unittest.TestCase):
    def test_repository_packages_keep_versions_ahead_of_changed_inputs(self):
        compared, problems = versions.check(ROOT)
        self.assertEqual(problems, [])
        if not compared:
            self.skipTest('no earlier commit is available to compare')

    def test_worktree_and_commit_inputs_hash_the_same_way(self):
        for package in versions.PACKAGES:
            with self.subTest(package=package):
                self.assertEqual(versions.state(ROOT, None, package)['inputs'],
                                 versions.state(ROOT, 'HEAD', package)['inputs'])

    def test_changed_inputs_without_a_higher_version_fail(self):
        before = {'piano-camera': {'version': '1.0-3', 'inputs': 'a'},
                  'xiaomi-keyboard-auth': {'version': '1.0-1', 'inputs': 'a'}}
        after = {'piano-camera': {'version': '1.0-3', 'inputs': 'b'},
                 'xiaomi-keyboard-auth': {'version': '1.0-2', 'inputs': 'b'}}

        def fake_state(root, commit, package):
            return dict((after if commit is None else before)[package])

        with patch.object(versions, 'baselines', return_value=['0' * 40]), \
                patch.object(versions, 'state', side_effect=fake_state):
            _, problems = versions.check(ROOT)
        self.assertEqual(len(problems), 1)
        self.assertIn('piano-camera', problems[0])

    def test_version_order(self):
        self.assertTrue(versions.newer('1.0-4', '1.0-3'))
        self.assertTrue(versions.newer('1.1-1', '1.0-9'))
        self.assertTrue(versions.newer('1.0-10', '1.0-9'))
        self.assertFalse(versions.newer('1.0-3', '1.0-3'))
        self.assertFalse(versions.newer('1.0-2', '1.0-3'))

    def test_commits_that_broke_publication_are_detected(self):
        # d6ceded3 changed piano-camera and xiaomi-keyboard-auth inputs and kept both versions.
        if not commit_exists('d6ceded3') or not commit_exists('9ad33156'):
            self.skipTest('history before the failing commits is not available')
        for package in versions.PACKAGES:
            with self.subTest(package=package):
                old = versions.state(ROOT, '9ad33156', package)
                changed = versions.state(ROOT, 'd6ceded3', package)
                self.assertNotEqual(old['inputs'], changed['inputs'])
                self.assertEqual(old['version'], changed['version'])
                current = versions.state(ROOT, None, package)
                self.assertTrue(versions.newer(current['version'], changed['version']))


if __name__ == '__main__':
    unittest.main()
