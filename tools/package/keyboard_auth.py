"""Build and verify the Xiaomi-generic Nanosic keyboard MiAuth userspace packages."""
import argparse
from datetime import datetime, timezone
from email.utils import format_datetime
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / 'tools') not in sys.path:
    sys.path.insert(0, str(ROOT / 'tools'))

from build.cache import atomic_json, sha, source_identity
from build_piano_ram_bootstrap import guest_resolve
from build_piano_runtime_helpers import verify_elf
from package.archive import debian_identity, pacman_identity, rpm_extract_tar_bytes, rpm_identity
import package_bsp


NAME = 'xiaomi-keyboard-auth'
DESCRIPTION = 'Xiaomi Nanosic magnetic keyboard MiAuth service over Linux QTEE'
MAINTAINER = 'Project SunUEFI <slwyts@tuta.io>'
URL = 'https://github.com/slwyts/Project-SunUEFI'
UNIT = 'xiaomi-keyboard-auth.service'
BINARY_PATH = 'usr/libexec/xiaomi-keyboard-auth'
LICENSE_PATH = 'usr/share/licenses/xiaomi-keyboard-auth/LICENSE-BSD-3-Clause'
COPYRIGHT = 'usr/share/doc/xiaomi-keyboard-auth/copyright'
OUTPUT = ROOT / 'artifacts/packages/keyboard-auth'
FORMATS = {
    'debian': (debian_identity, 'arm64'),
    'pacman': (pacman_identity, 'aarch64'),
    'rpm': (rpm_identity, 'aarch64'),
}
RUNTIME_PATHS = {BINARY_PATH, LICENSE_PATH}


def policy():
    return json.loads((ROOT / 'config/release.json').read_text())['keyboard_auth_package']


def cache_digest():
    inputs = source_identity(ROOT, (
        'tools/package/keyboard_auth.py', 'tools/build/cache.py',
        'tools/package/archive.py', 'tools/package_bsp.py',
        'linux/userspace/keyboard-auth', 'linux/bsp/optional/keyboard-auth',
    ))
    manifest = json.loads((ROOT / 'linux/bsp/manifest.json').read_text())
    inputs['keyboard_auth_configuration'] = [
        row for row in manifest['files'] if row['group'] == 'keyboard-auth'
    ]
    image_id = os.environ.get('SUNUEFI_BUILD_ENVIRONMENT_ID')
    if not image_id:
        image_id = hashlib.sha256(subprocess.check_output(['dpkg-query', '-W'])).hexdigest()
    record = {
        'policy': policy(), 'inputs': inputs, 'architecture': platform.machine(),
        'builder': image_id, 'workspace': os.environ.get('SUNUEFI_CACHE_WORKSPACE', str(ROOT)),
    }
    return hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()


def filename(package_format, version):
    if package_format == 'debian':
        return f'{NAME}_{version}_arm64.deb'
    if package_format == 'rpm':
        return f'{NAME}-{version}.aarch64.rpm'
    return f'{NAME}-{version}-aarch64.pkg.tar.zst'


def configuration():
    _, rows = package_bsp.payload(['keyboard-auth'])
    return {row['path']: (data, int(row['mode'], 8)) for row, data in rows
            if row['group'] == 'keyboard-auth'}


def package_contents(build, files):
    if set(files) != RUNTIME_PATHS:
        raise ValueError('Keyboard auth package requires the complete build output')
    build = build.resolve()
    contents = configuration()
    for name, item in sorted(files.items()):
        relative = Path(item['file'])
        source = build / relative
        if (relative.is_absolute() or '..' in relative.parts or
                not source.resolve().is_relative_to(build) or
                source.is_symlink() or not source.is_file()):
            raise ValueError('Invalid keyboard auth build file: ' + name)
        mode = 0o644 if name.startswith('usr/share/licenses/') else 0o755
        data = source.read_bytes()
        if ((len(data), package_bsp.sha(data), item['mode']) !=
                (item['bytes'], item['sha256'], mode)):
            raise ValueError('Keyboard auth build file differs from manifest: ' + name)
        if mode == 0o755:
            verify_elf(source)
        contents[name] = (data, mode)
    license_text = contents[LICENSE_PATH][0].strip()
    contents[COPYRIGHT] = (f'Source: {URL}\n\n'.encode() + license_text + b'\n', 0o644)
    return contents


def stage(tree, contents):
    tree.mkdir(parents=True)
    for name, (data, mode) in contents.items():
        destination = tree / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
        destination.chmod(mode)
    for directory in (tree, *[path for path in tree.rglob('*') if path.is_dir()]):
        directory.chmod(0o755)


