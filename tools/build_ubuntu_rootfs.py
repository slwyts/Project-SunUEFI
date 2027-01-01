#!/usr/bin/env python3
"""Build full-featured Ubuntu 26.10 (stonking) ARM64 overlays and product images for Piano."""
import argparse
from contextlib import contextmanager
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

import build_piano_runtime_helpers as runtime
import build_release_rootfs as release
import stage_piano_full_userspace as userspace
import stage_piano_kernel_modules as modules
import stage_piano_ram_hardware as hardware
from assemble_rootfs import product_fstab
from build_chroot import install_policy_rc_d, run_logged as _run
from build import mesa, overlay_packages, overlay_release, sensors
from desktop.defaults import COMMON, gdm_login
from package import camera, keyboard_auth
from package.archive import debian_identity
from package.boot import PUBLIC_REPOSITORY_URL
from package.download import download_debian

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / 'config/ubuntu.json'
TARGET = 'ubuntu-26.10'
REPO_NAME = 'apt-ubuntu'
MESA_RUNTIME_PACKAGES = (
    'mesa-libgallium', 'libgbm1', 'libgbm-dev', 'libegl-mesa0', 'libglx-mesa0',
    'libgl1-mesa-dri', 'mesa-vulkan-drivers', 'mesa-opencl-icd', 'mesa-teflon-delegate',
)
IIO_SENSOR_PROXY_MIN_VERSION = '3.9-1+piano1'
FASTRPC_SOURCE = {
    'version': '1.0.10-1',
    'files': (
        (
            'fastrpc_1.0.10-1.dsc',
            '275e1855fe162ed6d44f69bf92e6e2dd881f9e3d35a8b4350c12293e6a508380',
            (
                'https://deb.debian.org/debian/pool/contrib/f/fastrpc/fastrpc_1.0.10-1.dsc',
                'https://launchpad.net/ubuntu/+archive/primary/+sourcefiles/fastrpc/1.0.10-1/fastrpc_1.0.10-1.dsc',
            ),
        ),
        (
            'fastrpc_1.0.10.orig.tar.gz',
            '57665400288c65ca012c689e7b74e23194919dbd4f703440b493385ad66751fc',
            (
                'https://deb.debian.org/debian/pool/contrib/f/fastrpc/fastrpc_1.0.10.orig.tar.gz',
                'https://launchpad.net/ubuntu/+archive/primary/+sourcefiles/fastrpc/1.0.10-1/fastrpc_1.0.10.orig.tar.gz',
            ),
        ),
        (
            'fastrpc_1.0.10-1.debian.tar.xz',
            'c28348006abaeccd7e3e13246fac10b75cd439be70bdfd716eab67a27b961451',
            (
                'https://deb.debian.org/debian/pool/contrib/f/fastrpc/fastrpc_1.0.10-1.debian.tar.xz',
                'https://launchpad.net/ubuntu/+archive/primary/+sourcefiles/fastrpc/1.0.10-1/fastrpc_1.0.10-1.debian.tar.xz',
            ),
        ),
    ),
}


def is_runtime_deb(name):
    """Exclude development, test, doc, and debug packages from desktop overlays."""
    return not name.endswith(('-dev', '-tests', '-dbgsym', '-doc'))


def ubuntu_sensor_proxy_version(orig_ver, minimum=IIO_SENSOR_PROXY_MIN_VERSION):
    """Produce an Ubuntu iio-sensor-proxy version that satisfies piano-sensors.

    In dpkg version sorting, letters ('u' in '3.9-1ubuntu1') sort before '+'
    ('+piano1'), so appending '+sunuefi1' directly yields a version lower than
    '3.9-1+piano1'. Insert '+piano1+' ahead of the 'ubuntu' suffix whenever the
    base candidate does not already satisfy the minimum constraint.
    """
    candidate = orig_ver + '+sunuefi1'
    if subprocess.run(['dpkg', '--compare-versions', candidate, 'ge', minimum]).returncode != 0:
        if 'ubuntu' in orig_ver:
            base, suffix = orig_ver.split('ubuntu', 1)
            candidate = f'{base}+piano1+ubuntu{suffix}+sunuefi1'
        else:
            candidate = orig_ver + '+piano1+sunuefi1'
    return overlay_release.debian_version(candidate)


def _download_verified(dest, urls, expected_sha256, log):
    dest = Path(dest)
    if dest.is_file() and release.digest(dest) == expected_sha256:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    last_error = None
    for url in urls:
        tmp = dest.with_suffix(dest.suffix + '.part')
        tmp.unlink(missing_ok=True)
        try:
            _run(['curl', '--fail', '--location', '--retry', '3', '-o', str(tmp), url], log)
            if release.digest(tmp) != expected_sha256:
                raise ValueError(f'SHA256 mismatch for {dest.name} from {url}')
            tmp.replace(dest)
            return dest
        except (subprocess.SubprocessError, ValueError) as exc:
            tmp.unlink(missing_ok=True)
            last_error = exc
    raise ValueError(f'Failed to download verified {dest.name}: {last_error}')


def policy(root=ROOT):
    data = json.loads((Path(root) / 'config/ubuntu.json').read_text())
    if data.get('schema_version') != 1 or data.get('suite') != 'stonking':
        raise ValueError('config/ubuntu.json must configure Ubuntu 26.10 (stonking)')
    if not data.get('mirror', '').startswith('https://'):
        raise ValueError('Ubuntu mirror must use HTTPS')
    mirrors = data.get('mirrors', [data['mirror']])
    if (not isinstance(mirrors, list) or not mirrors or mirrors[0] != data['mirror'] or
            any(not isinstance(url, str) or not url.startswith('https://') for url in mirrors)):
        raise ValueError('Ubuntu mirrors must be an HTTPS list starting with the primary mirror')
    if 'ubuntu-desktop' not in data.get('desktop_packages', ()):
        raise ValueError('Ubuntu 26.10 image must install the full ubuntu-desktop suite')
    return data


def ubuntu_sources_deb822(cfg):
    suites = ' '.join(cfg['suites'])
    components = ' '.join(cfg['components'])
    return (
        'Types: deb deb-src\n'
        f"URIs: {' '.join(cfg.get('mirrors', [cfg['mirror']]))}\n"
        f'Suites: {suites}\n'
        f'Components: {components}\n'
        f"Signed-By: {cfg['keyring']}\n"
    )


