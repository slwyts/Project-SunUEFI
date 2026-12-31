"""Shared helper utilities for multi-distro rootfs overlay builders."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess

PIANO_GOODIX_DRIVER_RELPATH = Path('libfprint/drivers/piano-goodix')

BLUEZ_VERSION = '5.88'
BLUEZ_URL = f'https://www.kernel.org/pub/linux/bluetooth/bluez-{BLUEZ_VERSION}.tar.xz'
BLUEZ_SHA256 = '6952c39eb5f8b0ee712cc50ab3bcff03be17c410dd97ca640f4849d9a1653ba3'
BLUEZ_SERIES_RELPATH = Path(f'patches/bluez/{BLUEZ_VERSION}/series.json')


def _sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def extract_goodix_driver(src, backend_tar):
    """Extract the Piano Goodix backend archive where libfprint's meson.build checks."""
    goodix_dir = Path(src) / PIANO_GOODIX_DRIVER_RELPATH
    goodix_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(['tar', '-xf', str(backend_tar), '-C', str(goodix_dir)], check=True)
    if not (goodix_dir / 'piano-goodix.c').is_file():
        raise RuntimeError(f'Missing piano-goodix.c after extracting backend into {goodix_dir}')
    return goodix_dir


def verify_goodix_driver(search_roots, distro_label):
    """Fail if the built libfprint-2.so.2 binary omitted the piano_goodix driver."""
    built_sos = [
        p for base in search_roots
        if Path(base).exists()
        for p in Path(base).rglob('libfprint-2.so.2*')
        if p.is_file() and not p.is_symlink()
    ]
    if not built_sos or not any(b'piano_goodix' in p.read_bytes() for p in built_sos):
        raise RuntimeError(f'Built {distro_label} libfprint-2.so.2 does not contain the piano_goodix driver')
    return built_sos


def stage_bluez_source(archive, stage_dir, *, series_path, run,
                       download_url=BLUEZ_URL, expected_sha256=BLUEZ_SHA256):
    """Download/verify BlueZ 5.88 source tarball and apply the shared Focus Pen patches."""
    archive = Path(archive)
    stage_dir = Path(stage_dir)
    series_path = Path(series_path)
    if not archive.is_file():
        archive.parent.mkdir(parents=True, exist_ok=True)
        run(['curl', '--fail', '--location', '--retry', '3', '-o', str(archive), download_url])
    actual = _sha256_file(archive)
    if actual != expected_sha256:
        raise ValueError(f'BlueZ source tarball SHA256 mismatch: expected {expected_sha256}, got {actual}')
    stage_dir.mkdir(parents=True, exist_ok=True)
    run(['tar', '-xf', str(archive), '-C', str(stage_dir)])
    src = next(p for p in stage_dir.iterdir() if p.is_dir() and p.name.startswith('bluez-'))
    series = json.loads(series_path.read_text(encoding='utf-8'))
    for entry in series['patches']:
        patch_file = series_path.parent / entry['file']
        if _sha256_file(patch_file) != entry['sha256']:
            raise ValueError(f'BlueZ patch SHA256 mismatch: {patch_file.name}')
        run(['patch', '--batch', '--forward', '--fuzz=0', '--no-backup-if-mismatch',
             '-p1', '-i', str(patch_file), '-d', str(src)])
    return src


def verify_bluez_stage(pkg_root, distro_label, *, libexec_relpath='usr/libexec/bluetooth'):
    """Ensure bluetoothd, mpris-proxy, and 0755 /etc/bluetooth configs are staged."""
    pkg_root = Path(pkg_root)
    daemon = pkg_root / libexec_relpath / 'bluetoothd'
    mpris = pkg_root / 'usr/bin/mpris-proxy'
    for binary in (daemon, mpris):
        if not binary.is_file() or not (stat.S_IMODE(binary.stat().st_mode) & 0o111):
            raise RuntimeError(f'Missing executable {distro_label} BlueZ binary: {binary}')
    conf_dir = pkg_root / 'etc/bluetooth'
    if not conf_dir.is_dir():
        raise RuntimeError(f'Missing {distro_label} /etc/bluetooth directory: {conf_dir}')
    mode = stat.S_IMODE(conf_dir.stat().st_mode)
    if mode != 0o755:
        raise RuntimeError(f'{distro_label} /etc/bluetooth must have mode 0755, got {oct(mode)}')
    for name in ('main.conf', 'input.conf', 'network.conf'):
        if not (conf_dir / name).is_file():
            raise RuntimeError(f'Missing {distro_label} BlueZ config file: {conf_dir / name}')
    return daemon, mpris