def debian_preinst(paths):
    quoted = ' '.join(shlex.quote('/' + name) for name in sorted(paths))
    return (
        '#!/bin/sh\nset -eu\n'
        f'for path in {quoted}; do\n'
        '  if [ -e "$path" ] || [ -L "$path" ]; then\n'
        '    owner=$(dpkg-query --search "$path" 2>/dev/null || true)\n'
        f'    case "$owner" in "{NAME}: $path"|"{NAME}:arm64: $path") ;;\n'
        '      *) printf "%s\\n" "Keyboard auth file already exists: $path ($owner)" >&2\n'
        '         exit 1 ;;\n'
        '    esac\n'
        '  fi\n'
        'done\n'
    )


def debian(work, contents, version, epoch, env):
    source = work / 'debian'
    tree = source / NAME
    stage(tree, contents)
    (source / 'control').write_text(
        f'Source: {NAME}\nSection: utils\nPriority: optional\nMaintainer: {MAINTAINER}\n'
        'Build-Depends: debhelper-compat (= 13)\nRules-Requires-Root: no\n'
        f'Homepage: {URL}\n\n'
        f'Package: {NAME}\nArchitecture: arm64\n'
        'Depends: ${misc:Depends}, init-system-helpers, systemd, udev\n'
        f'Description: {DESCRIPTION}\n'
        ' Authenticates Xiaomi Nanosic WN8030 magnetic keyboards using the device\n'
        ' TrustZone devauth TA over the standard Linux /dev/tee0 interface.\n')
    (source / 'changelog').write_text(
        f'{NAME} ({version}) unstable; urgency=medium\n\n'
        '  * Package the Xiaomi Nanosic keyboard MiAuth daemon.\n\n'
        f' -- {MAINTAINER}  {format_datetime(datetime.fromtimestamp(epoch, timezone.utc))}\n')
    preinst = source / (NAME + '.preinst')
    preinst.write_text(debian_preinst(contents))
    preinst.chmod(0o755)
    env = {**env, 'DEB_HOST_ARCH': 'arm64', 'DEB_RULES_REQUIRES_ROOT': 'no'}
    for command in (['dh_installsystemd', '-p' + NAME, UNIT],
                    ['dh_installdeb', '-p' + NAME],
                    ['dh_gencontrol', '-p' + NAME]):
        subprocess.run(command, cwd=work, env=env, check=True)
    archive = work / f'{NAME}_{version}_arm64.deb'
    subprocess.run(['dpkg-deb', '--root-owner-group', '--build', tree, archive],
                   env=env, check=True)
    return archive


def pacman(work, contents, version, revision, epoch, env):
    payload = work / 'payload.tar'
    with tarfile.open(payload, 'w') as archive:
        for name, (data, mode) in sorted(contents.items()):
            member = tarfile.TarInfo(name)
            member.size, member.mode, member.mtime = len(data), mode, epoch
            member.uname = member.gname = 'root'
            archive.addfile(member, io.BytesIO(data))
    recipe = work / 'PKGBUILD'
    recipe.write_text(
        f'pkgname={NAME}\npkgver={version}\npkgrel={revision}\n'
        f'pkgdesc={shlex.quote(DESCRIPTION)}\nurl={shlex.quote(URL)}\n'
        'arch=(aarch64)\nlicense=(BSD-3-Clause)\n'
        'depends=(systemd)\n'
        'options=(!strip !debug)\nsource=(payload.tar)\nnoextract=(payload.tar)\n'
        f'sha256sums=({sha(payload)})\n'
        'package() { bsdtar --no-same-owner -xf "$srcdir/payload.tar" -C "$pkgdir"; }\n')
    config = work / 'makepkg.conf'
    config.write_text('. /etc/makepkg.conf\nCARCH=aarch64\n')
    command = ['makepkg', '--noconfirm', '--nodeps', '--config', config]
    if account := package_bsp.pacman_builder_account():
        for path in (work, payload, recipe, config):
            shutil.chown(path, account.pw_uid, account.pw_gid)
        command = ['runuser', '-u', account.pw_name, '--', *command]
    env = {**env, 'PACKAGER': MAINTAINER, 'PKGEXT': '.pkg.tar.zst',
           **{name: str(work) for name in ('BUILDDIR', 'SRCDEST', 'PKGDEST', 'LOGDEST')}}
    subprocess.run(command, cwd=work, env=env, check=True)
    return work / f'{NAME}-{version}-{revision}-aarch64.pkg.tar.zst'