def sunuefi_ubuntu_sources(cfg):
    repo = cfg['apt_repository']
    return (
        'Types: deb\n'
        f"URIs: {repo['url']}\n"
        f"Suites: {repo['suite']}\n"
        'Components: main\n'
        'Architectures: arm64\n'
        'Signed-By: /usr/share/keyrings/sunuefi-archive-keyring.gpg\n'
    )


def desktop_install_args(cfg):
    excluded = [f'{pkg}-' for pkg in cfg.get('chroot_excluded_snap_stubs', ())]
    return ['install', '-y', '--install-recommends',
            *cfg['desktop_packages'], *excluded]


def read_ubuntu_overlay_manifest(path):
    path = Path(path).resolve()
    if path.is_symlink() or not path.is_file():
        raise ValueError('Ubuntu overlay manifest is missing: ' + str(path))
    record = json.loads(path.read_text())
    if (record.get('schema_version') != 1 or record.get('target') != TARGET or
            record.get('repo') != REPO_NAME or not record.get('packages')):
        raise ValueError('Ubuntu overlay manifest does not match ubuntu-26.10 / apt-ubuntu')
    return record


def plan(kernel, source, output, *, kernel_build=None, root=ROOT, resume=False,
         packages_only=None, published_packages=None):
    root = Path(root).resolve()
    cfg = policy(root)
    rel_cfg = json.loads((root / 'config/release.json').read_text())
    kernel, source, output = [Path(p).resolve() for p in (kernel, source, output)]
    if packages_only and published_packages:
        raise ValueError('--packages-only and --published-packages are mutually exclusive')
    package_output = None
    if packages_only:
        package_output = Path(packages_only).resolve()
        if (package_output.exists() or not package_output.is_relative_to(root / 'artifacts/packages') or
                package_output == root / 'artifacts/packages'):
            raise ValueError('Use a new project artifacts/packages directory for Ubuntu overlay packages')
        if output == root / 'build/distros/ubuntu-26.10-piano':
            output = root / 'build/distros/overlays' / TARGET
        if output == root / 'build/distros/overlays' or not output.is_relative_to(root / 'build/distros/overlays'):
            raise ValueError('Use a separate build/distros/overlays directory for package builds')
    if published_packages:
        read_ubuntu_overlay_manifest(published_packages)
    if not output.is_relative_to(root / 'build/distros') or output.is_symlink() or (output.exists() and not resume):
        raise ValueError('Output must be a new project build/distros directory')
    if not kernel.is_relative_to(root / 'artifacts/kernels') or not source.is_relative_to(root / 'build/kernel-worktrees'):
        raise ValueError('Use project release kernel source and artifacts')

    missing = []
    if not (kernel / 'manifest.json').is_file():
        missing.append('kernel manifest')
    if not (source / 'Makefile').is_file():
        missing.append('kernel source')
    if not packages_only:
        firmware_dir = root / rel_cfg['firmware']['components']
        if not next(iter(sorted(firmware_dir.glob('*/manifest.json'))), None):
            missing.append('firmware')
    if not (root / rel_cfg['sensors']['source'] / 'piano-sensors').is_dir():
        missing.append('fixed Piano sensors source')

    steps = (
        ['bootstrap signed Ubuntu 26.10 (stonking) ARM64 package builder',
         'compile native Mesa 27, Piano sensors, Goodix libfprint, libwacom and BlueZ .deb packages',
         'export sealed apt-ubuntu package manifest']
        if packages_only else
        ['bootstrap signed Ubuntu 26.10 (stonking) ARM64 rootfs via debootstrap',
         'install full ubuntu-desktop, Chinese language packs, IBus Pinyin, Flatpak and snapd',
         'install Piano kernel, BSP, firmware, camera, keyboard-auth and Ubuntu 26.10 overlays',
         'apply GNOME defaults, configure GDM3 autologin, generate initramfs and seal manifest']
    )
    return {
        'status': 'PLAN_ONLY',
        'target': TARGET,
        'distro': 'ubuntu',
        'suite': cfg['suite'],
        'version': cfg['version'],
        'resume': resume,
        'root_policy': 'LABEL=PIANOROOT',
        'kernel': str(kernel),
        'source': str(source),
        'kernel_build': str(Path(kernel_build or root / 'build/kernels/release').resolve()),
        'output': str(output),
        'rootfs': str(output / 'rootfs'),
        'packages_only': str(package_output) if package_output else None,
        'published_packages': str(Path(published_packages).resolve()) if published_packages else None,
        'ubuntu_config': cfg,
        'release_config': rel_cfg,
        'missing_inputs': missing,
        'steps': steps,
    }


def guest_apt_command(rootfs, args):
    args = list(args)
    if not args or args[0] == 'apt-get':
        raise ValueError('guest_apt_command expects apt-get subcommand args, not a leading apt-get')
    return ['chroot', rootfs, '/usr/bin/env', 'DEBIAN_FRONTEND=noninteractive',
            'LC_ALL=C.UTF-8', 'LANG=C.UTF-8',
            'apt-get', '-o', 'Acquire::Retries=5', '-o', 'Acquire::http::Timeout=60',
            '-o', 'Acquire::https::Timeout=60', '-o', 'Acquire::http::Pipeline-Depth=0',
            *args]


def _guest_apt(rootfs, args, log):
    _run(guest_apt_command(rootfs, args), log)


