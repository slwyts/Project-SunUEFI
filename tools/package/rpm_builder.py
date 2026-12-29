"""Deterministic RPM package and SELinux policy module builder."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

SPEC = Path(__file__).resolve().parents[2] / 'linux/packaging/rpm/payload.spec'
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
              auto_provides=False,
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

    macros = {
        'name': name, 'version': sanitize_rpm_version(str(version)),
        'epoch': epoch, 'release': release, 'license': license_id,
        'summary': summary, 'description': description or summary, 'url': url,
        'requires': ', '.join(requires), 'provides': ', '.join(provides),
        'conflicts': ', '.join(conflicts), 'obsoletes': ', '.join(obsoletes),
        'auto_prov': 1 if auto_provides else None,
    }

    with tempfile.TemporaryDirectory(prefix='sunuefi-rpmbuild-') as tmp:
        top = Path(tmp)
        for sub in ('BUILD', 'BUILDROOT', 'RPMS', 'SOURCES', 'SPECS', 'SRPMS'):
            (top / sub).mkdir()
        sources = top / 'SOURCES'
        if files_lines:
            (sources / 'files').write_text('\n'.join(files_lines) + '\n')
            macros['files'] = 1
        for section, body in (('pre', pre), ('post', post), ('preun', preun), ('postun', postun)):
            if body:
                # Unlike inline scriptlets, rpmbuild keeps the last newline of -f files.
                (sources / section).write_text(body.rstrip())
                macros[section] = 1
        defines = []
        for key, value in macros.items():
            if value is not None and value != '':
                defines.extend(['--define', f'sunuefi_{key} {value}'])
        build_env = {
            **(env or os.environ),
            'SOURCE_DATE_EPOCH': str(source_date_epoch),
            'SUNUEFI_RPM_TREE': str(tree) if tree.is_dir() and any(tree.iterdir()) else '',
            'LC_ALL': 'C',
            'TZ': 'UTC',
        }
        subprocess.run([
            'rpmbuild', '-bb', '--nodeps', '--quiet',
            '--define', f'_topdir {top}',
            '--target', arch,
            *defines, str(SPEC),
        ], env=build_env, check=True)
        rpms = list((top / 'RPMS').rglob('*.rpm'))
        if len(rpms) != 1:
            raise ValueError(f'rpmbuild produced {len(rpms)} RPMs for {name}')
        built = rpms[0]
        dest = output_dir / built.name
        shutil.copyfile(built, dest)
        return dest
