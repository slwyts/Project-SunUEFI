"""Read the same desktop defaults for the generic and distribution builders."""
import json
from pathlib import Path

from package.hooks import render

DESKTOP_DIR = Path(__file__).resolve().parents[2] / 'linux/desktops'
CATALOG = DESKTOP_DIR / 'catalog.json'
COMMON = DESKTOP_DIR / 'common'
KDE = DESKTOP_DIR / 'kde'


def sid_packages():
    return json.loads(CATALOG.read_text())['debian_sid']


def gnome_defaults(scale_percent=None):
    if scale_percent is None:
        scale_percent = json.loads(CATALOG.read_text())['desktops']['gnome']['scale_percent']
    if scale_percent not in (100, 200, 300):
        raise ValueError('GNOME scale must be 100, 200 or 300 percent')
    return render(DESKTOP_DIR / 'gnome/defaults.ini.in', scale=scale_percent // 100)


def gdm_login(*, wayland=False):
    return render(DESKTOP_DIR / 'gnome/autologin.conf.in', wayland='true' if wayland else None)


def sddm_login(session, *, relogin=None):
    return render(KDE / 'sddm.conf.d/10-sunuefi.conf.in', session=session, relogin=relogin)


def qt_scale(scale):
    return render(KDE / 'environment.sh.in', scale=f'{scale / 100:g}')


def install_overlay(root, overlay, put):
    if not overlay.is_dir():
        raise FileNotFoundError(overlay)
    for source in sorted(overlay.rglob('*')):
        if source.is_file():
            put(root, source.relative_to(overlay).as_posix(), source.read_text())
