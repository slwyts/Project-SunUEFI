#!/usr/bin/env python3
"""Derive the Debian sid desktop recipe without altering the upstream tree."""
from pathlib import Path
import shutil

from build.debian_snapshot import (
    BUILD_APT_CONF, LIVE_HTTP_MIRROR, LIVE_MIRROR, load_debian_config, validate_debian_config,
)
from package.hooks import render
from package_bsp import payload, power_profiles_payload
from desktop.defaults import COMMON, KDE, qt_scale, sddm_login, sid_packages
from desktop.power_migration import RETIRED_OVERLAY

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


def sid_recipe(text, archive=None):
    """Replace the fixed source recipe's stable-only APT setup as one operation."""
    mirror = archive.mirror if archive is not None else LIVE_MIRROR
    http_mirror = archive.http_mirror if archive is not None else LIVE_HTTP_MIRROR
    apt_conf_block = ''
    if archive is not None:
        apt_conf_block = (
            '\nmkdir -p "$ROOTFS/etc/apt/apt.conf.d"\n'
            'cat > "$ROOTFS/' + BUILD_APT_CONF + '" <<\'APTCONF\'\n'
            + archive.apt_conf_text
            + 'APTCONF\n'
        )
    replacements = (
        ('[ "$SUITE" = trixie ] || die \'this desktop profile supports trixie only\'',
         '[ "$SUITE" = sid ] || die \'this desktop profile supports sid only\''),
        ('deb https://deb.debian.org/debian trixie main\n'
         'deb https://deb.debian.org/debian trixie-updates main\n'
         'deb https://security.debian.org/debian-security trixie-security main',
         f'deb {mirror} sid main contrib\n'
         f'deb-src {mirror} sid main contrib'),
        ("printf 'deb http://deb.debian.org/debian trixie main\\n'",
         f"printf 'deb {http_mirror} sid main\\n'"),
    )
    for old, replacement in replacements:
        if text.count(old) != 1:
            raise ValueError('Upstream Debian APT setup changed')
        text = text.replace(old, replacement)
    text = text.replace(
        'curl -fsI --max-time 30 https://deb.debian.org/debian/ >/dev/null',
        f'curl -fsIL --retry 3 --max-time 30 {mirror}/dists/sid/InRelease >/dev/null',
    )
    text = text.replace(
        '"$SUITE" "$ROOTFS" https://deb.debian.org/debian',
        f'"$SUITE" "$ROOTFS" {mirror}',
    )
    if apt_conf_block:
        anchor = 'cat > "$ROOTFS/etc/apt/sources.list" <<EOF\n'
        if anchor in text:
            sources_end = text.index('\nEOF\n', text.index(anchor)) + len('\nEOF\n')
            text = text[:sources_end] + apt_conf_block + text[sources_end:]
        else:
            text = text.replace(
                f'deb-src {mirror} sid main contrib\nEOF',
                f'deb-src {mirror} sid main contrib\nEOF' + apt_conf_block.rstrip('\n'),
                1,
            )
    start = text.index('# Newer userspace from trixie-backports,')
    end = text.index('if [ -n "$USERSPACE_DIR" ]; then', start)
    text = text[:start] + text[end:]
    start = text.index('if [ -n "$MESA_DIR" ]; then')
    end = text.index('# The checkout belongs to the building user;', start)
    text = text[:start] + text[end:]
    apt_net = (' '.join(archive.apt_options) if archive is not None else
               '-o Acquire::Retries=5 -o Acquire::http::Timeout=60 -o Acquire::https::Timeout=60 -o Acquire::http::Pipeline-Depth=0')
    text = text.replace('chroot "$ROOTFS" apt-get update',
                        f'chroot "$ROOTFS" apt-get -o APT::Update::Error-Mode=any {apt_net} update')
    text = text.replace(' -o Dir::Etc::sourceparts=- update',
                        f' -o Dir::Etc::sourceparts=- -o APT::Update::Error-Mode=any {apt_net} update')
    text = text.replace(' -o Dir::Etc::sourceparts=- install -y ca-certificates',
                        f' -o Dir::Etc::sourceparts=- {apt_net} install -y ca-certificates')
    text = text.replace('SUITE=trixie ', 'SUITE=sid ')
    text = text.replace('--suite trixie', '--suite sid')
    text = text.replace(" USERSPACE_DIR='' MESA_DIR=''", " USERSPACE_DIR=''")
    text = text.replace(' [--mesa-dir DIR]', '')
    text = text.replace('        --mesa-dir) MESA_DIR=$(realpath "${2:?}"); shift 2 ;;\n', '')
    # The device package uses udev to activate USB and touch on matching hardware.
    enable = 'chroot "$ROOTFS" systemctl enable NetworkManager ssh bluetooth'
    upstream_enable = enable + ' piano-usb piano-touch '
    if text.count(upstream_enable) != 1:
        raise ValueError('Upstream Debian service activation changed')
    text = ''.join(line.replace(upstream_enable, enable + ' ')
                   .replace(' piano-camera piano-camerad ', ' ')
                   if line.startswith(upstream_enable) else line
                   for line in text.splitlines(keepends=True))
    # Allow memory suspend; keep the disk hibernation modes masked.
    mask = 'chroot "$ROOTFS" systemctl mask '
    hibernation = 'hibernate.target hybrid-sleep.target suspend-then-hibernate.target'
    upstream_mask = ('# Preserve the bootloader display: neither suspend nor blanking is recoverable yet.\n'
                     + mask + 'sleep.target suspend.target ' + hibernation)
    if text.count(upstream_mask) != 1:
        raise ValueError('Upstream Debian sleep policy changed')
    text = text.replace(upstream_mask, mask + hibernation)
    if 'trixie' in text or 'MESA_DIR' in text:
        raise ValueError('Stable-only Debian source remains in the derived sid recipe')
    return text


def prepare(public, output, desktop, *, debian_config=None):
    if desktop not in DESKTOPS:
        raise ValueError('Unsupported Debian desktop')
    archive = (validate_debian_config(debian_config) if debian_config is not None
               else load_debian_config())
    destination = output / 'base-recipe'
    (destination / 'scripts').mkdir(parents=True)
    shutil.copy2(public / 'scripts/build-rootfs.sh', destination / 'scripts/build-rootfs.sh')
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
    script = destination / 'scripts/build-rootfs.sh'
    text = sid_recipe(script.read_text(), archive=archive)
    apt_net = ' '.join(archive.apt_options)
    install_desktop = 'apt-get install -y --no-install-recommends "${PKGS[@]}"'
    if text.count(install_desktop) != 1:
        raise ValueError('Upstream Debian desktop package installation changed')
    policy = '--install-recommends'
    text = text.replace(install_desktop, f'apt-get install -y {policy} "${{PKGS[@]}}" {apt_net}')
    if desktop != 'gnome':
        old = 'ln -sf /usr/lib/systemd/system/gdm3.service "$ROOTFS/etc/systemd/system/display-manager.service"'
        if text.count(old) != 1:
            raise ValueError('Upstream display-manager selection changed')
        text = text.replace(old, 'ln -sf /usr/lib/systemd/system/sddm.service "$ROOTFS/etc/systemd/system/display-manager.service"')
        text = text.replace('desktop=gnome', f'desktop={desktop}').replace('GNOME autologin', 'Plasma autologin')
    script.write_text(text)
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
