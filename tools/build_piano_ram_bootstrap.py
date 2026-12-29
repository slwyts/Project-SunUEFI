#!/usr/bin/env python3
"""Build the real ARM64 GNU-tar bootstrap around a frozen complete root payload.

Streaming newc carries the compressed tar as data, avoiding double compression
or multi-GB Python allocations. No firmware build, device access or boot claim.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import stat
import struct
import subprocess

from make_kernel_initramfs import make_newc, validate_static_arm64_elf
from package_piano_ram_root import ROOT, LIMIT, sha_file

BUSYBOX_SHA = '999cb969d09093a71716cfc747bb53cdada3f332c05eb5046c56e0f66a4d6d22'
APPLETS = ('sh', 'cat', 'mkdir', 'mount', 'mountpoint', 'awk', 'sha256sum',
           'chmod', 'uname', 'chroot', 'switch_root', 'gzip')


def guest_resolve(root, name, *, clamp_symlinks=False):
    """Resolve guest absolute symlinks within that guest, never the host root.

    Packaging can preserve distribution symlinks that Linux resolves by
    stopping at the root directory when following '..'.
    """
    root = Path(root).resolve()
    pending = [(part, False) for part in name.strip('/').split('/')]; parts = []; hops = 0
    while pending:
        part, from_symlink = pending.pop(0)
        if part in ('', '.'):
            continue
        if part == '..':
            if not parts:
                if clamp_symlinks and from_symlink:
                    continue
                raise ValueError('Guest link escapes root')
            parts.pop(); continue
        candidate = root.joinpath(*parts, part)
        if candidate.is_symlink():
            hops += 1
            if hops > 40:
                raise ValueError('Guest symlink cycle')
            target = str(candidate.readlink())
            if target.startswith('/'):
                parts = []
            pending = [(component, True) for component in target.split('/')] + pending
        else:
            parts.append(part)
    return root.joinpath(*parts)


def elf_dependencies(path):
    with Path(path).open('rb') as stream:
        header = stream.read(64)
    if len(header) < 64 or header[:5] != b'\x7fELF\x02' or struct.unpack_from('<H', header, 18)[0] != 183:
        raise ValueError('Expected ELF64 AArch64 bootstrap executable/library')
    dynamic = subprocess.check_output(['readelf', '-d', str(path)], text=True)
    program = subprocess.check_output(['readelf', '-l', str(path)], text=True)
    needed = re.findall(r'\(NEEDED\).*\[([^\]]+)\]', dynamic)
    interpreter = re.findall(r'Requesting program interpreter: ([^\]]+)\]', program)
    return needed, interpreter


def runtime_files(root):
    pending = ['/usr/bin/tar']; files = {}
    while pending:
        name = pending.pop(0)
        if name.lstrip('/') in files:
            continue
        source = guest_resolve(root, name)
        if not source.is_file():
            raise ValueError('Missing GNU tar runtime dependency: ' + name)
        needed, interpreters = elf_dependencies(source)
        files[name.lstrip('/')] = source
        pending += interpreters
        for soname in needed:
            if '/' in soname:
                raise ValueError('Unexpected ELF dependency path')
            pending.append('/lib/aarch64-linux-gnu/' + soname)
    return files


def build(root, payload_dir, busybox, output):
    root, payload_dir, busybox, output = map(lambda p: Path(p).resolve(), (root, payload_dir, busybox, output))
    if not root.is_relative_to(ROOT / 'build/distros') or not payload_dir.is_relative_to(ROOT / 'artifacts'):
        raise ValueError('Expected explicit workspace distro and root payload')
    if not output.is_relative_to(ROOT / 'artifacts') or output.exists():
        raise ValueError('Bootstrap output must be a fresh artifact directory')
    payload = payload_dir / 'Piano-rootfs.tar.gz'
    record = json.loads((payload_dir / 'manifest.json').read_text())
    if record.get('status') != 'HOST_PACKAGED_GNU_ROOT_NOT_BOOT_VERIFIED' or record.get('root_limit_bytes') != LIMIT:
        raise ValueError('Expected sealed 4GiB GNU root payload')
    if payload.stat().st_size != record['archive_bytes'] or sha_file(payload) != record['archive_sha256']:
        raise ValueError('Root payload differs from its sealed manifest')
    budget = record['regular_page_budget_bytes']
    if not 0 < budget < LIMIT:
        raise ValueError('Invalid expanded root budget')
    if sha_file(busybox) != BUSYBOX_SHA:
        raise ValueError('Static BusyBox differs from the known source artifact')
    validate_static_arm64_elf(busybox.read_bytes())
    files = runtime_files(root)
    # Verify all copied runtime members and preserve the real ARM64 tar closure.
    rows = {name: {'bytes': path.stat().st_size, 'sha256': sha_file(path)} for name, path in files.items()}
    dirs = {'bin', 'usr', 'usr/bin', 'dev', 'proc', 'sys', 'run', 'tmp', 'sysroot'}
    for name in files:
        dirs.update(parent.as_posix() for parent in Path(name).parents if parent.as_posix() != '.')
    output.mkdir(parents=True)
    archive = output / 'initramfs.cpio'
    entries = [{'name': name, 'mode': stat.S_IFDIR | (0o1777 if name == 'tmp' else 0o755)}
               for name in sorted(dirs, key=lambda name: (name.count('/'), name))]
    entries.append({'name': 'bin/busybox', 'mode': stat.S_IFREG | 0o755, 'source': busybox})
    entries += [{'name': 'bin/' + applet, 'mode': stat.S_IFLNK | 0o777, 'data': b'busybox'}
                for applet in APPLETS]
    entries += [{'name': name, 'mode': stat.S_IFREG | 0o755, 'source': source}
                for name, source in sorted(files.items())]
    entry = ROOT / 'linux/userspace/ram-bootstrap'
    entries += [
        {'name': 'pianoinit', 'mode': stat.S_IFREG | 0o755, 'source': entry},
        {'name': 'rootfs.sha256', 'mode': stat.S_IFREG | 0o600,
         'data': (record['archive_sha256'] + '  rootfs.tar.gz\n').encode()},
        {'name': 'rootfs.page-budget', 'mode': stat.S_IFREG | 0o600, 'data': f'{budget}\n'.encode()},
        {'name': 'rootfs.tar.gz', 'mode': stat.S_IFREG | 0o600, 'source': payload},
    ]
    with archive.open('xb') as stream:
        make_newc(entries, output=stream)
    if sha_file(payload) != record['archive_sha256'] or any(sha_file(files[name]) != row['sha256'] for name, row in rows.items()):
        raise ValueError('Runtime or payload changed during bootstrap construction')
    result = {'status': 'HOST_BUILT_GNU_ROOT_BOOTSTRAP_NOT_BOOT_VERIFIED',
              'initramfs_bytes': archive.stat().st_size, 'initramfs_sha256': sha_file(archive),
              'root_payload_sha256': record['archive_sha256'], 'root_limit_bytes': LIMIT,
              'expanded_root_page_budget_bytes': budget, 'gnu_tar_runtime': rows,
              'busybox_sha256': BUSYBOX_SHA, 'entry_sha256': sha_file(entry),
              'tool_sha256': sha_file(__file__), 'root_extraction_passes': 1,
              'piano_boot_verified': False, 'hardware_prepare_required': True,
              'firmware_download_limit_changed': False}
    (output / 'manifest.json').write_text(json.dumps(result, indent=2) + '\n')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rootfs', type=Path, required=True)
    parser.add_argument('--payload', type=Path, required=True)
    parser.add_argument('--busybox', type=Path, default=ROOT / 'build/linux-ram/busybox')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.rootfs, args.payload, args.busybox, args.output), indent=2))
