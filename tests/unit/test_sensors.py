"""Check the shared RPM and pacman payload against the pinned sensor source."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from build import sensors
import build_fedora_rootfs as fedora


class SensorsTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('rpm') and shutil.which('rpmbuild'), 'Requires RPM build tools')
    def test_fedora_sensor_build_logs_to_a_path_and_packages_the_shared_runtime(self):
        release = json.loads((ROOT / 'config/release.json').read_text())
        if not (ROOT / release['sensors']['source'] / 'piano-sensors').is_dir():
            self.skipTest('Pinned sensor source not fetched')
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            log = root / 'build.log'
            packages = fedora.build_fedora_sensors(root / 'rootfs', root / 'work', fedora.policy(), release, log)
            (archive, metadata), = packages.values()
            self.assertEqual(metadata['name'], 'piano-sensors')
            self.assertIn('piano-sensors-import', log.read_text())
            files = subprocess.check_output(['rpm', '-qp', '--nosignature', '--qf',
                                             '[%{FILENAMES}\\n]', archive], text=True)
            self.assertEqual(set(files.splitlines()), {'/' + name for name in sensors.ARCH_RUNTIME})

    def test_rpm_and_pacman_adapt_services_without_changing_debian(self):
        config = json.loads((ROOT / 'config/release.json').read_text())['sensors']
        if not (ROOT / config['source'] / 'piano-sensors').is_dir():
            self.skipTest('Pinned sensor source not fetched')
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            deb, _ = sensors.source_workspace(root / 'deb', config)
            source, record = sensors.source_workspace(root / 'native', config, rpm_pacman=True)
            with self.assertRaisesRegex(ValueError, 'fresh output'):
                sensors.source_workspace(deb, config, rpm_pacman=True)
            pkg = root / 'pkg'
            subprocess.run(['make', '-sC', sensors.RPM_PACMAN_RECIPE, 'install',
                            f'SRCDIR={source}', f'DESTDIR={pkg}'], check=True)
            self.assertEqual({p.relative_to(pkg).as_posix() for p in pkg.rglob('*') if p.is_file()},
                             sensors.ARCH_RUNTIME)
            self.assertEqual(json.loads((pkg / 'usr/share/doc/piano-sensors/source.json').read_text()), record)
            units = pkg / 'usr/lib/systemd/system'
            compatible = 'device-tree-compatible(xiaomi,piano)'
            for name in ('piano-sensors-import', 'adsprpcd-sensorspd'):
                unit = (units / f'{name}.service').read_text()
                self.assertIn('ConditionFirmware=' + compatible, unit.splitlines())
                self.assertNotIn('piano-adsp.service', unit)
                self.assertNotIn('/usr/sbin/', unit)
                self.assertNotIn('/usr/libexec/', unit)
                original = (deb / f'piano-sensors/debian/piano-sensors.{name}.service').read_text()
                self.assertIn('/usr/libexec/piano-sensors/', original)
                self.assertNotIn('ConditionFirmware=', original)
                if name == 'adsprpcd-sensorspd':
                    self.assertIn('After=piano-sensors-import.service piano-adsp.service', original.splitlines())
                    self.assertIn('After=piano-sensors-import.service', unit.splitlines())
                    self.assertIn('ExecStart=/usr/bin/adsprpcd sensorspd', unit.splitlines())
            for name in ('adsprpcd', 'adsprpcd_audiopd'):
                dropin = units / f'{name}.service.d/60-piano.conf'
                self.assertIn('ConditionFirmware=!' + compatible, dropin.read_text().splitlines())
            helpers = pkg / 'usr/lib/piano-sensors'
            self.assertIn('/usr/lib/piano-sensors/piano-sensors-lp-table',
                          (helpers / 'piano-sensors-import').read_text())
            for helper in helpers.iterdir():
                self.assertEqual(helper.stat().st_mode & 0o777, 0o755)


if __name__ == '__main__':
    unittest.main()
