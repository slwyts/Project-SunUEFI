#!/usr/bin/env python3
"""Build an offline Piano bundle with real FAT/ext4 tools; never access a device."""
import argparse
from collections import Counter
import gzip
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile

from make_kernel_initramfs import inspect_newc
from build_piano_ram_bootstrap import guest_resolve
from fdt import fdt_info
from prepare_boot_files import image_info, initramfs_info

ROOT = Path(__file__).resolve().parents[1]
MIB = 1024 * 1024
CLOCK_EPOCH = 'usr/lib/clock-epoch'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


class ToolError(subprocess.CalledProcessError):
    """CalledProcessError whose message includes the captured tool output."""

    def __str__(self):
        message = super().__str__()
        details = []
        for label, value in (('stderr', self.stderr), ('stdout', self.stdout)):
            if isinstance(value, bytes):
                value = value.decode('utf-8', 'replace')
            value = (value or '').strip()
            if value:
                details.append(f'{label}:\n{value}')
        return message + ('\n' + '\n'.join(details) if details else '')


def run(argv, **kwargs):
    try:
        return subprocess.run([str(x) for x in argv], check=True, capture_output=True, text=True, **kwargs)
    except subprocess.CalledProcessError as error:
        raise ToolError(error.returncode, error.cmd, error.stdout, error.stderr) from error


def record(path):
    data = json.loads(path.read_text()) if path.is_file() else {}
    require(isinstance(data, dict), 'Expected manifest object: ' + str(path))
    return data


def component(path, metadata, explicit, kind):
    require(path.is_file() and not path.is_symlink(), 'Expected regular component: ' + str(path))
    expected = metadata.get('files', {}).get(path.name, {}).get('sha256')
    entry = metadata.get(kind, {})
    expected = expected or (entry.get('sha256') if isinstance(entry, dict) else None) or metadata.get(kind + '_sha256')
    if explicit and expected:
        require(explicit == expected, 'Explicit hash disagrees with manifest: ' + path.name)
    expected = explicit or expected
    require(isinstance(expected, str) and re.fullmatch('[0-9a-f]{64}', expected), 'Missing component hash: ' + path.name)
    require(sha(path) == expected, 'Component hash mismatch: ' + path.name)
    return expected


def scan_root(root, release):
    """Inspect names/stat only for credentials; never open their contents."""
    require(root.is_dir() and not root.is_symlink(), 'Expected a clean rootfs directory')
    rows, links = {}, Counter()
    for path in [root, *sorted(root.rglob('*'))]:
        name = path.relative_to(root).as_posix()
        require(not any(c in name for c in '\n\r'), 'Unsupported rootfs filename')
        info = path.lstat()
        require(stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode), 'Special rootfs file: ' + name)
        if name.split('/')[0] in ('dev', 'proc', 'sys', 'run'):
            require(name in ('dev', 'proc', 'sys', 'run') and stat.S_ISDIR(info.st_mode), 'Runtime tree is not empty: ' + name)
        secret = '.ssh' in path.relative_to(root).parts or name.startswith('etc/ssh/ssh_host_')
        machine = name in ('etc/machine-id', 'var/lib/dbus/machine-id')
        identity = (guest_resolve(root, '/' + name, clamp_symlinks=True).lstat()
                    if machine and stat.S_ISLNK(info.st_mode) else info)
        require(not (secret or machine) or (stat.S_ISREG(identity.st_mode) and identity.st_size == 0) or stat.S_ISDIR(identity.st_mode),
                'Nonempty identity/SSH material: ' + name)
        if stat.S_ISLNK(info.st_mode):
            # Resolve chains in the guest namespace to catch escapes/loops.
            # Linux keeps '..' at / when resolving symlinks in the booted root.
            # Fedora GNOME Weather uses such a relative link; preserve it as
            # shipped, just like absolute links whose root is the guest.
            # Optional software can supply a link target after installation
            # (SteamOS libopenvr_api.so -> /opt/steamvr/...). tar and mke2fs
            # preserve the link itself; absence does not imply a host link.
            guest_resolve(root, '/' + name, clamp_symlinks=True)
        if stat.S_ISREG(info.st_mode):
            links[(info.st_dev, info.st_ino)] += 1
        rows[name] = info
    for name, info in rows.items():
        if stat.S_ISREG(info.st_mode):
            require(links[(info.st_dev, info.st_ino)] == info.st_nlink, 'Hardlink outside rootfs: ' + name)
    modules = guest_resolve(root, '/lib/modules')
    if not modules.is_dir():
        modules = guest_resolve(root, '/usr/lib/modules')
    require(modules.is_dir() and (modules / release).is_dir(), 'Rootfs kernel modules/release mismatch')
    return rows


