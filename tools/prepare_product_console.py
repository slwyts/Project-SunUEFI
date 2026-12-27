#!/usr/bin/env python3
"""Prepare the product's scaled text console and compact Chinese HII font."""
import hashlib
from collections import Counter
from pathlib import Path
import re

from core_source import core_source

SOURCE = Path('uefi/components/product-support/Library/ConsoleScale')
CONSOLE = Path('upstream/Mu-Silicium/Mu_Basecore/MdeModulePkg/Universal/Console/GraphicsConsoleDxe')
PKG = Path('upstream/Mu-Silicium/Mu_Basecore/MdeModulePkg')
STRINGS = (
    'Application/UiApp/FrontPageStrings.uni',
    'Library/DeviceManagerUiLib/DeviceManagerStrings.uni',
    'Library/BootManagerUiLib/BootManagerStrings.uni',
    'Library/BootMaintenanceManagerUiLib/BootMaintenanceManagerStrings.uni',
    'Universal/DisplayEngineDxe/FormDisplayStr.uni',
)
BOOT_SOURCES = ('PianoProductCore.c', 'PianoProductBootLog.c')


def wide_chars(text):
    return (ch for ch in text if 0x2e80 <= ord(ch) < 0xfff0)


def output_file(path, data, apply):
    if apply:
        if not path.is_file() or path.read_bytes() != data:
            path.write_bytes(data)
    elif not path.is_file() or path.read_bytes() != data:
        raise ValueError('Product console file not prepared: ' + str(path))


def translations(root, apply):
    chars, files = set(), []
    for relative in STRINGS:
        path = root / PKG / relative
        source = root / SOURCE / 'zh-CN' / path.name
        target = path.with_suffix('.zh-CN.uni')
        text = source.read_text(encoding='utf-8')
        expected = Counter(re.findall(r'^#string\s+(\w+)', path.read_text(), re.M))
        actual = Counter(re.findall(r'^#string\s+(\w+)\s+#language\s+zh-CN\s+"', text, re.M))
        if actual != expected:
            names = sorted((expected - actual) | (actual - expected))
            raise ValueError(f'Chinese Setup strings differ in {source.name}: {", ".join(names)}')
        output_file(target, text.encode('utf-8'), apply)
        chars.update(wide_chars(text))
        files.append(str(target.relative_to(root)))
    return chars, files


def font_header(root, chars, apply):
    import freetype
    fonts = (Path('/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc'),
             Path('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'))
    font = next((p for p in fonts if p.is_file()), None)
    if font is None:
        raise ValueError('Install fonts-noto-cjk / noto-fonts-cjk for Setup Chinese glyphs')
    face = freetype.Face(str(font), index=2)
    face.set_pixel_sizes(16, 16)
    rows = ['// Generated from Noto Sans CJK SC; retain its SIL OFL notice.',
            'STATIC CONST EFI_WIDE_GLYPH mPianoWideGlyphs[]={']
    for ch in sorted(chars):
        if not face.get_char_index(ord(ch)):
            raise ValueError('Missing Setup font glyph: ' + ch)
        face.load_char(ch, freetype.FT_LOAD_RENDER | freetype.FT_LOAD_TARGET_MONO |
                       freetype.FT_LOAD_MONOCHROME)
        slot, bitmap = face.glyph, face.glyph.bitmap
        pixels = [[0] * 16 for _ in range(19)]
        x0 = (16 - bitmap.width) // 2
        y0 = 16 - slot.bitmap_top
        for y in range(bitmap.rows):
            for x in range(bitmap.width):
                if 0 <= x0 + x < 16 and 0 <= y0 + y < 19:
                    byte = bitmap.buffer[y * abs(bitmap.pitch) + x // 8]
                    pixels[y0+y][x0+x] = bool(byte & (0x80 >> (x % 8)))
        cols = [[sum((0x80 >> x) if pixels[y][offset+x] else 0 for x in range(8))
                 for y in range(19)] for offset in (0, 8)]
        rows.append('{0x%04x,EFI_GLYPH_WIDE,{%s},{%s},{0,0,0}},' %
                    (ord(ch), ','.join(map(str, cols[0])), ','.join(map(str, cols[1]))))
    rows.append('};\n')
    target = root / CONSOLE / 'PianoChineseGlyphs.h'
    data = '\n'.join(rows).encode('utf-8')
    output_file(target, data, apply)
    return {'glyphs': len(chars), 'font_sha256': hashlib.sha256(font.read_bytes()).hexdigest(),
            'generated_sha256': hashlib.sha256(data).hexdigest()}


def prepare(root, apply=False):
    chars, files = translations(root, apply)
    for name in BOOT_SOURCES:
        source = core_source(name, root).read_text(encoding='utf-8')
        for literal in re.findall(r'L"((?:[^"\\\n]|\\.)*)"', source):
            chars.update(wide_chars(literal))
    output_file(root / CONSOLE / 'PianoConsoleScale.h',
                (root / SOURCE / 'PianoConsoleScale.h').read_bytes(), apply)
    return {'scale': 4, 'physical': [3200, 2136], 'logical': [800, 534],
            'translated_files': files, 'font': font_header(root, chars, apply)}
