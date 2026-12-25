#!/usr/bin/env python3
"""Assemble Valve's ARM64 userspace with the shared Piano BSP and boot files."""
import argparse
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import time

from assemble_rootfs import pacman_retry
from build_nyarch_apps import guest_environment
from build_release_rootfs import build_resolver, digest
from prepare_steamos_rootfs import prepare, download
import build_arch_package
import build_arch_ffmpeg
import stage_arch_piano
import prepare_steam_client
import prepare_steam_runtime
import build_steamos_gamescope
import build_steamos_manager
import build_piano_runtime_helpers as runtime_helpers
import build_release_helpers
from build import overlay_cache, overlay_packages, sensors

ROOT = Path(__file__).resolve().parents[1]


def configure_repositories(root):
    """Use Valve's public rolling repositories with the image's native DBPath."""
    path = root / 'etc/pacman.conf'
    options = path.read_text().split('[options]', 1)[1].split('\n[', 1)[0]
    public = 'https://holo-packages.steamos.cloud/archlinux-deckard/archlinux/main'
    # The distributed image contains build-specific snapshot endpoints. They
    # are not the public update channel and must not enter our shipped rootfs.
    path.write_text('[options]' + options.rstrip() + '\n\n' + ''.join(
        f'[{repo}]\nServer = {public}/$repo/os/$arch\n\n'
        for repo in ('core', 'extra')))


def run(*args, **kwargs):
    return subprocess.run([str(a) for a in args], check=True, **kwargs)


def upgrade_valve_packages(guest):
    args = ['--noconfirm', 'glibc-locales']
    for attempt in range(3):
        try:
            guest(['pacman', '-Syu', '--downloadonly', *args])
            break
        except subprocess.CalledProcessError:
            if attempt == 2:
                raise
            delay = 5 * (attempt + 1)
            print(f'Valve package download failed; retrying in {delay}s.', flush=True)
            time.sleep(delay)
    # Install once against the same database, without refreshing it again.
    guest(['pacman', '-Su', *args])


def sensor_recipes(output, source):
    for name in ('fastrpc', 'libssc', 'iio-sensor-proxy'):
        recipe = output / name
        shutil.copytree(ROOT / 'linux/bsp/arch' / name, recipe, dirs_exist_ok=True)
        if name == 'fastrpc':
            continue
        if name == 'libssc':
            filename, pool, checksum = (
                'libssc_0.4.4.orig.tar.gz', 'libs/libssc',
                '716d6bd6b34d2d753060c6b54c9a87e34fae75b724c763bf9ef487efa3621587')
        else:
            filename, pool, checksum = (
                'iio-sensor-proxy_3.9.orig.tar.bz2', 'i/iio-sensor-proxy',
                '19a4ae99b1b8af603fc789841025f9747bf445418d69ec7389e75adb6c8186bf')
        download('https://deb.debian.org/debian/pool/main/' + pool + '/' + filename,
                 recipe / filename, checksum)
        for patch in (source / 'patches' / name).glob('*.patch'):
            shutil.copy2(patch, recipe / patch.name)


