#!/usr/bin/env python3
"""Build versioned Piano DTB and standard kernel-install integration packages."""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile

from package.hooks import render

ROOT = Path(__file__).resolve().parents[2]
KERNEL_HOOKS = Path(__file__).with_name('kernel-hooks')
BOOT_SPACE_HOOK = Path(__file__).with_name('85-piano-boot-space.install')
BOOT_HISTORY_HOOK = Path(__file__).with_name('95-piano-boot-history.install')
PACMAN_BOOT_CONFIG_PKGREL = '3'
PACMAN_REPOSITORIES = ('sunuefi', 'sunuefi-steamos')
PUBLIC_REPOSITORY_URL = 'https://sunuefi-repo.okassets.uk'


def pacman_repository(name):
    if name not in PACMAN_REPOSITORIES:
        raise ValueError('Unknown Piano pacman repository: ' + name)
    return (f'[{name}]\nSigLevel = Required TrustedOnly\n'
            f'Server = {PUBLIC_REPOSITORY_URL}/pacman/$repo/os/$arch\n')


def dtb_package_name(release):
    return 'linux-piano-dtb-' + release.lower().replace('_', '-')


@contextmanager
def boot_package_workspace(build):
    # makepkg includes the recipe and build paths in .BUILDINFO.
    work = Path(build) / 'boot-packages'
    work.mkdir()
    try:
        yield work
    finally:
        shutil.rmtree(work)


