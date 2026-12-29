#!/usr/bin/env python3
"""Give an image the boot splash of its distribution's official desktop build.

Every image boots through the shared SunUEFI startup image and the shared
disk bootstrap initramfs, so the kernel command line cannot carry one
distribution's splash options without changing the others. Each image whose
official build shows a splash therefore records the option its distribution
uses in /etc/sunuefi/boot-splash. The disk bootstrap reads that file from the
mounted root and starts the root's own Plymouth with it.

After a kernel update the distribution generates its own initramfs and boot
entries. /etc/kernel/cmdline then gives those entries the same option, and
Arch-based images add the Plymouth hook to mkinitcpio.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MARKER = 'etc/sunuefi/boot-splash'
KERNEL_CMDLINE = 'etc/kernel/cmdline'
MKINITCPIO_DROPIN = 'etc/mkinitcpio.conf.d/zzz-sunuefi-splash.conf'
SPLASH_ARGUMENTS = ('splash', 'rhgb', 'loglevel=3 quiet splash plymouth.ignore-serial-consoles')

# The option each official build passes to show its splash.
SPLASH = {
    'ubuntu-26.10': 'splash',   # GRUB_CMDLINE_LINUX_DEFAULT="quiet splash"
    'fedora-gnome': 'rhgb',     # kiwi kernelcmdline="rhgb quiet"
    'fedora-kde': 'rhgb',
    'debian-gnome': 'splash',   # live images: bootappend "quiet splash"
    'debian-kde': 'splash',
    'nyarch-gnome': 'splash',   # GRUB_CMDLINE_LINUX_DEFAULT="loglevel=3 quiet splash"
    'steamos': 'loglevel=3 quiet splash plymouth.ignore-serial-consoles',
}

MKINITCPIO_SPLASH = '''# Show the distribution boot splash from initramfs images built after a kernel update.
if [ -e /usr/lib/initcpio/hooks/plymouth ]; then
    sunuefi_hooks=()
    for sunuefi_hook in "${HOOKS[@]}"; do
        [ "$sunuefi_hook" = plymouth ] && continue
        sunuefi_hooks+=("$sunuefi_hook")
        [ "$sunuefi_hook" = udev ] && sunuefi_hooks+=(plymouth)
    done
    HOOKS=("${sunuefi_hooks[@]}")
    unset sunuefi_hooks sunuefi_hook
fi
'''


def installed_command_line(command_line=None):
    """Return the command line that piano-boot-config writes for installed kernels."""
    if command_line is None:
        command_line = json.loads((ROOT / 'config/release.json').read_text())['kernel']['command_line']
    arguments = [value for value in command_line.split()
                 if value not in ('ro', 'rw') and
                 not value.startswith(('rdinit=', 'piano.root=', 'root='))]
    return ' '.join(dict.fromkeys(['root=LABEL=PIANOROOT', 'rw', *arguments]))


def configure(root, image, *, mkinitcpio=False, command_line=None):
    """Record the splash option for the bootstrap and for later kernel updates."""
    if image not in SPLASH:
        raise ValueError('No official boot splash is defined for ' + image)
    argument = SPLASH[image]
    extra = argument.split()
    base = installed_command_line(command_line).split()
    if any(value.startswith('loglevel=') for value in extra):
        base = [value for value in base if not value.startswith('loglevel=')]
    root = Path(root)
    files = {
        MARKER: argument + '\n',
        KERNEL_CMDLINE: ' '.join(dict.fromkeys([*base, *extra])) + '\n',
    }
    if mkinitcpio:
        files[MKINITCPIO_DROPIN] = MKINITCPIO_SPLASH
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return {'image': image, 'splash_argument': argument, 'files': sorted(files)}


def require_plymouth(root, theme=None):
    """Fail the build when the distribution Plymouth or its default theme is missing."""
    root = Path(root)
    if not any((root / path).is_file() for path in ('usr/sbin/plymouthd', 'usr/bin/plymouthd')):
        raise ValueError('Plymouth is not installed in ' + str(root))
    if theme is not None and not (root / 'usr/share/plymouth/themes' / theme / (theme + '.plymouth')).is_file():
        raise ValueError('Plymouth theme is missing: ' + theme)
