#!/usr/bin/env python3
"""Build shared FFmpeg BSP patches as native SteamOS or Arch packages.

Preserve the target's codec configuration and library ABI. SteamOS FFmpeg 8
and Debian/Nyarch FFmpeg 9 share the same stateful decoder and encoder fixes.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys

import prepare_ffmpeg_source as source
from build_nyarch_apps import guest_environment
from build_release_rootfs import build_resolver
from build import overlay_release
from desktop import package_build
from package.archive import pacman_identity

ROOT = Path(__file__).resolve().parents[1]


LEGACY_8 = ROOT / 'linux/bsp/patches/ffmpeg/series-8.json'
SERIES = ROOT / 'patches/ffmpeg'
UPSTREAM = re.compile(r'[0-9]+(?:\.[0-9]+)+')


def version_key(version):
    return tuple(int(part) for part in version.split('.'))


def installed_version(package_version):
    return package_version.rsplit(':', 1)[-1].rsplit('-', 1)[0]


def published_series():
    paths = [LEGACY_8, *sorted(SERIES.glob('*/series.json'))]
    series = [(path, json.loads(path.read_text())) for path in paths if path.is_file()]
    return [(version_key(row['upstream_version']), path)
            for path, row in series if UPSTREAM.fullmatch(row['upstream_version'])]


def patch_series(package_version):
    """Pick the lowest series that still upgrades the installed package.

    SteamOS and Arch move their FFmpeg release independently of this repository.
    A newer patch series may replace an older installed release; an older series
    never may, because replacing a newer package with it would downgrade it.
    """
    installed = version_key(installed_version(package_version))
    candidates = [(upstream, path) for upstream, path in published_series()
                  if upstream[0] == installed[0] and upstream >= installed]
    if not candidates:
        raise ValueError('Port the BSP fixes to the installed FFmpeg ABI before replacing '
                         + package_version)
    return min(candidates)[1]


def source_series(package_version):
    path = patch_series(package_version)
    return path, json.loads(path.read_text())


def installed_package(root):
    dbpath = subprocess.check_output(['chroot', root, 'pacman-conf', 'DBPath'], text=True).strip()
    records = [path for path in (root / dbpath.lstrip('/') / 'local').glob('ffmpeg-*/desc')
               if '%NAME%\nffmpeg\n' in path.read_text()]
    if len(records) != 1:
        raise ValueError('Expected one installed FFmpeg package record')
    text = records[0].read_text()
    files = records[0].with_name('files').read_text().splitlines()

    def field(name):
        return text.split('%' + name + '%\n', 1)[1].split('\n\n', 1)[0].splitlines()

    return {'version': field('VERSION')[0], 'depends': field('DEPENDS'),
            'provides': field('PROVIDES'), 'qt_faststart': 'usr/bin/qt-faststart' in files}


def installed_options(root):
    banner = subprocess.check_output(['chroot', root, 'ffmpeg', '-version'],
                                     text=True, stderr=subprocess.STDOUT)
    # Diagnostics may precede the banner on native ARM hosts.
    banner = re.sub(r'\x1b\[[0-9;]*m', '', banner)
    line = next((line for line in banner.splitlines() if line.startswith('configuration:')), None)
    if line is None:
        raise ValueError('Installed FFmpeg does not report its configure options')
    return shlex.split(line.split(':', 1)[1])


def is_current(output, root):
    try:
        record = json.loads((output / 'SOURCE.json').read_text())
        target = installed_package(root)
        recorded_target = record['target_package']
        if target != recorded_target and target != {**recorded_target, 'version': record['package_version']}:
            return False
        series_path, series = source_series(target['version'])
        origin = series['source']
        archive = (next(row for row in origin['archives'] if row['filename'].endswith('.orig.tar.xz'))
                   if 'archives' in origin else origin)
        patches = [{'path': str((series_path.parent / row['path']).resolve().relative_to(ROOT)),
                    'sha256': row['sha256']} for row in series['series']]
        return (record['upstream_version'] == series['upstream_version'] and
                record['local_revision'] == series['local_revision'] and
                record.get('overlay_release') == overlay_release.generation() and
                record['archive_sha256'] == archive['sha256'] and
                record['patches'] == patches and
                all(source.sha(ROOT / row['path']) == row['sha256'] for row in patches) and
                Path(record['package']).name == record['package'] and
                source.sha(output / record['package']) == record['package_sha256'] and
                (output / 'manifest.json').is_file() and
                installed_options(root) == record['original_configuration'])
    except (OSError, IndexError, KeyError, TypeError, ValueError, subprocess.SubprocessError):
        return False


LOCAL_REVISION = re.compile(r'sunuefi([1-9][0-9]*)')


def rebuilt_release(major, rebuild, series):
    """Keep the rebuilt pkgrel from dropping when the distribution resets pkgrel.

    The pkgrel follows the installed package release. A series may replace an
    older installed FFmpeg, and the release it inherits then belongs to that
    older upstream version. Once the distribution ships the series version
    itself, it may restart pkgrel at 1, so the rebuilt package keeps the series
    version but gets a lower pkgrel than the published rebuild. Never go below
    the series local revision, which only grows, and stay above the installed
    release so the rebuild still upgrades the installed package.
    """
    revision = LOCAL_REVISION.fullmatch(series['local_revision'])
    if not revision:
        raise ValueError('Unsupported FFmpeg local revision: ' + series['local_revision'])
    major = str(max(int(major), int(revision[1])))
    return major + '.' + str(int(rebuild or '0') + 1)


def package_recipe(version, epoch, pkgrel, options, deps, provides, *, qt_faststart):
    quote_array = lambda values: '(' + ' '.join(shlex.quote(v) for v in values) + ')'
    build_tools = "  make tools/qt-faststart\n" if qt_faststart else ""
    install_tools = ('  install -Dm755 tools/qt-faststart "$pkgdir/usr/bin/qt-faststart"\n'
                     if qt_faststart else '')
    return (
        f"pkgname=ffmpeg\npkgver={version}\npkgrel={pkgrel}\n"
        f"epoch={epoch}\npkgdesc='FFmpeg with Piano stateful V4L2 fixes'\n"
        "arch=(aarch64)\nurl=https://ffmpeg.org\nlicense=(GPL-3.0-or-later)\n"
        "options=(!debug !lto)\n"
        f"depends={quote_array(deps)}\nprovides={quote_array(provides)}\n"
        "build() {\n  cd \"$startdir/ffmpeg-source\"\n"
        f"  ./configure {shlex.join(options)}\n  make\n{build_tools}"
        "}\n"
        "package() {\n  cd \"$startdir/ffmpeg-source\"\n"
        "  make DESTDIR=\"$pkgdir\" install\n"
        f"{install_tools}"
        "  install -Dm644 COPYING.GPLv3 \"$pkgdir/usr/share/licenses/ffmpeg/COPYING.GPLv3\"\n}\n")


def build(root, output, resume=False):
    root, output = root.resolve(), output.resolve()
    if os.geteuid() or not root.is_relative_to(ROOT / 'build/distros'):
        raise ValueError('Use root and a disposable project rootfs')
    if (output.exists() and not resume) or not output.is_relative_to(ROOT / 'build'):
        raise ValueError('Use a new output below build/')
    target_package = installed_package(root)
    options = installed_options(root)
    deps, provides = target_package['depends'], target_package['provides']
    package_version = target_package['version']
    upstream_version = package_version.split(':')[-1]
    series_path, series = source_series(package_version)
    version = series['upstream_version']
    # Retain Arch's package release ordering while identifying our rebuild.
    release = upstream_version.rsplit('-', 1)[1]
    if not re.fullmatch(r'\d+(?:\.\d+)?', release):
        raise ValueError('Unsupported pacman package release: ' + release)
    major, _, rebuild = release.partition('.')
    pkgrel = overlay_release.pacman_release(rebuilt_release(major, rebuild, series))
    epoch = package_version.split(':')[0] if ':' in package_version else '0'
    output.mkdir(parents=True, exist_ok=resume)
    provenance = (json.loads((output / 'source/SOURCE.json').read_text())
                  if resume else source.prepare(output / 'source', series=series_path))
    expected_patches = [
        {'path': str((series_path.parent / row['path']).resolve().relative_to(ROOT)),
         'sha256': row['sha256']} for row in series['series']]
    if (provenance.get('patches') != expected_patches or
            provenance.get('upstream_version') != series['upstream_version']):
        raise ValueError('Cached FFmpeg source differs from the configured patch series')
    # Compile inside the target ABI with its complete installed codec options.
    guest_work = root / 'var/tmp/sunuefi-ffmpeg'
    if guest_work.exists() and not resume:
        raise ValueError('Existing FFmpeg build directory must be inspected before retry')
    guest_work.mkdir(parents=True, exist_ok=resume)
    if not (guest_work / 'ffmpeg-source').exists():
        shutil.copytree(output / 'source', guest_work / 'ffmpeg-source')
    recipe = package_recipe(version, epoch, pkgrel, options, deps, provides,
                            qt_faststart=target_package['qt_faststart'])
    (guest_work / 'PKGBUILD').write_text(recipe)
    with build_resolver(root), guest_environment(root) as guest:
        dependencies = ['base-devel', 'clang', 'ccache',
               'nasm', 'amf-headers', 'avisynthplus', 'ffnvcodec-headers',
               'frei0r-plugins', 'ladspa', 'opencl-headers', 'vulkan-headers',
               *series.get('pacman_makedepends', ()),
               *deps]
        # SteamOS retains some base-only packages and virtual soname
        # dependencies. Do not ask the repository to reinstall satisfied ones.
        missing = subprocess.run(['chroot', root, 'pacman', '-T', *dependencies],
                                 capture_output=True, text=True)
        if missing.returncode not in (0, 127):
            raise RuntimeError(missing.stderr)
        if missing.returncode:
            guest(['pacman', '-S', '--needed', '--noconfirm',
                   *missing.stdout.splitlines()])
        if subprocess.run(['chroot', root, 'id', 'sunuefi-ffmpeg'],
                          capture_output=True).returncode:
            guest(['useradd', '-m', 'sunuefi-ffmpeg'])
        guest(['chown', '-R', 'sunuefi-ffmpeg:sunuefi-ffmpeg', '/var/tmp/sunuefi-ffmpeg'])
        with package_build.environment(root, user='sunuefi-ffmpeg') as settings:
            settings['MAKEFLAGS'] = '-j' + str(package_build.default_jobs(768))
            guest(['runuser', '-u', 'sunuefi-ffmpeg', '--', 'env',
                   *package_build.arguments(settings), 'bash', '-c',
                   'cd /var/tmp/sunuefi-ffmpeg && makepkg --noconfirm --nocheck --nodeps'])
        packages = [p for p in guest_work.glob('ffmpeg-*.pkg.tar.*')
                    if p.is_file() and p.suffix in ('.xz', '.zst', '.gz', '.bz2', '.lz4', '.lzo')]
        if len(packages) != 1:
            raise ValueError('FFmpeg package was not produced')
        package = packages[0]
        _, built_version, _ = pacman_identity(package)
        guest(['pacman', '-U', '--noconfirm', '/var/tmp/sunuefi-ffmpeg/' + package.name])
        version = guest(['ffmpeg', '-version'], capture_output=True, text=True).stdout
        if series['upstream_version'] not in version:
            raise ValueError('Installed FFmpeg differs from the built package')
        guest(['userdel', '-r', 'sunuefi-ffmpeg'])
    shutil.copy2(package, output / package.name)
    provenance.update(package_format='pacman', packages_built=True, original_configuration=options,
                      package=package.name, package_sha256=source.sha(package),
                      target_package=target_package, package_version=built_version,
                      overlay_release=overlay_release.generation(),
                      installed_version=version, device_verified=False)
    (output / 'SOURCE.json').write_text(json.dumps(provenance, indent=2) + '\n')
    (output / 'manifest.json').write_text(json.dumps({
        'package_format': 'pacman', 'architecture': 'aarch64',
        'recipe_sha256': source.sha(guest_work / 'PKGBUILD'),
        'packages': {package.name: {'sha256': provenance['package_sha256']}}}, indent=2) + '\n')
    shutil.rmtree(guest_work)
    return provenance


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rootfs', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--worker', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--resume', action='store_true')
    args = parser.parse_args()
    if not args.worker:
        raise SystemExit(subprocess.run(
            ['unshare', '--mount', '--propagation', 'private',
             sys.executable, __file__, *sys.argv[1:], '--worker']).returncode)
    print(json.dumps(build(args.rootfs, args.output, args.resume), indent=2))
