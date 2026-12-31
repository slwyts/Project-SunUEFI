#!/usr/bin/env python3
"""Fail when a fixed-version native package's build inputs change without a version bump.

piano-camera and xiaomi-keyboard-auth keep a version written in config/release.json.
The signed repositories refuse to publish the same package version with different
bytes, so changing one of these packages' inputs without raising its version only
fails hours later in "repository / publish". This check compares the inputs and
version of the current tree with the commit it is based on, so the mistake fails
in the pull request checks instead.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import package_bsp

RELEASE = 'config/release.json'
MANIFEST = 'linux/bsp/manifest.json'
PACKAGES = {
    'piano-camera': {
        'policy': 'camera_package',
        'group': 'camera',
        'sources': (
            'tools/package/camera.py', 'tools/build_piano_runtime_helpers.py',
            'tools/build/cache.py', 'tools/package/archive.py', 'tools/package_bsp.py',
            *package_bsp.NATIVE_RECIPE_INPUTS, 'linux/packaging/camera/debian',
            'linux/userspace/camera', 'linux/bsp/optional/camera', 'patches/demosaic',
        ),
    },
    'xiaomi-keyboard-auth': {
        'policy': 'keyboard_auth_package',
        'group': 'keyboard-auth',
        'sources': (
            'tools/package/keyboard_auth.py', 'tools/build/cache.py',
            'tools/package/archive.py', 'tools/package_bsp.py',
            *package_bsp.NATIVE_RECIPE_INPUTS, 'linux/packaging/keyboard-auth/debian',
            'linux/userspace/keyboard-auth', 'linux/bsp/optional/keyboard-auth',
        ),
    },
}


def git(root, *args, check=True):
    return subprocess.run(['git', '-C', str(root), *args], check=check,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def under(name, sources):
    return any(name == source or name.startswith(source.rstrip('/') + '/') for source in sources)


def ignored(name):
    return Path(name).suffix.lower() in ('.md', '.rst') or '__pycache__' in Path(name).parts


def digest(files, manifest, group):
    """Hash the package inputs the same way for the working tree and a commit."""
    record = {'files': files, 'configuration': [row for row in manifest['files']
                                                 if row['group'] == group]}
    return hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()


def worktree_files(root, sources):
    names = set()
    output = git(root, 'ls-files', '--cached', '--others', '--exclude-standard', '-z',
                 '--', *sources).stdout
    names.update(os.fsdecode(raw) for raw in output.split(b'\0') if raw)
    names.update(source for source in sources if (root / source).is_file())
    rows = {}
    for name in names:
        path = root / name
        if path.is_dir() or ignored(name) or not (path.is_symlink() or path.is_file()):
            continue
        if path.is_symlink():
            rows[name] = {'link': os.readlink(path)}
        else:
            rows[name] = {'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                          'mode': path.stat().st_mode & 0o777}
    return rows


def commit_files(root, commit, sources):
    output = git(root, 'ls-tree', '-r', '-z', commit).stdout
    rows = {}
    for raw in output.split(b'\0'):
        if not raw:
            continue
        meta, name = raw.split(b'\t', 1)
        mode, kind, oid = meta.decode().split()
        name = os.fsdecode(name)
        if kind != 'blob' or not under(name, sources) or ignored(name):
            continue
        data = git(root, 'cat-file', 'blob', oid).stdout
        if mode == '120000':
            rows[name] = {'link': os.fsdecode(data)}
        else:
            rows[name] = {'sha256': hashlib.sha256(data).hexdigest(),
                          'mode': 0o755 if mode == '100755' else 0o644}
    return rows


def read_json_at(root, commit, name):
    if commit is None:
        return json.loads((root / name).read_text())
    return json.loads(git(root, 'show', f'{commit}:{name}').stdout)


def state(root, commit, package):
    spec = PACKAGES[package]
    files = (worktree_files(root, spec['sources']) if commit is None
             else commit_files(root, commit, spec['sources']))
    manifest = read_json_at(root, commit, MANIFEST)
    policy = read_json_at(root, commit, RELEASE)[spec['policy']]
    return {'version': f"{policy['version']}-{policy['revision']}",
            'inputs': digest(files, manifest, spec['group'])}


def version_key(version):
    """Order the numeric dotted versions these packages use (for example 1.0-3)."""
    upstream, _, revision = version.partition('-')
    parts = []
    for text in (upstream, revision or '0'):
        parts.append(tuple(int(piece) if piece.isdigit() else piece
                           for piece in text.replace('+', '.').split('.')))
    return tuple(parts)


def newer(current, previous):
    try:
        return version_key(current) > version_key(previous)
    except TypeError:
        return current != previous


def resolve(root, ref):
    result = git(root, 'rev-parse', '--verify', '--quiet', ref + '^{commit}', check=False)
    return result.stdout.decode().strip() if result.returncode == 0 else None


def baselines(root, base=None):
    """Commits whose package versions the current tree must stay ahead of."""
    head = resolve(root, 'HEAD')
    found = []
    if base:
        commit = resolve(root, base)
        if commit is None:
            raise SystemExit(f'Cannot resolve base commit {base}')
        found.append(commit)
    else:
        event_base = os.environ.get('SUNUEFI_PACKAGE_VERSION_BASE', '')
        if event_base and set(event_base) != {'0'}:
            commit = resolve(root, event_base)
            if commit:
                found.append(commit)
        parent = resolve(root, 'HEAD^1')
        if parent:
            found.append(parent)
        main = resolve(root, 'origin/main')
        if main and head:
            merge_base = git(root, 'merge-base', head, main, check=False).stdout.decode().strip()
            if merge_base:
                found.append(merge_base)
    unique = []
    for commit in found:
        if commit != head and commit not in unique:
            unique.append(commit)
    return unique


def check(root=ROOT, base=None):
    root = Path(root)
    problems = []
    compared = baselines(root, base)
    for package in PACKAGES:
        current = state(root, None, package)
        for commit in compared:
            try:
                previous = state(root, commit, package)
            except (subprocess.CalledProcessError, KeyError):
                continue
            if previous['inputs'] != current['inputs'] and not newer(current['version'],
                                                                      previous['version']):
                problems.append(
                    f'{package}: build inputs changed since {commit[:12]} but the version is '
                    f'still {current["version"]} (was {previous["version"]}). Raise '
                    f'{PACKAGES[package]["policy"]} in {RELEASE} so the signed repository can '
                    f'publish the rebuilt package.')
    return compared, problems


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--base', help='Commit to compare with instead of the parent and origin/main')
    args = parser.parse_args(argv)
    compared, problems = check(ROOT, args.base)
    if problems:
        for problem in problems:
            print('FAILED ' + problem)
        return 1
    if compared:
        print('PASSED fixed-version packages: inputs unchanged or version raised since '
              + ', '.join(commit[:12] for commit in compared))
    else:
        print('SKIPPED fixed-version packages: no earlier commit is available to compare')
    return 0


if __name__ == '__main__':
    sys.exit(main())