def add_packages(plan, output, manifest, digest, *, image_modules=()):
    """Build the device tree, boot configuration and kernel metapackages."""
    release = plan['kernel_release']
    name = dtb_package_name(release)
    version = plan['version']
    abi_version = plan['abi_version']
    revision = plan['revision']
    epoch = str(plan['package_epoch'])
    arguments = [value for value in manifest['command_line'].split()
                 if value not in ('ro', 'rw') and
                 not value.startswith(('rdinit=', 'piano.root=', 'root='))]
    install = {
        'etc/kernel/install.conf': 'layout=bls\n',
        'usr/lib/kernel/devicetree': 'piano/board.dtb\n',
        'usr/lib/kernel/cmdline': ' '.join(dict.fromkeys(
            ['root=LABEL=PIANOROOT', 'rw', *arguments])) + '\n',
        # A nofail mount can finish after local-fs.target. Order the updater
        # after any scheduled ESP mount without pulling in a missing mount.
        'usr/lib/systemd/system/systemd-boot-update.service.d/20-piano-esp.conf':
            KERNEL_HOOKS / '20-piano-esp.conf',
        f'usr/lib/kernel/install.d/{BOOT_SPACE_HOOK.name}': BOOT_SPACE_HOOK,
        f'usr/lib/kernel/install.d/{BOOT_HISTORY_HOOK.name}': BOOT_HISTORY_HOOK,
        'usr/lib/kernel/install.d/89-piano-loaderentry-remove.install':
            KERNEL_HOOKS / '89-piano-loaderentry-remove.install',
    }
    # Debian's systemd-boot already supplies kernel and initramfs hooks.
    # Arch's kernel-install setup replaces the preset-based ALPM hooks while
    # retaining the distro's unmodified mkinitcpio and systemd plugins.
    if plan['format'] == 'debian':
        dependencies = ('systemd (>= 258), systemd-boot, systemd-boot-efi, '
                        'systemd-ukify, initramfs-tools, python3')
        install['usr/share/initramfs-tools/hooks/piano'] = KERNEL_HOOKS / 'debian/initramfs-piano'
        install['etc/apt/sources.list.d/sunuefi.sources'] = (
            f'Types: deb\nURIs: {PUBLIC_REPOSITORY_URL}/apt\n'
            'Suites: sid\nComponents: main\nArchitectures: arm64\n'
            'Signed-By: /usr/share/keyrings/sunuefi-archive-keyring.gpg\n')
    elif plan['format'] == 'rpm':
        dependencies = ('systemd >= 258', 'dracut', 'python3')
        install['etc/kernel/install.conf'] += 'initrd_generator=dracut\n'
        install['etc/dracut.conf.d/zz-piano.conf'] = KERNEL_HOOKS / 'rpm/zz-piano.conf'
        install['etc/yum.repos.d/sunuefi.repo'] = (
            '[sunuefi]\n'
            'name=Project SunUEFI Piano Fedora $releasever ($basearch)\n'
            f'baseurl={PUBLIC_REPOSITORY_URL}/rpm/fedora-$releasever/$basearch/\n'
            'enabled=1\n'
            'gpgcheck=1\n'
            'repo_gpgcheck=1\n'
            'gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-sunuefi\n'
            'priority=10\n')
    else:
        dependencies = "'systemd>=258' systemd-ukify mkinitcpio python"
        install['etc/kernel/install.conf'] += 'initrd_generator=mkinitcpio\n'
        pacman = KERNEL_HOOKS / 'pacman'
        install['etc/mkinitcpio.conf.d/zz-piano.conf'] = pacman / 'zz-piano.conf'
        for hook in ('95-piano-kernel-install.hook', '40-piano-kernel-remove.hook'):
            install[f'usr/share/libalpm/hooks/{hook}'] = pacman / hook
        install['usr/libexec/piano-kernel-transaction'] = pacman / 'piano-kernel-transaction'
        for repository in PACMAN_REPOSITORIES:
            install[f'etc/pacman.d/{repository}.conf'] = pacman_repository(repository)
    result = []
    with boot_package_workspace(plan['build']) as work:
        # The versioned device tree has its own ownership and can coexist with
        # older kernels; the normal kernel package owns in-tree generic DTBs.
        tree = work / 'dtb'
        destination = ('usr/lib/linux-image-' + release if plan['format'] == 'debian' else
                       'usr/lib/modules/' + release + '/dtb')
        (tree / destination / 'piano').mkdir(parents=True)
        dtb = tree / destination / 'piano/board.dtb'
        shutil.copyfile(Path(plan['kernel']) / 'board.dtb', dtb)
        if digest(dtb) != manifest['dtb']['sha256']:
            raise ValueError('Kernel DTB hash mismatch')
        trees = [(name, tree, 'Matched Piano device tree', '')]
        config = work / 'boot'
        for relative, content in install.items():
            path = config / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, Path):
                shutil.copyfile(content, path)
                path.chmod(0o755 if content.stat().st_mode & 0o111 else 0o644)
            else:
                path.write_text(content)
                path.chmod(0o644)
        if plan['format'] == 'pacman':
            for hook in ('60-mkinitcpio-remove.hook', '90-mkinitcpio-install.hook'):
                target = config / 'etc/pacman.d/hooks' / hook
                target.parent.mkdir(parents=True, exist_ok=True)
                target.symlink_to('/dev/null')
        if plan['format'] == 'debian':
            keyring = config / 'usr/share/keyrings/sunuefi-archive-keyring.gpg'
            keyring.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / 'config/keys/sunuefi-archive-keyring.gpg', keyring)
        elif plan['format'] == 'rpm':
            keyring = config / 'etc/pki/rpm-gpg/RPM-GPG-KEY-sunuefi'
            keyring.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / 'config/keys/sunuefi-archive-keyring.asc', keyring)
        else:
            keyring = config / 'usr/share/pacman/keyrings/sunuefi.gpg'
            keyring.parent.mkdir(parents=True, exist_ok=True)
            fingerprint = subprocess.check_output([
                'gpg', '--batch', '--with-colons', '--show-keys',
                ROOT / 'config/keys/sunuefi-archive-keyring.gpg'], text=True)
            primary = next(row.split(':')[9] for row in fingerprint.splitlines() if row.startswith('fpr:'))
            (keyring.parent / 'sunuefi-trusted').write_text(primary + ':4:\n')
            (keyring.parent / 'sunuefi-revoked').touch()
            shutil.copyfile(ROOT / 'config/keys/sunuefi-archive-keyring.gpg', keyring)
        trees.append(('piano-boot-config', config, 'Piano standard kernel-install integration', dependencies))
        if plan['format'] == 'debian':
            for kind in ('image', 'headers'):
                meta = work / ('meta-' + kind)
                meta.mkdir()
                depends = f'linux-{kind}-{release} (= {abi_version}-{revision})'
                if kind == 'image':
                    depends += (f', {name} (= {version}-{revision}), '
                                f'piano-boot-config (>= {version}-{revision})')
                    depends += ''.join(f', {package} (= {module_version})'
                                       for package, module_version in image_modules)
                trees.append(('linux-' + kind + '-piano', meta,
                              'Latest Piano Linux ' + kind, depends))
        elif plan['format'] == 'rpm':
            base = 'linux-piano-' + release.lower().replace('_', '-')
            for kind in ('image', 'headers'):
                meta = work / ('meta-' + kind)
                meta.mkdir()
                reqs = [f'{base}{"-headers" if kind == "headers" else ""} = {abi_version}-{revision}']
                if kind == 'image':
                    reqs.append(f'{name} = {version}-{revision}')
                    reqs.append(f'piano-boot-config >= {version}-{revision}')
                    reqs.extend(f'{package} = {module_version}'
                                for package, module_version in image_modules)
                trees.append(('linux-piano' + ('-headers' if kind == 'headers' else ''),
                              meta, 'Latest Piano Linux ' + kind, tuple(reqs)))
        else:
            base = plan['environment']['PACMAN_PKGBASE']
            # Versioned native packages keep old modules/headers available for
            # the old boot entries. Stable metapackages select the latest generation.
            native_release = re.sub(r'-rc(\d+)', r'rc\1', release, count=1)
            native_version = native_release.replace('-', '_') + '-1'
            for kind in ('image', 'headers'):
                meta = work / ('meta-' + kind)
                meta.mkdir()
                depends = base + ('-headers' if kind == 'headers' else '') + '=' + native_version
                if kind == 'image':
                    depends += ' ' + name + '=' + version + "-1 'piano-boot-config>=" + version + "-1'"
                    depends += ''.join(f' {package}={revision}' for package, revision in image_modules)
                trees.append(('linux-piano' + ('-headers' if kind == 'headers' else ''),
                              meta, 'Latest Piano Linux ' + kind, depends))
        for package_name, payload, description, depends in trees:
            # Keep packaging timestamps fixed for this revision.
            for path in (*payload.rglob('*'), payload):
                if not path.is_symlink():
                    os.utime(path, (int(epoch), int(epoch)))
            env = dict(os.environ, SOURCE_DATE_EPOCH=epoch, LC_ALL='C', TZ='UTC')
            if plan['format'] == 'debian':
                control = payload / 'DEBIAN'
                control.mkdir()
                (control / 'control').write_text(
                    f'Package: {package_name}\nVersion: {version}-{revision}\nArchitecture: all\n'
                    f'Maintainer: Project SunUEFI <slwyts@tuta.io>\nDescription: {description}\n' +
                    ('Depends: ' + depends + '\n' if depends else ''))
                conffiles = [path for path in payload.rglob('*')
                             if path.is_file() and path.relative_to(payload).parts[0] == 'etc']
                if conffiles:
                    (control / 'conffiles').write_text(''.join(
                        '/' + path.relative_to(payload).as_posix() + '\n' for path in conffiles))
                if package_name == 'piano-boot-config':
                    (control / 'triggers').write_text('activate-noawait update-initramfs\n')
                if package_name == name:
                    postinst = control / 'postinst'
                    postinst.write_text(render(
                        KERNEL_HOOKS / 'debian/dtb.postinst.in', kernel_release=release))
                    postinst.chmod(0o755)
                archive = output / f'{package_name}_{version}-{revision}_all.deb'
                subprocess.run(['dpkg-deb', '--root-owner-group', '--build', payload, archive],
                               env=env, check=True)
            elif plan['format'] == 'rpm':
                from package.rpm_builder import build_rpm

                reqs = list(depends) if isinstance(depends, (tuple, list)) else ([depends] if depends else [])
                post = None
                if package_name == name:
                    post = render(KERNEL_HOOKS / 'rpm/dtb.post.in', kernel_release=release)
                archive = build_rpm(
                    output, payload,
                    name=package_name,
                    version=version,
                    release=str(revision),
                    arch='noarch',
                    summary=description,
                    license_id='GPL-2.0-only',
                    requires=reqs,
                    post=post,
                    source_date_epoch=int(epoch),
                    env=env,
                )
            else:
                archive_source = work / (package_name + '.tar')
                with tarfile.open(archive_source, 'w') as archive:
                    for path in sorted(payload.rglob('*')):
                        if path.is_file() or path.is_symlink():
                            info = archive.gettarinfo(path, arcname=path.relative_to(payload))
                            info.uid = info.gid = 0
                            info.uname = info.gname = 'root'
                            info.mtime = int(epoch)
                            if info.isfile():
                                with path.open('rb') as stream:
                                    archive.addfile(info, stream)
                            else:
                                archive.addfile(info)
                recipe = work / ('recipe-' + package_name)
                recipe.mkdir()
                shutil.copy2(archive_source, recipe / 'payload.tar')
                pkgrel = PACMAN_BOOT_CONFIG_PKGREL if package_name == 'piano-boot-config' else '1'
                backup = None
                if package_name == 'piano-boot-config':
                    files = [path.relative_to(payload).as_posix()
                             for path in sorted(payload.rglob('*'))
                             if path.is_file() and not path.is_symlink() and
                             path.relative_to(payload).parts[0] == 'etc']
                    backup = ' '.join(files)
                (recipe / 'PKGBUILD').write_text(render(
                    KERNEL_HOOKS / 'pacman/boot.PKGBUILD.in',
                    name=package_name, version=version, revision=pkgrel,
                    description=description, depends=depends, backup=backup,
                    payload_sha256=digest(recipe / 'payload.tar')))
                env.update(PKGDEST=str(output), PKGEXT='.pkg.tar.zst', PACKAGER='Project SunUEFI <slwyts@tuta.io>')
                command = ['makepkg', '--noconfirm', '--nodeps']
                if os.geteuid() == 0:
                    subprocess.run(['chown', '-R', 'sunuefi-build:sunuefi-build', work], check=True)
                    command = ['runuser', '-u', 'sunuefi-build', '--', *command]
                subprocess.run(command, cwd=recipe, env=env, check=True)
                archive = output / f'{package_name}-{version}-{pkgrel}-any.pkg.tar.zst'
                if not archive.is_file():
                    raise ValueError('makepkg did not produce the expected package: ' + archive.name)
            result.append(archive)
    return result
