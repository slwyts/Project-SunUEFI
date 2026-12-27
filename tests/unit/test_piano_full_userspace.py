"""Actual overlay preservation and RAM-entry block-root refusal, no device."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools'))
import stage_piano_full_userspace as stage
from package_bsp import payload
from desktop.power_migration import POWER_DEFAULTS, RETIRED_OVERLAY


class PianoFullUserspaceTests(unittest.TestCase):
    def test_complete_real_overlay_keeps_hardware_services_and_replaces_only_root_policy(self):
        source=ROOT/'upstream/debian-piano-current'
        if not source.is_dir():self.skipTest('Pinned source not fetched')
        with tempfile.TemporaryDirectory() as temporary, patch.object(stage, 'ROOT', Path(temporary)):
            (stage.ROOT / 'linux').symlink_to(ROOT / 'linux', target_is_directory=True)
            target = stage.ROOT / 'build/distros/rootfs'
            target.mkdir(parents=True)
            result=stage.stage(target,source)
            for name in ('display-start','touch-start','keyboard-start','radio-start','adsp-start','audio-start','video-start','camera-start'):
                relative=Path('usr/lib/piano')/name
                self.assertEqual((target/relative).read_bytes(),(source/'rootfs/overlay'/relative).read_bytes())
            for path in (source/'rootfs/overlay/etc/systemd/system').glob('piano-*.service'):
                if path.name=='piano-swapfile.service':continue
                self.assertEqual((target/'etc/systemd/system'/path.name).read_bytes(),path.read_bytes())
            self.assertNotIn('userdata',(target/'etc/fstab').read_text())
            self.assertEqual(os.readlink(target/'etc/systemd/system/piano-swapfile.service'),'/dev/null')
            self.assertEqual(os.readlink(target/'etc/systemd/system/qbootctl.service'),'/dev/null')
            rules = (target / 'etc/udev/rules.d/01-piano-protect-android.rules').read_text()
            self.assertIn('UDISKS_IGNORE', rules)
            self.assertIn('blockdev --setro', rules)
            self.assertNotIn('GOTO=', rules)
            self.assertFalse(result['piano_boot_verified'])
            for relative in RETIRED_OVERLAY - {POWER_DEFAULTS}:
                path = target / relative
                self.assertFalse(path.exists() or path.is_symlink(), relative)
            defaults = (target / POWER_DEFAULTS).read_text()
            self.assertIn('idle-delay=uint32 120', defaults)
            self.assertIn('sleep-inactive-battery-timeout=300', defaults)
            self.assertNotIn('power-button-action', defaults)
            self.assertNotIn('power-static', defaults)
            self.assertIn('MemorySleepMode=deep',
                          (target / 'etc/systemd/sleep.conf.d/piano.conf').read_text())
            _, packaged = payload(['camera'])
            for row, _ in packaged:
                path = target / row['path']
                self.assertFalse(path.exists() or path.is_symlink(), row['path'])
            subprocess.run(['bash','-n',str(target/'pianoinit')],check=True)

            for row, data in packaged:
                path = target / row['path']
                path.parent.mkdir(parents=True, exist_ok=True)
                if row['type'] == 'symlink':
                    path.symlink_to('installed-config')
                else:
                    # Use different bytes to detect even a same-file overwrite.
                    path.write_bytes(data + b'\n# installed configuration\n')
            for desktop in ('gnome', 'kde'):
                units = target / 'etc/systemd/system'
                suspend = ('sleep.target', 'suspend.target')
                hibernation = ('hibernate.target', 'hybrid-sleep.target', 'suspend-then-hibernate.target')
                for unit in (*suspend, *hibernation):
                    (units / unit).unlink(missing_ok=True)
                    (units / unit).symlink_to('/dev/null')
                stage.stage(target, source, desktop=desktop)
                for unit in suspend:
                    path = units / unit
                    self.assertFalse(path.exists() or path.is_symlink(), unit)
                for unit in hibernation:
                    self.assertEqual((units / unit).readlink(), Path('/dev/null'))
                for row, data in packaged:
                    path = target / row['path']
                    if row['type'] == 'symlink':
                        self.assertEqual(os.readlink(path), 'installed-config', row['path'])
                    else:
                        self.assertEqual(path.read_bytes(), data + b'\n# installed configuration\n', row['path'])

    @unittest.skipUnless(shutil.which('bwrap'),'bwrap required')
    def test_actual_entry_refuses_android_root_before_any_mount(self):
        script=ROOT/'linux/userspace/pianoinit'
        (ROOT/'build').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT/'build',prefix='ram-entry-test-')as temporary:
            path=Path(temporary);(path/'proc').mkdir();(path/'usr').mkdir()
            (path/'bin').symlink_to('usr/bin');(path/'lib').symlink_to('usr/lib');(path/'lib64').symlink_to('usr/lib')
            (path/'pianoinit').write_bytes(script.read_bytes());(path/'pianoinit').chmod(0o755)
            (path/'proc/cmdline').write_text('root=PARTLABEL=userdata piano.root=ram\n')
            result=subprocess.run(['bwrap','--unshare-user','--unshare-pid','--die-with-parent',
                '--ro-bind',str(path),'/','--ro-bind','/usr','/usr','--','/bin/bash','/pianoinit'],
                capture_output=True,text=True)
            self.assertEqual(result.returncode,1,result.stdout+result.stderr)
            self.assertIn('Android block-root arguments are forbidden',result.stdout)
            self.assertFalse((path/'run').exists())


if __name__=='__main__':unittest.main()
