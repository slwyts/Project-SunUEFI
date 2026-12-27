"""Keep build commands and their helpers inside temporary chroot environments."""
import json
import os
from pathlib import Path
import re
import select
import shutil
import signal
import stat
import subprocess
import sys
import time
from urllib.parse import urlsplit


def run_logged(argv, log, *, env=None, input_text=None, capture_output=False, text=False):
    """Log commands to a path and return captured output to package readers."""
    command = list(map(str, argv))
    with log.open('a') as stream:
        stream.write('+ ' + ' '.join(command) + '\n')
        stream.flush()
        return subprocess.run(command, env=env, input=input_text, text=text or input_text is not None,
                              stdout=subprocess.PIPE if capture_output else stream,
                              stderr=stream if capture_output else subprocess.STDOUT, check=True)


def install_policy_rc_d(path):
    """Prevent package scripts from starting services inside a build root."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        path.unlink()
    shutil.copyfile(Path(__file__).with_name('build') / 'policy-rc.d', path)
    path.chmod(0o755)


def guest_command(root, args):
    """Return after the command's descendants have exited, even after chroot changes."""
    root = Path(root)
    return ['unshare', '--pid', '--fork', '--kill-child',
            '--mount-proc=' + str(root / 'proc'), 'chroot', str(root),
            *map(str, args)]


def arch_mirror_url(url):
    address = urlsplit(url)
    if (address.scheme != 'https' or not address.hostname or address.username is not None or
            '?' in url or '#' in url or any(char.isspace() for char in url)):
        raise ValueError('The Arch Linux ARM build mirror must be a public HTTPS URL')
    return url.rstrip('/')


def arch_mirror_urls(urls):
    """Validate the ordered Arch Linux ARM build mirrors."""
    if not isinstance(urls, (list, tuple)) or not urls:
        raise ValueError('The Arch Linux ARM build mirrors must be a nonempty HTTPS list')
    return [arch_mirror_url(url) for url in urls]


def pacman_build_config(root, *, mirrors=None):
    """Select Arch build mirrors without editing the installed configuration."""
    root = Path(root)
    if mirrors is None and root.name == 'rootfs':
        manifest = root.parent / 'manifest.json'
        if manifest.is_file():
            record = json.loads(manifest.read_text())
            if record.get('distro') == 'arch':
                mirrors = record.get('pacman_build_mirrors')

    text = (root / 'etc/pacman.conf').read_text()
    # The host mount paths are not reachable from the build chroot.
    text = re.sub(r'^\s*CheckSpace\s*$', '# CheckSpace (build chroot)', text, flags=re.M)
    if mirrors is None:
        return text
    servers = [arch_mirror_url(mirror) + '/$arch/$repo' for mirror in arch_mirror_urls(mirrors)]
    text, includes = re.subn(r'^([ \t]*)Include[ \t]*=[ \t]*/etc/pacman\.d/mirrorlist[ \t]*(?:#.*)?$',
                            lambda match: '\n'.join(match[1] + 'Server = ' + server
                                                    for server in servers), text, flags=re.M)
    if not includes:
        raise ValueError('Arch Linux ARM configuration does not include /etc/pacman.d/mirrorlist')
    return text


def remove_pacman_sockets(root):
    """Remove dead IPC endpoints, not pacman's keys, trust or package state."""
    directory = Path(root) / 'etc/pacman.d/gnupg'
    for path in directory.glob('S.*'):
        if stat.S_ISSOCK(path.lstat().st_mode):
            path.unlink()


def stop_helpers(root):
    """Terminate only processes whose chroot is this build's root directory."""
    root = Path(root).resolve()
    if root == Path('/'):
        raise ValueError('Refusing to stop processes in the host root')
    pending = {}
    poller = select.poll()
    try:
        for proc in Path('/proc').glob('[0-9]*'):
            fd = None
            try:
                if not (proc / 'root').samefile(root):
                    continue
                fd = os.pidfd_open(int(proc.name))
                # The PID may have exited or been reused while opening it.
                if not (proc / 'root').samefile(root):
                    os.close(fd)
                    continue
                print(f'Stopping build helper {proc.name} in {root}', file=sys.stderr)
                signal.pidfd_send_signal(fd, signal.SIGTERM)
                poller.register(fd, select.POLLIN)
                pending[fd] = proc.name
            except (FileNotFoundError, ProcessLookupError, PermissionError):
                if fd is not None:
                    os.close(fd)
        # GnuPG's --kill command requests shutdown but need not wait for exit.
        # pidfds let us wait without confusing zombies or reused PIDs.
        for timeout, terminate in ((2000, False), (1000, True)):
            if not pending:
                break
            if terminate:
                for fd in pending:
                    try:
                        signal.pidfd_send_signal(fd, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
            deadline = time.monotonic() + timeout / 1000
            while pending:
                remaining = max(0, int((deadline - time.monotonic()) * 1000))
                for fd, _ in poller.poll(remaining):
                    poller.unregister(fd)
                    os.close(fd)
                    del pending[fd]
                if time.monotonic() >= deadline:
                    break
        if pending:
            raise RuntimeError(f'Build helpers did not exit: {list(pending.values())}')
    finally:
        for fd in pending:
            os.close(fd)
