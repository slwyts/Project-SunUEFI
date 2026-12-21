#!/usr/bin/env python3
"""Assemble the release bundle from the built kernel and staged roots."""
import fcntl
import hashlib
import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from prepare_steamos_rootfs import download


def shared_stub(record, *, boot=False):
    folder = ROOT / 'build/source-cache/efi-stub'
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / 'download.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return prepare_stub(record, folder, boot=boot)


def prepare_stub(record, folder, *, boot=False):
    archive = folder / (record['sha256'] + '.deb')
    download(record['url'], archive, record['sha256'])
    contents = subprocess.check_output(['dpkg-deb', '--fsys-tarfile', archive])
    with tarfile.open(fileobj=io.BytesIO(contents)) as stream:
        member = stream.getmember(record['boot_member' if boot else 'member'])
        if not member.isfile() or not 0 < member.size <= 1024 * 1024:
            raise ValueError('The shared EFI stub must be a regular file below 1 MiB')
        data = stream.extractfile(member).read()
    digest = record['boot_sha256' if boot else 'stub_sha256']
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError('The shared EFI component differs from the release configuration')
    stub = folder / (digest + ('.efi' if boot else '.efi.stub'))
    if not stub.is_file() or stub.read_bytes() != data:
        partial = stub.with_suffix('.partial')
        partial.write_bytes(data)
        partial.replace(stub)
    return stub


def main(argv):
    record = json.loads((ROOT / 'config/release.json').read_text())
    kernel = record['kernel']
    args = ['python3', 'tools/package_release.py',
            '--uefi', 'artifacts/product/SunUEFI-piano.img',
            '--kernel', 'artifacts/kernels/release']
    uki = any(value == '--boot-layout=uki' or
              (value == '--boot-layout' and index + 1 < len(argv) and argv[index + 1] == 'uki')
              for index, value in enumerate(argv))
    if uki and not any(value == '--stub' or value.startswith('--stub=') for value in argv):
        args += ['--stub', str(shared_stub(record['efi_stub']))]
    if not any(value == '--systemd-boot' or value.startswith('--systemd-boot=') for value in argv):
        args += ['--systemd-boot', str(shared_stub(record['efi_stub'], boot=True))]
    args += ['--initramfs', 'build/distros/release/initramfs/initramfs.cpio.gz',
             '--rootfs', 'build/distros/release/rootfs',
             '--rootfs-manifest', 'build/distros/release/manifest.json',
             '--output', 'artifacts/release', '--root-selector', kernel['root_policy']]
    return subprocess.run(args + argv, check=False).returncode


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