def verify_uki(path, sections):
    """Read the produced PE sections, not a build receipt."""
    import pefile
    # systemd-boot loads the UKI through UEFI, not through SimpleInit.
    image_info(path, kernel=False, simpleinit_limit=False)
    pe = pefile.PE(str(path), fast_load=True)
    rows = {}
    try:
        for section in pe.sections:
            name = section.Name.rstrip(b'\0').decode('ascii')
            require(name not in rows, 'Duplicate UKI section: ' + name)
            size = section.Misc_VirtualSize
            data = section.get_data()[:size]
            require(len(data) == size, 'Truncated UKI section: ' + name)
            rows[name] = data
        for name, expected in sections.items():
            require(rows.get(name) == expected, 'UKI section mismatch: ' + name)
        return {name: {'bytes': len(rows[name]), 'sha256': hashlib.sha256(rows[name]).hexdigest()}
                for name in sections}
    finally:
        pe.close()


def build_uki(tool, stub, output, image, initrd, dtb, command_line, release, os_release, work):
    (work / 'cmdline').write_text(command_line)
    (work / 'os-release').write_bytes(os_release)
    run([sys.executable, tool, '--config=/dev/null', 'build', '--efi-arch=aa64',
         '--stub', stub, '--linux', image, '--initrd', initrd, '--devicetree', dtb,
         '--cmdline=@' + str(work / 'cmdline'), '--os-release=@' + str(work / 'os-release'),
         '--uname', release, '--no-sign-kernel', '--output', output])
    sections = {'.linux': image.read_bytes(), '.initrd': initrd.read_bytes(),
                '.dtb': dtb.read_bytes(), '.cmdline': command_line.encode(),
                '.osrel': os_release, '.uname': release.encode()}
    return verify_uki(output, sections)


def archive_root(root, target, epoch):
    clock = root / CLOCK_EPOCH
    if clock.is_file() and not clock.is_symlink():
        # --mtime is global in GNU tar. Append this one semantic timestamp
        # without that option rather than normalizing systemd's clock floor.
        with tempfile.TemporaryDirectory(dir=target.parent) as temporary:
            archive = Path(temporary) / 'root.tar'
            common = ['tar', '--numeric-owner', '--xattrs', '--acls', '--format=pax',
                      '--pax-option=delete=atime,delete=ctime', '-C', str(root)]
            run([*common, '--sort=name', '--mtime=@' + str(epoch),
                 '--exclude=./' + CLOCK_EPOCH, '-cf', archive, '.'])
            run([*common, '-rf', archive, './' + CLOCK_EPOCH])
            run(['zstd', '-q', '-T0', '-6', '-o', target, archive])
        return
    with tempfile.TemporaryFile() as errors:
        tar = subprocess.Popen(['tar', '--numeric-owner', '--xattrs', '--acls', '--sort=name', '--format=pax',
                                '--pax-option=delete=atime,delete=ctime', '--mtime=@' + str(epoch), '-C', str(root), '-cf', '-', '.'],
                               stdout=subprocess.PIPE, stderr=errors)
        try:
            subprocess.run(['zstd', '-q', '-T0', '-6', '-o', str(target)], stdin=tar.stdout, check=True)
            tar.stdout.close()
            require(tar.wait() == 0, 'tar failed; rootfs may have changed during packing')
        finally:
            if tar.poll() is None:
                tar.terminate()
                tar.wait()


