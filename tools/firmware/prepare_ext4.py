#!/usr/bin/env python3
"""Stage the fixed lwext4 filesystem library in the disposable product tree."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import urllib.request

from apply_firmware_patches import patches


def prepare(root, target):
    root, target = Path(root), Path(target)
    config = json.loads((root / 'config/uefi-ext4.json').read_text())
    cache = root / 'build/source-cache' / ('lwext4-' + config['commit'] + '.tar.gz')
    if not cache.exists():
        cache.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(config['url'], timeout=60) as response:
            data = response.read(2 * 1024 * 1024)
        if hashlib.sha256(data).hexdigest() != config['sha256']:
            raise ValueError('lwext4 source digest mismatch')
        cache.write_bytes(data)
    if hashlib.sha256(cache.read_bytes()).hexdigest() != config['sha256']:
        raise ValueError('lwext4 source cache digest mismatch')
    destination = target / 'Library/PianoExt4Lib'
    shutil.copytree(root / 'uefi/components/ext4', destination)
    library = destination / 'lwext4'
    library.mkdir()
    with tarfile.open(cache, 'r:gz') as archive:
        prefix = 'lwext4-' + config['commit'] + '/'
        for entry in archive:
            relative = entry.name.removeprefix(prefix)
            if not entry.isfile() or not relative.startswith(('include/', 'src/')):
                continue
            path = Path(relative)
            if path.is_absolute() or '..' in path.parts:
                raise ValueError('Unexpected lwext4 archive path')
            path = library / path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(archive.extractfile(entry).read())
    series = [patch.resolve() for _, patch in patches(root, 'lwext4')]
    if not series:
        raise ValueError('Missing lwext4 firmware patches')
    for patch in series:
        subprocess.run(['patch', '--batch', '--forward', '--fuzz=0', '-p1', '-i', patch],
                       cwd=library, check=True)
    (destination / 'SOURCE.json').write_text(json.dumps(config, indent=2) + '\n')
