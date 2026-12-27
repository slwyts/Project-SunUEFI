#!/usr/bin/env python3
"""Apply the selected Nyarch desktop assets and shared Piano defaults."""
import argparse
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

from build_nyarch_apps import guest_environment
from build_piano_runtime_helpers import source_patches
from build_release_rootfs import put
from desktop.defaults import COMMON, DESKTOP_DIR, gdm_login, install_overlay
from package.hooks import render
from stage_piano_full_userspace import stage_gnome_desktop

ROOT = Path(__file__).resolve().parents[1]
NYARCH = DESKTOP_DIR / 'gnome/nyarch'
MATERIAL_YOU = 'material-you-colors@francescocaracciolo.github.io'


def stage(root, source, extensions=None):
    root, source = root.resolve(), source.resolve()
    if not root.is_relative_to(ROOT / 'build/distros'):
        raise ValueError('Use a project-built rootfs')
    commit = subprocess.check_output(['git', '-C', source, 'rev-parse', 'HEAD'], text=True).strip()
    if subprocess.check_output(['git', '-C', source, 'status', '--porcelain'], text=True):
        raise ValueError('Nyarch asset source must be clean')
    origin = source / 'Gnome/etc/skel/.local/share'
    inputs = {}
    for folder in ('themes', 'icons', 'backgrounds'):
        src = origin / folder
        dst = root / 'usr/share' / folder
        dst.mkdir(parents=True, exist_ok=True)
        subprocess.run(['rsync', '-a', '--', str(src) + '/', str(dst) + '/'], check=True)
        for path in src.rglob('*'):
            if path.is_file() and not path.is_symlink():
                inputs[str(path.relative_to(source))] = hashlib.sha256(path.read_bytes()).hexdigest()
    license_file = root / 'usr/share/licenses/nyarch-desktop/LICENSE'
    license_file.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source / 'LICENSE', license_file)
    # Preserve tablet defaults; no x86-only Node addons or forced incompatible
    # extensions are imported from the upstream desktop skeleton.
    stage_gnome_desktop(root)
    dconf = root / 'etc/dconf/db/local.d/10-nyarch'
    enabled = []
    if extensions:
        manifest = json.loads((ROOT / 'config/nyarch.json').read_text())
        defaults = {item['uuid'] for item in manifest['extensions']} | {MATERIAL_YOU}
        for folder in sorted(extensions.iterdir()):
            if not folder.is_dir() or not (folder / 'metadata.json').is_file():
                continue
            metadata = json.loads((folder / 'metadata.json').read_text())
            if '51' not in metadata.get('shell-version', []):
                raise ValueError('Extension has no GNOME 51 support: ' + folder.name)
            destination = root / 'usr/share/gnome-shell/extensions' / folder.name
            destination.mkdir(parents=True, exist_ok=True)
            subprocess.run(['rsync', '-a', '--', str(folder) + '/', str(destination) + '/'], check=True)
            if metadata['uuid'] == 'blur-my-shell@aunetx':
                patch, = source_patches(ROOT / 'patches/blur-my-shell/75/series.json')
                subprocess.run([
                    'patch', '--batch', '--fuzz=0', '-p1', '-i',
                    str(patch),
                ], cwd=root / 'usr/share/gnome-shell/extensions' / folder.name, check=True)
            if metadata['uuid'] == 'gsconnect@andyholmes.github.io':
                config = root / 'usr/share/gnome-shell/extensions' / folder.name / 'config.js'
                text = config.read_text().replace('/usr/local/share/gnome-shell/extensions',
                                                 '/usr/share/gnome-shell/extensions')
                text = text.replace('/usr/local/share/glib-2.0/schemas',
                                    '/usr/share/gnome-shell/extensions/' + folder.name + '/schemas')
                text = text.replace('/usr/local/share/locale',
                                    '/usr/share/gnome-shell/extensions/' + folder.name + '/locale')
                text = text.replace('/usr/local/lib/x86_64-linux-gnu', '/usr/lib')
                config.write_text(text)
            if metadata['uuid'] in defaults:
                enabled.append(metadata['uuid'])
        if 'blur-my-shell@aunetx' not in enabled:
            raise ValueError('Nyarch desktop requires Blur my Shell')
    enabled.append('kimpanel@kde.org')
    dconf.write_text(render(
        NYARCH / '10-nyarch.in', enabled=repr(enabled),
        extensions=(NYARCH / 'extensions.ini').read_text() if extensions else None,
        material_you=(NYARCH / 'material-you.ini').read_text() if MATERIAL_YOU in enabled else None,
    ))
    # Keep ID=arch so pacman-based desktop tools choose the right backend.
    release = root / 'usr/lib/os-release'
    text = release.read_text()
    rows = [line for line in text.splitlines() if not line.startswith(
        ('NAME=', 'PRETTY_NAME=', 'VARIANT=', 'VARIANT_ID='))]
    release.write_text('\n'.join(rows) + '\nNAME="Nyarch Linux"\n'
                       'PRETTY_NAME="Nyarch Linux (SunUEFI ARM64)"\n'
                       'VARIANT="Piano GNOME"\nVARIANT_ID=sunuefi\n')
    for name in ('locale.gen', 'locale.conf'):
        shutil.copyfile(COMMON / name, root / 'etc' / name)
    install_overlay(root, NYARCH / 'overlay', put)
    (root / 'etc/hostname').write_text('piano\n')
    (root / 'etc/gdm/custom.conf').write_text(gdm_login())
    source_theme = root / 'usr/share/themes/MaterialYou'
    user_theme = root / 'home/piano/.local/share/themes/MaterialYou'
    user_theme.mkdir(parents=True, exist_ok=True)
    subprocess.run(['rsync', '-a', '--', str(source_theme) + '/', str(user_theme) + '/'], check=True)
    with guest_environment(root) as guest:
        guest(['chown', '-R', 'piano:piano', '/home/piano/.local/share/themes'])
        guest(['locale-gen'])
        guest(['dconf', 'update'])
        guest(['glib-compile-schemas', '/usr/share/glib-2.0/schemas'])
        for folder in (root / 'usr/share/gnome-shell/extensions').glob('*/schemas'):
            guest(['glib-compile-schemas', '/' + str(folder.relative_to(root))])
        guest(['gtk-update-icon-cache', '-f', '-t', '/usr/share/icons/Tela-circle-MaterialYou'])
    record = {'source_url': 'https://github.com/NyarchLinux/NyarchLinux',
              'source_commit': commit, 'source_files': inputs,
              'desktop': 'gnome', 'base': 'Arch Linux ARM rolling',
              'extension_policy': 'No unsupported x86 binary addons or disabled version checks'}
    path = root / 'usr/share/piano-provenance/nyarch-desktop.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=2) + '\n')
    return record


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rootfs', type=Path, required=True)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--extensions', type=Path)
    args = parser.parse_args()
    # Caller uses unshare; mount lifetime is limited to guest_environment.
    stage(args.rootfs, args.source, args.extensions)
