#!/usr/bin/env python3
"""Build full-featured Fedora 45 ARM64 (GNOME Workstation & KDE Plasma) overlays and product images."""
import argparse
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

import build_piano_runtime_helpers as runtime
import build_release_rootfs as release
import stage_piano_full_userspace as userspace
import stage_piano_kernel_modules as modules
import stage_piano_ram_hardware as hardware
from assemble_rootfs import product_fstab
from build_chroot import run_logged as _run
from build import mesa, overlay_packages, overlay_release, sensors
from desktop.defaults import COMMON, gdm_login, sddm_login
from package import camera, keyboard_auth
from package.archive import rpm_identity
from package.rpm_builder import build_rpm

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / 'config/fedora.json'
REPO_NAME = 'rpm-fedora45'
OVERLAY_TARGET = 'fedora-gnome'
DESKTOPS = ('gnome', 'kde')


def policy(root=ROOT):
    root = Path(root)
    data = json.loads((root / 'config/fedora.json').read_text())
    if data.get('schema_version') != 1 or data.get('releasever') != '45' or data.get('arch') != 'aarch64':
        raise ValueError('config/fedora.json must configure Fedora 45 ARM64')
    for name, url in data.get('mirrors', {}).items():
        if not url.startswith('https://'):
            raise ValueError(f'Fedora mirror {name} must use HTTPS')
    for name, urls in data.get('mirror_fallbacks', {}).items():
        if name not in data.get('mirrors', {}) or not isinstance(urls, list) or not urls:
            raise ValueError(f'Fedora mirror fallback {name} must list HTTPS mirrors')
        for url in urls:
            if not isinstance(url, str) or not url.startswith('https://'):
                raise ValueError(f'Fedora mirror fallback {name} must use HTTPS')
    key_cfg = data['gpg_key']
    key_path = root / key_cfg['path']
    if not key_path.is_file():
        raise ValueError('Missing vendored Fedora 45 GPG key: ' + str(key_path))
    if hashlib.sha256(key_path.read_bytes()).hexdigest() != key_cfg['sha256']:
        raise ValueError('Fedora 45 GPG key SHA256 mismatch')
    if 'workstation-product-environment' not in data['desktops']['gnome']['environment_groups']:
        raise ValueError('Fedora GNOME must install the full workstation-product-environment')
    if 'kde-desktop-environment' not in data['desktops']['kde']['environment_groups']:
        raise ValueError('Fedora KDE must install the full kde-desktop-environment')
    return data


def fedora_baseurls(cfg, name):
    urls = [cfg['mirrors'][name], *cfg.get('mirror_fallbacks', {}).get(name, [])]
    return ' '.join(dict.fromkeys(urls))


def fedora_repo_config(cfg, key_path, *, include_sunuefi=False, sunuefi_key=None):
    lines = [
        '[main]',
        'gpgcheck=1',
        'installonly_limit=3',
        'clean_requirements_on_remove=True',
        'best=True',
        'skip_if_unavailable=False',
        'max_parallel_downloads=8',
        'retries=10',
        'timeout=60',
        '',
        '[fedora]',
        'name=Fedora $releasever - $basearch',
        f"baseurl={fedora_baseurls(cfg, 'fedora')}",
        'enabled=1',
        'gpgcheck=1',
        f'gpgkey=file://{key_path}',
        '',
        '[updates]',
        'name=Fedora $releasever - $basearch - Updates',
        f"baseurl={fedora_baseurls(cfg, 'updates')}",
        'enabled=1',
        'gpgcheck=1',
        f'gpgkey=file://{key_path}',
        '',
    ]
    if include_sunuefi:
        repo = cfg['rpm_repository']
        lines.extend([
            f"[{repo['id']}]",
            'name=Project SunUEFI Piano Fedora $releasever ($basearch)',
            f"baseurl={repo['url']}/",
            # SunUEFI RPMs are not individually signed; the signed repodata (repo_gpgcheck=1)
            # carries their SHA-256 checksums. Fedora 45 / rpm 6 refuse unsigned packages
            # from a repository with gpgcheck=1.
            'enabled=1',
            'gpgcheck=0',
            'repo_gpgcheck=1',
            f"gpgkey=file://{sunuefi_key or '/etc/pki/rpm-gpg/RPM-GPG-KEY-sunuefi'}",
            'priority=10',
            '',
        ])
    return '\n'.join(lines)


def sunuefi_repo_file(cfg):
    repo = cfg['rpm_repository']
    return (
        f"[{repo['id']}]\n"
        'name=Project SunUEFI Piano Fedora $releasever ($basearch)\n'
        f"baseurl={repo['url']}/\n"
        'enabled=1\n'
        'gpgcheck=0\n'
        'repo_gpgcheck=1\n'
        'gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-sunuefi\n'
        'priority=10\n'
    )


MINIMAL_BOOTSTRAP_PACKAGES = ('fedora-release', 'fedora-repos', 'dnf5', 'bash', 'coreutils')


def desktop_install_specs(cfg, desktop):
    if desktop not in DESKTOPS:
        raise ValueError('Unknown Fedora desktop: ' + str(desktop))
    desk = cfg['desktops'][desktop]
    groups = [f'@{g}' for g in (*desk['environment_groups'], *desk.get('extra_groups', ()))]
    packages = list(dict.fromkeys([*cfg['common_packages'], *desk['packages']]))
    return groups, packages


