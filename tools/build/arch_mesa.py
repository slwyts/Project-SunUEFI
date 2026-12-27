#!/usr/bin/env python3
"""Build complete native Mesa pacman packages without changing the Debian producer."""
import argparse
import configparser
import hashlib
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from build import debian, mesa, overlay_release
from desktop import package_build
from package.hooks import render_text


def subproject_wraps(archive, root):
    """Read the crate, Wayland and Git wrap metadata from the verified source once."""
    wraps = {}
    with tarfile.open(archive, 'r|gz') as source:
        for member in source:
            if not member.name.startswith(root + '/subprojects/') or not member.name.endswith('.wrap'):
                continue
            name = Path(member.name).stem
            wrap = configparser.ConfigParser()
            wrap.read_string(source.extractfile(member).read().decode())
            wraps[name] = wrap
    return wraps


def recipe(output, steamos=False):
    data = mesa.policy()
    arch = data['arch']
    patches = mesa.patch_proof()
    output.mkdir(parents=True, exist_ok=True)
    cache = ROOT / 'build/source-cache/mesa-27'
    upstream = mesa.download(arch['recipe_url'], cache / 'PKGBUILD.arch', arch['recipe_sha256'])
    recipe_patch, = mesa.recipe_patches('arch')
    template = subprocess.check_output(
        ['patch', '--silent', '--batch', '--forward', '--fuzz=0', '--reject-file=-',
         '-o', '-', upstream, recipe_patch],
        text=True)
    if steamos:
        template += '\n' + (ROOT / 'linux/bsp/steamos/mesa/PKGBUILD.append').read_text()

    source = mesa.source_archive()
    root = 'mesa-' + data['source']['commit']
    wraps = subproject_wraps(source, root)
    files = {source.name: data['source']['sha256']}
    mesa.copy_unchanged(source, output / source.name)
    noextract = []

    def add_dependency(wrap):
        name = wrap['source_filename']
        digest = wrap['source_hash']
        existing = output / name
        if existing.is_file() and package_build.sha(existing) == digest:
            mesa.copy_unchanged(existing, cache / name)
        cached = mesa.download(wrap['source_url'], cache / name, digest)
        mesa.copy_unchanged(cached, existing)
        files[name] = digest
        noextract.append(name)

    for name, wrap in wraps.items():
        if (name.endswith('-rs') or name == 'flatcc') and 'wrap-file' in wrap:
            add_dependency(wrap['wrap-file'])
    roots, directories = [], []
    for name, pin in data.get('subprojects', {}).items():
        dependency = mesa.subproject_archive(pin, output)
        with tarfile.open(dependency) as archive:
            roots.append(archive.next().name)
        directories.append(wraps[name]['wrap-git']['directory'])
        files[dependency.name] = pin['sha256']
    for row in patches:
        patch = ROOT / row['path']
        mesa.copy_unchanged(patch, output / patch.name)
        files[patch.name] = row['sha256']
    protocols = wraps['wayland-protocols']['wrap-file']
    add_dependency(protocols)

    b2sums = []
    for name in files:
        with (output / name).open('rb') as stream:
            b2sums.append(hashlib.file_digest(stream, 'blake2b').hexdigest())
    pkgbuild = render_text(
        template, version=shlex.quote(arch['package_version']), release=shlex.quote(arch['package_release']),
        sources=shlex.join(files), sha256sums=shlex.join(files.values()), b2sums=shlex.join(b2sums),
        noextract=shlex.join(noextract), mesa_root=shlex.quote(root),
        roots=shlex.join(roots), directories=shlex.join(directories),
        patches=shlex.join(Path(row['path']).name for row in patches),
        wayland_protocols=shlex.quote(protocols['source_filename']))
    (output / 'PKGBUILD').write_text(pkgbuild)
    record = {'official_source': data['source'], 'config_sha256': package_build.sha(mesa.CONFIG),
              'producer_sha256': package_build.sha(__file__), 'native_recipe': arch,
              'recipe_patches': {recipe_patch.name: package_build.sha(recipe_patch)},
              'source_preparation_sha256': package_build.sha(mesa.__file__),
              'recipe_sha256': package_build.sha(output / 'PKGBUILD'), 'patches': patches}
    (output / 'SOURCE.json').write_text(json.dumps(record, indent=2) + '\n')
    return output


