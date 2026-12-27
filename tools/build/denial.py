"""Install official Denial OS packages from signed repositories for Piano."""
import json
import os
from pathlib import Path
import re
import subprocess

from build_piano_ram_bootstrap import guest_resolve
from desktop.defaults import COMMON, DESKTOP_DIR, KDE, install_overlay
from package.hooks import render

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / 'config/denial-os.json'
KEY = ROOT / 'config/keys/denial-repo-key.asc'
FINGERPRINT = 'AE4108FA5E91E26BE0EE331E0F5B3AD16E023091'
PACMAN_INCLUDE = 'Include = /etc/pacman.d/denial.conf'
SESSION = 'usr/share/wayland-sessions/denial.desktop'
COMPOSITOR = '/usr/bin/deniald'


def policy(root=ROOT):
    data = json.loads((Path(root) / 'config/denial-os.json').read_text())
    if data.get('schema_version') != 1:
        raise ValueError('Unsupported Denial OS configuration schema')
    if data['signing_key']['fingerprint'] != FINGERPRINT:
        raise ValueError('Denial OS signing key fingerprint mismatch')
    for repo in data['repositories']:
        if repo.get('sig_level') != 'Required TrustedOnly':
            raise ValueError('Denial OS repository signatures must stay Required TrustedOnly')
        if not repo.get('server', '').startswith('https://'):
            raise ValueError('Denial OS repository URL must use HTTPS')
    return data


def repo_fragment(data=None):
    data = policy() if data is None else data
    blocks = []
    for repo in data['repositories']:
        blocks.append(
            f"[{repo['name']}]\n"
            f"SigLevel = {repo['sig_level']}\n"
            f"Server = {repo['server']}\n"
        )
    return '\n'.join(blocks)


def pacman_configuration(text, data=None):
    """Place Denial OS repositories after [sunuefi] and protect Piano hardware."""
    data = policy() if data is None else data
    ignored = data.get('protected_hardware_ignorepkg', [])
    lines = []
    sections = []
    for line in text.splitlines(keepends=True):
        uncommented = line.split('#', 1)[0].strip()
        if uncommented == PACMAN_INCLUDE:
            continue
        if re.fullmatch(r'IgnorePkg\s*=\s*mesa-denial\b.*', uncommented):
            continue
        section = re.fullmatch(r'\[([^\]]+)\]', uncommented)
        if section:
            sections.append((len(lines), section[1]))
        lines.append(line)
    if not sections or sections[0][1] != 'options':
        raise ValueError('pacman.conf must start with [options]')
    if ignored:
        insert_opt = sections[0][0] + 1
        lines.insert(insert_opt, 'IgnorePkg = ' + ' '.join(ignored) + '\n')
        sections = [(idx + 1 if idx >= insert_opt else idx, name) for idx, name in sections]
    # Insert after Include = /etc/pacman.d/sunuefi.conf if present, otherwise before the first repo.
    insertion = None
    for idx, line in enumerate(lines):
        if line.split('#', 1)[0].strip() == 'Include = /etc/pacman.d/sunuefi.conf':
            insertion = idx + 1
            break
    if insertion is None:
        if len(sections) < 2:
            raise ValueError('pacman.conf must contain at least one repository section')
        insertion = sections[1][0]
    lines.insert(insertion, PACMAN_INCLUDE + '\n')
    return ''.join(lines)


def configure_pacman(rootfs, put, data=None):
    data = policy() if data is None else data
    put(rootfs, 'etc/pacman.d/denial.asc', (ROOT / data['signing_key']['file']).read_text())
    put(rootfs, 'etc/pacman.d/denial.conf', repo_fragment(data))
    config = guest_resolve(rootfs, '/etc/pacman.conf').read_text()
    put(rootfs, 'etc/pacman.conf', pacman_configuration(config, data))


def configure_thunar_terminal(rootfs, put):
    stock = guest_resolve(rootfs, '/etc/xdg/Thunar/uca.xml')
    if not stock.is_file():
        return
    original = stock.read_text()
    settings = original
    for opener in ('exo-open', 'xfce-open'):
        settings = settings.replace(
            f'{opener} --working-directory %f --launch TerminalEmulator',
            'xdg-terminal-exec --dir=%f')
    if settings == original:
        return
    relative = '.config/Thunar/uca.xml'
    put(rootfs, 'etc/skel/' + relative, settings)
    name = 'home/piano/' + relative
    home = guest_resolve(rootfs, '/home/piano')
    path = guest_resolve(rootfs, '/' + name)
    if home.is_dir() and not path.exists() and not path.is_symlink():
        directories = [directory for directory in (path.parent, path.parent.parent)
                       if not directory.exists()]
        put(rootfs, name, settings)
        owner = home.stat()
        for entry in (*directories, path):
            os.chown(entry, owner.st_uid, owner.st_gid)


