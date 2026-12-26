"""Deterministic RPM package and SELinux policy module builder."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

STANDARD_DIRS = {
    'bin', 'boot', 'dev', 'etc', 'lib', 'lib64', 'opt', 'run', 'sbin', 'srv', 'usr', 'var',
    'etc/apt', 'etc/dracut.conf.d', 'etc/kernel', 'etc/modprobe.d', 'etc/modules-load.d',
    'etc/pki', 'etc/pki/rpm-gpg', 'etc/sysctl.d', 'etc/systemd', 'etc/systemd/system',
    'etc/tuned', 'etc/udev', 'etc/udev/rules.d', 'etc/wireplumber', 'etc/wireplumber/wireplumber.conf.d',
    'etc/yum.repos.d',
    'usr/bin', 'usr/lib', 'usr/lib/firmware', 'usr/lib/kernel', 'usr/lib/kernel/install.d',
    'usr/lib/modules', 'usr/lib/systemd', 'usr/lib/systemd/system', 'usr/lib/tuned',
    'usr/lib/tuned/profiles', 'usr/lib/udev', 'usr/lib/udev/rules.d',
    'usr/libexec', 'usr/sbin', 'usr/share', 'usr/share/doc', 'usr/share/licenses',
    'usr/share/selinux', 'usr/share/selinux/packages', 'usr/share/wireplumber',
    'usr/share/wireplumber/scripts', 'usr/src', 'usr/src/kernels',
}


def sanitize_rpm_version(version):
    """Map Debian/general versions to valid RPM Version strings (no hyphens)."""
    return version.replace('-', '.')


def split_rpm_version(version_release):
    """Split 'ver-rel' or 'epoch:ver-rel' into (epoch, version, release)."""
    epoch = None
    body = version_release
    if ':' in body:
        epoch, body = body.split(':', 1)
    if '-' in body:
        version, release = body.rsplit('-', 1)
    else:
        version, release = body, '1'
    return epoch, sanitize_rpm_version(version), release


def compile_selinux_module(te_path, out_pp):
    """Compile a .te SELinux type enforcement file into a loadable .pp package."""
    te_path, out_pp = Path(te_path), Path(out_pp)
    if not te_path.is_file():
        raise ValueError('Missing SELinux policy source: ' + str(te_path))
    for tool in ('checkmodule', 'semodule_package'):
        if not shutil.which(tool):
            raise ValueError('Missing SELinux compiler tool: ' + tool)
    out_pp.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='sunuefi-selinux-') as tmp:
        mod = Path(tmp) / (te_path.stem + '.mod')
        subprocess.run(['checkmodule', '-M', '-m', '-o', str(mod), str(te_path)], check=True)
        subprocess.run(['semodule_package', '-o', str(out_pp), '-m', str(mod)], check=True)
    return out_pp


def _rpm_escape(path):
    return '"' + path.replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%') + '"'


def build_rpm(output_dir, tree, *, name, version, release='1', arch='noarch',
              summary='Project SunUEFI package', description=None,
              license_id='MIT', url='https://github.com/slwyts/Project-SunUEFI',
              epoch=None, requires=(), provides=(), conflicts=(), obsoletes=(),
              config_paths=None, post=None, pre=None, postun=None, preun=None,
              source_date_epoch=0, env=None):
    """Build a deterministic binary RPM from a staged filesystem payload tree."""
    if not shutil.which('rpmbuild'):
        raise ValueError('Missing rpmbuild tool for RPM packaging')
    if not re.fullmatch(r'[A-Za-z0-9._+-]+', name):
        raise ValueError('Invalid RPM package name: ' + name)
    if arch not in ('noarch', 'aarch64'):
        raise ValueError('Unsupported RPM architecture: ' + arch)
    output_dir, tree = Path(output_dir).resolve(), Path(tree).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    config_set = set(config_paths or ())

    files_lines = []
    if tree.is_dir():
        for path in sorted(tree.rglob('*')):
            rel = path.relative_to(tree).as_posix()
            abs_path = '/' + rel
            if path.is_symlink() or path.is_file():
                is_cfg = rel in config_set or rel.startswith('etc/')
                prefix = '%config(noreplace) ' if (is_cfg and not path.is_symlink()) else ''
                files_lines.append(prefix + _rpm_escape(abs_path))
            elif path.is_dir() and rel not in STANDARD_DIRS:
                # Only own non-standard directories if they are empty or package-private.
                if not any(path.iterdir()):
                    files_lines.append('%dir ' + _rpm_escape(abs_path))

    spec_lines = [
        '%global __os_install_post %{nil}',
        '%global debug_package %{nil}',
        '%global _build_id_links none',
        '%global _binary_payload w3.zstdio',
        '%global _buildhost sunuefi',
        '%global clamp_mtime_to_source_date_epoch 1',
        '%global use_source_date_epoch_as_buildtime 1',
        'AutoReqProv: no',
        f'Name: {name}',
    ]
    if epoch is not None and str(epoch) != '':
        spec_lines.append(f'Epoch: {epoch}')
    spec_lines.extend([
        f'Version: {sanitize_rpm_version(str(version))}',
        f'Release: {release}',
        f'Summary: {summary}',
        f'License: {license_id}',
        f'URL: {url}',
        f'BuildArch: {arch}',
    ])
    for req in requires:
        spec_lines.append(f'Requires: {req}')
    for prov in provides:
        spec_lines.append(f'Provides: {prov}')
    for conf in conflicts:
        spec_lines.append(f'Conflicts: {conf}')
    for obs in obsoletes:
        spec_lines.append(f'Obsoletes: {obs}')
    spec_lines.extend([
        '',
        '%description',
        description or summary,
        '',
        '%install',
        'mkdir -p %{buildroot}',
        f'cp -a "{tree}/." %{{buildroot}}/' if tree.is_dir() and any(tree.iterdir()) else ':',
        '',
    ])
    for section, body in (('%pre', pre), ('%post', post), ('%preun', preun), ('%postun', postun)):
        if body:
            spec_lines.extend([section, body.rstrip(), ''])
    spec_lines.append('%files')
    spec_lines.append('%defattr(-,root,root,-)')
    spec_lines.extend(files_lines)
    spec_lines.append('')

    with tempfile.TemporaryDirectory(prefix='sunuefi-rpmbuild-') as tmp:
        top = Path(tmp)
        for sub in ('BUILD', 'BUILDROOT', 'RPMS', 'SOURCES', 'SPECS', 'SRPMS'):
            (top / sub).mkdir()
        spec = top / 'SPECS' / (name + '.spec')
        spec.write_text('\n'.join(spec_lines))
        build_env = {
            **(env or os.environ),
            'SOURCE_DATE_EPOCH': str(source_date_epoch),
            'LC_ALL': 'C',
            'TZ': 'UTC',
        }
        subprocess.run([
            'rpmbuild', '-bb', '--nodeps', '--quiet',
            '--define', f'_topdir {top}',
            '--target', arch,
            str(spec),
        ], env=build_env, check=True)
        rpms = list((top / 'RPMS').rglob('*.rpm'))
        if len(rpms) != 1:
            raise ValueError(f'rpmbuild produced {len(rpms)} RPMs for {name}')
        built = rpms[0]
        dest = output_dir / built.name
        shutil.copyfile(built, dest)
        return dest
