"""Shared helper utilities for multi-distro rootfs overlay builders."""
from pathlib import Path
import subprocess

PIANO_GOODIX_DRIVER_RELPATH = Path('libfprint/drivers/piano-goodix')


def extract_goodix_driver(src, backend_tar):
    """Extract the Piano Goodix backend archive where libfprint's meson.build checks."""
    goodix_dir = Path(src) / PIANO_GOODIX_DRIVER_RELPATH
    goodix_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(['tar', '-xf', str(backend_tar), '-C', str(goodix_dir)], check=True)
    if not (goodix_dir / 'piano-goodix.c').is_file():
        raise RuntimeError(f'Missing piano-goodix.c after extracting backend into {goodix_dir}')
    return goodix_dir


def verify_goodix_driver(search_roots, distro_label):
    """Fail if the built libfprint-2.so.2 binary omitted the piano_goodix driver."""
    built_sos = [
        p for base in search_roots
        if Path(base).exists()
        for p in Path(base).rglob('libfprint-2.so.2*')
        if p.is_file() and not p.is_symlink()
    ]
    if not built_sos or not any(b'piano_goodix' in p.read_bytes() for p in built_sos):
        raise RuntimeError(f'Built {distro_label} libfprint-2.so.2 does not contain the piano_goodix driver')
    return built_sos
