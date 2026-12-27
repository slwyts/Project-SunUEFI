#!/usr/bin/env python3
"""Verify the native ExitBootServices patches and stage the project libraries."""
from pathlib import Path
import hashlib
import json
import shutil

from apply_firmware_patches import patched_sources
from prepare_product_pump import BASE, BINDINGS, ROOT
from core_source import core_source, inf_section

CORE = (
    BASE + 'MdeModulePkg/Core/Dxe/DxeMain/DxeMain.c',
    BASE + 'MdeModulePkg/Core/Dxe/Image/Image.c',
    BASE + 'MdeModulePkg/Core/Dxe/Mem/Page.c',
)


def verify_core(root=ROOT):
    return patched_sources(root, CORE, allow_footer=True)


def prepare(root=ROOT, apply=False):
    root = Path(root)
    outputs = verify_core(root)
    outputs.update(patched_sources(root, BINDINGS))
    copies = {}
    source = root / 'uefi/components/product-handoff/Mu_Basecore'
    for path in source.rglob('*'):
        if path.is_file():
            copies[BASE + path.relative_to(source).as_posix()] = path.read_bytes()
    if apply:
        for name, data in copies.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.exists() or path.read_bytes() != data:
                path.write_bytes(data)
    outputs.update(copies)
    return {'status': 'NATIVE_LATE_APP_HOOK_APPLIED_NOT_DEVICE_VERIFIED' if apply else 'NATIVE_LATE_APP_HOOK_VERIFIED',
        'default_library':'PianoProductExitLibNull','product_library_override_required':True,
        'files':{name:hashlib.sha256(raw).hexdigest()for name,raw in sorted(outputs.items())},
        'product_provider_bound':False,'device_boot_performed':False}


def provider_files(root):
    folder = root / 'uefi/components/product-handoff'
    return {'LateHandoff/' + path.name: path for path in sorted(folder.iterdir())
            if path.suffix in ('.c', '.h')}


def stage_provider(root,app):
    """Stage exact Root provider source; does not initialize/Arm any image."""
    root=Path(root);app=Path(app);folder=app/'LateHandoff'
    if folder.exists():raise ValueError('Late provider already staged')
    # The generated module contains the canonical core header mirror.
    required=('PianoProductOwners.h','PianoCpuInput.h')
    for name in required:
        canonical=core_source(name, root)
        mirror=app/'core'/canonical.relative_to(root/'uefi/core')
        if not mirror.exists()or mirror.read_bytes()!=canonical.read_bytes():
            raise ValueError('Late provider shared header stale: '+name)
    folder.mkdir()
    files = provider_files(root)
    for name, path in files.items():
        shutil.copyfile(path, app / name)
    return {'status':'ROOT_PROVIDER_COMPILED_NOT_PLATFORM_ARMED',
            'sources':list(files), 'platform_bound':False,
            'files':{name:hashlib.sha256(path.read_bytes()).hexdigest() for name,path in files.items()}}


def verify_provider(root,app,record):
    root,app=Path(root),Path(app)
    expected = {name:hashlib.sha256(path.read_bytes()).hexdigest()
                for name,path in provider_files(root).items()}
    if record.get('files')!=expected:raise ValueError('Late provider canonical manifest differs')
    for name,digest in expected.items():
        path=app/name
        if path.is_symlink()or not path.is_file()or hashlib.sha256(path.read_bytes()).hexdigest()!=digest:
            raise ValueError('Compiled late provider source differs: '+name)
    if not expected or not expected.keys() <= set(inf_section(app / 'ProductCore.inf', 'Sources')):
        raise ValueError('ProductCore omits actual late provider source')
    return True


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('operation',choices=('apply','verify'))
    args=parser.parse_args();record=prepare(apply=args.operation=='apply')
    if args.operation=='verify':
        for name,digest in record['files'].items():
            path=ROOT/name
            if not path.is_file()or hashlib.sha256(path.read_bytes()).hexdigest()!=digest:
                raise ValueError('Native late handoff hook is not installed: '+name)
    print(json.dumps(record,indent=2))
