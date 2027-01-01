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


def verify_bluez_stage(pkg_root, distro_label, *, libexec_relpath='usr/libexec/bluetooth',
                       full_stack=False, libdir_relpath='usr/lib'):
    """Ensure BlueZ binaries, configs, and (when full_stack) runtime stack files are staged."""
    pkg_root = Path(pkg_root)
    daemon = pkg_root / libexec_relpath / 'bluetoothd'
    mpris = pkg_root / 'usr/bin/mpris-proxy'
    required_bins = [
        daemon,
        mpris,
        pkg_root / 'usr/bin/bluetoothctl',
        pkg_root / 'usr/bin/btmon',
    ]
    if full_stack:
        required_bins.extend([
            pkg_root / libexec_relpath / 'obexd',
            pkg_root / 'usr/lib/cups/backend/bluetooth',
            pkg_root / 'usr/lib/udev/hid2hci',
        ])
    for binary in required_bins:
        if not binary.is_file() or not (stat.S_IMODE(binary.stat().st_mode) & 0o111):
            raise RuntimeError(f'Missing executable {distro_label} BlueZ binary: {binary}')
    if full_stack:
        lib_dir = pkg_root / libdir_relpath
        libs = [p for p in lib_dir.glob('libbluetooth.so.3*') if p.is_file() or p.is_symlink()]
        if not libs:
            raise RuntimeError(f'Missing {distro_label} libbluetooth.so.3* in {lib_dir}')
    conf_dir = pkg_root / 'etc/bluetooth'
    if not conf_dir.is_dir():
        raise RuntimeError(f'Missing {distro_label} /etc/bluetooth directory: {conf_dir}')
    mode = stat.S_IMODE(conf_dir.stat().st_mode)
    if mode != 0o755:
        raise RuntimeError(f'{distro_label} /etc/bluetooth must have mode 0755, got {oct(mode)}')
    for name in ('main.conf', 'input.conf', 'network.conf'):
        if not (conf_dir / name).is_file():
            raise RuntimeError(f'Missing {distro_label} BlueZ config file: {conf_dir / name}')
    service_unit = pkg_root / 'usr/lib/systemd/system/bluetooth.service'
    if service_unit.is_file():
        service_text = service_unit.read_text(encoding='utf-8', errors='replace')
        expected_exec = f'ExecStart=/{libexec_relpath}/bluetoothd'
        if '/bluetooth/bluetooth/' in service_text or expected_exec not in service_text:
            raise RuntimeError(
                f'{distro_label} bluetooth.service must contain {expected_exec!r} '
                'without duplicate /bluetooth/bluetooth/'
            )
    return daemon, mpris


def _strip_bluez_dev_artifacts(pkg_root, libdir_relpath):
    """Remove development files that would conflict with distro bluez-libs-devel packages."""
    inc_dir = pkg_root / 'usr/include'
    if inc_dir.exists():
        shutil.rmtree(inc_dir)
    lib_dir = pkg_root / libdir_relpath
    pc_dir = lib_dir / 'pkgconfig'
    if pc_dir.exists():
        shutil.rmtree(pc_dir)
    unversioned_so = lib_dir / 'libbluetooth.so'
    if unversioned_so.is_symlink() or unversioned_so.is_file():
        unversioned_so.unlink()
    if lib_dir.is_dir():
        for pattern in ('*.la', '*.a'):
            for artifact in lib_dir.glob(pattern):
                if artifact.is_file() or artifact.is_symlink():
                    artifact.unlink()


def _relocate_cups_backend(pkg_root, libdir_relpath):
    """Place CUPS backend under /usr/lib/cups/backend/bluetooth regardless of libdir."""
    if libdir_relpath == 'usr/lib':
        return
    src_cups = pkg_root / libdir_relpath / 'cups/backend/bluetooth'
    if not src_cups.is_file():
        return
    dst_cups = pkg_root / 'usr/lib/cups/backend/bluetooth'
    dst_cups.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src_cups), str(dst_cups))
    dst_cups.chmod(0o755)
    for empty_dir in (pkg_root / libdir_relpath / 'cups/backend', pkg_root / libdir_relpath / 'cups'):
        if empty_dir.is_dir() and not any(empty_dir.iterdir()):
            empty_dir.rmdir()