def build(output, root, jobs, resume=False, steamos=False):
    import build_arch_package
    output, root = output.resolve(), root.resolve()
    if (not output.is_relative_to(ROOT / 'build') or output.is_relative_to(root) or
            root.is_relative_to(output) or jobs < 1):
        raise ValueError('Use separate project build output and ARM64 rootfs directories')
    output.mkdir(parents=True, exist_ok=True)
    (output / '.incomplete').write_text('Native Mesa package build has not completed.\n')
    selected = recipe(output / 'recipe', steamos)
    build_arch_package.build(root, selected, output / 'runtime', resume=resume, jobs=jobs,
                             validate=validate)
    record = json.loads((selected / 'SOURCE.json').read_text())
    record.update(packages_built=True,
                  packages=json.loads((output / 'runtime/manifest.json').read_text())['packages'],
                  validation=json.loads((output / 'runtime/VALIDATION.json').read_text()))
    (output / 'SOURCE.json').write_text(json.dumps(record, indent=2) + '\n')
    (output / 'SHA256SUMS').write_text(''.join(
        row['sha256'] + '  runtime/' + name + '\n' for name, row in sorted(record['packages'].items())))
    (output / '.incomplete').unlink()
    return record


def is_current(output, selected):
    import build_arch_package

    try:
        manifest = json.loads((output / 'manifest.json').read_text())
        validation = json.loads((output / 'VALIDATION.json').read_text())
        origin = json.loads((output / 'SOURCE.json').read_text())
        expected = json.loads((selected / 'SOURCE.json').read_text())
        packages = manifest['packages']
        if (manifest['recipe_sha256'] != build_arch_package.recipe_sha256(selected / 'PKGBUILD') or
                validation['official_source_files_checked'] <= 0 or not packages or
                validation.get('patches') != expected['patches'] or
                set(validation['packages']) != set(packages) or
                any(origin.get(key) != expected[key] for key in
                    ('official_source', 'config_sha256', 'recipe_sha256', 'recipe_patches', 'patches'))):
            return False
        return all(Path(name).name == name and
                   package_build.sha(output / name) == row['sha256']
                   for name, row in packages.items())
    except (KeyError, ValueError, OSError):
        return False


def verify_installed(root, validation):
    for name, package in validation['packages'].items():
        elf = package['elf_sha256']
        if elf:
            actual = debian.capture(['chroot', root, 'sha256sum', '--', *sorted(elf)])
            actual = {path: digest for digest, path in
                      (line.split('  ', 1) for line in actual.splitlines())}
            if actual != elf:
                raise ValueError('Installed native Mesa ELF differs from its package: ' + name)
        for path, object_type in package['elf_types'].items():
            if object_type == 1:
                continue
            if object_type not in (2, 3):
                raise ValueError('Unexpected native Mesa ELF object type: ' + path)
            dynamic = debian.capture(['readelf', '--dynamic', root / path.lstrip('/')])
            if '(NEEDED)' not in dynamic:
                continue
            result = subprocess.run(['chroot', root, 'ldd', '-r', path],
                                    capture_output=True, text=True)
            if result.returncode or any(word in result.stdout + result.stderr
                                       for word in ('not found', 'undefined symbol')):
                raise ValueError('Installed native Mesa ELF has unresolved dependencies: ' + path +
                                 '\n' + result.stdout + result.stderr)
        dependencies = package['control'].get('depend', [])
        if dependencies:
            result = subprocess.run(['chroot', root, 'pacman', '-T', *dependencies],
                                    capture_output=True, text=True)
            if result.returncode:
                raise ValueError('Installed native Mesa dependencies are unsatisfied: ' + name +
                                 '\n' + result.stdout + result.stderr)