def guest_desktop_install_commands(cfg, desktop):
    """Build guest dnf5 argument lists for Fedora 45 desktop environment/group + package install."""
    groups, pkgs = desktop_install_specs(cfg, desktop)
    # dnf5 group install matches bare environment/group IDs (without leading '@').
    group_ids = [g.lstrip('@') for g in groups]
    common = ['--setopt=install_weak_deps=True', '--setopt=tsflags=nodocs', '--setopt=retries=10']
    install = [*common, 'install']
    if desktop == 'kde':
        # The KDE groups installed with --with-optional pull in fcitx 4 (fcitx,
        # fcitx-gtk3, ...), which conflicts with the fcitx5 packages below.
        # Let dnf5 replace the conflicting fcitx 4 packages with fcitx5.
        install.append('--allowerasing')
    return [
        [*common, 'group', 'install', '--with-optional', *group_ids],
        [*install, *pkgs],
    ]


def read_fedora_overlay_manifest(path):
    path = Path(path).resolve()
    if path.is_symlink() or not path.is_file():
        raise ValueError('Fedora overlay manifest is missing: ' + str(path))
    record = json.loads(path.read_text())
    if (record.get('schema_version') != 1 or record.get('target') != OVERLAY_TARGET or
            record.get('repo') != REPO_NAME or not record.get('packages')):
        raise ValueError('Fedora overlay manifest does not match fedora-gnome / rpm-fedora45')
    return record


def plan(desktop, kernel, source, output, *, kernel_build=None, root=ROOT, resume=False,
         packages_only=None, published_packages=None):
    if desktop not in DESKTOPS:
        raise ValueError('Select --desktop gnome or kde')
    root = Path(root).resolve()
    cfg = policy(root)
    rel_cfg = json.loads((root / 'config/release.json').read_text())
    target = cfg['desktops'][desktop]['target']
    kernel, source, output = [Path(p).resolve() for p in (kernel, source, output)]
    if packages_only and published_packages:
        raise ValueError('--packages-only and --published-packages are mutually exclusive')
    package_output = None
    if packages_only:
        if desktop != 'gnome':
            raise ValueError('Build shared Fedora 45 overlay packages via fedora-gnome (--desktop gnome)')
        package_output = Path(packages_only).resolve()
        if (package_output.exists() or not package_output.is_relative_to(root / 'artifacts/packages') or
                package_output == root / 'artifacts/packages'):
            raise ValueError('Use a new project artifacts/packages directory for Fedora overlay packages')
        if output == root / 'build/distros' / (target + '-piano'):
            output = root / 'build/distros/overlays' / OVERLAY_TARGET
        if output == root / 'build/distros/overlays' or not output.is_relative_to(root / 'build/distros/overlays'):
            raise ValueError('Use a separate build/distros/overlays directory for package builds')
    if published_packages:
        read_fedora_overlay_manifest(published_packages)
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
    if not (root / cfg['selinux']['policy_source']).is_file():
        missing.append('SELinux piano-hardware policy')

    desk_name = cfg['desktops'][desktop]['display_name']
    steps = (
        ['bootstrap signed Fedora 45 ARM64 RPM build root via dnf --installroot',
         'compile native Mesa 27, Piano sensors, Goodix libfprint, libwacom and BlueZ RPM packages',
         'export sealed rpm-fedora45 overlay manifest']
        if packages_only else
        [f'bootstrap signed {desk_name} ARM64 rootfs via dnf --installroot',
         'install full Fedora desktop environment, Chinese language packs, input methods and Flatpak',
         'install Piano kernel, BSP + SELinux policy, firmware, camera, keyboard-auth and Fedora overlays',
         'apply desktop defaults, configure Wayland autologin, SELinux enforcing relabel, initramfs and seal manifest']
    )
    return {
        'status': 'PLAN_ONLY',
        'target': target,
        'distro': 'fedora',
        'releasever': cfg['releasever'],
        'desktop': desktop,
        'resume': resume,
        'root_policy': 'LABEL=PIANOROOT',
        'selinux_mode': cfg['selinux']['mode'],
        'kernel': str(kernel),
        'source': str(source),
        'kernel_build': str(Path(kernel_build or root / 'build/kernels/release').resolve()),
        'output': str(output),
        'rootfs': str(output / 'rootfs'),
        'packages_only': str(package_output) if package_output else None,
        'published_packages': str(Path(published_packages).resolve()) if published_packages else None,
        'fedora_config': cfg,
        'release_config': rel_cfg,
        'missing_inputs': missing,
        'steps': steps,
    }


def _dnf_host(rootfs, dnf_conf, cfg, args, log):
    args = list(args)
    if args and args[0] == 'group':
        raise ValueError(
            'Host dnf must not run comps group installs (Debian dnf4/libcomps SIGSEGV on Fedora 45); '
            'bootstrap minimal base with host dnf install, then run guest dnf5 inside chroot'
        )
    dnf_bin = shutil.which('dnf5') or shutil.which('dnf')
    if not dnf_bin:
        raise ValueError('Host dnf/dnf5 is required to bootstrap Fedora 45')
    _run([
        dnf_bin, '-y',
        '--config=' + str(dnf_conf),
        '--installroot=' + str(rootfs),
        '--releasever=' + cfg['releasever'],
        '--forcearch=' + cfg['arch'],
        '--setopt=install_weak_deps=True',
        '--setopt=tsflags=nodocs',
        *args,
    ], log)


