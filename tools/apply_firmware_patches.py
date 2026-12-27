#!/usr/bin/env python3
"""Apply the recorded firmware patches; keep strict prepare/verify checks."""
import hashlib
import json
from pathlib import Path
import re
import subprocess

from source_input_tail import split_source_tail

ROOT = Path(__file__).resolve().parents[1]


def patches(root, stage=None):
    folder = root / 'patches/firmware'
    manifest = json.loads((folder / 'series.json').read_text())
    if manifest.get('schema_version') != 1:
        raise ValueError('Unsupported firmware patch series')
    for row in manifest['patches']:
        if row.get('stage') not in (None, 'product-sec', 'lwext4'):
            raise ValueError('Unknown firmware patch stage: ' + row['stage'])
        if stage is not None and row.get('stage') != stage:
            continue
        patch = folder / row['patch']
        if not patch.resolve().is_relative_to(folder.resolve()):
            raise ValueError('Patch outside series directory')
        if hashlib.sha256(patch.read_bytes()).hexdigest() != row['sha256']:
            raise ValueError('Patch hash mismatch: ' + patch.name)
        yield row, patch


def patched_sources(root, names, *, allow_footer=False):
    """Verify complete Git blobs, using the last patch that touches each file."""
    names = set(names)
    expected = {}
    for row, patch in patches(root):
        if row.get('stage'):
            continue
        for block in patch.read_bytes().split(b'diff --git ')[1:]:
            header, _, body = block.partition(b'\n')
            relative = row['repository'] + '/' + header.split(b' b/', 1)[1].decode()
            if relative not in names:
                continue
            match = re.match(rb'index [0-9a-f]{40}\.\.([0-9a-f]{40}) 100644\n', body)
            expected[relative] = match[1] if match else None

    result = {}
    for name in sorted(names):
        path = root / name
        if not expected.get(name):
            raise ValueError('Missing full Git blob ID for ' + name)
        if path.is_symlink() or not path.is_file():
            raise ValueError('Missing patched source: ' + name)
        data = path.read_bytes()
        checked = data
        if allow_footer:
            # Mu uses CRLF. Only standalone trailing comments may vary.
            body, _ = split_source_tail(data.decode())
            checked = (body + '\n').replace('\n', '\r\n').encode()
        actual = subprocess.check_output(['git', 'hash-object', '--stdin'], input=checked).strip()
        if actual != expected[name]:
            raise ValueError('Patched source differs from firmware series: ' + name)
        result[name] = data
    return result


def apply(root=ROOT):
    for row, patch in patches(root):
        if row.get('stage') == 'lwext4':
            continue  # prepare_ext4 applies this after verifying the source archive.
        repo = root / row['repository']
        head = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], text=True).strip()
        if head != row['base_commit']:
            raise ValueError('Unexpected upstream commit: ' + row['repository'])
        if row.get('stage') == 'product-sec':
            continue  # Applied to the product copy, never to the shared SEC.
        command = ['git', '-C', str(repo), 'apply']
        forward = subprocess.run([*command, '--check', str(patch)], capture_output=True)
        if forward.returncode == 0:
            subprocess.run([*command, str(patch)], check=True)
            state = 'applied'
        else:
            reverse = subprocess.run([*command, '--reverse', '--check', str(patch)], capture_output=True)
            if reverse.returncode:
                raise ValueError('Patch conflicts with upstream edits: ' + patch.name)
            state = 'already applied'
        print(patch.name + ': ' + state, flush=True)


if __name__ == '__main__':
    try:
        apply()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise SystemExit(str(error))