def install_cached(root, output):
    import build_arch_package
    build_arch_package.install_cached(root, output)
    verify_installed(root, json.loads((output / 'VALIDATION.json').read_text()))


def validate(root, work, output):
    """Inspect actual package ELF and configured features before removing objects."""
    source = mesa.policy()['source']
    candidates = [path for path in (work / 'src').glob('mesa-*') if path.is_dir()]
    if len(candidates) != 1:
        raise ValueError('Native Mesa build has an ambiguous prepared source tree')
    prepared = candidates[0]
    selected = debian.capture(['bash', '-c',
        'source "$1"; printf "%s\\n" "${pkgname[@]}"', 'packages', work / 'PKGBUILD']).splitlines()
    patches = mesa.patch_proof()
    if json.loads((work / 'SOURCE.json').read_text())['patches'] != patches:
        raise ValueError('Prepared native Mesa patch series differs from the selected patches')
    changed = mesa.patched_source_hashes(patches)
    source_files = 0
    with tarfile.open(mesa.source_archive()) as archive:
        prefix = 'mesa-' + source['commit'] + '/'
        for member in archive:
            if not member.isfile():
                continue
            name = member.name.removeprefix(prefix)
            expected = (changed.pop(name) if name in changed else
                        hashlib.sha256(archive.extractfile(member).read()).hexdigest())
            if not mesa.source_file_matches(prepared / name, expected):
                raise ValueError('Prepared native Mesa source differs from its official archive: ' + name)
            source_files += 1
    for name, digest in changed.items():
        if not mesa.source_file_matches(prepared / name, digest):
            raise ValueError('Prepared native Mesa source differs from its patch series: ' + name)
    options = json.loads((work / 'src/build/meson-info/intro-buildoptions.json').read_text())
    options = {row['name']: row['value'] for row in options}
    expected = {
        'gallium-drivers': ['r300', 'r600', 'radeonsi', 'crocus', 'v3d', 'vc4', 'freedreno',
                            'etnaviv', 'i915', 'nouveau', 'svga', 'tegra', 'virgl', 'lima',
                            'panfrost', 'llvmpipe', 'softpipe', 'iris', 'zink', 'd3d12',
                            'asahi', 'rocket', 'ethosu'],
        'gallium-rusticl': True, 'teflon': True,
        'video-codecs': ['all'], 'html-docs': 'enabled',
        'vulkan-drivers': ['amd', 'intel', 'intel_hasvk', 'swrast', 'freedreno', 'panfrost',
                           'virtio', 'broadcom', 'imagination', 'microsoft-experimental',
                           'nouveau', 'asahi', 'gfxstream'],
        'vulkan-layers': ['device-select', 'intel-nullhw', 'overlay', 'screenshot', 'vram-report-limit'],
    }
    for name, value in expected.items():
        if options.get(name) != value:
            raise ValueError('Native Mesa package lost a configured feature: ' + name)
    bindings = work / 'src/build/src/panfrost/compiler/kraid/kraid_bindings.rs'
    declaration = re.search(r'pub fn fwrite\([\s\S]*?\) -> [^;]+;', bindings.read_text())
    if (declaration is None or '__size: usize' not in declaration[0] or
            '__n: usize' not in declaration[0] or ') -> usize;' not in declaration[0]):
        raise ValueError('Generated fwrite bindings do not preserve the ARM64 size_t ABI')
    bindgen = {'file': str(bindings.relative_to(work)), 'sha256': package_build.sha(bindings),
               'fwrite': declaration[0]}
    arch_policy = mesa.policy()['arch']
    version = ('1:' + arch_policy['package_version'] + '-' +
               overlay_release.pacman_release(arch_policy['package_release']))
    packages = {}
    for archive in sorted(path for path in output.glob('*.pkg.tar.*')
                          if path.suffix in ('.xz', '.zst', '.gz')):
        metadata = debian.capture(['bsdtar', '-xOf', archive, '.PKGINFO'])
        fields = {}
        for line in metadata.splitlines():
            if ' = ' in line:
                name, value = line.split(' = ', 1)
                fields.setdefault(name, []).append(value)
        if fields.get('arch') not in (['aarch64'], ['any']) or fields.get('pkgver') != [version]:
            raise ValueError('Native Mesa package identity differs: ' + archive.name)
        elf, object_types = {}, {}
        process = subprocess.Popen(['bsdtar', '-cf', '-', '--format=gnutar', '@' + str(archive)],
                                   stdout=subprocess.PIPE)
        try:
            with tarfile.open(fileobj=process.stdout, mode='r|') as contents:
                for member in contents:
                    if not member.isfile():
                        continue
                    name = Path(member.name)
                    if name.is_absolute() or '..' in name.parts:
                        raise ValueError('Unsafe native package filename')
                    with contents.extractfile(member) as stream:
                        header = stream.read(20)
                        if not header.startswith(b'\x7fELF'):
                            continue
                        if header[:6] != b'\x7fELF\x02\x01' or header[18:20] != b'\xb7\x00':
                            raise ValueError('Native Mesa package contains a non-ARM64 ELF: ' + str(name))
                        installed = '/' + name.as_posix()
                        object_types[installed] = int.from_bytes(header[16:18], 'little')
                        elf[installed] = hashlib.sha256(header + stream.read()).hexdigest()
        finally:
            process.stdout.close()
            status = process.wait()
        if status:
            raise ValueError('Cannot inspect native Mesa archive: ' + archive.name)
        buildinfo = debian.capture(['bsdtar', '-xOf', archive, '.BUILDINFO'])
        if ('pkgbuild_sha256sum = ' + package_build.sha(work / 'PKGBUILD')) not in buildinfo.splitlines():
            raise ValueError('Native Mesa build receipt differs from its recipe: ' + archive.name)
        (output / (archive.name + '.BUILDINFO')).write_text(buildinfo + '\n')
        packages[archive.name] = {'control': fields, 'elf_sha256': elf, 'elf_types': object_types}
    if not packages or not any(row['elf_sha256'] for row in packages.values()):
        raise ValueError('Native Mesa build produced no ARM64 runtime ELF files')
    if {row['control']['pkgname'][0] for row in packages.values()} != set(selected):
        raise ValueError('Native Mesa build did not produce the complete selected package set')
    (output / 'builder-packages.tsv').write_text(debian.capture(['chroot', root, 'pacman', '-Q']) + '\n')
    validation = {
        'official_source_files_checked': source_files, 'patches': patches,
        'bindgen': bindgen, 'build_options': options, 'packages': packages}
    verify_installed(root, validation)
    (output / 'VALIDATION.json').write_text(json.dumps(validation, indent=2) + '\n')


def main(argv):
    dispatch = argparse.ArgumentParser(add_help=False)
    dispatch.add_argument('--format', choices=('debian', 'pacman'), default='debian')
    selected, remaining = dispatch.parse_known_args(argv)
    if selected.format == 'debian':
        return mesa.main(remaining)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--rootfs', type=Path, required=True,
                        help='Isolated ARM64 pacman root; installs built packages')
    parser.add_argument('--steamos', action='store_true', help='Keep Valve package identity')
    parser.add_argument('--jobs', type=int, default=package_build.default_jobs())
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--worker', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args(remaining)
    if args.jobs < 1:
        parser.error('--jobs must be positive')
    if not args.worker:
        return subprocess.run(['unshare', '--mount', '--propagation', 'private', sys.executable,
                               __file__, *argv, '--worker']).returncode
    try:
        print(json.dumps(build(args.output, args.rootfs, args.jobs, args.resume, args.steamos), indent=2))
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        parser.exit(2, str(error) + '\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