def _dnf_guest(rootfs, args, log):
    _run(['chroot', rootfs, '/usr/bin/env', 'LC_ALL=C.UTF-8', 'LANG=C.UTF-8',
          'dnf5', '-y', *args], log)


def legacy_fcitx4_packages(installed):
    """Return installed fcitx 4 packages (fcitx, fcitx-data, ...), never fcitx5."""
    return sorted({name for name in installed
                   if name == 'fcitx' or name.startswith('fcitx-')})


def remove_legacy_fcitx4(rootfs, log):
    """Remove fcitx 4 left behind by the KDE --with-optional groups.

    dnf5 --allowerasing drops fcitx, fcitx-gtk2 and fcitx-gtk3 because fcitx5
    declares conflicts with them, but fcitx-data and fcitx-libs stay installed.
    fcitx-data owns the same icon files as fcitx5-chinese-addons-data, so the
    RPM transaction fails on file conflicts, which --allowerasing cannot solve.
    """
    installed = subprocess.run(
        ['rpm', '--root', str(rootfs), '-qa', '--qf', '%{NAME}\n'],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True).stdout.split()
    legacy = legacy_fcitx4_packages(installed)
    if legacy:
        _dnf_guest(rootfs, ['remove', *legacy], log)


def bootstrap_fedora(rootfs, work, cfg, desktop, log, *, builder_only=False):
    rootfs.mkdir(parents=True, exist_ok=True)
    key_src = ROOT / cfg['gpg_key']['path']
    key_tmp = work / 'RPM-GPG-KEY-fedora-45-primary'
    shutil.copyfile(key_src, key_tmp)
    dnf_conf = work / 'dnf-bootstrap.conf'
    dnf_conf.write_text(fedora_repo_config(cfg, key_tmp))

    # Import Fedora 45 primary GPG key into target RPM database before installing.
    _run(['rpm', '--root', str(rootfs), '--initdb'], log)
    _run(['rpm', '--root', str(rootfs), '--import', str(key_tmp)], log)

    if builder_only:
        base_pkgs = [
            *MINIMAL_BOOTSTRAP_PACKAGES, 'tar', 'gzip',
            'zstd', 'xz', 'patch', 'git', 'curl', 'pkgconf-pkg-config', 'rpm-build',
            'gcc', 'gcc-c++', 'clang', 'lld', 'llvm-devel', 'meson', 'ninja-build',
            'cmake', 'make', 'python3', 'python3-mako', 'python3-pyyaml', 'rust', 'cargo',
            'bindgen-cli', 'glslang', 'spirv-tools', 'bison', 'flex',
        ]
        _dnf_host(rootfs, dnf_conf, cfg, ['install', *base_pkgs], log)
    else:
        # Bootstrap minimal Fedora 45 + native dnf5 with host dnf install (never host dnf group
        # install, which SIGSEGVs inside Debian's dnf4/libcomps on Fedora 45 comps metadata).
        _dnf_host(rootfs, dnf_conf, cfg, ['install', *MINIMAL_BOOTSTRAP_PACKAGES], log)

    if platform.machine() not in ('aarch64', 'arm64'):
        qemu = shutil.which('qemu-aarch64-static')
        if not qemu:
            raise ValueError('Cross Fedora build requires qemu-aarch64-static')
        shutil.copy2(qemu, rootfs / 'usr/bin/qemu-aarch64-static')

    if not builder_only:
        with release.build_devices(rootfs), release.build_resolver(rootfs):
            commands = guest_desktop_install_commands(cfg, desktop)
            for index, cmd_args in enumerate(commands):
                if desktop == 'kde' and index == len(commands) - 1:
                    remove_legacy_fcitx4(rootfs, log)
                _dnf_guest(rootfs, cmd_args, log)

    # Install SunUEFI RPM signing key and repo configuration.
    sun_key = release.target(rootfs, 'etc/pki/rpm-gpg/RPM-GPG-KEY-sunuefi')
    sun_key.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / 'config/keys/sunuefi-archive-keyring.asc', sun_key)
    release.put(rootfs, 'etc/yum.repos.d/sunuefi.repo', sunuefi_repo_file(cfg))


def _collect_rpms(directory, component):
    found = {}
    for rpm_path in sorted(Path(directory).glob('*.rpm')):
        name, version, arch = rpm_identity(rpm_path)
        if name.endswith(('-debuginfo', '-debugsource')) or arch not in ('aarch64', 'noarch'):
            continue
        found[rpm_path.name] = (rpm_path, {
            'name': name, 'version': version, 'architecture': arch,
            'sha256': release.digest(rpm_path), 'component': component,
        })
    if not found:
        raise ValueError(f'Fedora {component} build produced no .rpm packages in {directory}')
    return found