def bootstrap_ubuntu(rootfs, cfg, log):
    keyring = Path(cfg['keyring'])
    if not keyring.is_file():
        raise ValueError('Missing Ubuntu archive keyring: ' + str(keyring))
    # Ubuntu 26.10 publishes SHA512 only and rust-coreutils /bin/true needs a
    # mounted /proc before in_target /bin/true, so use the vendored 1.0.145
    # debootstrap binary and its matching script.
    vendored = ROOT / 'vendor/debootstrap'
    debootstrap = vendored / 'debootstrap'
    if not debootstrap.is_file() or not (vendored / 'functions').is_file():
        raise ValueError('Missing vendored debootstrap 1.0.145: ' + str(vendored))
    configured_script = Path(cfg['debootstrap_script'])
    vendored_script = vendored / 'scripts' / configured_script.name
    script = vendored_script if vendored_script.is_file() else configured_script
    if not script.is_file():
        raise ValueError('Missing debootstrap script for Ubuntu: ' + str(script))
    cross = platform.machine() not in ('aarch64', 'arm64')
    mirrors = list(cfg.get('mirrors', [cfg['mirror']]))
    errors = []
    for mirror in mirrors:
        if rootfs.exists():
            shutil.rmtree(rootfs)
        cmd = [str(debootstrap), '--arch=' + cfg['arch'], '--force-check-gpg',
               '--keyring=' + str(keyring), '--include=ca-certificates,gnupg,locales,sudo,systemd-sysv']
        if cross:
            cmd.append('--foreign')
        cmd.extend([cfg['suite'], str(rootfs), mirror, str(script)])
        try:
            _run(cmd, log, env={**os.environ, 'DEBOOTSTRAP_DIR': str(vendored)})
            break
        except subprocess.CalledProcessError as error:
            errors.append(f'{mirror}: exit {error.returncode}')
            debootstrap_log = rootfs / 'debootstrap/debootstrap.log'
            with log.open('a') as stream:
                if debootstrap_log.is_file():
                    stream.write(debootstrap_log.read_text(errors='replace'))
                stream.write(f'Ubuntu bootstrap from {mirror} failed; trying the next mirror\n')
    else:
        raise OSError('Ubuntu bootstrap failed on every mirror: ' + '; '.join(errors))
    if cross:
        qemu = shutil.which('qemu-aarch64-static')
        if not qemu:
            raise ValueError('Cross Ubuntu bootstrap requires qemu-aarch64-static')
        shutil.copy2(qemu, rootfs / 'usr/bin/qemu-aarch64-static')
        _run(['chroot', rootfs, '/debootstrap/debootstrap', '--second-stage'], log)
    # Remove default sources.list and configure signed DEB822 ubuntu.sources.
    (rootfs / 'etc/apt/sources.list').unlink(missing_ok=True)
    for stale in (rootfs / 'etc/apt/sources.list.d').glob('*.sources'):
        stale.unlink()
    release.put(rootfs, 'etc/apt/sources.list.d/ubuntu.sources', ubuntu_sources_deb822(cfg))
    install_policy_rc_d(release.target(rootfs, 'usr/sbin/policy-rc.d'))
    with release.build_devices(rootfs), release.build_resolver(rootfs):
        _guest_apt(rootfs, ['-o', 'APT::Update::Error-Mode=any', 'update'], log)
        _guest_apt(rootfs, ['upgrade', '-y'], log)


def _collect_debs(directory, component):
    found = {}
    for deb in sorted(Path(directory).glob('*.deb')):
        name, version, arch = debian_identity(deb)
        if name.endswith('-dbgsym') or arch not in ('arm64', 'all'):
            continue
        found[deb.name] = (deb, {
            'name': name, 'version': version, 'architecture': arch,
            'sha256': release.digest(deb), 'component': component,
        })
    if not found:
        raise ValueError(f'Ubuntu {component} build produced no .deb packages in {directory}')
    return found


def build_ubuntu_mesa(rootfs, work, log):
    """Build pinned Mesa 27.0.0-devel against Ubuntu 26.10 stonking ABI."""
    mesa_cfg = mesa.policy()
    patches = mesa.patch_proof()
    version = overlay_release.debian_version(mesa_cfg['debian']['package_version'] + 'ubuntu1')
    stage = rootfs / 'tmp/ubuntu-mesa'
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    _guest_apt(rootfs, ['build-dep', '-y', 'mesa'], log)
    _guest_apt(rootfs, ['install', '-y', 'devscripts', 'quilt', 'debhelper', 'dpkg-dev', 'curl'], log)
    _run(['chroot', rootfs, 'bash', '-euc',
          'cd /tmp/ubuntu-mesa && apt-get source --download-only mesa && '
          'dpkg-source -x mesa_*.dsc ubuntu-recipe'], log)
    src = stage / 'mesa-27'
    src.mkdir()
    mesa.extract_source(src)
    shutil.copytree(stage / 'ubuntu-recipe/debian', src / 'debian')
    if (src / 'debian/patches').exists():
        shutil.rmtree(src / 'debian/patches')
    from build import debian as deb_helper
    deb_helper.add_patches(src, [ROOT / row['path'] for row in patches], 'mesa', version,
                           'Ubuntu 26.10 Piano Mesa 27.0 development overlay.')
    mesa.patch_debian_recipe(src, 'ubuntu')
    mesa.subprojects(src)
    jobs = max(1, os.cpu_count() or 4)
    _run(['chroot', rootfs, '/usr/bin/env', 'DEBIAN_FRONTEND=noninteractive',
          'DEB_BUILD_OPTIONS=nocheck', 'bash', '-euc',
          f'cd /tmp/ubuntu-mesa/mesa-27 && dpkg-buildpackage -B -us -uc -j{jobs}'], log)
    out = work / 'mesa'
    out.mkdir(parents=True, exist_ok=True)
    for deb in stage.glob('*.deb'):
        name, _, _ = debian_identity(deb)
        if name in MESA_RUNTIME_PACKAGES:
            shutil.copy2(deb, out / deb.name)
    shutil.rmtree(stage)
    return _collect_debs(out, 'mesa')


