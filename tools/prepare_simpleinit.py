#!/usr/bin/env python3
"""Prepare the pinned simple-init app for the local Mu/LLVM build, host only."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import urllib.request

from apply_firmware_patches import patched_sources
from prepare_product_pump import PINS, SI, prepare

LOCAL_SOURCES = {
    'uefi/components/simple-init/piano_config.c': 'src/confd/piano_config.c',
    'uefi/components/simple-init/piano_language.c': 'src/main/piano_language.c',
    'uefi/components/simple-init/piano_boot_probe.c': 'src/boot/piano_boot_probe.c',
    'uefi/components/simple-init/piano_boot_probe.h': 'src/boot/piano_boot_probe.h',
    'uefi/components/simple-init/piano_efi_handoff.c': 'src/boot/piano_efi_handoff.c',
    'uefi/components/simple-init/piano_efi_handoff.h': 'src/boot/piano_efi_handoff.h',
    'uefi/components/android-boot/Include/PianoAndroidHandoff.h': 'src/boot/PianoAndroidHandoff.h',
    'config/simpleinit.static.uefi.cfg': 'root/etc/simpleinit.static.uefi.cfg',
    'uefi/core/boot/PianoSnapshot.c': 'src/main/PianoSnapshot.c',
    'uefi/core/input/PianoTouchInput.h': 'src/gui/drivers/PianoTouchInput.h',
    'uefi/core/native/QuadFloatCompat.c': 'libs/compatible/PianoQuadFloatCompat.c',
}
PATCHED_SOURCES = (
    'SimpleInit.dsc', 'SimpleInit.inc', 'libs/compatible/SimpleInitCompatible.inf',
    'src/gui/drivers.c', 'src/gui/drivers/uefi_keyboard.c', 'src/gui/drivers/uefi_touch.c',
    'src/gui/drivers/uefi_pointer.c', 'src/linux-boot/arm.c', 'src/linux-boot/SimpleInitBootLinux.inf',
    'src/main/uefimain.c', 'src/main/SimpleInitMain.inf',
    'src/boot/exit.c', 'src/confd/uefi.c', 'src/confd/SimpleInitConfd.inf', 'src/confd/file.c',
    'src/filesystem/volume/uefi.c', 'src/filesystem/layer/uefi.c',
)


def stage_sources(root, si):
    patched_sources(root, (SI + name for name in PATCHED_SOURCES))
    for source, destination in LOCAL_SOURCES.items():
        shutil.copyfile(root / source, si / destination)


def display_default(config, key):
    values = re.findall(r'^' + re.escape(key) + r'\s*=\s*([0-9]+)\s*$', config, re.MULTILINE)
    if len(values) != 1:
        raise ValueError('Expected one integer display default: ' + key)
    value = int(values[0])
    if key == 'gui.dpi' and not 72 <= value <= 1200:
        raise ValueError('SimpleInit default DPI out of range')
    if key == 'gui.rotate' and value not in (0, 90, 180, 270):
        raise ValueError('SimpleInit default rotation out of range')
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--product-gui-pump', action='store_true',
                        help='bind the real product client and enable cooperative GUI pump')
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    si = root / 'upstream/simple-init'
    build = root / ('build/simpleinit-product-edk2' if args.product_gui_pump else 'build/simpleinit-edk2')
    prepare(root, apply=True)
    ui_hooks=None
    if args.product_gui_pump:
        from prepare_product_ui import prepare as prepare_ui
        ui_hooks=prepare_ui(root,apply=True)
    commit = subprocess.check_output(['git', '-C', str(si), 'rev-parse', 'HEAD'], text=True).strip()
    if commit != PINS[SI.rstrip('/')]:
        raise SystemExit('Unexpected simple-init source commit')
    fontdir = si / 'root/usr/share/fonts'
    fontdir.mkdir(parents=True, exist_ok=True)
    from fontTools.ttLib import TTCollection
    source_font = next((path for path in (
        Path('/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc'),
        Path('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'),
    ) if path.is_file()), None)
    target_font = fontdir / 'NotoSansCJKsc-Regular.otf'
    if not target_font.exists():
        if source_font is None:
            raise SystemExit('Noto Sans CJK Regular collection missing; install fonts-noto-cjk or noto-fonts-cjk')
        collection = TTCollection(str(source_font))
        # The installed Noto collection has JP/KR/SC/TC/HK faces in this order.
        face = collection.fonts[2]
        family = face['name'].getDebugName(1)
        if 'SC' not in family:
            raise SystemExit('Expected Simplified Chinese Noto face')
        face.save(str(target_font))
    icons = fontdir / 'fontawesome5.ttf'
    if not icons.exists():
        url = 'https://raw.githubusercontent.com/FortAwesome/Font-Awesome/5.15.4/webfonts/fa-solid-900.ttf'
        icons.write_bytes(urllib.request.urlopen(url, timeout=30).read())
    default_font = si / 'root/etc/default.ttf'
    if not default_font.is_symlink() or default_font.resolve() != target_font.resolve():
        raise ValueError('Unexpected SimpleInit default font')
    for lang in ('zh_CN',):
        directory = si / f'root/usr/share/locale/{lang}/LC_MESSAGES'
        directory.mkdir(parents=True, exist_ok=True)
        # Product menu labels are English message IDs. Their translations come
        # first so they also replace upstream entries with the same ID.
        catalog = subprocess.run(['msgcat', '--use-first', str(root / f'uefi/components/simple-init/{lang}.po'),
                                  str(si / f'po/{lang}.po')], check=True, capture_output=True).stdout
        subprocess.run(['msgfmt', '-o', str(directory / 'simple-init.mo'), '-'], input=catalog, check=True)
    stage_sources(root, si)
    static_config = root / 'config/simpleinit.static.uefi.cfg'
    config = static_config.read_text()
    defines = [
        '[Defines]',
        f"  DEFINE SUNUEFI_GUI_ROTATE = {display_default(config, 'gui.rotate')}",
        f"  DEFINE SUNUEFI_GUI_DPI = {display_default(config, 'gui.dpi')}",
    ]
    if args.product_gui_pump:
        defines.append('  DEFINE PIANO_PRODUCT_GUI_PUMP = 1')
    dsc = '\n'.join([*defines, '!include SimpleInit.dsc', ''])
    build.mkdir(parents=True, exist_ok=True)
    (build / 'SunSimpleInit.dsc').write_text(dsc)
    fonts = {'noto': {'source': str(source_font), 'sha256': hashlib.sha256(target_font.read_bytes()).hexdigest()},
             'fontawesome': {'version': '5.15.4', 'sha256': hashlib.sha256(icons.read_bytes()).hexdigest()}}
    inputs = (*PATCHED_SOURCES, *LOCAL_SOURCES.values(), 'src/gui/interface/core/bootmenu.c',
              'src/gui/SimpleInitGUI.inf')
    owned_paths = (static_config, root / 'uefi/components/simple-init/zh_CN.po',
                   *(si / name for name in inputs))
    if args.product_gui_pump:
        from simpleinit_build_identity import PRODUCT_NAVIGATION_SOURCES
        owned_paths += tuple(root/relative for relative in PRODUCT_NAVIGATION_SOURCES)
    (build / 'source-manifest.json').write_text(json.dumps({'commit': commit, 'fonts': fonts,
        'product_gui_pump': args.product_gui_pump,
        'pump_hooks': prepare(root, apply=False),
        'ui_hooks': ui_hooks,
        'owned_sources': {str(path.relative_to(root)):hashlib.sha256(path.read_bytes()).hexdigest()
          for path in owned_paths},
        'dsc_sha256': hashlib.sha256(dsc.encode()).hexdigest()}, indent=2) + '\n')


if __name__ == '__main__':
    main()