def build_bluez_overlay(rootfs, stage_dir, pkg_root, *, distro_label, libexecdir,
                        install_deps, run, archive, series_path, run_tests=True,
                        full_stack=False, libdir='/usr/lib'):
    """Build patched BlueZ 5.88 into pkg_root for a distro chroot."""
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
    libexec_rel = libexecdir.lstrip('/')
    configure_libexecdir = (
        libexecdir[:-len('/bluetooth')]
        if libexecdir.endswith('/bluetooth')
        else libexecdir
    )
    libdir_rel = libdir.lstrip('/')
    jobs = max(1, os.cpu_count() or 4)
    if full_stack:
        pkg_root.mkdir(parents=True, exist_ok=True)
        rel_pkg = '/' + pkg_root.relative_to(rootfs).as_posix()
        configure_cmd = (
            f'cd {rel_src} && ./configure '
            '--prefix=/usr '
            f'--libdir={libdir} '
            '--mandir=/usr/share/man '
            '--sysconfdir=/etc '
            '--localstatedir=/var '
            f'--libexecdir={configure_libexecdir} '
            '--with-dbusconfdir=/usr/share '
            '--with-udevdir=/usr/lib/udev '
            '--with-systemdsystemunitdir=/usr/lib/systemd/system '
            '--with-systemduserunitdir=/usr/lib/systemd/user '
            '--enable-library '
            '--enable-client '
            '--enable-monitor '
            '--enable-tools '
            '--enable-obex '
            '--enable-cups '
            '--enable-hid2hci '
            '--enable-midi '
            '--enable-sixaxis '
            '--enable-datafiles '
            '--enable-systemd '
            '--disable-manpages && '
            f'make -j{jobs} && '
            f'DESTDIR={rel_pkg} make install'
        )
    else:
        configure_cmd = (
            f'cd {rel_src} && ./configure '
            '--prefix=/usr '
            f'--libdir={libdir} '
            '--mandir=/usr/share/man '
            '--sysconfdir=/etc '
            '--localstatedir=/var '
            f'--libexecdir={configure_libexecdir} '
            '--with-dbusconfdir=/usr/share '
            '--enable-midi '
            '--enable-sixaxis '
            '--enable-datafiles '
            '--enable-client '
            '--enable-monitor '
            '--disable-cups '
            '--disable-obex '
            '--disable-manpages && '
            f'make -j{jobs} src/builtin.h && '
            f'make -j{jobs} src/bluetoothd tools/mpris-proxy client/bluetoothctl monitor/btmon'
        )
    if run_tests:
        configure_cmd += f' && make -j{jobs} unit/test-hog && ./unit/test-hog'
    run(['chroot', rootfs, 'bash', '-euc', configure_cmd])

    daemon_dst = pkg_root / libexec_rel / 'bluetoothd'
    mpris_dst = pkg_root / 'usr/bin/mpris-proxy'
    ctl_dst = pkg_root / 'usr/bin/bluetoothctl'
    btmon_dst = pkg_root / 'usr/bin/btmon'
    conf_dst = pkg_root / 'etc/bluetooth'
    unit_dst = pkg_root / 'usr/lib/systemd/system/bluetooth.service'
    mpris_unit_dst = pkg_root / 'usr/lib/systemd/user/mpris-proxy.service'
    dbus_svc_dst = pkg_root / 'usr/share/dbus-1/system-services/org.bluez.service'
    dbus_conf_dst = pkg_root / 'usr/share/dbus-1/system.d/bluetooth.conf'
    if full_stack:
        _relocate_cups_backend(pkg_root, libdir_rel)
        _strip_bluez_dev_artifacts(pkg_root, libdir_rel)
        conf_dst.mkdir(parents=True, exist_ok=True)
    else:
        for parent in (daemon_dst.parent, mpris_dst.parent, ctl_dst.parent, btmon_dst.parent,
                       conf_dst, unit_dst.parent, mpris_unit_dst.parent,
                       dbus_svc_dst.parent, dbus_conf_dst.parent):
            parent.mkdir(parents=True, exist_ok=True)
        for src_bin, dst_bin in (
            (src / 'src/bluetoothd', daemon_dst),
            (src / 'tools/mpris-proxy', mpris_dst),
            (src / 'client/bluetoothctl', ctl_dst),
            (src / 'monitor/btmon', btmon_dst),
        ):
            shutil.copy2(src_bin, dst_bin)
            dst_bin.chmod(0o755)
    for conf_src in (src / 'src/main.conf', src / 'profiles/input/input.conf',
                     src / 'profiles/network/network.conf'):
        dst = conf_dst / conf_src.name
        if not full_stack or not dst.is_file():
            shutil.copy2(conf_src, dst)
        dst.chmod(0o644)
    conf_dst.chmod(0o755)
    for src_file, dst_file in (
        (src / 'src/bluetooth.service', unit_dst),
        (src / 'tools/mpris-proxy.service', mpris_unit_dst),
        (src / 'src/org.bluez.service', dbus_svc_dst),
        (src / 'src/bluetooth.conf', dbus_conf_dst),
    ):
        if src_file.is_file() and (not full_stack or not dst_file.is_file()):
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, dst_file)
            dst_file.chmod(0o644)
    verify_bluez_stage(pkg_root, distro_label, libexec_relpath=libexec_rel,
                       full_stack=full_stack, libdir_relpath=libdir_rel)
    return pkg_root