def build_fedora_mesa(rootfs, work, cfg, log):
    """Build pinned Mesa 27.0.0-devel ARM64 RPMs for Fedora 45."""
    patches = mesa.patch_proof()
    ov = cfg['overlay_versions']
    rel = overlay_release.pacman_release('1') + '.fc45'
    stage = rootfs / 'tmp/fedora-mesa'
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    _dnf_guest(rootfs, [
        'install', 'libdrm-devel', 'wayland-devel', 'wayland-protocols-devel',
        'libglvnd-devel', 'libX11-devel', 'libXext-devel', 'libXfixes-devel',
        'libXrandr-devel', 'libXxf86vm-devel', 'libxshmfence-devel', 'libxcb-devel',
        'xcb-util-keysyms-devel', 'expat-devel', 'zlib-ng-compat-devel', 'libzstd-devel',
        'elfutils-libelf-devel', 'libunwind-devel', 'lm_sensors-devel', 'libclc',
        'spirv-llvm-translator-devel', 'libdisplay-info-devel', 'vulkan-loader-devel',
        'glslang', 'spirv-tools', 'rust', 'cargo', 'bindgen-cli', 'python3-mako', 'python3-pyyaml',
    ], log)
    src = stage / 'src'
    src.mkdir()
    mesa.extract_source(src)
    for row in patches:
        subprocess.run(['patch', '--batch', '--forward', '--fuzz=0', '--no-backup-if-mismatch',
                        '-p1', '-i', str(ROOT / row['path'])],
                       cwd=src, env={**os.environ, 'LC_ALL': 'C'}, check=True)
    mesa.subprojects(src)
    jobs = max(1, os.cpu_count() or 4)
    _run(['chroot', rootfs, 'bash', '-euc',
          f'cd /tmp/fedora-mesa/src && '
          'meson setup _build --prefix=/usr --libdir=/usr/lib64 --buildtype=release '
          '-Dplatforms=wayland,x11 '
          '-Dgallium-drivers=freedreno,llvmpipe,softpipe,zink,virgl '
          '-Dvulkan-drivers=freedreno,swrast '
          '-Dglvnd=enabled -Dgbm=enabled -Dgles1=disabled -Dgles2=enabled '
          '-Dopengl=true -Dshared-glapi=enabled -Dllvm=enabled -Dvalgrind=disabled && '
          f'ninja -C _build -j{jobs} && '
          'DESTDIR=/tmp/fedora-mesa/pkg ninja -C _build install'], log)
    glx_system = stage / 'pkg/usr/lib64/libGLX_system.so.0'
    if (stage / 'pkg/usr/lib64/libGLX_mesa.so.0').exists() and not glx_system.exists():
        glx_system.symlink_to('libGLX_mesa.so.0')
    out = work / 'mesa'
    out.mkdir(parents=True, exist_ok=True)
    mesa_evr = f"{ov['mesa_version']}-{rel}"
    replaced_mesa = (
        'mesa-dri-drivers',
        'mesa-vulkan-drivers',
        'mesa-libEGL',
        'mesa-libGL',
        'mesa-libgbm',
    )
    mesa_provides = tuple(
        item
        for pkg in (*replaced_mesa, 'libgbm', 'mesa-va-drivers')
        for item in (f"{pkg} = {mesa_evr}", f"{pkg}(aarch-64) = {mesa_evr}")
    )
    build_rpm(
        out, stage / 'pkg',
        name='mesa-piano-overlay',
        version=ov['mesa_version'],
        release=rel,
        arch='aarch64',
        summary='Project SunUEFI Mesa 27.0 Freedreno/Turnip overlay for Fedora 45',
        license_id='MIT',
        auto_provides=True,
        provides=mesa_provides,
        conflicts=tuple(f'{pkg} < 27' for pkg in replaced_mesa),
        obsoletes=tuple(f'{pkg} < 27' for pkg in replaced_mesa),
    )
    shutil.rmtree(stage)
    return _collect_rpms(out, 'mesa')


def build_fedora_libwacom(rootfs, work, cfg, log):
    """Build libwacom with Piano SPI digitizer/stylus patch as Fedora 45 RPM."""
    series = ROOT / 'patches/libwacom/2.20/series.json'
    series_data = json.loads(series.read_text())
    patches = runtime.source_patches(series)
    ov = cfg['overlay_versions']
    rel = overlay_release.pacman_release('1') + '.fc45'
    stage = rootfs / 'tmp/fedora-libwacom'
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    _dnf_guest(rootfs, ['install', 'libgudev-devel', 'libevdev-devel', 'glib2-devel',
                        'libxml2-devel', 'python3-pytest'], log)
    archive = work / 'libwacom.tar.gz'
    if not archive.is_file():
        _run(['curl', '--fail', '--location', '--retry', '3', '-o', str(archive),
              series_data['source']['url']], log)
    if release.digest(archive) != series_data['source']['sha256']:
        raise ValueError('libwacom source tarball SHA256 mismatch')
    _run(['tar', '-xf', str(archive), '-C', str(stage)], log)
    src = next(p for p in stage.iterdir() if p.is_dir())
    for patch in patches:
        subprocess.run(['patch', '--batch', '--forward', '--fuzz=0', '--no-backup-if-mismatch',
                        '-p1', '-i', str(patch)], cwd=src, check=True)
    jobs = max(1, os.cpu_count() or 4)
    _run(['chroot', rootfs, 'bash', '-euc',
          f'cd /{src.relative_to(rootfs).as_posix()} && '
          'meson setup _build --prefix=/usr --libdir=/usr/lib64 --buildtype=release -Dtests=disabled && '
          f'ninja -C _build -j{jobs} && DESTDIR=/tmp/fedora-libwacom/pkg ninja -C _build install'], log)
    out = work / 'libwacom'
    out.mkdir(parents=True, exist_ok=True)
    build_rpm(
        out, stage / 'pkg',
        name='libwacom',
        epoch=ov['libwacom_epoch'],
        version=ov['libwacom_version'],
        release=rel,
        arch='aarch64',
        summary='Tablet/stylus identification library with Xiaomi Pad 8 Pro SPI support',
        license_id='MIT',
        auto_provides=True,
        provides=(f"libwacom-data = {ov['libwacom_epoch']}:{ov['libwacom_version']}-{rel}",),
        obsoletes=('libwacom-data < 1:2.20.0',),
    )
    shutil.rmtree(stage)
    return _collect_rpms(out, 'libwacom')


