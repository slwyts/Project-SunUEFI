#!/usr/bin/env python3
"""Discover and verify a signed Debian sid snapshot for config/release.json."""
import argparse
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import hashlib
import json
import lzma
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from build.debian_snapshot import (
    SNAPSHOT_BASE, SNAPSHOT_PATTERN, fetch_bytes, parse_snapshot_timestamp,
)

DEBIAN_KEYRING = Path('/usr/share/keyrings/debian-archive-keyring.gpg')
REQUIRED_DESKTOP_PACKAGES = (
    'gnome', 'gnome-shell', 'gdm3', 'kde-standard', 'plasma-workspace', 'sddm',
    'chromium', 'ffmpeg', 'mesa-vulkan-drivers', 'pipewire', 'tuned-ppd',
    'gstreamer1.0-plugins-bad',
)


def candidate_months(now=None):
    now = now or datetime.now(timezone.utc)
    months = [(now.year, now.month)]
    if now.day <= 2:
        previous = now.replace(day=1) - timedelta(days=1)
        months.append((previous.year, previous.month))
    return months


def discover_snapshots(now=None, limit=8):
    """List the newest Debian archive snapshot timestamps from snapshot.debian.org."""
    found = set()
    for year, month in candidate_months(now):
        url = f'{SNAPSHOT_BASE}/?year={year:04d}&month={month:02d}'
        html = fetch_bytes(url, limit=4 << 20, timeout=60).decode('utf-8', 'replace')
        for match in re.findall(r'[0-9]{8}T[0-9]{6}Z', html):
            if SNAPSHOT_PATTERN.fullmatch(match):
                found.add(match)
        if found:
            break
    if not found:
        raise ValueError('No Debian snapshot timestamps found on snapshot.debian.org')
    return sorted(found, reverse=True)[:limit]


def parse_inrelease_fields(text):
    fields = {}
    section = None
    sha256 = {}
    for line in text.splitlines():
        if line.startswith('-----BEGIN PGP SIGNATURE-----'):
            break
        if line.startswith((' ', '\t')):
            if section == 'SHA256':
                parts = line.split()
                if len(parts) == 3:
                    sha256[parts[2]] = (int(parts[1]), parts[0])
            continue
        if ':' in line:
            key, value = line.split(':', 1)
            fields[key.strip()] = value.strip()
            section = key.strip()
        else:
            section = None
    return fields, sha256


def parse_package_names(index_text):
    names = {}
    for stanza in index_text.split('\n\n'):
        package = arch = version = None
        for line in stanza.splitlines():
            if line.startswith('Package: '):
                package = line.split(': ', 1)[1].strip()
            elif line.startswith('Architecture: '):
                arch = line.split(': ', 1)[1].strip()
            elif line.startswith('Version: '):
                version = line.split(': ', 1)[1].strip()
        if package and arch and version:
            names.setdefault(package, set()).add(arch)
    return names


