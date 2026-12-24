#!/usr/bin/env python3
"""Signed Debian sid archive policy and snapshot mirror helpers."""
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
LIVE_MIRROR = 'https://deb.debian.org/debian'
LIVE_HTTP_MIRROR = 'http://deb.debian.org/debian'
SNAPSHOT_BASE = 'https://snapshot.debian.org/archive/debian'
SNAPSHOT_HTTP_BASE = 'http://snapshot.debian.org/archive/debian'
SNAPSHOT_PATTERN = re.compile(r'^[0-9]{8}T[0-9]{6}Z$')
BUILD_APT_CONF = 'etc/apt/apt.conf.d/99-sunuefi-build-snapshot'
KEYRING = '/usr/share/keyrings/debian-archive-keyring.gpg'


@dataclass(frozen=True)
class DebianArchiveConfig:
    apt_policy: str
    snapshot: str | None
    mirror: str
    http_mirror: str
    is_snapshot: bool
    snapshot_time: datetime | None

    @property
    def apt_options(self):
        options = [
            '-o', 'Acquire::Retries=5',
            '-o', 'Acquire::http::Timeout=60',
            '-o', 'Acquire::https::Timeout=60',
            '-o', 'Acquire::http::Pipeline-Depth=0',
        ]
        if self.is_snapshot:
            options.extend(['-o', 'Acquire::Check-Valid-Until=false'])
        return options

    @property
    def apt_conf_text(self):
        lines = [
            '// Build-only APT transport settings; removed before sealing the user image.',
            'Acquire::Retries "5";',
            'Acquire::http::Timeout "60";',
            'Acquire::https::Timeout "60";',
            'Acquire::http::Pipeline-Depth "0";',
        ]
        if self.is_snapshot:
            lines.append('Acquire::Check-Valid-Until "false";')
        return '\n'.join(lines) + '\n'


def parse_snapshot_timestamp(value):
    if not isinstance(value, str) or not SNAPSHOT_PATTERN.fullmatch(value):
        raise ValueError('Debian snapshot must be a UTC timestamp formatted as YYYYMMDDTHHMMSSZ')
    try:
        return datetime.strptime(value, '%Y%m%dT%H%M%SZ').replace(tzinfo=timezone.utc)
    except ValueError as error:
        raise ValueError('Debian snapshot is not a valid calendar timestamp: ' + value) from error


def validate_debian_config(debian_config):
    """Validate config['debian'] and return the resolved signed archive config."""
    if not isinstance(debian_config, dict):
        raise ValueError('Debian release configuration must be a JSON object')
    if debian_config.get('suite') != 'sid':
        raise ValueError('The Debian product builds only sid')
    policy = debian_config.get('apt_policy')
    snapshot = debian_config.get('snapshot')
    if policy == 'mutable-recorded':
        if snapshot is not None:
            raise ValueError('mutable-recorded APT policy must not set a snapshot timestamp')
        return DebianArchiveConfig(
            apt_policy=policy,
            snapshot=None,
            mirror=LIVE_MIRROR,
            http_mirror=LIVE_HTTP_MIRROR,
            is_snapshot=False,
            snapshot_time=None,
        )
    if policy == 'signed-snapshot':
        timestamp = parse_snapshot_timestamp(snapshot)
        return DebianArchiveConfig(
            apt_policy=policy,
            snapshot=snapshot,
            mirror=f'{SNAPSHOT_BASE}/{snapshot}',
            http_mirror=f'{SNAPSHOT_HTTP_BASE}/{snapshot}',
            is_snapshot=True,
            snapshot_time=timestamp,
        )
    raise ValueError(
        'Unsupported Debian apt_policy; expected signed-snapshot or mutable-recorded, not '
        + repr(policy)
    )


def load_debian_config(root=ROOT):
    policy = json.loads((Path(root) / 'config/release.json').read_text())
    return validate_debian_config(policy['debian'])


def configure_build_apt(rootfs, archive_config, *, signed_by=True):
    """Point a build chroot at the configured signed archive with build-only APT options."""
    rootfs = Path(rootfs)
    prefix = f'[signed-by={KEYRING}] ' if signed_by else ''
    sources = rootfs / 'etc/apt/sources.list'
    sources.parent.mkdir(parents=True, exist_ok=True)
    sources.write_text(
        f'deb {prefix}{archive_config.mirror} sid main contrib\n'
        f'deb-src {prefix}{archive_config.mirror} sid main contrib\n'
    )
    conf = rootfs / BUILD_APT_CONF
    conf.parent.mkdir(parents=True, exist_ok=True)
    conf.write_text(archive_config.apt_conf_text)


def restore_live_sources(rootfs):
    """Restore live deb.debian.org sources and default Valid-Until checks for end users."""
    rootfs = Path(rootfs)
    conf = rootfs / BUILD_APT_CONF
    if conf.exists() or conf.is_symlink():
        conf.unlink()
    sources = rootfs / 'etc/apt/sources.list'
    sources.parent.mkdir(parents=True, exist_ok=True)
    sources.write_text(
        f'deb {LIVE_MIRROR} sid main contrib\n'
        f'deb-src {LIVE_MIRROR} sid main contrib\n'
    )


def pool_fallback_urls(url, root=ROOT):
    """Return candidate URLs, adding a pinned snapshot fallback for Debian pool archives."""
    urls = [url]
    for prefix in (LIVE_MIRROR + '/pool/', LIVE_HTTP_MIRROR + '/pool/'):
        if url.startswith(prefix):
            relative = url[len(prefix):]
            try:
                archive = load_debian_config(root)
            except (OSError, ValueError, KeyError, json.JSONDecodeError):
                archive = None
            if archive is not None and archive.is_snapshot:
                fallback = f'{archive.mirror}/pool/{relative}'
                if fallback not in urls:
                    urls.append(fallback)
            break
    return urls


def fetch_bytes(url, *, limit=None, timeout=120, attempts=3, user_agent='sunuefi-build'):
    """Fetch bytes over HTTP(S) with bounded retries on transient network/5xx errors."""
    last_error = None
    for attempt in range(attempts):
        request = urllib.request.Request(url, headers={'User-Agent': user_agent})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                data = response.read(limit + 1) if limit is not None else response.read()
            if limit is not None and len(data) > limit:
                raise ValueError('Downloaded file exceeds its size bound: ' + url)
            return data
        except urllib.error.HTTPError as error:
            last_error = error
            if error.code < 500 and error.code != 429:
                raise
        except (OSError, urllib.error.URLError) as error:
            last_error = error
        if attempt + 1 < attempts:
            time.sleep(5 * (attempt + 1))
    raise last_error