def quote(name):
    path = '/' if name == '.' else '/' + name
    return '"' + path.replace('\\', '\\\\').replace('"', '\\"') + '"'


def xattr_equal(name, left, right):
    if name in ('system.posix_acl_access', 'system.posix_acl_default'):
        # POSIX ACL object/mask entries have no numeric identity. libext2fs
        # emits zero there, while the kernel exposes ACL_UNDEFINED_ID.
        def acl(data):
            require(len(data) >= 4 and (len(data) - 4) % 8 == 0 and data[:4] == b'\2\0\0\0', 'Invalid POSIX ACL format')
            return [(tag, perm, ident if tag in (2, 8) else None) for tag, perm, ident in struct.iter_unpack('<HHI', data[4:])]
        return acl(left) == acl(right)
    return left == right


def inode_mtime(name, info, epoch):
    if name == CLOCK_EPOCH and stat.S_ISREG(info.st_mode):
        timestamp = int(info.st_mtime)
        require(0 <= timestamp <= 0x7fffffff, 'Invalid systemd clock epoch timestamp')
        return timestamp
    return epoch


EXT4_BLOCK = 4096
# mke2fs stores symlink targets of at most 60 bytes inside the inode.
EXT4_INLINE_SYMLINK = 60
ROOT_SIZE_LIMIT_MIB = 65536