def build_fedora_bluez(rootfs, work, cfg, log):
    """Build patched BlueZ 5.88 (HoG uncached PnP ID + mpris-proxy) RPM for Fedora 45."""
    from build.distro_common import BLUEZ_SERIES_RELPATH, BLUEZ_VERSION, build_bluez_overlay
    ov = cfg['overlay_versions']
    rel = overlay_release.pacman_release('1') + '.fc45'
    stage = rootfs / 'tmp/fedora-bluez'
    pkg_root = stage / 'pkg'
    archive = work / f'bluez-{BLUEZ_VERSION}.tar.xz'
    run = partial(_run, log=log)
    build_bluez_overlay(
        rootfs, stage / 'src', pkg_root,
        distro_label='Fedora',
        libexecdir='/usr/libexec/bluetooth',
        install_deps=lambda: _dnf_guest(rootfs, [
            'install', 'dbus-devel', 'glib2-devel', 'libical-devel', 'readline-devel',
            'systemd-devel', 'systemd-udev', 'alsa-lib-devel', 'json-c-devel', 'gcc', 'make',
            'automake', 'autoconf', 'libtool', 'pkgconf-pkg-config',
        ], log),
        run=run,
        archive=archive,
        series_path=ROOT / BLUEZ_SERIES_RELPATH,
        run_tests=True,
        full_stack=True,
        libdir='/usr/lib64',
    )
    out = work / 'bluez'
    out.mkdir(parents=True, exist_ok=True)
    bluez_evr = f"{ov['bluez_epoch']}:{ov['bluez_version']}-{rel}"
    replaced_bluez = (
        'bluez-libs',
        'bluez-obexd',
        'bluez-cups',
        'bluez-hid2hci',
    )
    bluez_provides = tuple(
        item
        for pkg in ('bluez', *replaced_bluez)
        for item in (f'{pkg} = {bluez_evr}', f'{pkg}(aarch-64) = {bluez_evr}')
    )
    bluez_replace_bounds = tuple(
        f"{pkg} < {ov['bluez_epoch']}:{ov['bluez_version']}"
        for pkg in replaced_bluez
    )
    build_rpm(
        out, pkg_root,
        name='bluez',
        epoch=ov['bluez_epoch'],
        version=ov['bluez_version'],
        release=rel,
        arch='aarch64',
        summary='Bluetooth protocol stack with Focus Pen HoG PnP ID fix',
        license_id='GPL-2.0-or-later',
        auto_provides=True,
        provides=bluez_provides,
        conflicts=bluez_replace_bounds,
        obsoletes=bluez_replace_bounds,
    )
    shutil.rmtree(stage)
    return _collect_rpms(out, 'bluez')