def build_bluez_overlay(rootfs, stage_dir, pkg_root, *, distro_label, libexecdir,
                        install_deps, run, archive, series_path, run_tests=True):
    """Build patched BlueZ 5.88 (bluetoothd + mpris-proxy) into pkg_root for a distro chroot."""
    rootfs = Path(rootfs)
    stage_dir = Path(stage_dir)
    pkg_root = Path(pkg_root)
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    if pkg_root.exists():
        shutil.rmtree(pkg_root)
    install_deps()
    src = stage_bluez_source(archive, stage_dir, series_path=series_path, run=run)
    rel_src = '/' + src.relative_to(rootfs).as_posix()
    jobs = max(1, os.cpu_count() or 4)
    configure_cmd = (
        f'cd {rel_src} && ./configure '
        '--prefix=/usr '
        '--mandir=/usr/share/man '
        '--sysconfdir=/etc '
        '--localstatedir=/var '
        f'--libexecdir={libexecdir} '
        '--with-dbusconfdir=/usr/share '
        '--enable-midi '
        '--enable-sixaxis '
        '--enable-datafiles '
        '--disable-client '
        '--disable-monitor '
        '--disable-cups '
        '--disable-obex '
        '--disable-manpages && '
        f'make -j{jobs} src/builtin.h && '
        f'make -j{jobs} src/bluetoothd tools/mpris-proxy'
    )
    if run_tests:
        configure_cmd += f' && make -j{jobs} unit/test-hog && ./unit/test-hog'
    run(['chroot', rootfs, 'bash', '-euc', configure_cmd])

    libexec_rel = libexecdir.lstrip('/')
    daemon_dst = pkg_root / libexec_rel / 'bluetoothd'
    mpris_dst = pkg_root / 'usr/bin/mpris-proxy'
    conf_dst = pkg_root / 'etc/bluetooth'
    unit_dst = pkg_root / 'usr/lib/systemd/system/bluetooth.service'
    dbus_svc_dst = pkg_root / 'usr/share/dbus-1/system-services/org.bluez.service'
    dbus_conf_dst = pkg_root / 'usr/share/dbus-1/system.d/bluetooth.conf'
    for parent in (daemon_dst.parent, mpris_dst.parent, conf_dst, unit_dst.parent,
                   dbus_svc_dst.parent, dbus_conf_dst.parent):
        parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src / 'src/bluetoothd', daemon_dst)
    daemon_dst.chmod(0o755)
    shutil.copy2(src / 'tools/mpris-proxy', mpris_dst)
    mpris_dst.chmod(0o755)
    for conf_src in (src / 'src/main.conf', src / 'profiles/input/input.conf',
                     src / 'profiles/network/network.conf'):
        dst = conf_dst / conf_src.name
        shutil.copy2(conf_src, dst)
        dst.chmod(0o644)
    conf_dst.chmod(0o755)
    for src_file, dst_file in (
        (src / 'src/bluetooth.service', unit_dst),
        (src / 'src/org.bluez.service', dbus_svc_dst),
        (src / 'src/bluetooth.conf', dbus_conf_dst),
    ):
        if src_file.is_file():
            shutil.copy2(src_file, dst_file)
            dst_file.chmod(0o644)
    verify_bluez_stage(pkg_root, distro_label, libexec_relpath=libexec_rel)
    return pkg_root
