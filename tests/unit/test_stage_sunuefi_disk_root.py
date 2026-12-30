"""Stage the partition plan in a disposable root, without touching a block device."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from device import stage_sunuefi_disk_root as disk


class DiskRootTests(unittest.TestCase):
    def setUp(self):
        workspace = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(disk, 'BASE', workspace))
        (workspace / 'linux').symlink_to(ROOT / 'linux', target_is_directory=True)
        self.root = workspace / 'build/distros/test/rootfs'
        self.root.mkdir(parents=True)
        self.esp, self.linux = str(uuid4()), str(uuid4())
        self.plan = {'new_partitions': [
            {'name': 'sunuefi_esp', 'partition_guid': self.esp},
            {'name': 'sunuefi_root', 'partition_guid': self.linux},
        ]}

    def test_only_the_two_planned_partitions_are_writable(self):
        disk.stage(self.root, self.plan)
        rules = (self.root / 'etc/udev/rules.d/01-piano-protect-android.rules').read_text()
        exceptions = [line.split('"')[1] for line in rules.splitlines() if 'ID_PART_ENTRY_UUID' in line]
        self.assertCountEqual(exceptions, [self.linux, self.esp])
        self.assertNotIn('ID_FS_LABEL', rules)
        self.assertNotIn('KERNELS!=', rules)
        self.assertIn('KERNELS=="1d84000.*", GOTO=', rules)
        self.assertIn('blockdev --setro', rules)
        policy = json.loads((self.root / 'etc/piano/root-policy.json').read_text())
        self.assertEqual(policy['root_partuuid'], self.linux)
        self.assertEqual(policy['esp_partuuid'], self.esp)
        fstab = (self.root / 'etc/fstab').read_text()
        self.assertIn(f'PARTUUID={self.linux} / ext4 ', fstab)
        self.assertIn(f'PARTUUID={self.esp} /boot/efi vfat ', fstab)

    def test_invalid_partition_plan_cannot_change_the_tree(self):
        for value in ('*', self.esp, '00000000-0000-0000-0000-000000000000'):
            with self.subTest(value=value):
                self.plan['new_partitions'][1]['partition_guid'] = value
                with self.assertRaises(ValueError):
                    disk.stage(self.root, self.plan)
                self.assertEqual(list(self.root.iterdir()), [])