def kde_recipes(output, root):
    """Build Qt-sensitive desktop components against Valve's current Qt ABI."""
    packages = json.loads((ROOT / 'config/steamos.json').read_text())['kde_packages']
    qt_version = subprocess.check_output(
        ['chroot', root, 'pacman', '-Q', 'qt6-base'], text=True).split()[1]
    for item in packages:
        folder = output / item['name']
        folder.mkdir(parents=True, exist_ok=True)
        q = shlex.quote
        patches = (runtime_helpers.source_patches(ROOT / item['patch_series'])
                   if item.get('patch_series') else
                   [ROOT / p for p in item.get('patches', [])])
        for patch in patches:
            shutil.copy2(patch, folder / patch.name)
        sources = [item['url'], *[p.name for p in patches]]
        checksums = [item['sha256'], *[digest(p) for p in patches]]
        prepare_commands = ''.join(
            f'  patch --batch --fuzz=0 -p1 -i "$srcdir/{p.name}"\n'
            for p in patches)
        # Match Valve's native Wayland compositor package.
        package_commands = ('  setcap CAP_SYS_NICE=+ep "$pkgdir/usr/bin/kwin_wayland"\n'
                            if item['name'] == 'kwin' else '')
        license = ' '.join(q(p) for p in item.get(
            'license', ['GPL-2.0-or-later', 'LGPL-2.1-or-later']))
        (folder / 'PKGBUILD').write_text(
            f"# Qt ABI used for this build: {qt_version}\n"
            f"pkgname={q(item['name'])}\npkgver={q(item['version'])}"
            f"\npkgrel={q(item.get('pkgrel', '1.2'))}\n"
            "pkgdesc='KDE desktop component for SteamOS ARM64'\narch=(aarch64)\n"
            f"url='https://kde.org/'\nlicense=({license})\n"
            f"depends=({' '.join(q(p) for p in item['depends'])})\n"
            f"makedepends=(base-devel cmake ninja extra-cmake-modules kdoctools libglvnd"
            f"{''.join(' ' + q(p) for p in item.get('makedepends', []))})\n"
            "options=(!lto !debug)\n"
            f"source=({' '.join(q(p) for p in sources)})\n"
            f"sha256sums=({' '.join(q(p) for p in checksums)})\n"
            + ('prepare() {\n  cd "$pkgname-$pkgver"\n'
               + prepare_commands + '}\n' if patches else '') +
            'build() {\n'
            '  local opengl_libdir glx_libdir qt_libdir\n'
            '  opengl_libdir=$(pkg-config --variable=libdir opengl)\n'
            '  glx_libdir=$(pkg-config --variable=libdir glx)\n'
            '  test -r "$opengl_libdir/libOpenGL.so"\n'
            '  test -r "$glx_libdir/libGLX.so"\n'
            '  qt_libdir=$(pkg-config --variable=libdir Qt6Core)\n'
            '  test -r "$qt_libdir/cmake/Qt6/qt.toolchain.cmake"\n'
            '  cmake -S "$pkgname-$pkgver" -B build -G Ninja '
            '-DCMAKE_TOOLCHAIN_FILE="$qt_libdir/cmake/Qt6/qt.toolchain.cmake" '
            '-DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/usr '
            '-DCMAKE_INSTALL_LIBDIR=lib -DCMAKE_INSTALL_LIBEXECDIR=lib '
            '-DCMAKE_LIBRARY_PATH="$opengl_libdir;$glx_libdir;$qt_libdir" '
            '-DOPENGL_opengl_LIBRARY="$opengl_libdir/libOpenGL.so" '
            '-DOPENGL_glx_LIBRARY="$glx_libdir/libGLX.so" '
            '-DBUILD_TESTING=OFF -DBUILD_QCH=OFF\n'
            '  cmake --build build -j4\n}\n'
            'package() {\n  DESTDIR="$pkgdir" cmake --install build\n'
            + package_commands +
            '  install -d "$pkgdir/usr/share/licenses/$pkgname"\n'
            '  cp -a "$pkgname-$pkgver/LICENSES/." "$pkgdir/usr/share/licenses/$pkgname/"\n}\n')
    return [item['name'] for item in packages]


def kde_package_is_current(package_dir, recipe):
    manifest = package_dir / 'manifest.json'
    if not manifest.is_file():
        return False
    try:
        record = json.loads(manifest.read_text())
    except (OSError, json.JSONDecodeError):
        return False
    return (record.get('recipe_sha256') == build_arch_package.recipe_sha256(recipe / 'PKGBUILD') and
            all((package_dir / name).is_file() and
                digest(package_dir / name) == row.get('sha256')
                for name, row in record.get('packages', {}).items()) and
            bool(record.get('packages')))


def build_webrtc(root, output, config):
    name = overlay_packages.STEAMOS_WEBRTC_PACKAGE
    abseil = subprocess.check_output(['chroot', root, 'pacman', '-Q', 'abseil-cpp'],
                                    text=True).split()[1]
    series = ROOT / config['patch_series']
    policy = json.loads(series.read_text())
    patches = runtime_helpers.source_patches(series)
    recipe = output / (name + '-recipe')
    recipe.mkdir(parents=True, exist_ok=True)
    for patch in patches:
        shutil.copy2(patch, recipe / patch.name)
    template = (ROOT / 'linux/bsp/steamos' / name / 'PKGBUILD').read_text()
    for key, value in {
        'VERSION': shlex.quote(policy['version']),
        'ABSEIL_VERSION': abseil,
        'ABSEIL_DEPENDENCY': shlex.quote('abseil-cpp=' + abseil.rsplit('-', 1)[0]),
        'SOURCE_URL': shlex.quote(policy['source']['url']),
        'SOURCE_SHA256': policy['source']['sha256'],
        'PATCHES': shlex.join(patch.name for patch in patches),
        'PATCH_SHA256S': ' '.join(digest(patch) for patch in patches),
    }.items():
        template = template.replace('@' + key + '@', value)
    (recipe / 'PKGBUILD').write_text(template)

    packages = output / 'packages' / name
    if kde_package_is_current(packages, recipe):
        build_arch_package.install_cached(root, packages)
    else:
        build_arch_package.build(root, recipe, packages, check=True)
    return overlay_packages.pacman_outputs(packages)


