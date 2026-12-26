#!/usr/bin/env python3
"""Build Debian sid ARM64 GNOME Control Center with the Gunyah primary-domain fix."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

import build_gsd_packages as debian
from build_piano_runtime_helpers import source_patches
from desktop import debian_package
from desktop import package_build

ROOT = Path(__file__).resolve().parents[1]
SERIES = ROOT / 'patches/gnome-control-center/51.1/series.json'
PATCHES = [path.resolve() for path in source_patches(SERIES)]
RUNTIME = {'gnome-control-center': 'arm64', 'gnome-control-center-data': 'all'}
REVISION = 1


def patch_records():
    return [{'path': path.relative_to(ROOT).as_posix(), 'sha256': debian.sha(path)} for path in PATCHES]


def upstream_version(source_version):
    return source_version.split(':', 1)[-1].split('-', 1)[0]


def selection(rootfs):
    target = debian_package.target_identity(rootfs, 'gnome-control-center')
    if upstream_version(target['binary']['source_version']) not in json.loads(SERIES.read_text())['versions']:
        raise ValueError('The GNOME Control Center Gunyah fix requires a supported signed sid GNOME 51.0 or 51.1 source')
    return target


def validate_runtime(folder):
    binary = (folder / 'usr/bin/gnome-control-center').read_bytes()
    if binary[:6] != b'\x7fELF\x02\x01' or binary[18:20] != b'\xb7\x00':
        raise ValueError('Actual gnome-control-center runtime must be little-endian ELF64 AArch64')
    if b'/proc/device-tree/hypervisor/qcom,gunyah-vm/qcom,vmid' not in binary:
        raise ValueError('Actual gnome-control-center binary is missing the Gunyah primary-domain check')


def reusable(output, rootfs):
    inputs = debian_package.input_records([Path(__file__), SERIES, Path(debian_package.__file__),
                                           Path(package_build.__file__)])
    return debian_package.reusable(Path(output), selection(rootfs), patch_records(), RUNTIME, inputs, REVISION)


def build(output, sysroot, jobs, builder_root=None, install_dependencies=True):
    selection(sysroot or builder_root)
    return debian_package.build(output, sysroot, jobs, 'gnome-control-center', PATCHES, RUNTIME,
                                [Path(__file__), SERIES], revision=REVISION, builder_root=builder_root,
                                validate_runtime=validate_runtime,
                                install_dependencies=install_dependencies)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'build/gnome-control-center')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--sysroot', type=Path, help='Completed sid ARM64 input; cloned before use')
    mode.add_argument('--builder-root', type=Path, help='Existing isolated sid ARM64 package builder')
    parser.add_argument('--jobs', type=int, default=package_build.default_jobs())
    parser.add_argument('--skip-install-dependencies', action='store_true',
                        help='Use an already provisioned sid package builder')
    parser.add_argument('--worker', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not args.worker:
        raise SystemExit(subprocess.run(['unshare', '--mount', '--propagation', 'private',
                                        sys.executable, __file__, *sys.argv[1:], '--worker']).returncode)
    try:
        print(json.dumps(build(args.output, args.sysroot, args.jobs, args.builder_root,
                               not args.skip_install_dependencies), indent=2))
    except (ValueError, OSError, subprocess.SubprocessError, StopIteration) as error:
        parser.exit(2, str(error) + '\n')
