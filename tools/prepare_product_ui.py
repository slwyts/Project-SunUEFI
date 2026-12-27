#!/usr/bin/env python3
"""Verify the patched firmware UI and stage the local menu and console resources."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

from apply_firmware_patches import patches
from prepare_product_console import prepare as prepare_console
from prepare_product_pump import ROOT, BASE, SI, PINS


def ui_patches(root):
    """Read the exact patched blob IDs recorded by git diff --full-index."""
    for row, patch in patches(root):
        if row.get('component') != 'product-ui':
            continue
        repo = row['repository']
        if row['base_commit'] != PINS[repo]:
            raise ValueError('Unexpected UI patch base: ' + repo)
        stats = subprocess.check_output(['git', 'apply', '--numstat', '-z', patch], cwd=root / repo)
        names = [stat.split(b'\t', 2)[2].decode() for stat in stats.split(b'\0') if stat]
        ids = re.findall(rb'^index [0-9a-f]{40}\.\.([0-9a-f]{40}) 100644$', patch.read_bytes(), re.M)
        if not names or len(names) != len(ids):
            raise ValueError('Use git diff --full-index for UI source changes: ' + patch.name)
        yield repo, patch, dict(zip(names, ids))


def prepare(root=ROOT, apply=False, check_pins=True):
    hashes = {}
    repositories = set()
    for repo, patch, expected in ui_patches(root):
        directory = root / repo
        if check_pins:
            actual = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=directory, text=True).strip()
            if actual != PINS[repo]:
                raise ValueError('Unexpected UI source commit: ' + repo)
        repositories.add(repo)
        # Check whole files so a second copy of a hook cannot pass a hunk check.
        objects = subprocess.check_output(['git', 'hash-object', '--no-filters', *expected],
                                          cwd=directory).splitlines()
        for name, actual in zip(expected, objects, strict=True):
            path = directory / name
            if path.is_symlink() or actual != expected[name]:
                raise ValueError(f'UI source differs from {patch.name}: {name}')
            hashes[repo + '/' + name] = hashlib.sha256(path.read_bytes()).hexdigest()
    if repositories != {BASE.rstrip('/'), SI.rstrip('/')}:
        raise ValueError('Missing Mu Basecore or SimpleInit UI patch')

    console = prepare_console(root, apply=apply)
    for relative in console['translated_files']:
        hashes[relative] = hashlib.sha256((root / relative).read_bytes()).hexdigest()
    staged = (
        ('uefi/components/simple-init/piano_bootmenu.c', SI + 'src/gui/interface/core/piano_bootmenu.c'),
        ('uefi/components/simple-init/piano_bootmenu.h', SI + 'src/gui/interface/core/piano_bootmenu.h'),
        ('uefi/components/simple-init/piano_boot_probe.c', SI + 'src/boot/piano_boot_probe.c'),
        ('uefi/components/simple-init/piano_boot_probe.h', SI + 'src/boot/piano_boot_probe.h'),
        ('uefi/components/simple-init/piano_efi_handoff.c', SI + 'src/boot/piano_efi_handoff.c'),
        ('uefi/components/simple-init/piano_efi_handoff.h', SI + 'src/boot/piano_efi_handoff.h'),
        ('uefi/components/android-boot/Include/PianoAndroidHandoff.h', SI + 'src/boot/PianoAndroidHandoff.h'),
    )
    for source_rel, relative in staged:
        data = (root / source_rel).read_bytes()
        path = root / relative
        if not path.is_file() or path.read_bytes() != data:
            if not apply:
                raise ValueError('Product menu source is stale: ' + relative)
            path.write_bytes(data)
        hashes[relative] = hashlib.sha256(data).hexdigest()
    return {
        'pin': PINS[BASE.rstrip('/')], 'simpleinit_pin': PINS[SI.rstrip('/')],
        'files': hashes, 'sha256': hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest(),
        'console': console, 'default_binding': 'PianoProductPumpLibNull',
        'product_requires_real_library_override': True,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('apply', 'verify'))
    parser.add_argument('--manifest', type=Path)
    args = parser.parse_args()
    result = json.dumps(prepare(apply=args.operation == 'apply'), indent=2) + '\n'
    if args.manifest:
        args.manifest.parent.mkdir(parents=True, exist_ok=True)
        args.manifest.write_text(result)
    print(result, end='')


if __name__ == '__main__':
    main()