def configure_applications(rootfs, put):
    browser = ('vector5.desktop'
               if guest_resolve(rootfs, '/usr/share/applications/vector5.desktop').is_file()
               else 'chromium.desktop')
    desktop = DESKTOP_DIR / 'denial'
    install_overlay(rootfs, desktop / 'overlay', put)
    put(rootfs, 'etc/xdg/denial-mimeapps.list',
        render(desktop / 'denial-mimeapps.list.in', browser=browser))
    put(rootfs, 'etc/xdg/fcitx5/profile', (COMMON / 'fcitx5/profile').read_text())
    configure_thunar_terminal(rootfs, put)


def configure_session(rootfs, put, data=None):
    data = policy() if data is None else data
    session = guest_resolve(rootfs, '/' + SESSION)
    if not session.is_file() or 'Exec=/usr/bin/denial-session' not in session.read_text().splitlines():
        raise ValueError('The Denial package did not install its Wayland session')
    config = 'etc/denial/session.conf'
    config_path = guest_resolve(rootfs, '/' + config)
    settings = config_path.read_text().splitlines() if config_path.is_file() else []
    defaults = tuple(data['session_environment'])
    missing = [setting for setting in defaults if setting not in settings]
    if missing:
        put(rootfs, config, '\n'.join([*settings, '', *missing]).lstrip('\n') + '\n')
    put(rootfs, 'etc/sddm.conf.d/10-sunuefi.conf', (DESKTOP_DIR / 'denial/10-sunuefi.conf').read_text())
    configure_applications(rootfs, put)
    name = 'sddm.service.d/20-native-kms.conf'
    put(rootfs, 'etc/systemd/system/' + name, (KDE / name).read_text())


def install_denial_os(rootfs):
    """Install official Denial OS packages from signed repositories into an Arch ARM root."""
    from assemble_rootfs import pacman_retry
    from build_nyarch_apps import guest_environment
    from build_release_rootfs import build_resolver, put, target

    data = policy()
    configure_pacman(rootfs, put, data)
    with build_resolver(rootfs), guest_environment(rootfs) as guest:
        guest(['pacman-key', '--add', '/etc/pacman.d/denial.asc'])
        guest(['pacman-key', '--lsign-key', FINGERPRINT])
        # Sync only the signed Denial repositories so Arch/SunUEFI ABI stays locked.
        sync_config = '/run/sunuefi-denial-sync.conf'
        put(rootfs, sync_config.lstrip('/'),
            '[options]\nArchitecture = aarch64\n\n' + PACMAN_INCLUDE + '\n')
        pacman_retry(guest, ['pacman', '--config', sync_config, '-Sy'])

        core = [f'denial/{pkg}' for pkg in data['core_packages']]
        phonewave = [f'denial-phone/{pkg}' for pkg in data['phonewave_packages']]
        desktop = list(data['desktop_packages'])
        pacman_retry(guest, ['pacman', '-S', '--needed', '--noconfirm',
                             *core, *phonewave, *desktop])

        queried = [*data['core_packages'], *data['phonewave_packages']]
        result = guest(['pacman', '-Q', *queried], text=True, stdout=subprocess.PIPE)
        versions = dict(line.split() for line in result.stdout.splitlines())
        guest(['env', 'LD_BIND_NOW=1', COMPOSITOR, '--version'])

        fonts = target(rootfs, 'etc/fonts/conf.d/10-nerd-font-symbols.conf')
        if not fonts.exists() and not fonts.is_symlink():
            fonts.symlink_to('/usr/share/fontconfig/conf.avail/10-nerd-font-symbols.conf')
        put(rootfs, 'etc/locale.gen', (COMMON / 'locale.gen').read_text())
        put(rootfs, 'etc/locale.conf', (COMMON / 'locale.conf').read_text())
        guest(['locale-gen'])
        localtime = target(rootfs, 'etc/localtime')
        localtime.unlink(missing_ok=True)
        localtime.symlink_to('/usr/share/zoneinfo/Asia/Shanghai')
        configure_session(rootfs, put, data)
        guest(['systemctl', 'enable', 'sddm.service'])
        for optional_unit in ('zram-swap.service', 'usb-sleep-inhibit.service'):
            unit = target(rootfs, 'usr/lib/systemd/system/' + optional_unit)
            if unit.is_file():
                guest(['systemctl', 'enable', optional_unit])
    return versions