def build_ubuntu_sensors(rootfs, work, rel_cfg, log):
    """Build fastrpc, piano-sensors, libssc, and iio-sensor-proxy against Ubuntu 26.10 ABI."""
    sensor_src, _ = sensors.source_workspace(work / 'sensors-src', rel_cfg['sensors'])
    stage = rootfs / 'tmp/ubuntu-sensors'
    if stage.exists():
        shutil.rmtree(stage)
    shutil.copytree(sensor_src, stage)
    _guest_apt(rootfs, ['install', '-y', 'build-essential', 'debhelper', 'devscripts',
                        'dh-sequence-installsysusers', 'dpkg-dev', 'libbsd-dev', 'libyaml-dev',
                        'meson', 'ninja-build', 'pkgconf', 'pkg-config', 'cmake', 'git', 'curl',
                        'libglib2.0-dev', 'libgudev-1.0-dev', 'libpolkit-gobject-1-dev',
                        'libqrtr-glib-dev', 'protobuf-c-compiler', 'libprotobuf-c-dev',
                        'libprotobuf-dev', 'protobuf-compiler', 'systemd', 'systemd-dev',
                        'gtk-doc-tools'], log)
    from build import debian as deb_helper
    policy_data = json.loads(sensors.POLICY.read_text())
    native_ver = overlay_release.debian_version(policy_data['native_version'] + 'ubuntu1')
    piano_dir = stage / 'piano-sensors'
    deb_helper.add_patches(piano_dir, [], 'piano-sensors', native_ver,
                           'Build Piano sensor integration for Ubuntu 26.10.')
    jobs = max(1, os.cpu_count() or 4)
    _run(['chroot', rootfs, '/usr/bin/env', 'DEBIAN_FRONTEND=noninteractive',
          'DEB_BUILD_OPTIONS=nocheck', 'bash', '-euc',
          f'cd /tmp/ubuntu-sensors/piano-sensors && dpkg-buildpackage -b -us -uc -j{jobs}'], log)

    # Ubuntu 26.10 (stonking) ships fastrpc 1.0.6-2, while piano-sensors requires
    # fastrpc-support (>= 1.0.7). Build fastrpc 1.0.10-1 natively against stonking.
    fastrpc_stage = stage / 'fastrpc'
    fastrpc_stage.mkdir(exist_ok=True)
    cache_dir = work / 'fastrpc-src'
    for filename, expected_sha, urls in FASTRPC_SOURCE['files']:
        cached = _download_verified(cache_dir / filename, urls, expected_sha, log)
        shutil.copy2(cached, fastrpc_stage / filename)
    _run(['chroot', rootfs, 'bash', '-euc',
          'cd /tmp/ubuntu-sensors/fastrpc && dpkg-source -x --no-check fastrpc_1.0.10-1.dsc src'], log)
    fastrpc_src = fastrpc_stage / 'src'
    fastrpc_ver = overlay_release.debian_version(FASTRPC_SOURCE['version'] + 'ubuntu1')
    deb_helper.add_patches(fastrpc_src, [], 'fastrpc', fastrpc_ver,
                           'Build Qualcomm FastRPC 1.0.10 for Ubuntu 26.10.')
    _run(['chroot', rootfs, '/usr/bin/env', 'DEBIAN_FRONTEND=noninteractive',
          'DEB_BUILD_OPTIONS=nocheck', 'bash', '-euc',
          f'cd /tmp/ubuntu-sensors/fastrpc/src && dpkg-buildpackage -B -us -uc -j{jobs}'], log)

    for name in ('libssc', 'iio-sensor-proxy'):
        patches = sorted((stage / 'patches' / name).glob('*.patch'))
        sub = stage / name
        sub.mkdir(exist_ok=True)
        _guest_apt(rootfs, ['build-dep', '-y', name], log)
        _run(['chroot', rootfs, 'bash', '-euc',
              f'cd /tmp/ubuntu-sensors/{name} && apt-get source {name}'], log)
        src = next(p for p in sub.iterdir() if p.is_dir() and p.name.startswith(name + '-'))
        orig_ver = subprocess.check_output(
            ['chroot', rootfs, 'dpkg-parsechangelog', '-l',
             '/' + (src / 'debian/changelog').relative_to(rootfs).as_posix(), '-SVersion'],
            text=True).strip()
        ver = (ubuntu_sensor_proxy_version(orig_ver) if name == 'iio-sensor-proxy'
               else overlay_release.debian_version(orig_ver + '+sunuefi1'))
        deb_helper.add_patches(src, patches, name, ver,
                               f'Apply Piano SSC sensor patches for Ubuntu 26.10 ({name}).')
        if name == 'libssc':
            install = src / 'debian/libssc-bin.install'
            if install.is_file() and 'usr/bin/piano-ssc-vector' not in install.read_text().splitlines():
                install.write_text(install.read_text().rstrip() + '\nusr/bin/piano-ssc-vector\n')
        _run(['chroot', rootfs, '/usr/bin/env', 'DEBIAN_FRONTEND=noninteractive',
              'DEB_BUILD_OPTIONS=nocheck', 'bash', '-euc',
              f'cd /{src.relative_to(rootfs).as_posix()} && dpkg-buildpackage -B -us -uc -j{jobs}'], log)
        if name == 'libssc':
            dev_debs = ['/' + p.relative_to(rootfs).as_posix() for p in sub.glob('*.deb')
                        if p.name.startswith(('libssc-dev_', 'libssc2_', 'gir1.2-ssc-2_'))]
            if dev_debs:
                _guest_apt(rootfs, ['install', '-y', *dev_debs], log)
    out = work / 'sensors'
    out.mkdir(parents=True, exist_ok=True)
    for deb in stage.rglob('*.deb'):
        pkg_name, _, _ = debian_identity(deb)
        if pkg_name in sensors.RUNTIME:
            shutil.copy2(deb, out / deb.name)
    shutil.rmtree(stage)
    collected = _collect_debs(out, 'sensors')
    produced = {meta['name'] for _, meta in collected.values()}
    if produced != sensors.RUNTIME:
        raise ValueError(f'Ubuntu sensors build missing runtime packages: {sorted(sensors.RUNTIME - produced)}')
    return collected