def rpm_archive(work, contents, version, revision, epoch, env):
    from package.rpm_builder import build_rpm

    tree = work / 'rpm-tree'
    stage(tree, contents)
    return build_rpm(
        work, tree,
        name=NAME,
        version=version,
        release=revision,
        arch='aarch64',
        summary=DESCRIPTION,
        license_id='BSD-3-Clause',
        url=URL,
        requires=('systemd', 'systemd-udev'),
        post=(
            'if [ -d /run/systemd/system ]; then\n'
            '  systemctl --system daemon-reload >/dev/null 2>&1 || true\n'
            'fi\n'
        ),
        source_date_epoch=epoch,
        env=env,
    )


def archive_contents(package_format, archive):
    if package_format == 'rpm':
        data = rpm_extract_tar_bytes(archive)
    else:
        data = subprocess.check_output(['dpkg-deb', '--fsys-tarfile', archive]
                                       if package_format == 'debian' else ['zstd', '-dq', '-c', archive])
    result = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:') as members:
        for member in members:
            name = member.name.removeprefix('./')
            if member.isdir() or (package_format == 'pacman' and
                                  name in ('.PKGINFO', '.BUILDINFO', '.MTREE')):
                continue
            if not member.isfile() or member.uid or member.gid or name in result:
                raise ValueError(f'Invalid keyboard auth package payload: {member.name}')
            result[name] = (members.extractfile(member).read(), member.mode)
    return result


def build_package(package_format, output, recipe, build, files, *, version, revision, epoch):
    if package_format not in FORMATS:
        raise ValueError('Use Debian, pacman or rpm keyboard auth packaging')
    if (not re.fullmatch(r'[0-9][0-9A-Za-z.+]*', version) or
            not re.fullmatch(r'[1-9][0-9]*(?:\.[0-9]+)?', revision) or
            type(epoch) is not int or epoch < 0):
        raise ValueError('Invalid keyboard auth package version')
    output, recipe, build = map(Path, (output, recipe, build))
    if recipe.is_symlink() or recipe.exists() or output.resolve().is_relative_to(recipe.resolve()):
        raise ValueError('Use a fresh recipe directory outside the keyboard auth package output')
    identity, arch = FORMATS[package_format]
    full_version = f'{version}-{revision}'
    destination = output / filename(package_format, full_version)
    if destination.exists() or destination.is_symlink():
        raise ValueError('Keyboard auth package already exists: ' + str(destination))
    contents = package_contents(build, files)
    env = {**os.environ, 'SOURCE_DATE_EPOCH': str(epoch), 'LC_ALL': 'C', 'TZ': 'UTC'}
    recipe.mkdir(parents=True)
    try:
        if package_format == 'debian':
            archive = debian(recipe.resolve(), contents, full_version, epoch, env)
        elif package_format == 'rpm':
            archive = rpm_archive(recipe.resolve(), contents, version, revision, epoch, env)
        else:
            archive = pacman(recipe.resolve(), contents, version, revision, epoch, env)
        if (archive.is_symlink() or identity(archive) != (NAME, full_version, arch) or
                archive_contents(package_format, archive) != contents):
            raise ValueError('Native keyboard auth archive differs from the verified payload')
        output.mkdir(parents=True, exist_ok=True)
        with archive.open('rb') as source, destination.open('xb') as target:
            shutil.copyfileobj(source, target)
    finally:
        shutil.rmtree(recipe)
    return destination, NAME, full_version


def shared_package(package_format, directory=None, *, digest=None):
    directory = OUTPUT / package_format if directory is None else Path(directory)
    receipt = directory / 'manifest.json'
    if directory.is_symlink() or receipt.is_symlink():
        raise ValueError('Keyboard auth package cache must not contain symlinks')
    record = json.loads(receipt.read_text())
    settings = policy()
    version = settings['version'] + '-' + settings['revision']
    read_identity, arch = FORMATS[package_format]
    metadata = record['package']
    archive = directory / filename(package_format, version)
    if (record.get('schema_version') != 1 or record.get('build') != (digest or cache_digest()) or
            (metadata['name'], metadata['version'], metadata['architecture']) != (NAME, version, arch) or
            archive.is_symlink() or not archive.is_file() or sha(archive) != metadata['sha256'] or
            read_identity(archive) != (NAME, version, arch)):
        raise ValueError('Keyboard auth package cache differs from current build: ' + str(directory))
    return archive, metadata