def build_fedora_fingerprint(rootfs, work, cfg, kernel_source, kernel_build, commit, log):
    """Build Goodix UIO libfprint RPM for Fedora 45."""
    from build_piano_fingerprint import prepare_desktop_backend, source as fp_source
    from build_release_helpers import export_uapi

    fp_cfg = json.loads((ROOT / 'config/fingerprint.json').read_text())
    lib_cfg = fp_cfg['desktop']['libfprint']
    ov = cfg['overlay_versions']
    rel = overlay_release.pacman_release('1') + '.fc45'

    uapi = work / 'uapi'
    export_uapi(kernel_source, kernel_build, commit, uapi)
    backend_work = work / 'fp-backend'
    if backend_work.exists():
        shutil.rmtree(backend_work)
    backend_work.mkdir(parents=True)
    prepare_desktop_backend(backend_work, uapi)
    backend_tar = backend_work / 'fingerprint/piano-goodix-sources.tar'

    stage = rootfs / 'tmp/fedora-libfprint'
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    _dnf_guest(rootfs, ['install', 'glib2-devel', 'libgusb-devel', 'libgudev-devel',
                        'pixman-devel', 'nss-devel', 'openssl-devel', 'gobject-introspection-devel',
                        'systemd-devel', 'systemd-udev'], log)
    upstream = fp_source('libfprint', lib_cfg)
    src = stage / 'src'
    src.mkdir()
    tar_path = stage / 'libfprint.tar'
    subprocess.run(['git', '-C', str(upstream), 'archive', '--format=tar',
                    '--output=' + str(tar_path), lib_cfg['commit']], check=True)
    subprocess.run(['tar', '-xf', str(tar_path), '-C', str(src)], check=True)
    tar_path.unlink()
    from build.distro_common import extract_goodix_driver, verify_goodix_driver
    extract_goodix_driver(src, backend_tar)
    for patch in runtime.source_patches(ROOT / lib_cfg['patch_series']):
        subprocess.run(['patch', '--batch', '--forward', '--fuzz=0', '--no-backup-if-mismatch',
                        '-p1', '-i', str(patch)], cwd=src, check=True)
    jobs = max(1, os.cpu_count() or 4)
    _run(['chroot', rootfs, 'bash', '-euc',
          'cd /tmp/fedora-libfprint/src && '
          'meson setup _build --prefix=/usr --libdir=/usr/lib64 --buildtype=release '
          '-Ddoc=false -Dgtk-examples=false -Dinstalled-tests=false && '
          f'ninja -C _build -j{jobs} && DESTDIR=/tmp/fedora-libfprint/pkg ninja -C _build install'], log)
    verify_goodix_driver((stage / 'pkg',), 'Fedora')
    out = work / 'fingerprint'
    out.mkdir(parents=True, exist_ok=True)
    build_rpm(
        out, stage / 'pkg',
        name='libfprint',
        epoch=ov['libfprint_epoch'],
        version=ov['libfprint_version'],
        release=rel,
        arch='aarch64',
        summary='Fingerprint library with Xiaomi Pad 8 Pro Goodix UIO backend',
        license_id='LGPL-2.1-or-later',
        auto_provides=True,
    )
    shutil.rmtree(stage)
    return _collect_rpms(out, 'fingerprint')


def build_fedora_sensors(rootfs, work, cfg, rel_cfg, log):
    """Build piano-sensors integration RPM for Fedora 45 from the verified upstream source."""
    sensor_src, _ = sensors.source_workspace(work / 'sensors-src', rel_cfg['sensors'], rpm_pacman=True)
    policy_data = json.loads(sensors.POLICY.read_text())
    ov = cfg['overlay_versions']
    rel = overlay_release.pacman_release('1') + '.fc45'
    pkg_dir = work / 'sensors-pkg'
    if pkg_dir.exists():
        shutil.rmtree(pkg_dir)
    _run(['make', '-C', sensors.RPM_PACMAN_RECIPE, 'install',
          f'SRCDIR={sensor_src.resolve()}', f'DESTDIR={pkg_dir.resolve()}'], log)

    out = work / 'sensors'
    out.mkdir(parents=True, exist_ok=True)
    build_rpm(
        out, pkg_dir,
        name='piano-sensors',
        epoch=ov['sensors_epoch'],
        version=policy_data['native_version'],
        release=rel,
        arch='noarch',
        summary='Xiaomi Pad 8 Pro sensor data import and SensorProxy integration for Fedora 45',
        license_id='MIT',
        requires=('iio-sensor-proxy', 'systemd', 'python3', 'erofs-utils'),
    )
    shutil.rmtree(pkg_dir)
    return _collect_rpms(out, 'sensors')