def rootfs_usage(root, rows):
    """Estimate the ext4 blocks and inodes that mke2fs -d needs for this tree."""
    block = EXT4_BLOCK
    seen = set()
    data = 0
    for name, info in rows.items():
        if stat.S_ISREG(info.st_mode):
            key = (info.st_dev, info.st_ino)
            if key in seen:
                continue
            seen.add(key)
            data += -(-info.st_size // block) * block
            try:
                attributes = os.listxattr(root / name, follow_symlinks=False)
            except OSError:
                attributes = []
            # Small xattrs, including SELinux labels, live inside the inode.
            # Larger ones take their own blocks; count them so the estimate stays high.
            extra = 0
            for attr in attributes:
                try:
                    extra += len(os.getxattr(root / name, attr, follow_symlinks=False))
                except OSError:
                    pass
            if extra > 128:
                data += -(-extra // block) * block
        elif stat.S_ISLNK(info.st_mode):
            if info.st_size > EXT4_INLINE_SYMLINK:
                data += -(-info.st_size // block) * block
        elif stat.S_ISDIR(info.st_mode):
            data += max(block, -(-info.st_size // block) * block)
    return data, len(rows)


def root_image_size_mib(root, rows, minimum):
    """Keep the requested size unless the rootfs no longer fits in it.

    The requested size stays the minimum, so images that already fit keep
    their current capacity. When the contents need more, size the image from
    the tree plus filesystem metadata and free space for first boot.
    """
    data, inodes = rootfs_usage(root, rows)
    # Journal, inode tables and bitmaps are a few percent; 8% plus 256 MiB is
    # deliberately above that. Directories on the host can be smaller than the
    # ext4 directories, so add one block per entry as well.
    metadata = data * 8 // 100 + 256 * MIB + inodes * EXT4_BLOCK
    fit = data + metadata
    # Default inode ratio is one inode per 16 KiB. Leave a margin so mke2fs
    # does not run out of inodes on trees with many small files.
    fit = max(fit, inodes * 16384 * 5 // 4)
    minimum_bytes = minimum * MIB
    if fit <= minimum_bytes:
        size = minimum
    else:
        headroom = max(1024 * MIB, data // 10)
        needed = fit + headroom
        mib = -(-needed // MIB)
        size = -(-mib // 1024) * 1024
        size = max(size, minimum)
    require(size <= ROOT_SIZE_LIMIT_MIB,
            f'Rootfs needs about {size} MiB, above the {ROOT_SIZE_LIMIT_MIB} MiB image limit')
    return size


def ext4(root, target, size, label, epoch, rows, work):
    """No mount: verify every inode's mode/owner/mtime and source xattrs."""
    owner = rows['.']
    command = ['mke2fs', '-q', '-t', 'ext4', '-F', '-L', label, '-E', f'root_owner={owner.st_uid}:{owner.st_gid}', '-d', root, target]
    minimum = size
    while True:
        with target.open('xb') as stream:
            stream.truncate(size * MIB)
        try:
            run(command, env={**os.environ, 'E2FSPROGS_FAKE_TIME': str(epoch)})
            break
        except subprocess.CalledProcessError as error:
            detail = error.stderr or ''
            if isinstance(detail, bytes):
                detail = detail.decode('utf-8', 'replace')
            # Only a full filesystem is retried. Any other mke2fs failure is
            # reported with its own output.
            if 'Could not allocate' not in detail:
                raise
            target.unlink()
            grown = root_image_size_mib(root, rows, minimum) if size == minimum else size + 1024
            grown = max(grown, size + 1024)
            require(grown <= ROOT_SIZE_LIMIT_MIB,
                    f'Rootfs does not fit in {size} MiB and needs more than the {ROOT_SIZE_LIMIT_MIB} MiB image limit\n{detail.strip()}')
            size = grown
    ext4.image_size_mib = size


    # debugfs does not reliably unescape embedded quotes in filenames. Use
    # inode references for these paths; directory listing names stay literal.
    inodes = {'.': 2}
    children = {}
    def inode_reference(name):
        parent = '.'
        for part in PurePosixPath(name).parts:
            child = part if parent == '.' else parent + '/' + part
            if child not in inodes:
                if parent not in children:
                    listing = run(['debugfs', '-R', f'ls -p <{inodes[parent]}>', target]).stdout
                    entries = {}
                    for line in listing.splitlines():
                        fields = line.split('/')
                        if len(fields) >= 8 and fields[1].isdigit():
                            entries[fields[5]] = int(fields[1])
                    children[parent] = entries
                require(part in children[parent], 'ext4 directory entry missing: ' + child)
                inodes[child] = children[parent][part]
            parent = child
        return f'<{inodes[parent]}>'
    references = {n: inode_reference(n) if any(c in n for c in '"\\') else quote(n) for n in rows}
    script = work / 'inode-checks'
    script.write_text(f'set_inode_field "/" mode 0{owner.st_mode:o}\n' + ''.join(f'set_inode_field {references[n]} mtime @{inode_mtime(n, info, epoch)}\nset_inode_field {references[n]} ctime @{epoch}\nstat {references[n]}\n' for n, info in rows.items()))
    output = run(['debugfs', '-w', '-f', script, target]).stdout
    sections = re.split(r'debugfs:\s+stat ', output)[1:]
    require(len(sections) == len(rows), 'ext4 inode checks incomplete')
    for (name, info), text in zip(rows.items(), sections):
        mode = re.search(r'Mode:\s+([0-7]+)', text)
        owner = re.search(r'User:\s*(\d+)\s+Group:\s*(\d+)', text)
        mtime = re.search(r'mtime:\s+0x([0-9a-f]+)', text)
        ctime = re.search(r'ctime:\s+0x([0-9a-f]+)', text)
        require(mode and owner and mtime and int(mode[1], 8) == stat.S_IMODE(info.st_mode)
                and ctime and tuple(map(int, owner.groups())) == (info.st_uid, info.st_gid)
                and int(mtime[1], 16) == inode_mtime(name, info, epoch)
                and int(ctime[1], 16) == epoch,
                'ext4 metadata mismatch: ' + name)
        for attr in os.listxattr(root / name, follow_symlinks=False):
            require(re.fullmatch('[A-Za-z0-9_.-]+', attr), 'Unsupported xattr name')
            saved = work / 'xattr-value'
            saved.unlink(missing_ok=True)
            run(['debugfs', '-R', f'ea_get -f "{saved}" {references[name]} {attr}', target])
            require(saved.is_file() and xattr_equal(attr, saved.read_bytes(), os.getxattr(root / name, attr, follow_symlinks=False)), 'ext4 xattr/ACL mismatch: ' + name)


def package(args):
    uefi, kernel, initrd, root = [Path(getattr(args, n)).absolute() for n in ('uefi', 'kernel', 'initramfs', 'rootfs')]
    require(not root.is_symlink(), 'Rootfs must not be a host symlink')
    require(not args.output.is_symlink(), 'Output must not be a host symlink')
    root, output = root.resolve(), args.output.resolve()
    require(not output.exists() and not output.is_relative_to(root), 'Output must be fresh and outside rootfs')
    require(64 <= args.esp_size_mib <= 2048 and (args.root_size_mib is None or 64 <= args.root_size_mib <= 65536), 'Invalid image capacity')
    require(0 <= args.epoch <= 0x7fffffff, 'Invalid SOURCE_DATE_EPOCH')
    # Qt treats an exact zero file timestamp as invalid. SDDM then skips all
    # configuration files on a fresh image. Keep deterministic, positive times.
    args.epoch = max(1, args.epoch)
    require(re.fullmatch('LABEL=[A-Za-z0-9_-]{1,16}', args.root_selector), 'Portable bundle requires a filesystem LABEL root selector')
    kernel_meta = record(kernel / 'manifest.json')
    initrd_meta = record(initrd.parent / 'manifest.json')
    image = kernel / 'Image'
    dtb = kernel / 'board.dtb'
    hashes = [
        component(uefi, record(uefi.parent / 'manifest.json'), args.uefi_sha256, 'uefi'),
        component(image, kernel_meta, args.kernel_sha256, 'image'),
        component(dtb, kernel_meta, None, 'dtb'),
        component(initrd, initrd_meta, args.initramfs_sha256, 'initramfs'),
    ]
    require(kernel_meta.get('source_dirty') is not True and kernel_meta.get('source_clean') is not False
            and not any(word in kernel_meta.get('status', '').upper() for word in ('FAILED', 'INCOMPLETE')), 'Kernel manifest is not a completed clean build')
    release = args.kernel_release or kernel_meta.get('kernel_release')
    require(isinstance(release, str) and re.fullmatch('[A-Za-z0-9._+-]{1,128}', release), 'Missing/invalid kernel release')
    for meta in (kernel_meta, initrd_meta):
        require(not meta.get('kernel_release') or meta['kernel_release'] == release, 'Component kernel release mismatch')
    require(args.rootfs_manifest is None or args.rootfs_manifest.is_file(), 'Rootfs manifest does not exist')
    root_meta = record(args.rootfs_manifest or root.parent / 'manifest.json')
    require(not root_meta.get('kernel_release') or root_meta['kernel_release'] == release, 'Rootfs manifest release mismatch')
    for meta in (kernel_meta, initrd_meta, root_meta):
        policy = meta.get('root_policy') or meta.get('root_selector')
        require(not policy or policy == args.root_selector, 'Component root selector mismatch')
    for meta in (initrd_meta, root_meta):
        if meta.get('kernel_manifest_sha256'):
            require(sha(kernel / 'manifest.json') == meta['kernel_manifest_sha256'], 'Component refers to another kernel manifest')
        if meta.get('kernel_commit'):
            require(meta['kernel_commit'] == kernel_meta.get('source_commit'), 'Rootfs kernel commit mismatch')
    command_line = kernel_meta.get('command_line', '')
    tokens = command_line.split()
    roots = [v.split('=', 1)[1] for v in tokens if v.startswith(('root=', 'piano.root='))]
    require(roots == [args.root_selector], 'Kernel command line selects another root')
    require(command_line == ' '.join(tokens) and command_line.isascii() and
            len(command_line.encode()) < 2048 and 'rdinit=/pianoinit' in tokens,
            'Boot arguments must include the product initramfs and fit the kernel command line')
    if kernel_meta.get('config_sha256'):
        require(sha(kernel / 'config') == kernel_meta['config_sha256'], 'Kernel config hash mismatch')
        from build_piano_full_kernel import config_values
        values = config_values((kernel / 'config').read_text())
        require(values.get('CONFIG_CMDLINE', '""') == '""' and
                values.get('CONFIG_CMDLINE_FORCE', 'n') == 'n',
                'Product kernel must accept boot arguments without embedded defaults')
    require(uefi.read_bytes()[:8] == b'ANDROID!', 'UEFI must be an Android boot container')
    image_info(image, simpleinit_limit=False)
    fdt_info(dtb)
    initramfs_info(initrd)
    with gzip.open(initrd, 'rb') as stream:
        ram = stream.read(128 * MIB + 1)
    require(len(ram) <= 128 * MIB, 'Initramfs exceeds the bounded bootstrap budget')
    entries = inspect_newc(ram)
    embedded = {r['name']: r['data'] for r in entries}
    require('init' in embedded or 'pianoinit' in embedded, 'Initramfs has no init')
    if 'etc/piano/kernel-release' in embedded:
        require(embedded['etc/piano/kernel-release'].decode().strip() == release, 'Initramfs embedded release mismatch')
    require(all(n.split('/')[2] == release for n in embedded if n.startswith('lib/modules/') and len(n.split('/')) > 2), 'Initramfs module release mismatch')
    rows = scan_root(root, release)
    stub = (Path(args.stub).absolute() if getattr(args, 'stub', None) else
            guest_resolve(root, '/usr/lib/systemd/boot/efi/linuxaa64.efi.stub'))
    systemd_boot = (Path(args.systemd_boot).absolute() if getattr(args, 'systemd_boot', None) else
                    guest_resolve(root, '/usr/lib/systemd/boot/efi/systemd-bootaa64.efi'))
    layout = getattr(args, 'boot_layout', 'bls')
    ukify = Path(args.ukify).absolute()
    if layout == 'uki':
        require(ukify.is_file(), 'Install systemd-ukify or pass --ukify')
    efi_sources = {}
    efi_inputs = [('systemd_boot', systemd_boot)]
    if layout == 'uki':
        efi_inputs.insert(0, ('stub', stub))
    for name, source in efi_inputs:
        require(source.is_file() and not source.is_symlink(), 'Expected regular EFI application: ' + str(source))
        info = image_info(source, kernel=False, simpleinit_limit=False)
        efi_sources[name] = {'source': str(source), 'bytes': info['bytes'], 'sha256': info['sha256']}
    esp_only = getattr(args, 'esp_only', False)
    build_root = bool(args.root_size_mib) and not esp_only
    build_archive = not esp_only and (not args.root_size_mib or args.root_archive)
    tools = ['mkfs.vfat', 'mcopy']
    if build_archive:
        tools += ['tar', 'zstd']
    if build_root:
        tools += ['mke2fs', 'debugfs']
    require(all(shutil.which(t) for t in tools), 'Missing host tools: ' + ', '.join(t for t in tools if not shutil.which(t)))
    output.mkdir(parents=True)
    incomplete = output / '.incomplete'
    incomplete.write_text('Packaging has not completed.\n')
    work = output / '.work'
    work.mkdir()
    sources = (uefi, image, dtb, initrd)
    names = ('SunUEFI-piano.img', 'Image', 'board.dtb', 'initramfs')
    for source, name, expected in zip(sources, names, hashes):
        shutil.copyfile(source, work / name)
        require(sha(work / name) == expected, 'Source changed while copying: ' + name)
    for name, source in efi_inputs:
        filename = 'linuxaa64.efi.stub' if name == 'stub' else 'systemd-bootaa64.efi'
        shutil.copyfile(source, work / filename)
        require(sha(work / filename) == efi_sources[name]['sha256'], 'Source changed while copying: ' + filename)
    # Omit the sort key from the shared entry so distro-managed entries take priority.
    os_release = b'PRETTY_NAME="Linux"\n'
    loader_config = work / 'loader.conf'
    loader_config.write_text('timeout 3\nconsole-mode keep\n')
    uki_sections = None
    if layout == 'uki':
        uki_name = 'linux-' + release + '.efi'
        uki = work / uki_name
        uki_sections = build_uki(ukify, work / 'linuxaa64.efi.stub', uki, work / 'Image',
                                work / 'initramfs', work / 'board.dtb', command_line,
                                release, os_release, work)
        esp_files = {'/EFI/Linux/' + uki_name: uki}
    else:
        entry = work / 'linux.conf'
        base = '/linux/' + release
        entry.write_text('title Linux\nversion ' + release + '\n'
                         'linux ' + base + '/linux\ninitrd ' + base + '/initrd\n'
                         'devicetree ' + base + '/board.dtb\noptions ' + command_line + '\n')
        esp_files = {base + '/linux': work / 'Image', base + '/initrd': work / 'initramfs',
                     base + '/board.dtb': work / 'board.dtb',
                     '/loader/entries/linux-' + release + '.conf': entry}
    esp_files.update({'/EFI/systemd/systemd-bootaa64.efi': work / 'systemd-bootaa64.efi',
                 '/EFI/BOOT/BOOTAA64.EFI': work / 'systemd-bootaa64.efi',
                 '/loader/loader.conf': loader_config})
    for path in esp_files.values():
        os.utime(path, (max(args.epoch, 315532800),) * 2)  # FAT dates start in 1980.
    esp = output / 'esp.img'
    require(sum(path.stat().st_size for path in esp_files.values()) + 2 * MIB < args.esp_size_mib * MIB, 'Payload exceeds ESP capacity')
    with esp.open('xb') as stream:
        stream.truncate(args.esp_size_mib * MIB)
    # Piano UFS exposes 4 KiB logical sectors; Linux rejects a smaller BPB
    # sector size even when firmware can read the filesystem.
    run(['mkfs.vfat', '--invariant', '-S', '4096', '-F', '32', '-n', 'SUNUEFI_ESP', esp])
    esp_tree = work / 'esp-tree'
    for destination, path in esp_files.items():
        target = esp_tree / destination.lstrip('/')
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    for path in [*esp_tree.rglob('*'), esp_tree]:
        os.utime(path, (max(args.epoch, 315532800),) * 2)
    # Copy the directory tree with preserved times too. mmd stamps directories
    # with wall-clock time, making otherwise identical product ESPs differ.
    for directory in sorted(esp_tree.iterdir()):
        run(['mcopy', '-s', '-m', '-i', esp, directory, '::/'])
    for destination, path in esp_files.items():
        verify = work / ('readback-' + destination.lstrip('/').replace('/', '-'))
        run(['mcopy', '-i', esp, '::' + destination, verify])
        require(sha(verify) == sha(path), 'ESP file readback differs: ' + path.name)
    if build_archive:
        archive_root(root, output / 'root.tar.zst', args.epoch)
    if build_root:
        ext4(root, output / 'root.ext4.img', args.root_size_mib, args.root_selector.split('=', 1)[1], args.epoch, rows, work)
        root_size_mib = ext4.image_size_mib
    require({n: (s.st_mode, s.st_uid, s.st_gid, s.st_size, s.st_mtime_ns, s.st_ctime_ns) for n, s in rows.items()} ==
            {n: (s.st_mode, s.st_uid, s.st_gid, s.st_size, s.st_mtime_ns, s.st_ctime_ns) for n, s in scan_root(root, release).items()}, 'Rootfs changed while packaging')
    shutil.move(work / names[0], output / names[0])
    result = {'schema_version': 1, 'status': 'HOST_BUILT_NOT_DEVICE_READY', 'kernel_release': release, 'root_policy': args.root_selector,
              'command_line': command_line,
              'epoch': args.epoch, 'boot_layout': layout,
              'uki': {'sections': uki_sections, 'ukify_sha256': sha(ukify),
                      'stub_sha256': sha(stub)} if layout == 'uki' else None,
              'device_operation_performed': False, 'device_ready': False,
              'components': {**{name: {'sha256': value} for name, value in zip(('uefi', 'kernel', 'dtb', 'initramfs'), hashes)}, **efi_sources},
              'kernel_manifest_sha256': sha(kernel / 'manifest.json') if (kernel / 'manifest.json').is_file() else None,
              'partitions': {'esp': {'partlabel': 'sunuefi_esp', 'label': 'SUNUEFI_ESP', 'sector_bytes': 4096, 'capacity_bytes': esp.stat().st_size},
                             'root': {'partlabel': 'sunuefi_root', 'label': args.root_selector.split('=', 1)[1], 'capacity_bytes': root_size_mib * MIB if build_root else None}},
              'esp_files': list(esp_files),
              'metadata': {'archive': 'numeric uid/gid, modes, symlinks, hardlinks, xattrs and ACLs; mtime normalized except /usr/lib/clock-epoch' if build_archive else None,
                           'ext4': 'all inode uid/gid/mode/mtime and source xattrs/ACLs checked; ctime normalized; sparse source allocation not preserved' if build_root else None},
              'files': {}}
    if CLOCK_EPOCH in rows and stat.S_ISREG(rows[CLOCK_EPOCH].st_mode):
        result['clock_epoch'] = {'path': '/' + CLOCK_EPOCH,
                                 'mtime': inode_mtime(CLOCK_EPOCH, rows[CLOCK_EPOCH], args.epoch)}
    shutil.rmtree(work)
    for path in sorted(output.iterdir()):
        if path.name == '.incomplete':
            continue
        result['files'][path.name] = {'bytes': path.stat().st_size, 'sha256': sha(path), 'format': 'raw-fat32' if path == esp else 'raw-ext4' if path.name == 'root.ext4.img' else 'tar-zstd' if path.name == 'root.tar.zst' else 'android-boot', 'expanded_bytes': path.stat().st_size}
    manifest = output / 'manifest.json'
    manifest.write_text(json.dumps(result, indent=2) + '\n')
    (output / 'SHA256SUMS').write_text(''.join(f'{sha(p)}  {p.name}\n' for p in sorted(output.iterdir()) if p.name not in ('.incomplete', 'SHA256SUMS')))
    incomplete.unlink()
    return result


def parser():
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ('uefi', 'kernel', 'initramfs', 'rootfs', 'output'):
        ap.add_argument('--' + name, type=Path, required=True)
    for name in ('uefi', 'kernel', 'initramfs'):
        ap.add_argument('--' + name + '-sha256')
    ap.add_argument('--kernel-release')
    ap.add_argument('--boot-layout', choices=('bls', 'uki'), default='bls',
                    help='Standard split kernel/initramfs entries (default), or unified kernel images')
    ap.add_argument('--rootfs-manifest', type=Path)
    ap.add_argument('--stub', type=Path,
                    help='ARM64 systemd EFI stub (default: from rootfs)')
    ap.add_argument('--systemd-boot', type=Path,
                    help='ARM64 systemd-boot EFI application (default: from rootfs)')
    ap.add_argument('--ukify', type=Path, default=Path('/usr/lib/systemd/ukify'),
                    help='systemd ukify build tool')
    ap.add_argument('--root-selector', default='LABEL=PIANOROOT')
    ap.add_argument('--esp-size-mib', type=int, default=512)
    ap.add_argument('--esp-only', action='store_true', help='Export the startup images without rebuilding a root image or archive')
    ap.add_argument('--root-size-mib', type=int)
    ap.add_argument('--root-archive', action='store_true',
                    help='Also export root.tar.zst when building a root.ext4.img')
    epoch = os.environ.get('SOURCE_DATE_EPOCH')
    if epoch is None:
        epoch = subprocess.check_output(
            ['git', '-C', ROOT, 'show', '-s', '--format=%ct', 'HEAD'], text=True).strip()
    ap.add_argument('--epoch', type=int, default=int(epoch))
    return ap


if __name__ == '__main__':
    try:
        manifest = package(parser().parse_args())
        print(json.dumps({'status': manifest['status'], 'files': manifest['files']}, indent=2))
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        raise SystemExit(str(error))
