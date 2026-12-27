#!/usr/bin/env python3
"""Resolve core source files by name regardless of their subsystem directory.

Core sources are grouped by subsystem under uefi/core, but tools and the
ProductCore INF refer to them by bare filename. Keeping the lookup in one place
means a file can move between subsystems without touching every caller.
"""
from itertools import chain
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / 'uefi/core'
PRODUCT_CORE_INF = Path('uefi/components/product-support/Applications/ProductCore/ProductCore.inf')


def inf_section(path, section):
    """Read ProductCore's common and AArch64 entries in file order."""
    section = section.lower()
    accepted = {section, section + '.common', section + '.aarch64'}
    entries = []
    active = False
    for line in path.read_text().splitlines():
        line = line.partition('#')[0].strip()
        if line.startswith('[') and line.endswith(']'):
            active = any(name.strip().lower() in accepted for name in line[1:-1].split(','))
        elif line and active:
            entries.append(line)
    return entries


def product_sources(root):
    """Map the ProductCore INF entries to their sources before staging."""
    names = inf_section(root / PRODUCT_CORE_INF, 'Sources')
    if not names or len(names) != len(set(names)):
        raise ValueError('ProductCore INF sources missing or duplicated')
    uefi = root / 'uefi'
    # The loader and late handoff keep their relative includes. Other sources
    # share the module directory, so a bare name must have exactly one origin.
    nested = {
        uefi / 'components/os-boot': 'Components/os-boot',
        uefi / 'components/product-handoff': 'LateHandoff',
    }
    wanted = set(names)
    files = {}
    for path in chain((uefi / 'core').rglob('*'), (uefi / 'components').glob('*/*'),
                      (uefi / 'handoff/early-memory').iterdir()):
        prefix = nested.get(path.parent)
        name = prefix + '/' + path.name if prefix else path.name
        if name not in wanted:
            continue
        if name in files or path.is_symlink() or not path.is_file():
            raise ValueError('Invalid or ambiguous ProductCore source: ' + name)
        files[name] = path
    if missing := wanted - files.keys():
        raise ValueError('Missing ProductCore sources: ' + ', '.join(sorted(missing)))
    return {name: files[name] for name in names}


def core_source(name, root=None):
    base = Path(root) / 'uefi/core' if root is not None else CORE
    direct = base / name
    if direct.is_file():
        return direct
    matches = sorted(path for path in base.rglob(Path(name).name) if path.is_file())
    if not matches:
        raise ValueError('Core source not found: ' + name)
    if len(matches) > 1:
        raise ValueError('Core source name is ambiguous: ' + name + ' -> ' +
                         ', '.join(str(path.relative_to(base)) for path in matches))
    return matches[0]


def core_names(root=None):
    base = Path(root) / 'uefi/core' if root is not None else CORE
    return {path.name for path in base.rglob('*') if path.is_file()}


def core_include_dirs(root=None):
    """Every core subsystem directory, plus core itself for Protocol/."""
    base = Path(root) / 'uefi/core' if root is not None else CORE
    return [base, *sorted(path for path in base.iterdir() if path.is_dir() and path.name != 'Protocol')]


def core_include_flags(root=None):
    """Compiler arguments that resolve bare core header names."""
    flags = []
    for path in core_include_dirs(root):
        flags += ['-I', str(path)]
    return flags