def export_overlays(package_output, packages, components):
    package_output = Path(package_output).resolve()
    package_output.mkdir(parents=True)
    (package_output / '.incomplete').write_text('Fedora 45 overlay export in progress.\n')
    exported = {}
    for filename, (path, meta) in sorted(packages.items()):
        shutil.copy2(path, package_output / filename)
        exported[filename] = meta
    manifest = {
        'schema_version': 1,
        'target': OVERLAY_TARGET,
        'repo': REPO_NAME,
        'packages': exported,
        'components': components,
    }
    (package_output / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    (package_output / '.incomplete').unlink()
    return manifest


def configure_desktop_services(rootfs, cfg, desktop, log):
    """Configure automatic login and enable the services required by the desktop."""
    systemctl = ['chroot', rootfs, 'systemctl']
    if desktop == 'gnome':
        release.put(rootfs, 'etc/gdm/custom.conf', gdm_login(wayland=True))
        _run(['chroot', rootfs, 'dconf', 'update'], log)
    else:
        # Fedora KDE enables Plasma Login Manager during package installation.
        release.put(rootfs, 'etc/plasmalogin.conf.d/10-piano-autologin.conf',
                    sddm_login('plasma', relogin='false'))
        # Remove the unused configuration when resuming an earlier build.
        release.target(rootfs, 'etc/sddm.conf.d/10-piano-autologin.conf').unlink(missing_ok=True)

    dm = cfg['desktops'][desktop]['display_manager']
    _run([*systemctl, 'enable', 'NetworkManager', 'sshd', 'bluetooth',
          dm, 'tuned-ppd.service', 'piano-camerad', 'xiaomi-keyboard-auth',
          'adsprpcd-sensorspd', 'systemd-boot-update.service'], log)
    _run([*systemctl, 'set-default', 'graphical.target'], log)


def execute(record):
    release.require_host()
    out = Path(record['output'])
    rootfs = Path(record['rootfs'])
    cfg = record['fedora_config']
    rel_cfg = record['release_config']
    desktop = record['desktop']
    kernel = Path(record['kernel'])
    source = Path(record['source'])
    kernel_build = Path(record['kernel_build'])
    packages_only = Path(record['packages_only']) if record.get('packages_only') else None
    published = Path(record['published_packages']) if record.get('published_packages') else None
    log = out / 'build.log'
    run = partial(_run, log=log)
    out.mkdir(parents=True, exist_ok=True)

    kernel_manifest, kernel_hash = modules.inspect(kernel)
    work = out / 'work'
    work.mkdir(exist_ok=True)

    if not (rootfs / 'etc/os-release').is_file():
        bootstrap_fedora(rootfs, work, cfg, desktop, log, builder_only=bool(packages_only))

    if packages_only:
        with release.build_devices(rootfs), release.build_resolver(rootfs):
            all_packages = {}
            components = {}
            for name, fn in (
                ('mesa', lambda: build_fedora_mesa(rootfs, work, cfg, log)),
                ('libwacom', lambda: build_fedora_libwacom(rootfs, work, cfg, log)),
                ('bluez', lambda: build_fedora_bluez(rootfs, work, cfg, log)),
                ('fingerprint', lambda: build_fedora_fingerprint(
                    rootfs, work, cfg, source, kernel_build, kernel_manifest['source_commit'], log)),
                ('sensors', lambda: build_fedora_sensors(rootfs, work, cfg, rel_cfg, log)),
            ):
                built = fn()
                all_packages.update(built)
                components[name] = {'packages': {meta['name']: {**meta, 'file': filename}
                                                 for filename, (_, meta) in built.items()}}
        return export_overlays(packages_only, all_packages, components)

    # Full Fedora 45 GNOME Workstation or KDE Plasma assembly
    with release.build_devices(rootfs), release.build_resolver(rootfs):
        # Install Piano kernel RPMs.
        from package.kernel import install as install_kernel
        install_kernel(rootfs, 'rpm', kernel, published=bool(published))

        # Install Fedora 45 native overlay RPMs.
        if published:
            pub_manifest = read_fedora_overlay_manifest(published)
            _dnf_guest(rootfs, ['makecache', '--repo=sunuefi'], log)
            pkg_specs = [f"{row['name']}-{row['version']}" for row in pub_manifest['packages'].values()]
            # Do not restrict the transaction to --repo=sunuefi: the overlay RPMs
            # depend on Fedora packages (piano-sensors requires erofs-utils), and a
            # repo-limited solve fails with "nothing provides erofs-utils". The
            # specs pin exact NEVRAs, and the sunuefi repo keeps priority=10.
            # Never pass --allowerasing here: proper Obsoletes + auto ELF Provides
            # replace Fedora's Mesa/libwacom/libfprint cleanly without erasing desktop
            # packages or downgrading unrelated dependencies.
            _dnf_guest(rootfs, ['install', *pkg_specs], log)
        else:
            rpms = []
            for fn in (
                lambda: build_fedora_mesa(rootfs, work, cfg, log),
                lambda: build_fedora_libwacom(rootfs, work, cfg, log),
                lambda: build_fedora_bluez(rootfs, work, cfg, log),
                lambda: build_fedora_fingerprint(
                    rootfs, work, cfg, source, kernel_build, kernel_manifest['source_commit'], log),
                lambda: build_fedora_sensors(rootfs, work, cfg, rel_cfg, log),
            ):
                for _, (path, _) in fn().items():
                    dst = rootfs / 'tmp' / path.name
                    shutil.copy2(path, dst)
                    rpms.append('/tmp/' + path.name)
            _run(['chroot', rootfs, 'rpm', '-Uvh', '--nosignature', '--replacepkgs', '--nodeps', *rpms], log)
            for p in rpms:
                (rootfs / p.lstrip('/')).unlink(missing_ok=True)

        # Install shared Piano BSP (+ SELinux piano-hardware.pp), topology, power, camera, keyboard-auth.
        bsp_archive, bsp = (overlay_packages.shared_bsp('rpm') if published
                            else overlay_packages.build_bsp(out / 'bsp', 'rpm'))
        topo_archive, topology = (overlay_packages.shared_topology('rpm') if published
                                  else overlay_packages.build_bsp(out / 'topo', 'rpm', component='audio-topology'))
        pwr_archive, power = (overlay_packages.shared_bsp('rpm', component='power-profiles') if published
                              else overlay_packages.build_bsp(out / 'power', 'rpm', component='power-profiles'))
        cam_archive, cam_record = (camera.shared_package('rpm') if published else camera.ensure('rpm'))
        kbd_archive, kbd_record = (keyboard_auth.shared_package('rpm') if published else keyboard_auth.ensure('rpm'))
        # Published images install the repository's stock firmware packages here;
        # local images build and install them while staging firmware.
        firmware_archives = ([archive for archive, _ in overlay_packages.shared_stock_firmware('rpm')]
                             if published else [])
        local_rpms = []
        for arch_path in (bsp_archive, topo_archive, pwr_archive, cam_archive, kbd_archive, *firmware_archives):
            dst = rootfs / 'tmp' / arch_path.name
            shutil.copy2(arch_path, dst)
            local_rpms.append('/tmp/' + arch_path.name)
        _run(['chroot', rootfs, 'rpm', '-Uvh', '--nosignature', '--replacepkgs', '--nodeps', *local_rpms], log)
        for p in local_rpms:
            (rootfs / p.lstrip('/')).unlink(missing_ok=True)

    # Stage shared Piano userspace defaults, adapters and firmware.
    userspace.stage(rootfs, ROOT / rel_cfg['debian']['source'], desktop=desktop)
    adapters = out / 'adapters'
    if adapters.exists():
        shutil.rmtree(adapters)
    hardware.build(adapters, ROOT / rel_cfg['debian']['source'], rootfs)
    from stage_piano_firmware import stage as stage_firmware, verify_firmware_packages
    firmware = stage_firmware(ROOT / rel_cfg['firmware']['components'], rootfs, 'rpm',
                              shared=bool(published), run=run)
    release.apply_policy(rootfs, out, rel_cfg)

    # Configure locale, timezone, user, Wayland autologin, SELinux Enforcing + relabel.
    with release.build_devices(rootfs):
        release.put(rootfs, 'etc/locale.conf', (COMMON / 'locale-fedora.conf').read_text())
        release.put(rootfs, 'etc/hostname', 'piano\n')
        release.put(rootfs, 'etc/fstab', product_fstab(pacman=False))
        release.put(rootfs, 'etc/selinux/config',
                    f"SELINUX={cfg['selinux']['mode']}\nSELINUXTYPE=targeted\n")
        (rootfs / '.autorelabel').write_text('')
        localtime = release.target(rootfs, 'etc/localtime')
        localtime.unlink(missing_ok=True)
        localtime.symlink_to('/usr/share/zoneinfo/Asia/Shanghai')

        if subprocess.run(['chroot', rootfs, 'id', 'piano'], capture_output=True).returncode != 0:
            _run(['chroot', rootfs, 'useradd', '-m', '-u', '1000', '-s', '/bin/bash', 'piano'], log)
        _run(['chroot', rootfs, 'usermod', '-aG', 'wheel,audio,video,input,render,dialout', 'piano'], log)
        _run(['chroot', rootfs, 'chpasswd'], log, input_text='piano:' + rel_cfg['login']['password'] + '\n')

        configure_desktop_services(rootfs, cfg, desktop, log)

    boot_request = release.stage_static_helpers(rootfs, out, kernel, source, kernel_build, run)
    release.sanitize(rootfs, out)
    from package.v4l2loopback import verify_installed
    verify_installed(rootfs, 'rpm', kernel_manifest['kernel_release'])
    overlay_packages.verify_bsp_files(rootfs, 'rpm')
    overlay_packages.verify_bsp_files(rootfs, 'rpm', component='power-profiles')
    overlay_packages.verify_topology(rootfs, 'rpm', topology)
    verify_firmware_packages(rootfs, 'rpm', firmware['packages'])
    camera.verify_installed(rootfs, 'rpm', cam_archive)
    keyboard_auth.verify_installed(rootfs, 'rpm', kbd_archive)

    packages = release.capture(['chroot', rootfs, 'rpm', '-qa',
                                '--qf', '%{NAME}\t%|EPOCH?{%{EPOCH}:}:{}|%{VERSION}-%{RELEASE}\t%{ARCH}\n'])
    (out / 'packages.tsv').write_text('\n'.join(sorted(packages.splitlines())) + '\n')
    from desktop import boot_splash
    boot_splash.require_plymouth(rootfs, 'bgrt')
    boot_splash.configure(rootfs, cfg['desktops'][desktop]['target'])
    boot = release.bootstrap(kernel, out, kernel_manifest['kernel_release'])
    clock = release.clock_epoch(rootfs)
    result = {
        'status': f'HOST_BUILT_FEDORA_45_{desktop.upper()}_ROOT_NOT_BOOT_VERIFIED',
        'distro': 'fedora',
        'releasever': cfg['releasever'],
        'desktop': desktop,
        'target': record['target'],
        'rootfs': str(rootfs),
        'root_policy': 'LABEL=PIANOROOT',
        'selinux_mode': cfg['selinux']['mode'],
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
    parser.add_argument('--desktop', choices=DESKTOPS, default='gnome')
    parser.add_argument('--kernel', type=Path, default=ROOT / 'artifacts/kernels/release')
    parser.add_argument('--source', type=Path)
    parser.add_argument('--kernel-build', type=Path, default=ROOT / 'build/kernels/release')
    parser.add_argument('--output', type=Path)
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
    output = args.output or (ROOT / 'build/distros' / f'fedora-{args.desktop}-piano')
    do_execute = args.execute or not args.plan
    if do_execute and not args.worker:
        raise SystemExit(subprocess.run(
            ['unshare', '--mount', '--propagation', 'private',
             sys.executable, __file__, *sys.argv[1:], '--worker']).returncode)
    try:
        rec = plan(args.desktop, args.kernel, source, output, kernel_build=args.kernel_build,
                   resume=args.resume, packages_only=args.packages_only,
                   published_packages=args.published_packages)
        print(json.dumps(execute(rec) if do_execute else rec, indent=2))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise SystemExit(str(exc))


if __name__ == '__main__':
    main()