def gtk3_recipe(output):
    config = json.loads((ROOT / 'config/steamos.json').read_text())['gtk3']
    patch, = runtime_helpers.source_patches(ROOT / config['patch_series'])
    output.mkdir(parents=True, exist_ok=True)
    shutil.copy2(patch, output / patch.name)
    template = (ROOT / 'linux/bsp/steamos/gtk3/PKGBUILD').read_text()
    for key, value in {'VERSION': config['version'], 'PKGREL': config['pkgrel'],
                       'SOURCE_URL': config['url'], 'SOURCE_SHA256': config['sha256'],
                       'PATCH_SHA256': digest(patch)}.items():
        template = template.replace('@' + key + '@', value)
    (output / 'PKGBUILD').write_text(template)
    return output


def kde_repository_package_works(root, name):
    """Keep an unpatched Valve package when it works with the installed Qt."""
    packages = json.loads((ROOT / 'config/steamos.json').read_text())['kde_packages']
    item = next(p for p in packages if p['name'] == name)
    if item.get('patch_series') or item.get('patches'):
        return False
    installed = subprocess.run(['chroot', root, 'pacman', '-Q', name], capture_output=True, text=True)
    if installed.returncode:
        return False

    version = installed.stdout.split()[1].rsplit('-', 1)[0]
    if name == 'libkscreen':
        # libkscreen speaks KWin's private Wayland output protocol (e.g.
        # kde_output_device_v2 vs kde_output_device_registry_v2). Keep it on
        # the same Plasma minor series as the patched kwin recipe so PowerDevil
        # receives screen configuration and lid-close events.
        kwin = next(p for p in packages if p['name'] == 'kwin')
        if version.split('.')[:2] != kwin['version'].split('.')[:2]:
            return False
    order = int(subprocess.check_output(
        ['chroot', root, 'vercmp', version, item['version']], text=True))
    if order < 0:
        return False

    files = subprocess.check_output(['chroot', root, 'pacman', '-Qlq', name], text=True).splitlines()
    checked = False
    for filename in files:
        path = root / filename.lstrip('/')
        if not path.is_file() or path.is_symlink() or '.so' not in path.name:
            continue
        with path.open('rb') as entry:
            if entry.read(4) != b'\x7fELF':
                continue
        result = subprocess.run(['chroot', root, 'env', 'LC_ALL=C', 'ldd', '-r', filename],
                                capture_output=True, text=True)
        if result.returncode or any(word in result.stdout + result.stderr
                                   for word in ('not found', 'undefined symbol')):
            break
        checked = True
    else:
        if checked:
            return True

    if order > 0:
        raise ValueError(f'Valve {name} {version} failed the Qt library check; '
                         f'update its source recipe instead of rebuilding {item["version"]}.')
    return False


def mesa_recipe(output, config):
    """Use the same pinned official development source as Debian and Nyarch."""
    from build import arch_mesa, mesa
    if config.get('source_config') != str(mesa.CONFIG.relative_to(ROOT)):
        raise ValueError('SteamOS Mesa must use the shared official source configuration')
    return arch_mesa.recipe(output, steamos=True)


