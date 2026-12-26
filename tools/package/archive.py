"""Read metadata from native Debian, pacman, and RPM archives."""
import subprocess


def debian_identity(path):
    output = subprocess.check_output(
        ['dpkg-deb', '-f', path, 'Package', 'Version', 'Architecture'], text=True)
    fields = dict(line.split(': ', 1) for line in output.splitlines())
    return fields['Package'], fields['Version'], fields['Architecture']


def pacman_info(archive):
    text = subprocess.check_output(['bsdtar', '-xOf', archive, '.PKGINFO'], text=True)
    fields = {}
    for line in text.splitlines():
        if ' = ' in line:
            name, value = line.split(' = ', 1)
            fields.setdefault(name, []).append(value)
    return fields


def pacman_identity(archive):
    fields = pacman_info(archive)
    names = ('pkgname', 'pkgver', 'arch')
    if any(len(fields.get(name, ())) != 1 for name in names):
        raise ValueError('Missing or repeated identity in ' + archive.name)
    return tuple(fields[name][0] for name in names)


def rpm_identity(path):
    output = subprocess.check_output(
        ['rpm', '-qp', '--nosignature', '--qf',
         '%{NAME}\n%|EPOCH?{%{EPOCH}:}:{}|%{VERSION}-%{RELEASE}\n%{ARCH}\n',
         str(path)],
        text=True, stderr=subprocess.DEVNULL)
    lines = output.splitlines()
    if len(lines) != 3 or any(not line for line in lines):
        raise ValueError('Missing or malformed RPM identity in ' + Path(path).name)
    return lines[0], lines[1], lines[2]


def rpm_extract_tar_bytes(path):
    """Convert an RPM payload to a tar stream via rpm2cpio + bsdtar."""
    cpio = subprocess.Popen(['rpm2cpio', str(path)], stdout=subprocess.PIPE)
    try:
        tar = subprocess.run(['bsdtar', '-cf', '-', '@-'], stdin=cpio.stdout,
                             stdout=subprocess.PIPE, check=True)
        cpio.stdout.close()
        rc = cpio.wait()
        if rc != 0:
            raise subprocess.CalledProcessError(rc, ['rpm2cpio', str(path)])
        return tar.stdout
    finally:
        if cpio.poll() is None:
            cpio.kill()
            cpio.wait()


from pathlib import Path  # noqa: E402