def compile_userspace(work, epoch):
    work = Path(work).resolve()
    source = work / 'source'
    built = work / 'bin'
    shutil.copytree(ROOT / 'linux/userspace/keyboard-auth', source)
    native = platform.machine() in ('aarch64', 'arm64')
    cc = 'cc' if native else 'aarch64-linux-gnu-gcc'
    emulator = None if native else shutil.which('qemu-aarch64') or shutil.which('qemu-aarch64-static')
    if not native and not emulator:
        raise ValueError('Cross-building xiaomi-keyboard-auth requires qemu-aarch64')
    env = {**os.environ, 'SOURCE_DATE_EPOCH': str(epoch), 'LC_ALL': 'C', 'TZ': 'UTC'}
    subprocess.run([
        'make', '-C', str(source), 'OUT=' + str(built),
        'CC=' + cc, 'CFLAGS=-O2 -Wall -Wextra -Werror',
        'LDFLAGS=-static',
    ], env=env, check=True)
    binary = built / 'xiaomi-keyboard-auth'
    row = verify_elf(binary)
    check = ([str(emulator)] if emulator else []) + [str(binary), '--help']
    subprocess.run(check, env=env, check=True, timeout=10, stdout=subprocess.DEVNULL)
    row.update(file=str(binary.relative_to(work)), mode=0o755)
    license_file = source / 'LICENSE-BSD-3-Clause.txt'
    return {
        BINARY_PATH: row,
        LICENSE_PATH: {
            'file': str(license_file.relative_to(work)), 'mode': 0o644,
            'bytes': license_file.stat().st_size, 'sha256': sha(license_file),
        },
    }


def ensure_packages(formats, *, verify_only=False):
    work = ROOT / 'build/keyboard-auth-package'
    work.mkdir(parents=True, exist_ok=True)
    with (work / 'build.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        digest, settings = cache_digest(), policy()
        results, missing = {}, []
        for package_format in formats:
            try:
                results[package_format] = shared_package(package_format, digest=digest)
            except (FileNotFoundError, KeyError, ValueError):
                if verify_only:
                    raise
                missing.append(package_format)
        if not missing:
            return results
        build = work / 'userspace'
        if build.exists():
            shutil.rmtree(build)
        epoch = settings['source_date_epoch']
        files = compile_userspace(build, epoch)
        if OUTPUT.is_symlink():
            raise ValueError('Use a regular keyboard auth package output directory')
        OUTPUT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='keyboard-auth-', dir=OUTPUT) as temporary:
            for package_format in missing:
                stage_dir = Path(temporary) / package_format
                archive, name, version = build_package(
                    package_format, stage_dir, work / ('recipe-' + package_format), build, files,
                    version=settings['version'], revision=settings['revision'], epoch=epoch)
                record = {'name': name, 'version': version,
                          'architecture': FORMATS[package_format][1], 'sha256': sha(archive)}
                atomic_json(stage_dir / 'manifest.json',
                            {'schema_version': 1, 'build': digest, 'package': record})
                shared_package(package_format, stage_dir, digest=digest)
            if cache_digest() != digest:
                raise ValueError('Keyboard auth package inputs changed while building')
            for package_format in missing:
                destination = OUTPUT / package_format
                if destination.is_symlink():
                    raise ValueError('Use a regular package directory: ' + str(destination))
                if destination.exists():
                    shutil.rmtree(destination)
                (Path(temporary) / package_format).rename(destination)
                results[package_format] = shared_package(package_format, digest=digest)
        return results


def ensure(package_format):
    return ensure_packages((package_format,))[package_format]


def verify_installed(root, package_format, archive):
    if package_format == 'debian':
        arguments = ('dpkg-query', '-L', NAME)
    elif package_format == 'rpm':
        arguments = ('rpm', '-ql', NAME)
    else:
        arguments = ('pacman', '-Qlq', NAME)
    owned = set(subprocess.check_output(['chroot', root, *arguments], text=True).splitlines())
    for name, (data, mode) in archive_contents(package_format, archive).items():
        relative = Path(name)
        path = guest_resolve(root, relative.parent.as_posix()) / relative.name
        if '/' + name not in owned or path.is_symlink() or not path.is_file():
            raise ValueError(f'{NAME} does not own /{name} in the product root')
        if not name.startswith('etc/') and (path.read_bytes() != data or
                                            stat.S_IMODE(path.stat().st_mode) != mode):
            raise ValueError('Packaged keyboard auth file was overwritten: /' + name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--format', choices=(*FORMATS, 'both', 'all'), default='all')
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--cache-key', action='store_true')
    action.add_argument('--verify', action='store_true')
    args = parser.parse_args()
    if args.cache_key:
        print('keyboard-auth-packages-v2-' + cache_digest())
        return
    formats = ('debian', 'pacman') if args.format == 'both' else (
        tuple(FORMATS) if args.format == 'all' else (args.format,))
    results = ensure_packages(formats, verify_only=args.verify)
    print(json.dumps({fmt: metadata for fmt, (_, metadata) in results.items()}, indent=2))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        raise SystemExit(str(error))
