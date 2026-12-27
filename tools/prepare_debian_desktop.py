#!/usr/bin/env python3
"""Derive the Debian sid desktop recipe without altering the upstream tree."""
from pathlib import Path
import shutil
import subprocess

from build.debian_snapshot import configure_build_apt
from build_chroot import install_policy_rc_d
from build_piano_runtime_helpers import source_patches
from package.hooks import render
from package_bsp import payload, power_profiles_payload
from desktop.defaults import COMMON, KDE, qt_scale, sddm_login, sid_packages
from desktop.power_migration import RETIRED_OVERLAY

SID_SERIES = Path(__file__).resolve().parents[1] / 'patches/debian-piano/series.json'
DESKTOPS = ('gnome', 'kde')
SID_PACKAGES = sid_packages()
GNOME_PATHS = (
    'etc/gdm3', 'etc/dconf', 'usr/share/glib-2.0/schemas/90_piano.gschema.override',
)


def select_packages(packages, changes):
    keep = [name for name in packages if name not in changes['remove']]
    return list(dict.fromkeys(keep + changes['add']))


def desktop_packages(packages, desktop):
    if desktop not in DESKTOPS:
        raise ValueError('Unsupported Debian desktop')
    return select_packages(packages, SID_PACKAGES[desktop])


def gnome_path(name):
    return any(name == prefix or name.startswith(prefix + '/') for prefix in GNOME_PATHS)


def packaged_overlay_paths():
    """Paths owned by native packages rather than the public overlay."""
    _, rows = payload(['camera'])
    return {row['path'] for row, _ in (*rows, *power_profiles_payload())}


def prepare(public, output, desktop, archive):
    if desktop not in DESKTOPS:
        raise ValueError('Unsupported Debian desktop')
    destination = output / 'base-recipe'
    (destination / 'scripts').mkdir(parents=True)
    script = destination / 'scripts/build-rootfs.sh'
    shutil.copy2(public / 'scripts/build-rootfs.sh', script)
    for patch in source_patches(SID_SERIES):
        subprocess.run(['patch', '--batch', '--forward', '--fuzz=0', '--no-backup-if-mismatch',
                        '-p1', '-i', patch], cwd=destination, check=True)
    text = script.read_text()
    if 'trixie' in text or 'MESA_DIR' in text:
        raise ValueError('Stable-only Debian source remains in the derived sid recipe')

    bootstrap = destination / 'bootstrap'
    install_policy_rc_d(bootstrap / 'policy-rc.d')
    configure_build_apt(bootstrap, archive, signed_by=False)
    http_source = bootstrap / 'etc/apt/sources.list.d/bootstrap.list'
    http_source.parent.mkdir()
    http_source.write_text(f'deb {archive.http_mirror} sid main\n')

    source_rootfs = public / 'rootfs'
    excluded_paths = {Path('overlay') / path for path in packaged_overlay_paths() | RETIRED_OVERLAY}

    def ignore_overlay(directory, names):
        relative = Path(directory).relative_to(source_rootfs)
        return {name for name in names if relative / name in excluded_paths}

    shutil.copytree(source_rootfs, destination / 'rootfs', symlinks=True, ignore=ignore_overlay)
    if desktop != 'gnome':
        for name in GNOME_PATHS:
            path = destination / 'rootfs/overlay' / name
            if path.is_symlink() or path.is_file():
                path.unlink()
            elif path.is_dir():
                shutil.rmtree(path)
    package_file = destination / 'rootfs/packages.txt'
    packages = [line.strip() for line in package_file.read_text().splitlines()
                if line.strip() and not line.lstrip().startswith('#')]
    backports = destination / 'rootfs/packages-backports.txt'
    packages.extend(line.strip() for line in backports.read_text().splitlines()
                    if line.strip() and not line.lstrip().startswith('#'))
    backports.unlink()
    # Codec SONAME dependencies come from FFmpeg, not the old stable ABI list.
    packages = select_packages(desktop_packages(packages, desktop), SID_PACKAGES['base'])
    package_file.write_text('\n'.join(packages) + '\n')
    return destination


def configure(rootfs, run, input_method='fcitx'):
    if input_method not in ('fcitx', 'ibus'):
        raise ValueError('Unsupported input method: ' + input_method)
    sessions = sorted((rootfs / 'usr/share/wayland-sessions').glob('*plasma*.desktop'))
    if len(sessions) != 1:
        raise ValueError('Expected one installed Plasma Wayland session')
    path = rootfs / 'etc/sddm.conf.d/10-sunuefi.conf'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(sddm_login(sessions[0].name))
    shutil.copyfile(KDE / 'sddm.conf.d/20-native-wayland.conf',
                    path.with_name('20-native-wayland.conf'))
    dropin = Path('sddm.service.d/20-native-kms.conf')
    destination = rootfs / 'etc/systemd/system' / dropin
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(KDE / dropin, destination)
    # The generic stock KDE base uses per-application Qt scaling. The release
    # uses compositor output scaling, so remove only that generated default.
    for home in ('etc/skel', 'home/piano'):
        scale = rootfs / home / '.config/plasma-workspace/env/sunuefi-scale.sh'
        if scale.is_file() and scale.read_text() == qt_scale(200):
            scale.unlink()
    config = rootfs / 'home/piano/.config'
    config.mkdir(parents=True, exist_ok=True)
    for source in sorted((KDE / 'config').iterdir()):
        shutil.copyfile(source, config / source.name)
    if input_method == 'fcitx':
        (config / 'fcitx5').mkdir(parents=True, exist_ok=True)
        shutil.copyfile(COMMON / 'fcitx5/profile', config / 'fcitx5/profile')
        # Only KWin can grant Fcitx the privileged input-method-v1 socket.
        (config / 'kwinrc').write_text(render(KDE / 'kwinrc.in',
                                             entry='org.fcitx.Fcitx5.desktop', enabled='true'))
        (rootfs / 'etc/xdg/autostart/sunuefi-fcitx5.desktop').unlink(missing_ok=True)
    environment = rootfs / 'etc/environment.d'
    environment.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(KDE / input_method / '60-sunuefi-input-method.conf',
                    environment / '60-sunuefi-input-method.conf')
    # Panel source modes need fitting even when listed as native driver modes.
    shutil.copyfile(KDE / '60-piano-display.conf', environment / '60-piano-display.conf')
    # KWin chooses screen scaling from the panel dimensions. An application
    # QT_SCALE_FACTOR would double-scale Qt and leave GTK applications behind.
    run(['chroot', rootfs, 'chown', '-R', 'piano:piano', '/home/piano/.config'], check=True)