def build_ubuntu_libwacom(rootfs, work, log):
    """Build libwacom with the shared Piano SPI digitizer/stylus patch."""
    series = ROOT / 'patches/libwacom/2.20/series.json'
    patches = runtime.source_patches(series)
    stage = rootfs / 'tmp/ubuntu-libwacom'
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    _guest_apt(rootfs, ['build-dep', '-y', 'libwacom'], log)
    _run(['chroot', rootfs, 'bash', '-euc',
          'cd /tmp/ubuntu-libwacom && apt-get source libwacom'], log)
    src = next(p for p in stage.iterdir() if p.is_dir() and p.name.startswith('libwacom-'))
    from build import debian as deb_helper
    orig_ver = subprocess.check_output(
        ['chroot', rootfs, 'dpkg-parsechangelog', '-l',
         '/' + (src / 'debian/changelog').relative_to(rootfs).as_posix(), '-SVersion'],
        text=True).strip()
    version = overlay_release.debian_version(orig_ver + '+sunuefi1')
    deb_helper.add_patches(src, patches, 'libwacom', version, 'Add Xiaomi Pad 8 Pro digitizer and stylus.')
    jobs = max(1, os.cpu_count() or 4)
    _run(['chroot', rootfs, '/usr/bin/env', 'DEBIAN_FRONTEND=noninteractive',
          'DEB_BUILD_OPTIONS=nocheck', 'bash', '-euc',
          f'cd /{src.relative_to(rootfs).as_posix()} && dpkg-buildpackage -B -us -uc -j{jobs}'], log)
    out = work / 'libwacom'
    out.mkdir(parents=True, exist_ok=True)
    for deb in stage.glob('*.deb'):
        pkg_name, _, _ = debian_identity(deb)
        if is_runtime_deb(pkg_name):
            shutil.copy2(deb, out / deb.name)
    shutil.rmtree(stage)
    return _collect_debs(out, 'libwacom')


def build_ubuntu_bluez(rootfs, work, log):
    """Build patched BlueZ 5.88 (HoG uncached PnP ID + mpris-proxy) .deb for Ubuntu 26.10."""
    from build.distro_common import BLUEZ_SERIES_RELPATH, BLUEZ_VERSION, build_bluez_overlay
    stage = rootfs / 'tmp/ubuntu-bluez'
    pkg_root = stage / 'pkg'
    archive = work / f'bluez-{BLUEZ_VERSION}.tar.xz'
    run = partial(_run, log=log)
    build_bluez_overlay(
        rootfs, stage / 'src', pkg_root,
        distro_label='Ubuntu',
        libexecdir='/usr/libexec/bluetooth',
        install_deps=lambda: _guest_apt(rootfs, ['build-dep', '-y', 'bluez'], log),
        run=run,
        archive=archive,
        series_path=ROOT / BLUEZ_SERIES_RELPATH,
        run_tests=True,
        libdir='/usr/lib/aarch64-linux-gnu',
    )
    version = overlay_release.debian_version(f'{BLUEZ_VERSION}-0ubuntu1+sunuefi1')
    debian_dir = pkg_root / 'DEBIAN'
    debian_dir.mkdir(parents=True, exist_ok=True)
    (debian_dir / 'control').write_text(
        'Package: bluez\n'
        f'Version: {version}\n'
        'Section: admin\n'
        'Priority: optional\n'
        'Architecture: arm64\n'
        'Maintainer: Project SunUEFI <mengslwyts@gmail.com>\n'
        'Depends: libc6, libdbus-1-3, libglib2.0-0t64 | libglib2.0-0, libudev1, '
        'libreadline8t64 | libreadline8, libasound2t64 | libasound2, dbus, kmod, udev\n'
        'Description: Bluetooth protocol stack with Focus Pen HoG PnP ID fix\n'
        ' Built from BlueZ 5.88 with Project-SunUEFI Focus Pen and mpris-proxy patches.\n',
        encoding='utf-8',
    )
    (debian_dir / 'conffiles').write_text(
        '/etc/bluetooth/main.conf\n'
        '/etc/bluetooth/input.conf\n'
        '/etc/bluetooth/network.conf\n',
        encoding='utf-8',
    )
    out = work / 'bluez'
    out.mkdir(parents=True, exist_ok=True)
    deb_path = out / f'bluez_{version}_arm64.deb'
    run(['dpkg-deb', '--root-owner-group', '--build', str(pkg_root), str(deb_path)])
    shutil.rmtree(stage)
    return _collect_debs(out, 'bluez')



def _control_stanzas(text):
    """Split a debian/control file into paragraphs, keeping the trailing layout."""
    return re.split(r'\n[ \t]*\n', text.rstrip('\n') + '\n')


def _stanza_package(stanza):
    match = re.search(r'^Package:\s*(\S+)\s*$', stanza, re.M)
    return match.group(1) if match else None


def _is_tod_package(name):
    return bool(name) and re.search(r'-tod(?:\d+)?(?:-|$)', name) is not None


def _camel_to_snake(name):
    first = re.sub(r'(.)([A-Z][a-z]+)', r'\1_\2', name)
    return re.sub(r'([a-z0-9])([A-Z])', r'\1_\2', first).lower()


def upstream_public_symbols(src):
    """Return the public fp_* symbols that an upstream libfprint tree can export."""
    names = set()
    text = []
    for path in sorted(Path(src).rglob('*')):
        if path.is_file() and path.suffix in ('.c', '.h') and 'debian' not in path.relative_to(src).parts:
            text.append(path.read_text(errors='ignore'))
    joined = '\n'.join(text)
    names.update(re.findall(r'\b(fp_[a-z0-9_]+)\b', joined))
    for prefix in re.findall(r'G_DECLARE_(?:FINAL|DERIVABLE|INTERFACE)_TYPE\s*\(\s*\w+\s*,\s*(\w+)', joined):
        names.add(prefix + '_get_type')
    for typename in re.findall(r'\}\s*([A-Z]\w*)\s*;', joined):
        names.add(_camel_to_snake(typename) + '_get_type')
    return names


