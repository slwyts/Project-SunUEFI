#!/usr/bin/env python3
"""Select only the real product builds affected by a push; full builds stay explicit."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]

DISTROS = ['debian-gnome', 'debian-kde', 'ubuntu-26.10', 'fedora-gnome', 'fedora-kde',
           'nyarch-gnome', 'arch-kde', 'denial-os', 'steamos']
DEBIAN_TARGETS = ('debian-gnome', 'debian-kde')
UBUNTU_TARGETS = ('ubuntu-26.10',)
FEDORA_TARGETS = ('fedora-gnome', 'fedora-kde')
ARCH_TARGETS = ('nyarch-gnome', 'arch-kde', 'denial-os')
GNOME_TARGETS = ('debian-gnome', 'ubuntu-26.10', 'fedora-gnome', 'nyarch-gnome')
KDE_TARGETS = ('debian-kde', 'fedora-kde', 'arch-kde', 'steamos')
TARGETS = ('uefi', 'linux', *DISTROS)

# Files that never affect any product artifact.
NON_PRODUCT_FILES = {
    '.github/workflows/_checks.yml', '.github/workflows/_downloads.yml',
    '.github/workflows/refresh-debian-snapshot.yml',
    '.github/workflows/publish-release-images.yml',
    '.github/workflows/retry-downloads.yml',
    '.github/scripts/publish_build_downloads.py', '.github/scripts/publish_release_images.py',
    'tools/check_host.py', 'tools/build/check_patch_series.py',
    'tools/build/refresh_debian_snapshot.py', 'tools/ci_build_targets.py',
    'patches/linux/AGENTS.md', 'patches/linux/LICENSE', 'patches/linux/README.md',
    'patches/linux/7.3/README.md',
}

# Changes here genuinely affect every product target.
FULL_FILES = {
    '.github/workflows/build-products.yml',
    '.github/workflows/_shared.yml',
    '.github/workflows/_overlays.yml',
    '.github/workflows/_publish.yml',
    '.github/workflows/_rootfs.yml',
    '.gitmodules',
    'build.sh', 'Makefile', 'sources.lock.json', 'requirements-build.txt',
    'config/release.json', 'config/build-container.json',
    'config/mesa.json', 'config/libcamera.json', 'config/pipewire.json',
    'config/fingerprint.json', 'config/plasma-camera.json',
    'containers/Dockerfile',
    'tools/desktop/defaults.py', 'linux/desktops/catalog.json',
    'tools/build_release_rootfs.py',
    'tools/host/initramfs.c', 'tools/make_kernel_initramfs.py',
    'linux/packaging/debian/initramfs.triggers',
    'android/native/piano-boot-request.c',
    'uefi/handoff/bootselect/BootRequest.c',
    'uefi/handoff/bootselect/BootRequest.h',
    'docs/user/install-from-artifact.md',
}
FULL_PREFIXES = (
    '.github/actions/',
    'config/keys/',
    'linux/bsp/',
    'linux/desktops/common/',
    'linux/packaging/rpm/',
    'linux/rootfs/udev/',
    'linux/userspace/',
    'vendor/firmware/',
    'patches/mesa/',
    'patches/libcamera/',
    'patches/bluez/',
    'patches/libwacom/',
    'patches/libfprint/',
    'patches/ffmpeg/',
    'patches/piano-sensors/',
    'patches/demosaic/',
    'upstream/audioreach-topology',
    'upstream/piano-sensors-current',
)

# Changes scoped strictly to UEFI firmware / Android assistant module.
UEFI_FILES = {
    'config/piano-product.json', 'config/uefi-ext4.json',
    'config/simpleinit.static.uefi.cfg',
    'tools/build_android_product_module.py', 'tools/build_android_module.py',
    'tools/build_boot_repack.py', 'tools/build_boot_request.py',
    'tools/build_storage.py', 'tools/build_resize_f2fs.py',
    'tools/build_e2fs_tools.py', 'tools/build_product.sh',
    'tools/build_simpleinit.sh', 'tools/build_stage0.sh',
    'tools/firmware_workspace.py', 'tools/apply_firmware_patches.py',
    'tools/prepare_simpleinit.py', 'tools/simpleinit_build_identity.py',
    'tools/prepare_product.py', 'tools/prepare_nv_runtime_guard.py',
    'tools/product_contract.py',
    'tools/package_product.py', 'tools/package_product_trampoline.py',
    'tools/build_integrity.py', 'tools/product_payload_digest.py',
    'tools/piano_vendor_inputs.py', 'tools/piano_display_mapping.py',
    'tools/piano_inherited_clock.py', 'tools/core_source.py',
    'upstream/Mu-Silicium', 'upstream/simple-init', 'upstream/dtc',
}
UEFI_PREFIXES = (
    'android/', 'uefi/', 'vendor/piano/', 'patches/firmware/',
    'patches/f2fs-tools/', 'tools/prepare_product_', 'tools/android/',
    'tools/firmware/',
)

# Changes scoped strictly to the Linux kernel and kernel packages.
KERNEL_FILES = {
    'config/kernel-llvm.json',
    'tools/prepare_release_kernel.py', 'tools/build/kernel.py',
    'tools/build/kernel_worktree.py', 'tools/build_piano_full_kernel.py',
    'tools/build_kernel.py', 'tools/prepare_linux_modules.py',
    'tools/stage_piano_kernel_modules.py', 'tools/desktop/prepare_kernel_llvm.py',
    'tools/package/kernel.py', 'tools/package/kernel-debian.mk',
    'tools/package/v4l2loopback.py', 'tools/fdt.py',
    'upstream/v4l2loopback',
}
KERNEL_PREFIXES = (
    'patches/linux/', 'patches/v4l2loopback/', 'linux/configs/', 'tools/package/kernel-hooks/',
    'linux/packaging/kernel/',
)

# Official Denial OS specific files (installs signed Denial OS packages on Arch ARM).
DENIAL_OS_PREFIXES = ('linux/desktops/denial/', 'linux/packaging/droidloom/')
DENIAL_OS_FILES = {
    'config/denial-os.json', 'config/droidloom.json', 'config/keys/denial-repo-key.asc',
    'tools/build/denial.py', 'tools/package/droidloom.py',
    *DENIAL_OS_PREFIXES,
}

# Specific recipes take precedence over shared directory prefixes.
SCOPED_RULES = (
    # Debian GNOME specific
    (
        {
            'tools/build_gnome_shell_packages.py',
            'tools/build_control_center_packages.py',
            'tools/build_gsd_packages.py',
            'tools/build_mutter_packages.py',
            'tools/desktop/build_gdm_packages.py',
        },
        ('patches/gnome-shell/51.0/',),
        ('debian-gnome',),
    ),
    # Debian KDE specific
    (
        {
            'tools/desktop/build_kwin_package.py',
            'tools/desktop/build_qt_multimedia_packages.py',
        },
        ('patches/kwin/6.7.4/', 'patches/qt6-multimedia/'),
        ('debian-kde',),
    ),
    # Shared GNOME desktop patches/defaults
    (
        {'linux/desktops/gnome/autologin.conf.in'},
        (
            'linux/desktops/gnome/defaults.ini.in',
            'linux/desktops/gnome/ambient-policy/',
            'linux/desktops/gnome/patches/',
            'patches/gnome-settings-daemon/',
            'patches/gnome-control-center/',
            'patches/mutter/',
            'patches/gdm/',
        ),
        GNOME_TARGETS,
    ),
    # Nyarch GNOME specific
    (
        {
            'config/nyarch.json',
            'tools/build_nyarch_apps.py',
            'tools/prepare_nyarch_material.py',
            'tools/stage_nyarch_desktop.py',
        },
        (
            'linux/desktops/gnome/arch/',
            'linux/desktops/gnome/nyarch/',
            'patches/gnome-shell/51.2/',
            'patches/blur-my-shell/',
            'patches/material-you-colors/',
        ),
        ('nyarch-gnome',),
    ),
    # Shared KDE desktop defaults
    ({'linux/desktops/kde/sddm.service.d/20-native-kms.conf'}, (), (*KDE_TARGETS, 'denial-os')),
    ({'tools/prepare_debian_desktop.py'}, (), (*DEBIAN_TARGETS, 'arch-kde', 'steamos')),
    (
        set(),
        ('linux/desktops/kde/',),
        KDE_TARGETS,
    ),
    # SteamOS specific
    (
        {
            'config/steamos.json', 'config/steam-client.json', 'config/steam-runtime.json',
            'tools/build_steamos_rootfs.py', 'tools/prepare_steamos_rootfs.py',
            'tools/prepare_steam_runtime.py', 'tools/stage_steamos_desktop.py',
        },
        (
            'linux/desktops/steamos/', 'linux/bsp/steamos/',
            'patches/gamescope/', 'patches/steamos-manager/',
            'patches/kwin/6.6.5/', 'patches/kscreen/', 'patches/powerdevil/',
            'patches/gtk/', 'patches/ibus/', 'patches/webrtc-audio-processing/',
            'patches/pipewire/1.6.9/',
        ),
        ('steamos',),
    ),
    # Ubuntu 26.10 specific
    (
        {
            'config/ubuntu.json', 'linux/rootfs/ubuntu.json',
            'tools/build_ubuntu_rootfs.py', 'linux/bsp/patches/mesa/series-ubuntu.json',
        },
        (),
        UBUNTU_TARGETS,
    ),
    # Fedora 45 specific
    (
        {
            'config/fedora.json', 'config/keys/fedora-45-primary.asc',
            'tools/build_fedora_rootfs.py',
        },
        ('linux/bsp/fedora/',),
        FEDORA_TARGETS,
    ),
    # Shared Ubuntu + Fedora overlay helper (Goodix libfprint + BlueZ 5.88)
    (
        {'tools/build/distro_common.py'},
        (),
        (*UBUNTU_TARGETS, *FEDORA_TARGETS),
    ),
    (
        {'patches/piano-sensors/5/series-rpm-pacman.json',
         'patches/piano-sensors/5/0001-rpm-pacman-runtime.patch'},
        ('linux/packaging/piano-sensors/',),
        (*FEDORA_TARGETS, *ARCH_TARGETS, 'steamos'),
    ),
    (
        {'tools/build/policy-rc.d', 'linux/packaging/debian/service.rules',
         'linux/bsp/patches/mesa/debian-rules.patch',
         'linux/bsp/patches/mesa/debian-install.patch'},
        ('linux/packaging/bsp/debian/', 'linux/packaging/camera/debian/',
         'linux/packaging/keyboard-auth/debian/'),
        (*DEBIAN_TARGETS, *UBUNTU_TARGETS),
    ),
    # Debian-family shared build scripts
    (
        {
            'tools/desktop/debian_package.py', 'tools/build/debian.py',
            'tools/build/debian_snapshot.py', 'upstream/debian-piano-current',
            'linux/bsp/patches/mesa/series-debian.json',
        },
        ('patches/pipewire/1.6.11/', 'patches/debian-piano/'),
        DEBIAN_TARGETS,
    ),
    # Arch-family shared build scripts
    (
        {'tools/stage_arch_piano.py', 'tools/build_arch_package.py', 'tools/package/pkgbuild-sources.sh',
         'tools/build_arch_ffmpeg.py', 'tools/build/arch_mesa.py',
         'linux/bsp/patches/mesa/series-arch.json', 'linux/bsp/patches/mesa/PKGBUILD.patch'},
        ('linux/bsp/arch/ffmpeg/', 'linux/bsp/arch/piano-sensors/'),
        (*ARCH_TARGETS, 'steamos'),
    ),
    (
        {
            'tools/build_nyarch_rootfs.py',
            'tools/desktop/libcamera_arch.py',
            'tools/desktop/pipewire_arch.py',
        },
        ('patches/pipewire/1.6.12/',),
        ARCH_TARGETS,
    ),
)

# Remaining unmapped paths under these prefixes conservatively trigger full builds.
FALLBACK_FULL_PREFIXES = ('tools/', 'config/', 'containers/', 'linux/', 'patches/', 'upstream/')


def shared_kinds(targets):
    result = []
    if any(target != 'linux' for target in targets):
        result.append('firmware')
    if any(target != 'uefi' for target in targets):
        result.append('kernel')
    return result


BUILD_INPUT_NAME = re.compile(r'^[a-z0-9]+(-[a-z0-9]+)*$')


def overlay_build_input_name(target):
    """Name the build input that hands one overlay package set to publication.

    Build input names accept only lowercase letters, numbers and hyphens, while a
    distribution target may carry a version dot (ubuntu-26.10). Dots become
    hyphens so upload, download and publication all use one accepted name.
    """
    return 'overlay-' + target.replace('.', '-')


def overlay_targets_from_artifacts(artifact_names):
    """Recover overlay targets from the build-input artifacts uploaded by this run."""
    by_artifact = {'build-input-' + overlay_build_input_name(target):
                   target for target in overlay_targets(DISTROS)}
    return sorted({by_artifact[name] for name in artifact_names if name in by_artifact})


def overlay_targets(targets):
    """Build only the overlay groups needed by the selected distribution targets."""
    selected = set(targets)
    result = ['debian-gnome'] if any(name.startswith('debian-') for name in selected) else []
    if 'ubuntu-26.10' in selected:
        result.append('ubuntu-26.10')
    if any(name.startswith('fedora-') for name in selected):
        result.append('fedora-gnome')
    # The shared Arch sensor package must have an ABI-matched SSC provider in both repositories.
    if selected & {'nyarch-gnome', 'arch-kde', 'denial-os', 'steamos'}:
        result.extend(('nyarch-gnome', 'steamos'))
    return result


def filter_publication(requested_overlays, requested_rootfs, available_overlays):
    """Keep only complete overlay groups and distros whose required overlays succeeded."""
    available = set(available_overlays)
    debian_ready = 'debian-gnome' in available
    ubuntu_ready = 'ubuntu-26.10' in available
    fedora_ready = 'fedora-gnome' in available
    arch_ready = {'nyarch-gnome', 'steamos'} <= available

    publishable_overlays = set()
    if debian_ready:
        publishable_overlays.add('debian-gnome')
    if ubuntu_ready:
        publishable_overlays.add('ubuntu-26.10')
    if fedora_ready:
        publishable_overlays.add('fedora-gnome')
    if arch_ready:
        publishable_overlays.update(('nyarch-gnome', 'steamos'))

    published_overlays = [t for t in requested_overlays if t in publishable_overlays]
    skipped_overlays = [t for t in requested_overlays if t not in publishable_overlays]

    published_rootfs = []
    skipped_rootfs = []
    for target in requested_rootfs:
        if target in DEBIAN_TARGETS:
            ok = 'debian-gnome' in publishable_overlays
        elif target in UBUNTU_TARGETS:
            ok = 'ubuntu-26.10' in publishable_overlays
        elif target in FEDORA_TARGETS:
            ok = 'fedora-gnome' in publishable_overlays
        elif target in (*ARCH_TARGETS, 'steamos'):
            ok = {'nyarch-gnome', 'steamos'} <= publishable_overlays
        else:
            raise ValueError('Unknown distribution target: ' + target)
        (published_rootfs if ok else skipped_rootfs).append(target)

    return published_overlays, published_rootfs, skipped_overlays, skipped_rootfs


def _matches_prefix(name, prefixes):
    return any(name == prefix or name.startswith(prefix) for prefix in prefixes)


def select(files, manual=None):
    if manual:
        if manual == 'all':
            return DISTROS.copy()
        if manual not in TARGETS:
            raise ValueError('Unknown manual product target')
        return [manual]

    selected = set()
    for name in files:
        if not name or name in NON_PRODUCT_FILES:
            continue
        if name.startswith(('docs/', 'tests/')) and name not in FULL_FILES:
            continue
        if name.endswith(('.md', '.txt')) and name not in FULL_FILES and not name.startswith(('linux/bsp/', 'config/')):
            continue
        if name in DENIAL_OS_FILES or name.startswith(DENIAL_OS_PREFIXES):
            selected.add('denial-os')
            continue
        if name in FULL_FILES:
            return DISTROS.copy()
        if name in UEFI_FILES or _matches_prefix(name, UEFI_PREFIXES):
            selected.add('uefi')
            continue
        if name in KERNEL_FILES or _matches_prefix(name, KERNEL_PREFIXES):
            selected.add('linux')
            continue
        matched = False
        for rule_files, rule_prefixes, rule_targets in SCOPED_RULES:
            if name in rule_files or _matches_prefix(name, rule_prefixes):
                selected.update(rule_targets)
                matched = True
                break
        if matched:
            continue
        if _matches_prefix(name, FULL_PREFIXES) or _matches_prefix(name, FALLBACK_FULL_PREFIXES):
            return DISTROS.copy()

    # Keep SunUEFI-ESP and all published rootfs images on a single kernel release:
    # a kernel-only (or kernel+uefi) push updates packages/firmware without rebuilding
    # rootfs images, whereas mixing kernel changes with a distro image change rebuilds
    # all distro images so inherited rootfs archives never mismatch the new ESP kernel.
    distros = [target for target in DISTROS if target in selected]
    if distros:
        if 'linux' in selected:
            return DISTROS.copy()
        return distros
    return [target for target in ('uefi', 'linux') if target in selected]


def changed_files(root, before):
    if before and re.fullmatch(r'[0-9a-f]{40}', before) and before != '0' * 40:
        exists = subprocess.run(['git', '-C', str(root), 'cat-file', '-e', before + '^{commit}'],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if exists.returncode == 0:
            # A rename into an unfiltered directory still removes a build input.
            return subprocess.check_output(
                ['git', '-C', str(root), 'diff', '--no-renames', '--name-only', '-z',
                 before, 'HEAD'], text=True).split('\0')
    # An unavailable push base selects full from the complete tracked input set.
    return subprocess.check_output(['git', '-C', str(root), 'ls-files', '-z'], text=True).split('\0')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--before', default=os.environ.get('PUSH_BEFORE', ''))
    parser.add_argument('--target', default=os.environ.get('MANUAL_TARGET', ''))
    parser.add_argument('--filter-publication', action='store_true')
    parser.add_argument('--requested-overlays', default='{"target":[]}')
    parser.add_argument('--requested-rootfs', default='{"target":[]}')
    parser.add_argument('--available-overlays', default='[]')
    args = parser.parse_args()

    def matrix(axis, values):
        return json.dumps({axis: values}, separators=(',', ':'))

    if args.filter_publication:
        req_overlays = json.loads(args.requested_overlays)['target']
        req_rootfs = json.loads(args.requested_rootfs)['target']
        avail = json.loads(args.available_overlays)
        pub_overlays, pub_rootfs, skipped_overlays, skipped_rootfs = filter_publication(
            req_overlays, req_rootfs, avail
        )
        if output := os.environ.get('GITHUB_OUTPUT'):
            with open(output, 'a') as stream:
                values = {
                    'overlay_matrix': matrix('target', pub_overlays),
                    'rootfs_matrix': matrix('target', pub_rootfs),
                    'has_rootfs': 'true' if pub_rootfs else 'false',
                    'skipped_overlays': ','.join(skipped_overlays),
                    'skipped_rootfs': ','.join(skipped_rootfs),
                }
                stream.write(''.join(f'{name}={value}\n' for name, value in values.items()))
        print(json.dumps({
            'overlays': pub_overlays,
            'rootfs': pub_rootfs,
            'skipped_overlays': skipped_overlays,
            'skipped_rootfs': skipped_rootfs,
        }))
        return

    targets = select(changed_files(ROOT, args.before), args.target)
    distributions = [target for target in targets if target in DISTROS]
    overlays = overlay_targets(distributions)

    if output := os.environ.get('GITHUB_OUTPUT'):
        with open(output, 'a') as stream:
            values = {
                'has_build': 'true' if targets else 'false',
                'has_rootfs': 'true' if distributions else 'false',
                'rootfs_matrix': matrix('target', distributions),
                'overlay_matrix': matrix('target', overlays),
                'shared_matrix': matrix('kind', shared_kinds(targets)),
            }
            stream.write(''.join(f'{name}={value}\n' for name, value in values.items()))
    print(matrix('target', targets))


if __name__ == '__main__':
    main()
