#!/usr/bin/env python3
"""Connect VariableRuntimeDxe to the boot-time variable store.

The product restores ordinary variables through SetVariable and saves them
through its boot-service file backend. This does not activate standard FVB/FTW
or make persistent runtime writes available.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

from apply_firmware_patches import patched_sources
from prepare_product_pump import PINS, ROOT

BASE = 'upstream/Mu-Silicium/Mu_Basecore'
PIN = PINS[BASE]
RUNTIME = BASE + '/MdeModulePkg/Universal/Variable/RuntimeDxe/'
FILE = RUNTIME + 'Variable.c'
DXE = RUNTIME + 'VariableDxe.c'


def prepare(root=ROOT, apply=False, check_pin=True):
    if check_pin and subprocess.check_output(
            ['git', '-C', str(root / BASE), 'rev-parse', 'HEAD'], text=True).strip() != PIN:
        raise ValueError('Wrong VariableRuntimeDxe source pin')
    sources = patched_sources(root, (FILE, DXE))
    header = 'MdePkg/Include/Protocol/PianoNvFile.h'
    destination = root / BASE / header
    data = (root / 'uefi/components/nv/Include/Protocol/PianoNvFile.h').read_bytes()
    if apply:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
    elif not destination.is_file() or destination.read_bytes() != data:
        raise ValueError('NV file protocol header differs')
    sources[BASE + '/' + header] = data
    files = {name: hashlib.sha256(value).hexdigest() for name, value in sources.items()}
    return {'pin': PIN, 'files': files, 'runtime_set_variable': 'EFI_UNSUPPORTED', 'physical_nv_ready': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('apply', 'verify'))
    args = parser.parse_args()
    print(json.dumps(prepare(apply=args.operation == 'apply'), indent=2))