def build(args):
    target = 'steamos'
    output, package_output, published = overlay_packages.pacman_build_mode(args, target, ROOT)
    if os.geteuid() or not output.is_relative_to(ROOT / 'build/distros'):
        raise ValueError('Run as root with output below build/distros')
    if output.exists() and not args.resume:
        raise ValueError('Output exists; use --resume only for this same build')
    output.mkdir(parents=True, exist_ok=True)
    cfg = json.loads((ROOT / 'config/release.json').read_text())
    steamos_config = json.loads((ROOT / 'config/steamos.json').read_text())
    base_config = steamos_config['base']
    base = ROOT / 'build' / ('steamos-base-' + base_config['build'])
    base_record = prepare(base, workers=32)
    root = output / 'rootfs'
    if not root.exists():
        mount = output / 'base-mount'
        mount.mkdir()
        run('mount', '-o', 'loop,ro', base / 'rootfs.img', mount)
        try:
            root.mkdir()
            run('rsync', '-aHAX', '--numeric-ids', '--filter=-x btrfs.*', str(mount) + '/', root)
        finally:
            run('umount', mount)
        (output / 'BASE.json').write_text(json.dumps(base_record, indent=2) + '\n')
    elif not (output / 'BASE.json').is_file():
        raise ValueError('Existing root has no verified base record')
    if json.loads((output / 'BASE.json').read_text())['base'] != base_record['base']:
        raise ValueError('Existing root belongs to another Valve base image')

    configure_repositories(root)
    # Keep the native pacman ABI and separate FEX guest runtime. Native Mesa
    # is checked below for both rendering and display-buffer support.
    with build_resolver(root), guest_environment(root) as guest:
        # SunUEFI supplies the kernel and boot files. Remove Frame packages
        # that would otherwise put U-Boot and headset initramfs in the ESP.
        installed = subprocess.check_output(
            ['chroot', root, 'pacman', '-Qq'], text=True).splitlines()
        frame_boot = [p for p in installed if p == 'deckard-boot-firmware' or
                      re.fullmatch(r'linux-[0-9]+-(?:v4l2loopback-)?deckard', p)]
        if frame_boot:
            guest(['pacman', '-R', '--noconfirm', *frame_boot])
        (root / 'boot/initrd.uImage').unlink(missing_ok=True)
        # The native chromium package supplies the browser and its launcher.
        # Frame's integration package opens Discover to install a Flatpak.
        if 'deckard-chromium-integration' in installed:
            guest(['pacman', '-R', '--noconfirm', 'deckard-chromium-integration'])
        # Refresh the complete Valve package cohort before building local
        # adapters against it. Partial package upgrades can mix library ABIs.
        # Frame split these files into clang-libs; the public repository now
        # ships them in clang itself. Remove that obsolete split package before
        # the full transaction, which installs the current compiler and libs.
        for obsolete in ('clang-libs', 'deckard-steamvr-session'):
            if subprocess.run(['chroot', root, 'pacman', '-Qq', obsolete],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
                # The VR session also claims plasma.desktop, now supplied by
                # the ordinary Plasma package used on the tablet.
                guest(['pacman', '-Rdd', '--noconfirm', obsolete])
        # Frame's prebuilt locale subset pins its image's exact glibc version
        # and is absent from the public repository. Replace it with the public
        # locale package in the full upgrade, keeping glibc and locales matched.
        if subprocess.run(['chroot', root, 'pacman', '-Qq', 'holo-glibc-locales'],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            guest(['pacman', '-R', '--noconfirm', 'holo-glibc-locales'])
        upgrade_valve_packages(guest)
        packages = ['base-devel',
               'sddm', 'openssh', 'bluez', 'bluez-utils', 'networkmanager', 'wpa_supplicant',
               'alsa-utils', 'pipewire', 'pipewire-pulse', 'wireplumber',
               'python', 'python-gobject', 'polkit', 'erofs-utils', 'rsync', 'chromium',
               'protobuf-c', 'libglvnd',
               'bluez-qt', 'networkmanager-qt', 'modemmanager-qt',
               'bluedevil', 'plasma-nm', 'kinfocenter', 'powerdevil',
               'discover', 'packagekit', 'packagekit-qt6', 'pacman-contrib',
               'dconf', 'noto-fonts-cjk']
        # Some Frame packages, including SDDM, are shipped in the base but
        # absent from the public repositories. Syu already refreshes packages
        # available there; request only unmet dependencies in this step.
        missing = subprocess.run(['chroot', root, 'pacman', '-T', *packages],
                                 capture_output=True, text=True)
        if missing.returncode not in (0, 127):
            raise RuntimeError(missing.stderr)
        if missing.returncode:
            pacman_retry(guest, ['pacman', '-S', '--needed', '--noconfirm',
                                 *missing.stdout.splitlines()])
        # Valve includes the Wayland modules in qt6-base. Ask pacman to check
        # the complete Qt cohorts rather than checking one CMake file at a time.
        for package in ('qt6-base', 'qt6-declarative'):
            if subprocess.run(['chroot', root, 'pacman', '-Qk', package]).returncode:
                pacman_retry(guest, ['pacman', '-S', '--noconfirm', package])
            guest(['pacman', '-Qk', package])
        # Resolve inside the target root, including absolute symlink targets.
        # KDE recipes pass these pkg-config paths to Qt's CMake dependency scan.
        opengl_check = ['bash', '-euc', '''
for module in opengl glx; do
    directory=$(pkg-config --variable=libdir "$module")
    case "$module" in opengl) library=libOpenGL.so ;; glx) library=libGLX.so ;; esac
    test -r "$directory/$library"
done
''']
        if subprocess.run(['chroot', root, *opengl_check]).returncode:
            pacman_retry(guest, ['pacman', '-S', '--noconfirm', 'libglvnd'])
        guest(opengl_check)
        if not (root / 'usr/share/ibus/component/pinyin.xml').is_file():
            raise ValueError('The Valve base image must include its native IBus Pinyin engine')
        if subprocess.run(['chroot', root, 'id', 'piano'], capture_output=True).returncode:
            guest(['usermod', '-l', 'piano', '-d', '/home/piano', '-m', 'steamos'])
            guest(['groupmod', '-n', 'piano', 'steamos'])
        # Keep Arch's standard account policy; the password is documented in
        # README and shared with the other images.
        guest(['usermod', '-aG', 'wheel', 'piano'])
        # Valve's standard restricted sysfs writer grants the deck group
        # access to backlight controls after its polkit check.
        guest(['groupadd', '-r', '-f', 'deck'])
        guest(['usermod', '-aG', 'deck', 'piano'])
        locale = root / 'etc/locale.gen'
        locale.write_text('en_US.UTF-8 UTF-8\nzh_CN.UTF-8 UTF-8\n')
        guest(['locale-gen'])

    kernel = ROOT / 'artifacts/kernels/release'
    kernel_source = Path(json.loads((ROOT / 'build/release/source-manifest.json').read_text())['worktree'])
    cache_inputs = None
    if package_output:
        cache_inputs = overlay_cache.pacman_inputs(
            ROOT, root, kernel / 'manifest.json', base_record['base']['rootfs_sha256'])
        if reused := overlay_cache.restore_pacman(ROOT, package_output, target, cache_inputs):
            return reused
    installed_overlays = None
    if published:
        records, installed_overlays = overlay_packages.install_arch_overlays(root, kernel, target, published)
    else:
        source, _ = sensors.source_workspace(output / 'sensor-source', cfg['sensors'])
        records, packages = build_overlays(root, output, source, steamos_config)
        if package_output:
            commit = json.loads((kernel / 'manifest.json').read_text())['source_commit']
            packages.update(overlay_packages.fingerprint_pacman_packages(
                root, output / 'fingerprint-packages', kernel_source, args.kernel_build.resolve(),
                commit, steamos=True))
            overlay_cache.check_pacman_inputs(ROOT, root, cache_inputs)
            return overlay_packages.export(package_output, target, overlay_packages.ARCH_REPOSITORIES[target],
                                           overlay_packages.pacman_packages(root, target, packages), records,
                                           build_inputs=cache_inputs)
        bsp, topology, _ = overlay_packages.install_local_arch_bsp(
            root, power=records['power_profiles_package'])
        records.update(device_configuration=bsp, audio_topology_package=topology)
    finish_product(args, root, output, kernel, kernel_source, base_record, records, installed_overlays)


def build_overlays(root, output, source, steamos_config):
    from desktop.libcamera_arch import build_target

    if build_target(root) != 'steamos':
        raise ValueError('SteamOS overlays require the Valve pacman build root')
    outputs = {}
    for name in kde_recipes(output / 'kde-recipes', root):
        if kde_repository_package_works(root, name):
            continue
        recipe = output / 'kde-recipes' / name
        packages = output / 'packages' / name
        if not kde_package_is_current(packages, recipe):
            for stale in packages.glob('*.pkg.tar.*'):
                stale.unlink()
            build_arch_package.build(root, recipe, packages)
        else:
            build_arch_package.install_cached(root, packages)
        outputs[name] = overlay_packages.pacman_outputs(packages)
    gtk_recipe = gtk3_recipe(output / 'gtk3-recipe')
    gtk_packages = output / 'packages/gtk3'
    if not kde_package_is_current(gtk_packages, gtk_recipe):
        build_arch_package.build(root, gtk_recipe, gtk_packages)
    else:
        build_arch_package.install_cached(root, gtk_packages)
    outputs['gtk3'] = overlay_packages.pacman_outputs(gtk_packages)
    ibus_recipe = output / 'ibus-recipe'
    ibus_recipe.mkdir(exist_ok=True)
    ibus_patches = runtime_helpers.source_patches(ROOT / 'patches/ibus/1.5.34/series.json')
    recipe = (ROOT / 'linux/bsp/steamos/ibus/PKGBUILD').read_text()
    for patch in ibus_patches:
        shutil.copy2(patch, ibus_recipe / patch.name)
        placeholder = '@' + patch.name.removesuffix('.patch').split('-', 1)[1].upper().replace('-', '_') + '_SHA256@'
        if recipe.count(placeholder) != 1:
            raise ValueError('IBus recipe has no checksum placeholder for ' + patch.name)
        recipe = recipe.replace(placeholder, digest(patch))
    (ibus_recipe / 'PKGBUILD').write_text(recipe)
    ibus = output / 'packages/ibus'
    if not kde_package_is_current(ibus, ibus_recipe):
        build_arch_package.build(root, ibus_recipe, ibus)
    else:
        build_arch_package.install_cached(root, ibus)
    outputs['ibus'] = overlay_packages.pacman_outputs(ibus)
    with guest_environment(root) as guest:
        overlay_packages.remove_steamos_power_profiles_daemon(root, guest)
    for name in overlay_packages.STEAMOS_TUNED_RECIPES:
        recipe = ROOT / 'linux/bsp/steamos' / name
        packages = output / 'packages' / name
        if not kde_package_is_current(packages, recipe):
            build_arch_package.build(root, recipe, packages)
        else:
            build_arch_package.install_cached(root, packages)
        outputs[name] = overlay_packages.pacman_outputs(packages)
    recipes = output / 'sensor-recipes'
    sensor_recipes(recipes, source)
    for name in ('fastrpc', 'libssc', 'iio-sensor-proxy'):
        packages = output / 'packages' / name
        if not kde_package_is_current(packages, recipes / name):
            build_arch_package.build(root, recipes / name, packages)
        else:
            build_arch_package.install_cached(root, packages)
        outputs[name] = overlay_packages.pacman_outputs(packages)
    mesa = ROOT / 'build/mesa-pacman/steamos'
    recipe = mesa_recipe(output / 'mesa-recipe', steamos_config['mesa'])
    from build import arch_mesa
    if not arch_mesa.is_current(mesa, recipe):
        if mesa.exists():
            shutil.rmtree(mesa)
        build_arch_package.build(root, recipe, mesa, validate=arch_mesa.validate)
        shutil.copy2(recipe / 'SOURCE.json', mesa / 'SOURCE.json')
    else:
        arch_mesa.install_cached(root, mesa)
    outputs['mesa'] = overlay_packages.pacman_outputs(mesa)
    gamescope = output / 'packages/gamescope'
    manager = output / 'packages/steamos-manager'
    power = overlay_packages.install_local_arch_power_profiles(root)
    if not build_steamos_manager.is_current(manager):
        if manager.exists():
            shutil.rmtree(manager)
        build_steamos_manager.build(root, manager)
    else:
        build_arch_package.install_cached(root, manager)
    outputs['steamos-manager'] = overlay_packages.pacman_outputs(manager)
    if not build_steamos_gamescope.is_current(gamescope):
        if gamescope.exists():
            shutil.rmtree(gamescope)
        build_steamos_gamescope.build(root, gamescope)
    else:
        build_arch_package.install_cached(root, gamescope)
    outputs['gamescope'] = overlay_packages.pacman_outputs(gamescope)
    ffmpeg = output / 'packages/ffmpeg'
    if not build_arch_ffmpeg.is_current(ffmpeg, root):
        if ffmpeg.exists():
            shutil.rmtree(ffmpeg)
        build_arch_ffmpeg.build(root, ffmpeg)
    else:
        build_arch_package.install_cached(root, ffmpeg)
    outputs['ffmpeg'] = overlay_packages.pacman_outputs(ffmpeg)
    outputs[overlay_packages.STEAMOS_WEBRTC_PACKAGE] = build_webrtc(
        root, output, steamos_config['webrtc_audio_processing'])
    records, camera_packages = overlay_packages.build_pacman_camera(root, output / 'packages', plasma=True)
    outputs.update(camera_packages)
    libwacom = output / 'packages/libwacom'
    run(ROOT / 'build.sh', 'libwacom', '--rootfs', root, '--output', libwacom)
    outputs['libwacom'] = overlay_packages.pacman_outputs(libwacom / 'runtime')
    records.update({name: json.loads((directory / 'SOURCE.json').read_text())
                    for name, directory in (('ffmpeg', ffmpeg), ('libwacom', libwacom))})
    records['power_profiles_package'] = power
    return records, outputs


def finish_product(args, root, output, kernel, kernel_source, base_record, records, installed_overlays):
    client = output / 'steam-client'
    if (not (client / 'SOURCE.json').is_file() or
            json.loads((client / 'SOURCE.json').read_text()) != prepare_steam_client.source_record()):
        prepare_steam_client.prepare(root, client)
    prepare_steam_client.enable_first_launch(root)
    game_runtime = output / 'steam-runtime'
    if not (game_runtime / 'SOURCE.json').is_file():
        prepare_steam_runtime.prepare(root, game_runtime)
    runtime_record = json.loads((game_runtime / 'SOURCE.json').read_text())
    if runtime_record['config_sha256'] != digest(ROOT / 'config/steam-runtime.json'):
        raise ValueError('Cached Proton/runtime differs from config/steam-runtime.json')

    runtime = output / 'runtime'
    kernel_record = json.loads((kernel / 'manifest.json').read_text())
    runtime_kernel = runtime_helpers.kernel_identity(
        args.kernel_build.resolve(), kernel_source,
        kernel_record['source_commit'], kernel_record['kernel_release'])
    if (runtime / 'manifest.json').is_file():
        old = json.loads((runtime / 'manifest.json').read_text())
        if old['kernel'] != runtime_kernel or not build_release_helpers.inputs_current(runtime):
            shutil.rmtree(runtime)
    if not (runtime / 'manifest.json').exists():
        from build_piano_full_kernel import toolchain
        helper_env, helper_tools = toolchain()
        run(sys.executable, ROOT / 'tools/build_release_helpers.py',
            '--kernel', kernel, '--source', kernel_source,
            '--kernel-build', args.kernel_build.resolve(),
            '--output', runtime, '--sysroot', args.bootstrap_sysroot.resolve(),
            '--firmware-root', root,
            '--cc', helper_tools['paths']['clang'], env=helper_env)
    # Shared stager installs the camera package, firmware, other hardware
    # helpers, suspend policy and the LABEL-based initramfs.
    stage_arch_piano.stage(argparse.Namespace(
        rootfs=root, kernel=kernel, runtime=runtime,
        bootstrap_sysroot=args.bootstrap_sysroot, desktop='steamos',
        published_packages=installed_overlays,
        device_configuration=records['device_configuration'],
        audio_topology_package=records['audio_topology_package'],
        power_profiles_package=records['power_profiles_package']))
    manifest = output / 'manifest.json'
    record = json.loads(manifest.read_text())
    record.update(base_source=base_record, **records,
                  steam_client=json.loads((client / 'SOURCE.json').read_text()),
                  steam_runtime=runtime_record)
    if installed_overlays is not None:
        record['overlay_manifest_sha256'] = digest(args.published_packages)
    manifest.write_text(json.dumps(record, indent=2) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'build/distros/steamos-piano')
    parser.add_argument('--bootstrap-sysroot', type=Path, default=Path('/'),
                        help='Native ARM64 Debian build environment containing busybox-static')
    parser.add_argument('--kernel-build', type=Path, default=ROOT / 'build/kernels/release',
                        help='Build directory matching artifacts/kernels/release')
    parser.add_argument('--resume', action='store_true')
    overlay_packages.pacman_arguments(parser)
    parser.add_argument('--worker', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not args.worker:
        raise SystemExit(run('unshare', '--mount', '--propagation', 'private',
                             sys.executable, __file__, *sys.argv[1:], '--worker').returncode)
    build(args)
