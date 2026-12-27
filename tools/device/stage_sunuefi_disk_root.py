#!/usr/bin/env python3
"""Stage only the two planned SunUEFI partitions in a derived distro tree."""
import argparse
import json
from pathlib import Path
import shutil
import sys
from uuid import UUID

BASE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BASE / 'tools'))
from package.hooks import render


def stage(root, plan):
    root = root.resolve()
    if not root.is_relative_to(BASE / 'build/distros') or not root.is_dir():
        raise ValueError('Expected derived workspace distro')
    esp, linux = plan['new_partitions']
    if (esp['name'], linux['name']) != ('sunuefi_esp', 'sunuefi_root'):
        raise ValueError('Unexpected partition names')
    # A udev match accepts globs. Only write literal GUIDs from the partition plan.
    rid, eid = (UUID(part['partition_guid']) for part in (linux, esp))
    if rid == eid or not rid.int or not eid.int:
        raise ValueError('Expected two distinct nonzero partition GUIDs')
    rules = render(BASE / 'linux/rootfs/udev/partition.rules.in',
                   root_partuuid=rid, esp_partuuid=eid)
    policy = {'version': 1, 'mode': 'partition', 'root_partuuid': str(rid),
              'root_label': 'sunuefi_root', 'esp_partuuid': str(eid), 'esp_label': 'sunuefi_esp'}
    files = {
        'etc/piano/root-policy.json': json.dumps(policy, indent=2) + '\n',
        'etc/fstab': ('# Dedicated SunUEFI partitions; no Android mounts.\n'
                      f'PARTUUID={rid} / ext4 defaults,noatime 0 1\n'
                      f'PARTUUID={eid} /boot/efi vfat umask=0077,nofail,x-systemd.device-timeout=10s 0 2\n'),
        'etc/udev/rules.d/01-piano-protect-android.rules': rules,
    }
    helpers = ('usr/lib/piano/piano-ram-hardware-prepare', 'usr/local/sbin/piano-debug-bootstrap')
    for name in (*files, *helpers, 'boot/efi'):
        target = root / name
        if target.is_symlink() or any(parent.is_symlink() for parent in target.parents):
            raise ValueError('Refuse writing through a guest symlink: ' + name)
    (root / 'boot/efi').mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    for name in helpers:
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(BASE / 'linux/userspace' / target.name, target)
    disk = root / 'usr/lib/piano/piano-disk-hardware-prepare'
    disk.unlink(missing_ok=True)
    disk.symlink_to('piano-ram-hardware-prepare')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rootfs', type=Path, required=True)
    parser.add_argument('--plan', type=Path, required=True)
    args = parser.parse_args()
    try:
        stage(args.rootfs, json.loads(args.plan.read_text()))
    except ValueError as exc:
        parser.error(str(exc))
    print('staged disk root policy, two PARTUUID mounts, original partitions read-only, shared hardware helper')