def adapt_ubuntu_libfprint_recipe(src):
    """Drop Ubuntu's downstream TOD driver packaging from an upstream libfprint build.

    Ubuntu ships the libfprint-tod fork, whose debian/ recipe adds the
    libfprint-2-tod1 / libfprint-2-tod-dev binary packages and TOD-only symbols
    such as fp_sdcp_device_get_type. SunUEFI builds upstream libfprint with the
    Piano Goodix backend, which never installs those TOD files, so dh_install
    and dpkg-gensymbols would fail. Keep the rest of Ubuntu's recipe (including
    its udev triggers) and follow it as Ubuntu updates libfprint.
    """
    src = Path(src)
    debian = src / 'debian'
    control = debian / 'control'
    stanzas = _control_stanzas(control.read_text())
    removed = {name for name in (_stanza_package(s) for s in stanzas) if _is_tod_package(name)}
    if removed:
        kept = []
        for stanza in stanzas:
            if _stanza_package(stanza) in removed:
                continue
            if _stanza_package(stanza):
                stanza = _drop_relations(stanza, removed)
            kept.append(stanza.strip('\n'))
        control.write_text('\n\n'.join(kept) + '\n')
        for path in sorted(debian.rglob('*')):
            if path.is_file() and any(path.name.startswith(pkg + '.') for pkg in removed):
                path.unlink()
    exported = upstream_public_symbols(src)
    dropped_symbols = []
    for symbols in sorted(debian.glob('*.symbols')):
        lines = symbols.read_text().splitlines()
        kept_lines = []
        for line in lines:
            match = re.match(r'\s+(?:\([^)]*\)\s*)*([A-Za-z_][\w]*)@', line)
            if match and match.group(1).startswith('fp_') and match.group(1) not in exported:
                dropped_symbols.append(match.group(1))
                continue
            kept_lines.append(line)
        if len(kept_lines) != len(lines):
            symbols.write_text('\n'.join(kept_lines) + '\n')
    remaining = [name for name in (_stanza_package(s) for s in _control_stanzas(control.read_text()))
                 if _is_tod_package(name)]
    if remaining:
        raise ValueError('Ubuntu libfprint recipe still packages TOD binaries: ' + ', '.join(remaining))
    return {'removed_packages': sorted(removed), 'dropped_symbols': sorted(dropped_symbols)}


def _drop_relations(stanza, removed):
    """Remove dependencies on dropped binary packages from a kept stanza."""
    fields = ('Depends', 'Pre-Depends', 'Recommends', 'Suggests', 'Breaks', 'Replaces',
              'Conflicts', 'Provides', 'Enhances')
    out = []
    dropping = False
    for line in stanza.split('\n'):
        field = re.match(r'^([A-Za-z-]+):', line)
        if field:
            dropping = field.group(1) in fields
        elif not line.startswith((' ', '\t')):
            dropping = False
        if dropping and any(re.search(r'(?<![\w.+-])' + re.escape(pkg) + r'(?![\w.+-])', line)
                            for pkg in removed):
            # Drop the whole relation entry; handle simple one-entry lines and continuations.
            if field:
                entries = [e.strip() for e in line.split(':', 1)[1].split(',')]
                entries = [e for e in entries if not any(
                    re.search(r'(?<![\w.+-])' + re.escape(pkg) + r'(?![\w.+-])', e) for pkg in removed)]
                if entries:
                    out.append(field.group(1) + ': ' + ', '.join(entries))
            continue
        out.append(line)
    return '\n'.join(out)


def build_ubuntu_fingerprint(rootfs, work, cfg, kernel_source, kernel_build, commit, log):
    """Build Goodix UIO libfprint against Ubuntu 26.10 stonking ABI."""
    from build_piano_fingerprint import prepare_desktop_backend, source as fp_source
    from build_release_helpers import export_uapi

    fp_cfg = json.loads((ROOT / 'config/fingerprint.json').read_text())
    lib_cfg = fp_cfg['desktop']['libfprint']
    uapi = work / 'uapi'
    export_uapi(kernel_source, kernel_build, commit, uapi)
    backend_work = work / 'fingerprint-backend'
    if backend_work.exists():
        shutil.rmtree(backend_work)
    backend_work.mkdir(parents=True)
    prepare_desktop_backend(backend_work, uapi)
    backend_tar = backend_work / 'fingerprint/piano-goodix-sources.tar'

    stage = rootfs / 'tmp/ubuntu-libfprint'
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    _guest_apt(rootfs, ['build-dep', '-y', 'libfprint'], log)
    _run(['chroot', rootfs, 'bash', '-euc',
          'cd /tmp/ubuntu-libfprint && apt-get source --download-only libfprint && '
          'dpkg-source -x libfprint_*.dsc recipe'], log)
    upstream = fp_source('libfprint', lib_cfg)
    src = stage / 'libfprint-src'
    src.mkdir()
    tar_path = stage / 'libfprint.tar'
    subprocess.run(['git', '-C', str(upstream), 'archive', '--format=tar',
                    '--output=' + str(tar_path), lib_cfg['commit']], check=True)
    subprocess.run(['tar', '-xf', str(tar_path), '-C', str(src)], check=True)
    tar_path.unlink()
    from build.distro_common import extract_goodix_driver, verify_goodix_driver
    extract_goodix_driver(src, backend_tar)
    shutil.copytree(stage / 'recipe/debian', src / 'debian')
    if (src / 'debian/patches').exists():
        shutil.rmtree(src / 'debian/patches')
    adapt_ubuntu_libfprint_recipe(src)
    patches = runtime.source_patches(ROOT / lib_cfg['patch_series'])
    version = overlay_release.debian_version(cfg['fingerprint_package_version'])
    from build import debian as deb_helper
    deb_helper.add_patches(src, patches, 'libfprint', version, 'Enable Xiaomi Pad 8 Pro Goodix UIO backend.')
    jobs = max(1, os.cpu_count() or 4)
    _run(['chroot', rootfs, '/usr/bin/env', 'DEBIAN_FRONTEND=noninteractive',
          'DEB_BUILD_OPTIONS=nocheck', 'bash', '-euc',
          f'cd /tmp/ubuntu-libfprint/libfprint-src && dpkg-buildpackage -B -us -uc -j{jobs}'], log)
    verify_goodix_driver((src / 'debian/libfprint-2-2', src / 'debian/tmp'), 'Ubuntu')
    out = work / 'fingerprint'
    out.mkdir(parents=True, exist_ok=True)
    for deb in stage.glob('*.deb'):
        pkg_name, _, _ = debian_identity(deb)
        if is_runtime_deb(pkg_name):
            shutil.copy2(deb, out / deb.name)
    shutil.rmtree(stage)
    return _collect_debs(out, 'fingerprint')


