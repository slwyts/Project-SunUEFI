"""Inspect native binary packages with RPM's own metadata reader."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from package.rpm_builder import build_rpm


def query(archive, fields):
    return subprocess.check_output(
        ['rpm', '-qp', '--nosignature', '--qf', fields, archive], text=True)


@unittest.skipUnless(shutil.which('rpm') and shutil.which('rpmbuild'), 'Requires RPM build tools')
class RpmBuilderTests(unittest.TestCase):
    def test_empty_metapackage_keeps_versioned_dependencies(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            tree = work / 'meta'
            tree.mkdir()
            archive = build_rpm(work, tree, name='kernel-meta', version='1.2', epoch=2,
                                requires=('kernel-image = 1.2-1', 'kernel-boot >= 1.0'))
            self.assertEqual(query(archive, '%{EPOCH}:%{VERSION}-%{RELEASE}'), '2:1.2-1')
            self.assertEqual(query(archive, '%{ARCH}'), 'noarch')
            self.assertEqual(query(archive, '[%{FILENAMES}]'), '')
            dependencies = query(archive, '[%{REQUIRENAME} %{REQUIREFLAGS:depflags} %{REQUIREVERSION}\\n]')
            self.assertIn('kernel-image = 1.2-1', dependencies.splitlines())
            self.assertIn('kernel-boot >= 1.0', dependencies.splitlines())

    def test_config_and_install_scripts_survive_packaging(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            tree = work / 'staged files'
            (tree / 'etc').mkdir(parents=True)
            (tree / 'etc/example.conf').write_text('setting=1\n')
            archive = build_rpm(work, tree, name='example', version='1', arch='aarch64',
                                post='echo installed\n', preun='echo removing\n')
            self.assertEqual(query(archive, '%{ARCH}'), 'aarch64')
            self.assertEqual(query(archive, '[%{FILENAMES}]'), '/etc/example.conf')
            self.assertEqual(set(query(archive, '[%{FILEFLAGS:fflags}]')), {'c', 'n'})
            self.assertEqual(query(archive, '%{POSTIN}'), 'echo installed')
            self.assertEqual(query(archive, '%{PREUN}'), 'echo removing')
