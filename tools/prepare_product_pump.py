#!/usr/bin/env python3
"""Verify the firmware wait and GUI patches and stage their local libraries."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

from apply_firmware_patches import patched_sources

ROOT = Path(__file__).resolve().parents[1]
PINS = {'upstream/'+name: row['commit'] for name, row in
        json.loads((ROOT/'sources.lock.json').read_text()).items()
        if name in ('Mu-Silicium', 'Mu-Silicium/Mu_Basecore', 'simple-init')}
BASE = "upstream/Mu-Silicium/Mu_Basecore/"
SI = "upstream/simple-init/"
BINDINGS = (
    BASE + "MdeModulePkg/Core/Dxe/DxeMain.inf",
    BASE + "MdePkg/MdePkg.dec",
    BASE + "MdePkg/MdeLibs.dsc.inc",
    "upstream/Mu-Silicium/Silicon/Silicium/SiliciumPkg/SiliciumPkg.dsc.inc",
)
PUMP_SOURCES = (
    *BINDINGS,
    BASE + "MdeModulePkg/Core/Dxe/Event/Event.c",
    SI + "src/gui/gui_init.c",
    SI + "src/gui/SimpleInitGUI.inf",
)


def canonical_files(root=ROOT):
    source = root / "uefi/components/product-pump"
    copies = {}
    for directory, destination in ((source / "Mu_Basecore", root / BASE),
                                   (source / "simple-init", root / SI)):
        for path in sorted(directory.rglob("*")):
            if path.is_file():
                copies[destination / path.relative_to(directory)] = path.read_bytes()
    copies[root / (BASE + "MdePkg/Include/Protocol/PianoProductRuntime.h")] = (
        root / "uefi/core/Protocol/PianoProductRuntime.h").read_bytes()
    return copies


def prepare(root=ROOT, apply=False, check_pins=True):
    if check_pins:
        for directory, pin in PINS.items():
            actual = subprocess.check_output(["git", "-C", str(root / directory), "rev-parse", "HEAD"], text=True).strip()
            if actual != pin:
                raise ValueError("unexpected source commit: " + directory)
    verified = patched_sources(root, PUMP_SOURCES)
    outputs = canonical_files(root)
    # Check every source before mutations; a mismatched tracked hook is fatal.
    if not apply:
        for path, expected in outputs.items():
            if not path.is_file() or path.read_bytes() != expected:
                raise ValueError("product hook not prepared or stale: " + str(path.relative_to(root)))
    else:
        for path, expected in outputs.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.exists() or path.read_bytes() != expected:
                path.write_bytes(expected)
    verified.update({str(path.relative_to(root)): data for path, data in outputs.items()})
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in sorted(verified.items())}
    return {"source_pins": PINS, "files": hashes, "sha256": hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest(),
            "default_binding": "PianoProductPumpLibNull", "product_requires_real_library_override": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("apply", "verify"))
    parser.add_argument("--manifest", type=Path)
    args = parser.parse_args()
    result = prepare(apply=args.operation == "apply")
    encoded = json.dumps(result, indent=2) + "\n"
    if args.manifest:
        args.manifest.parent.mkdir(parents=True, exist_ok=True)
        args.manifest.write_text(encoded)
    print(encoded, end="")


if __name__ == "__main__":
    main()