def export_overlays(package_output, packages, components):
    package_output = Path(package_output).resolve()
    package_output.mkdir(parents=True)
    (package_output / '.incomplete').write_text('Ubuntu overlay export in progress.\n')
    exported = {}
    for filename, (path, meta) in sorted(packages.items()):
        shutil.copy2(path, package_output / filename)
        exported[filename] = meta
    manifest = {
        'schema_version': 1,
        'target': TARGET,
        'repo': REPO_NAME,
        'packages': exported,
        'components': components,
    }
    (package_output / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    (package_output / '.incomplete').unlink()
    return manifest


def execute(record):
    release.require_host()
    out = Path(record['output'])
    rootfs = Path(record['rootfs'])
    cfg = record['ubuntu_config']
    rel_cfg = record['release_config']
    kernel = Path(record['kernel'])
    source = Path(record['source'])
    kernel_build = Path(record['kernel_build'])
    packages_only = Path(record['packages_only']) if record.get('packages_only') else None
    published = Path(record['published_packages']) if record.get('published_packages') else None
    log = out / 'build.log'
    run = partial(_run, log=log)
    out.mkdir(parents=True, exist_ok=True)

    kernel_manifest, kernel_hash = modules.inspect(kernel)
    if not (rootfs / 'etc/os-release').is_file():
        bootstrap_ubuntu(rootfs, cfg, log)

    if packages_only:
        work = out / 'overlay-work'
        work.mkdir(exist_ok=True)
        with release.build_devices(rootfs), release.build_resolver(rootfs):
            all_packages = {}
            components = {}
            for name, builder_fn in (
                ('mesa', lambda: build_ubuntu_mesa(rootfs, work, log)),
                ('sensors', lambda: build_ubuntu_sensors(rootfs, work, rel_cfg, log)),
                ('libwacom', lambda: build_ubuntu_libwacom(rootfs, work, log)),
                ('bluez', lambda: build_ubuntu_bluez(rootfs, work, log)),
                ('fingerprint', lambda: build_ubuntu_fingerprint(
                    rootfs, work, cfg, source, kernel_build, kernel_manifest['source_commit'], log)),
            ):
                built = builder_fn()
                all_packages.update(built)
                components[name] = {'packages': {meta['name']: {**meta, 'file': fn}
                                                 for fn, (_, meta) in built.items()}}
        return export_overlays(packages_only, all_packages, components)

    # Full Ubuntu 26.10 image assembly
    with release.build_devices(rootfs), release.build_resolver(rootfs):
        _guest_apt(rootfs, desktop_install_args(cfg), log)
        # Ensure Chinese locale is generated and default.
        release.put(rootfs, 'etc/locale.gen', (COMMON / 'locale.gen').read_text())
        _run(['chroot', rootfs, 'locale-gen'], log)
        for name in ('etc/default/locale', 'etc/locale.conf'):
            release.put(rootfs, name, (COMMON / 'locale.conf').read_text())

        # Configure SunUEFI signed apt-ubuntu keyring & repository.
        keyring_dst = release.target(rootfs, 'usr/share/keyrings/sunuefi-archive-keyring.gpg')
        keyring_dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / 'config/keys/sunuefi-archive-keyring.gpg', keyring_dst)
        release.put(rootfs, 'etc/apt/sources.list.d/sunuefi.sources', sunuefi_ubuntu_sources(cfg))

        # Install Piano kernel + DTB + v4l2loopback + boot config.
        from package.kernel import install as install_kernel
        install_kernel(rootfs, 'debian', kernel, published=bool(published))
        # Keep Ubuntu's stonking suite on sunuefi.sources (piano-boot-config defaults to sid).
        release.put(rootfs, 'etc/apt/sources.list.d/sunuefi.sources', sunuefi_ubuntu_sources(cfg))

        # Install Ubuntu 26.10 native overlay packages.
        if published:
            pub_manifest = read_ubuntu_overlay_manifest(published)
            _guest_apt(rootfs, ['-o', 'APT::Update::Error-Mode=any', 'update'], log)
            tmp = release.target(rootfs, 'var/tmp')
            tmp.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix='sunuefi-ubuntu-ov-', dir=tmp) as folder:
                work = Path(folder)
                work.chmod(0o755)
                paths = download_debian(rootfs, work, pub_manifest['packages'], run)
                _guest_apt(rootfs, ['install', '-y', '--allow-downgrades', *paths], log)
        else:
            work = out / 'overlay-work'
            work.mkdir(exist_ok=True)
            debs = []
            for builder_fn in (
                lambda: build_ubuntu_mesa(rootfs, work, log),
                lambda: build_ubuntu_sensors(rootfs, work, rel_cfg, log),
                lambda: build_ubuntu_libwacom(rootfs, work, log),
                lambda: build_ubuntu_bluez(rootfs, work, log),
                lambda: build_ubuntu_fingerprint(
                    rootfs, work, cfg, source, kernel_build, kernel_manifest['source_commit'], log),
            ):
                for _, (path, _) in builder_fn().items():
                    dst = rootfs / 'tmp' / path.name
                    shutil.copy2(path, dst)
                    debs.append('/tmp/' + path.name)
            _guest_apt(rootfs, ['install', '-y', '--allow-downgrades', *debs], log)
            for p in debs:
                (rootfs / p.lstrip('/')).unlink(missing_ok=True)

        # Install shared Piano BSP, topology, power profiles, camera, keyboard-auth, firmware.
        bsp_archive, bsp = (overlay_packages.shared_bsp('debian') if published
                            else overlay_packages.build_bsp(out / 'bsp', 'debian'))
        topo_archive, topology = (overlay_packages.shared_topology('debian') if published
                                  else overlay_packages.build_bsp(out / 'topo', 'debian', component='audio-topology'))
        pwr_archive, power = (overlay_packages.shared_bsp('debian', component='power-profiles') if published
                              else overlay_packages.build_bsp(out / 'power', 'debian', component='power-profiles'))
        cam_archive, cam_record = (camera.shared_package('debian') if published else camera.ensure('debian'))
        kbd_archive, kbd_record = (keyboard_auth.shared_package('debian') if published else keyboard_auth.ensure('debian'))
        # Published images install the repository's stock firmware packages here;
        # local images build and install them while staging firmware.
        firmware_archives = ([archive for archive, _ in overlay_packages.shared_stock_firmware('debian')]
                             if published else [])
        local_debs = []
        for arch_path in (bsp_archive, topo_archive, pwr_archive, cam_archive, kbd_archive, *firmware_archives):
            dst = rootfs / 'tmp' / arch_path.name
            shutil.copy2(arch_path, dst)
            local_debs.append('/tmp/' + arch_path.name)
        _guest_apt(rootfs, ['install', '-y', *local_debs], log)
        for p in local_debs:
            (rootfs / p.lstrip('/')).unlink(missing_ok=True)

    # Stage shared Piano userspace overlay, adapters and firmware.
    userspace.stage(rootfs, ROOT / rel_cfg['debian']['source'], desktop='gnome')
    adapters = out / 'adapters'
    if adapters.exists():
        shutil.rmtree(adapters)
    hardware.build(adapters, ROOT / rel_cfg['debian']['source'], rootfs)
    from stage_piano_firmware import stage as stage_firmware, verify_firmware_packages
    firmware = stage_firmware(ROOT / rel_cfg['firmware']['components'], rootfs, 'debian',
                              shared=bool(published), run=run)
    release.apply_policy(rootfs, out, rel_cfg)

    # Create piano user with standard password + GDM3 Wayland autologin + services.
    with release.build_devices(rootfs):
        if subprocess.run(['chroot', rootfs, 'id', 'piano'], capture_output=True).returncode != 0:
            _run(['chroot', rootfs, 'useradd', '-m', '-u', '1000', '-s', '/bin/bash', 'piano'], log)
        _run(['chroot', rootfs, 'usermod', '-aG', 'sudo,audio,video,input,render,plugdev', 'piano'], log)
        _run(['chroot', rootfs, 'chpasswd'], log, input_text='piano:' + rel_cfg['login']['password'] + '\n')
        release.put(rootfs, 'etc/gdm3/custom.conf', gdm_login(wayland=True))
        release.put(rootfs, 'etc/hostname', 'piano\n')
        release.put(rootfs, 'etc/fstab', product_fstab(pacman=False))
        localtime = release.target(rootfs, 'etc/localtime')
        localtime.unlink(missing_ok=True)
        localtime.symlink_to('/usr/share/zoneinfo/Asia/Shanghai')
        _run(['chroot', rootfs, 'dconf', 'update'], log)
        _run(['chroot', rootfs, 'systemctl', 'enable', 'NetworkManager', 'ssh', 'bluetooth',
              'gdm3', 'tuned-ppd.service', 'piano-camerad', 'xiaomi-keyboard-auth',
              'adsprpcd-sensorspd', 'systemd-boot-update.service'], log)
        _run(['chroot', rootfs, 'systemctl', 'set-default', 'graphical.target'], log)

    boot_request = release.stage_static_helpers(rootfs, out, kernel, source, kernel_build, run)
    release.sanitize(rootfs, out)
    (rootfs / 'usr/sbin/policy-rc.d').unlink(missing_ok=True)
    from package.v4l2loopback import verify_installed
    verify_installed(rootfs, 'debian', kernel_manifest['kernel_release'])
    overlay_packages.verify_bsp_files(rootfs, 'debian')
    overlay_packages.verify_bsp_files(rootfs, 'debian', component='power-profiles')
    overlay_packages.verify_topology(rootfs, 'debian', topology)
    verify_firmware_packages(rootfs, 'debian', firmware['packages'])
    camera.verify_installed(rootfs, 'debian', cam_archive)
    keyboard_auth.verify_installed(rootfs, 'debian', kbd_archive)

    packages = release.capture(['chroot', rootfs, 'dpkg-query', '-W',
                                '-f=${binary:Package}\t${Version}\t${Architecture}\t${db:Status-Status}\n'])
    (out / 'packages.tsv').write_text(packages + '\n')
    from desktop import boot_splash
    boot_splash.require_plymouth(rootfs, 'bgrt')
    boot_splash.configure(rootfs, 'ubuntu-26.10')
    boot = release.bootstrap(kernel, out, kernel_manifest['kernel_release'])
    clock = release.clock_epoch(rootfs)
    result = {
        'status': 'HOST_BUILT_UBUNTU_26_10_ROOT_NOT_BOOT_VERIFIED',
        'distro': 'ubuntu',
        'suite': cfg['suite'],
        'version': cfg['version'],
        'desktop': 'gnome',
        'rootfs': str(rootfs),
        'root_policy': 'LABEL=PIANOROOT',
        'kernel_release': kernel_manifest['kernel_release'],
        'kernel_commit': kernel_manifest['source_commit'],
        'kernel_manifest_sha256': kernel_hash,
        'packages_sha256': release.digest(out / 'packages.tsv'),
        'device_configuration': bsp,
        'audio_topology_package': topology,
        'power_profiles_package': power,
        'camera_package': cam_record,
        'keyboard_auth_package': kbd_record,
        'firmware_packages': firmware['packages'],
        'boot_request': boot_request,
        'initramfs': boot,
        'clock_epoch': clock,
        'login': rel_cfg['login'],
    }
    if published:
        result['overlay_manifest_sha256'] = release.digest(published)
    (out / 'manifest.json').write_text(json.dumps(result, indent=2) + '\n')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kernel', type=Path, default=ROOT / 'artifacts/kernels/release')
    parser.add_argument('--source', type=Path)
    parser.add_argument('--kernel-build', type=Path, default=ROOT / 'build/kernels/release')
    parser.add_argument('--output', type=Path, default=ROOT / 'build/distros/ubuntu-26.10-piano')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--plan', action='store_true')
    mode.add_argument('--execute', action='store_true')
    pkg_mode = parser.add_mutually_exclusive_group()
    pkg_mode.add_argument('--packages-only', type=Path, metavar='DIRECTORY')
    pkg_mode.add_argument('--published-packages', type=Path, metavar='MANIFEST')
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--worker', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    source = args.source
    if source is None:
        source = Path(json.loads((ROOT / 'build/release/source-manifest.json').read_text())['worktree'])
    do_execute = args.execute or not args.plan
    if do_execute and not args.worker:
        raise SystemExit(subprocess.run(
            ['unshare', '--mount', '--propagation', 'private',
             sys.executable, __file__, *sys.argv[1:], '--worker']).returncode)
    try:
        rec = plan(args.kernel, source, args.output, kernel_build=args.kernel_build,
                   resume=args.resume, packages_only=args.packages_only,
                   published_packages=args.published_packages)
        print(json.dumps(execute(rec) if do_execute else rec, indent=2))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise SystemExit(str(exc))


if __name__ == '__main__':
    main()