def verify_snapshot(timestamp, *, keyring=DEBIAN_KEYRING, bootstrap_packages=()):
    """Verify GPG signature, InRelease validity at snapshot time, and key ARM64 packages."""
    snapshot_dt = parse_snapshot_timestamp(timestamp)
    if not Path(keyring).is_file():
        raise ValueError('Missing Debian archive keyring: ' + str(keyring))
    mirror = f'{SNAPSHOT_BASE}/{timestamp}'
    inrelease = fetch_bytes(f'{mirror}/dists/sid/InRelease', limit=8 << 20, timeout=60)
    with tempfile.TemporaryDirectory(prefix='verify-debian-snapshot-') as folder:
        work = Path(folder)
        (work / 'InRelease').write_bytes(inrelease)
        release_path = work / 'Release'
        subprocess.run(
            ['gpgv', '--keyring', str(keyring), '--output', str(release_path), str(work / 'InRelease')],
            check=True, capture_output=True, text=True,
        )
        release_text = release_path.read_text()
    fields, sha256 = parse_inrelease_fields(release_text)
    if (fields.get('Origin'), fields.get('Suite'), fields.get('Codename')) != ('Debian', 'unstable', 'sid'):
        raise ValueError('Snapshot InRelease is not Debian sid/unstable')
    date = parsedate_to_datetime(fields['Date'])
    if date > snapshot_dt + timedelta(minutes=10):
        raise ValueError('Snapshot InRelease Date is newer than the snapshot timestamp')
    if 'Valid-Until' in fields and parsedate_to_datetime(fields['Valid-Until']) < snapshot_dt:
        raise ValueError('Snapshot InRelease was already expired at the snapshot timestamp')

    available = {}
    for index in ('main/binary-arm64/Packages.xz', 'main/binary-all/Packages.xz'):
        if index not in sha256:
            raise ValueError('Snapshot InRelease is missing ' + index)
        size, expected = sha256[index]
        data = fetch_bytes(f'{mirror}/dists/sid/{index}', limit=size, timeout=120)
        if len(data) != size or hashlib.sha256(data).hexdigest() != expected:
            raise ValueError('Snapshot Packages index hash mismatch: ' + index)
        for name, arches in parse_package_names(lzma.decompress(data).decode('utf-8', 'replace')).items():
            available.setdefault(name, set()).update(arches)

    missing_bootstrap = sorted(
        name for name in bootstrap_packages if 'arm64' not in available.get(name, set())
    )
    if missing_bootstrap:
        raise ValueError('Snapshot is missing ARM64 bootstrap packages: ' + ', '.join(missing_bootstrap))
    missing_desktop = sorted(
        name for name in REQUIRED_DESKTOP_PACKAGES if not available.get(name)
    )
    if missing_desktop:
        raise ValueError('Snapshot is missing key desktop packages: ' + ', '.join(missing_desktop))
    return {
        'snapshot': timestamp,
        'mirror': mirror,
        'inrelease_date': fields['Date'],
        'inrelease_sha256': hashlib.sha256(inrelease).hexdigest(),
    }


def select_snapshot(requested=None, *, root=ROOT, keyring=DEBIAN_KEYRING):
    config = json.loads((Path(root) / 'config/release.json').read_text())
    bootstrap = config.get('bootstrap_packages', [])
    candidates = [requested] if requested else discover_snapshots()
    errors = []
    for candidate in candidates:
        try:
            return verify_snapshot(candidate, keyring=keyring, bootstrap_packages=bootstrap)
        except Exception as error:
            errors.append(f'{candidate}: {error}')
            if requested:
                raise
    raise ValueError('No candidate Debian snapshot passed verification:\n' + '\n'.join(errors))


def apply_snapshot(timestamp, *, root=ROOT):
    path = Path(root) / 'config/release.json'
    config = json.loads(path.read_text())
    previous = config['debian'].get('snapshot')
    changed = (config['debian'].get('apt_policy') != 'signed-snapshot' or previous != timestamp)
    config['debian']['apt_policy'] = 'signed-snapshot'
    config['debian']['snapshot'] = timestamp
    if changed:
        path.write_text(json.dumps(config, indent=2) + '\n')
    return previous, changed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot', default='', help='Explicit UTC snapshot timestamp YYYYMMDDTHHMMSSZ')
    parser.add_argument('--apply', action='store_true', help='Update config/release.json in place')
    parser.add_argument('--github-output', type=Path, help='Write snapshot/previous/changed outputs')
    args = parser.parse_args()
    requested = args.snapshot.strip() or None
    verified = select_snapshot(requested)
    previous, changed = apply_snapshot(verified['snapshot']) if args.apply else (
        json.loads((ROOT / 'config/release.json').read_text())['debian'].get('snapshot'), False
    )
    if args.github_output:
        with args.github_output.open('a') as stream:
            stream.write(f"snapshot={verified['snapshot']}\n")
            stream.write(f"previous={previous or ''}\n")
            stream.write(f"changed={'true' if changed else 'false'}\n")
            stream.write(f"inrelease_date={verified['inrelease_date']}\n")
    print(json.dumps({**verified, 'previous': previous, 'changed': changed}, indent=2))


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        raise SystemExit(str(error))
