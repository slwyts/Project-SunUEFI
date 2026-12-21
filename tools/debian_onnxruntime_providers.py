#!/usr/bin/env python3
"""Keep Debian sid's libonnxruntime1.23 installable across the onnxruntime 1.32 transition.

onnxruntime 1.32.0+dfsg-2 entered sid on 2026-12-20 and replaced
libonnxruntime-providers with 1.32.0+dfsg-2. The older ABI package
libonnxruntime1.23 (1.23.2+dfsg-6.1+b1) is still in sid and still depends on
libonnxruntime-providers (= 1.23.2+dfsg-6.1+b1), so nothing can install it.
gstreamer1.0-plugins-bad and libspa-0.2-modules-extra still depend on
libonnxruntime1.23, which stopped the Debian desktop rootfs installs.

While sid is in that state, install the matching libonnxruntime-providers from a
Debian snapshot, authenticated through the snapshot's signed InRelease and its
SHA-256 index, and pin it so later upgrades keep it. Once sid ships a matching
providers package again, or drops libonnxruntime1.23, the pin is removed and the
archive version is used again.
"""
import argparse
import hashlib
import lzma
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import urllib.request

SNAPSHOT = 'https://snapshot.debian.org/archive/debian/20261208T203211Z'
KEYRING = Path('/usr/share/keyrings/debian-archive-keyring.gpg')
PIN_FILE = 'etc/apt/preferences.d/sunuefi-onnxruntime-providers'
LIBRARY = 'libonnxruntime1.23'
PROVIDERS = 'libonnxruntime-providers'


def fetch(url, limit):
    request = urllib.request.Request(url, headers={'User-Agent': 'sunuefi-build'})
    with urllib.request.urlopen(request, timeout=120) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError('Download exceeds its size limit: ' + url)
    return data


def paragraphs(text):
    for block in text.split('\n\n'):
        fields = {}
        for line in block.splitlines():
            if line[:1].isspace() or ':' not in line:
                continue
            key, value = line.split(':', 1)
            fields[key] = value.strip()
        if fields:
            yield fields


def required_providers(depends):
    """Return the exact providers version libonnxruntime1.23 requires, if any."""
    for relation in depends.split(','):
        match = re.fullmatch(r'\s*' + re.escape(PROVIDERS) + r'\s*\(=\s*([^)\s]+)\s*\)\s*', relation)
        if match:
            return match[1]
    return None


def chroot(rootfs, *args):
    return subprocess.run(['chroot', str(rootfs), *args], check=True,
                          capture_output=True, text=True).stdout


def candidate(rootfs, package):
    result = subprocess.run(['chroot', str(rootfs), 'apt-cache', 'show', '--no-all-versions', package],
                            capture_output=True, text=True)
    if result.returncode or not result.stdout.strip():
        return None
    return next(paragraphs(result.stdout), None)


def available_versions(rootfs, package):
    result = subprocess.run(['chroot', str(rootfs), 'apt-cache', 'madison', package],
                            capture_output=True, text=True)
    return {line.split('|')[1].strip() for line in result.stdout.splitlines() if line.count('|') >= 2}


def archived_providers(required, work):
    """Download the providers package of the required version from the signed snapshot."""
    if not KEYRING.is_file():
        raise ValueError('The build host needs the Debian archive keyring')
    release_path = work / 'InRelease'
    release_path.write_bytes(fetch(SNAPSHOT + '/dists/sid/InRelease', 8 << 20))
    release = work / 'Release'
    subprocess.run(['gpgv', '--keyring', str(KEYRING), '--output', str(release), str(release_path)],
                   check=True)
    section = re.search(r'^SHA256:\n((?:[ \t]+[^\n]+(?:\n|$))+)', release.read_text(), re.M)
    if not section:
        raise ValueError('The snapshot Release has no SHA256 section')
    index = 'main/binary-arm64/Packages.xz'
    rows = [line.split() for line in section[1].splitlines()]
    match = [row for row in rows if row[2] == index]
    if len(match) != 1:
        raise ValueError('The snapshot Release does not list ' + index)
    data = fetch(SNAPSHOT + '/dists/sid/' + index, 64 << 20)
    if hashlib.sha256(data).hexdigest() != match[0][0] or len(data) != int(match[0][1]):
        raise ValueError('The snapshot package index differs from its signed Release')
    packages = [row for row in paragraphs(lzma.decompress(data).decode())
                if row.get('Package') == PROVIDERS and row.get('Version') == required
                and row.get('Architecture') == 'arm64']
    if len(packages) != 1:
        raise ValueError(f'The snapshot does not contain {PROVIDERS} {required} for arm64')
    row = packages[0]
    deb = fetch(SNAPSHOT + '/' + row['Filename'], 256 << 20)
    if hashlib.sha256(deb).hexdigest() != row['SHA256'] or len(deb) != int(row['Size']):
        raise ValueError('The snapshot providers package differs from its signed index')
    path = work / Path(row['Filename']).name
    path.write_bytes(deb)
    return path


def reconcile(rootfs):
    rootfs = Path(rootfs).resolve()
    pin = rootfs / PIN_FILE
    library = candidate(rootfs, LIBRARY)
    required = required_providers(library.get('Depends', '')) if library else None
    if required is None or required in available_versions(rootfs, PROVIDERS):
        if pin.exists():
            pin.unlink()
            print(f'Removed {PIN_FILE}: sid provides a usable {PROVIDERS} again.', flush=True)
        return None
    with tempfile.TemporaryDirectory(prefix='onnxruntime-providers-') as temporary:
        work = Path(temporary)
        deb = archived_providers(required, work)
        staged = rootfs / 'var/tmp' / deb.name
        staged.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(deb, staged)
        staged.chmod(0o644)
        try:
            pin.parent.mkdir(parents=True, exist_ok=True)
            pin.write_text(f'Package: {PROVIDERS}\nPin: version {required}\nPin-Priority: 1001\n')
            subprocess.run(['chroot', str(rootfs), 'env', 'DEBIAN_FRONTEND=noninteractive',
                            'apt-get', 'install', '-y', '--no-install-recommends',
                            '--allow-downgrades', '/var/tmp/' + deb.name], check=True)
        finally:
            staged.unlink(missing_ok=True)
    installed = chroot(rootfs, 'dpkg-query', '-W', '-f=${Version}', PROVIDERS).strip()
    if installed != required:
        raise ValueError(f'{PROVIDERS} {required} was not installed, found {installed}')
    print(f'Installed {PROVIDERS} {required} from the signed Debian snapshot because sid '
          f'{LIBRARY} requires it and sid only ships a different providers version.', flush=True)
    return required


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rootfs', type=Path, required=True)
    args = parser.parse_args()
    if os.geteuid() or not args.rootfs.is_dir():
        raise SystemExit('Run as root with an existing Debian rootfs')
    reconcile(args.rootfs)


if __name__ == '__main__':
    main()
