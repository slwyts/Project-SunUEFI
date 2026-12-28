"""Prevent regressions from Build products #52229255624 image failures.

* ubuntu-26.10: piano-boot-config ships /etc/apt/sources.list.d/sunuefi.sources (sid)
  as a conffile, while the Ubuntu rootfs pre-seeds the same path with stonking.
* fedora-gnome: Fedora 45 ships rpm 6, which refuses unsigned local RPMs.
* fedora-kde: KDE groups installed with --with-optional pull fcitx 4, which
  conflicts with the fcitx5 packages installed afterwards.
"""
import ast
from pathlib import Path
import tempfile
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
import build_fedora_rootfs as fedora


def source(relative):
    return (ROOT / relative).read_text()


def string_lists_containing(tree, marker):
    """Yield lists of string constants that contain marker (e.g. an rpm argv)."""
    for node in ast.walk(tree):
        if isinstance(node, (ast.List, ast.Tuple)):
            values = [e.value for e in node.elts if isinstance(e, ast.Constant)]
            if marker in values:
                yield values


class UbuntuConffileTests(unittest.TestCase):
    def test_boot_config_sources_differ_from_ubuntu_preseed(self):
        import build_ubuntu_rootfs as ubuntu
        boot = source('tools/package/boot.py')
        self.assertIn("install['etc/apt/sources.list.d/sunuefi.sources']", boot)
        self.assertIn('Suites: sid\\n', boot)
        preseed = ubuntu.sunuefi_ubuntu_sources(ubuntu.policy())
        self.assertIn('Suites: stonking', preseed)
        self.assertNotIn('Suites: sid', preseed)
        self.assertIn("release.put(rootfs, 'etc/apt/sources.list.d/sunuefi.sources'",
                      source('tools/build_ubuntu_rootfs.py'))

    def test_kernel_deb_install_keeps_existing_conffiles_without_prompting(self):
        tree = ast.parse(source('tools/package/kernel.py'))
        apt_argvs = [v for v in string_lists_containing(tree, 'DEBIAN_FRONTEND=noninteractive')]
        self.assertTrue(apt_argvs, 'kernel install apt-get invocation not found')
        for argv in apt_argvs:
            self.assertIn('Dpkg::Options::=--force-confold', argv)
            self.assertIn('Dpkg::Options::=--force-confdef', argv)
            # Options must precede the apt-get command arguments.
            self.assertLess(argv.index('apt-get'), argv.index('Dpkg::Options::=--force-confold'))


class FedoraUnsignedRpmTests(unittest.TestCase):
    def test_every_local_rpm_install_skips_signature_enforcement(self):
        found = 0
        for relative in ('tools/package/kernel.py', 'tools/build_fedora_rootfs.py',
                         'tools/stage_piano_firmware.py'):
            tree = ast.parse(source(relative))
            for node in ast.walk(tree):
                if not isinstance(node, (ast.List, ast.Tuple)):
                    continue
                values = [e.value for e in node.elts if isinstance(e, ast.Constant)]
                if 'rpm' in values and '-Uvh' in values:
                    found += 1
                    self.assertIn('--nosignature', values,
                                  f'{relative}:{node.lineno} installs local unsigned RPMs without --nosignature')
        self.assertGreaterEqual(found, 4)

    def test_sunuefi_rpm_repo_accepts_unsigned_packages_but_keeps_signed_metadata(self):
        cfg = fedora.policy()
        repo = fedora.sunuefi_repo_file(cfg)
        self.assertIn('\ngpgcheck=0\n', repo)
        self.assertIn('\nrepo_gpgcheck=1\n', repo)
        boot = source('tools/package/boot.py')
        start = boot.index("install['etc/yum.repos.d/sunuefi.repo'] = (")
        packaged = boot[start:boot.index("priority=10", start)]
        self.assertIn('gpgcheck=0\\n', packaged)
        self.assertIn('repo_gpgcheck=1\\n', packaged)
        # Fedora's own repositories keep package signature checks enabled.
        text = fedora.fedora_repo_config(cfg, '/etc/pki/rpm-gpg/RPM-GPG-KEY-fedora-45-primary',
                                         include_sunuefi=True)
        fedora_sections = text.split('[sunuefi]')[0]
        self.assertIn('gpgcheck=1', fedora_sections)
        self.assertNotIn('gpgcheck=0', fedora_sections)


class FedoraKdeFcitxTests(unittest.TestCase):
    def test_kde_package_install_allows_replacing_fcitx4_with_fcitx5(self):
        cfg = fedora.policy()
        _, pkg_cmd = fedora.guest_desktop_install_commands(cfg, 'kde')
        self.assertIn('fcitx5', pkg_cmd)
        self.assertIn('--allowerasing', pkg_cmd)
        self.assertEqual(pkg_cmd[pkg_cmd.index('install') + 1], '--allowerasing')

    def test_gnome_package_install_is_unchanged(self):
        cfg = fedora.policy()
        _, pkg_cmd = fedora.guest_desktop_install_commands(cfg, 'gnome')
        self.assertNotIn('--allowerasing', pkg_cmd)


class SteamOSGitLabArchiveTests(unittest.TestCase):
    URL = ('https://gitlab.freedesktop.org/pulseaudio/webrtc-audio-processing/-/archive/'
           'v2.1/webrtc-audio-processing-v2.1.tar.gz')

    def test_tag_archive_url_is_recognised_for_git_rebuild(self):
        import build_arch_package as builder
        match = builder.GITLAB_ARCHIVE.match(self.URL)
        self.assertIsNotNone(match)
        self.assertEqual(match.groups(), (
            'https://gitlab.freedesktop.org/pulseaudio/webrtc-audio-processing',
            'v2.1', 'webrtc-audio-processing-v2.1', 'tar.gz'))
        self.assertIsNone(builder.GITLAB_ARCHIVE.match(
            'https://download.kde.org/stable/plasma/6.6.5/kwin-6.6.5.tar.xz'))

    def test_checksum_mismatch_falls_back_to_git_archive(self):
        import hashlib
        from unittest.mock import patch
        import build_arch_package as builder
        rebuilt = b'rebuilt archive'
        digest = hashlib.sha256(rebuilt).hexdigest()
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            (work / 'PKGBUILD').write_text(
                'source=(' + self.URL + ')\nsha256sums=(' + digest + ')\n')

            def mismatch(url, target, checksum):
                raise ValueError('Package source checksum differs: ' + url)

            with patch.object(builder, 'download_source', side_effect=mismatch), \
                    patch.object(builder, 'gitlab_archive_bytes', return_value=rebuilt) as rebuild:
                builder.stage_sources(builder.run, folder, work)
            rebuild.assert_called_once_with(self.URL)
            self.assertEqual((work / 'webrtc-audio-processing-v2.1.tar.gz').read_bytes(), rebuilt)

    def test_git_archive_with_wrong_checksum_is_rejected(self):
        from unittest.mock import patch
        import build_arch_package as builder
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            (work / 'PKGBUILD').write_text(
                'source=(' + self.URL + ')\nsha256sums=(' + '0' * 64 + ')\n')

            def mismatch(url, target, checksum):
                raise ValueError('Package source checksum differs: ' + url)

            with patch.object(builder, 'download_source', side_effect=mismatch), \
                    patch.object(builder, 'gitlab_archive_bytes', return_value=b'other'):
                with self.assertRaisesRegex(ValueError, 'checksum differs'):
                    builder.stage_sources(builder.run, folder, work)
            self.assertFalse((work / 'webrtc-audio-processing-v2.1.tar.gz').exists())

    def test_every_gitlab_archive_source_has_a_pinned_checksum(self):
        import json
        import build_arch_package as builder
        found = []
        for path in ROOT.rglob('*.json'):
            if any(part in ('build', 'artifacts', '.git', 'vendor') for part in path.relative_to(ROOT).parts):
                continue
            text = path.read_text(errors='replace')
            if 'gitlab.freedesktop.org' not in text or '/-/archive/' not in text:
                continue
            def walk(node):
                if isinstance(node, dict):
                    url = node.get('url')
                    if isinstance(url, str) and builder.GITLAB_ARCHIVE.match(url):
                        found.append(url)
                        self.assertRegex(str(node.get('sha256', '')), r'^[0-9a-f]{64}$', url)
                    for value in node.values():
                        walk(value)
                elif isinstance(node, list):
                    for value in node:
                        walk(value)
            walk(json.loads(text))
        self.assertIn(self.URL, found)


class UbuntuKdumpChrootDetectionTests(unittest.TestCase):
    def test_debian_kernel_install_keeps_host_pid1_visible_to_ischroot(self):
        text = source('tools/package/kernel.py')
        text = text[text.index('def install('):]
        start = text.index("if package_format == 'debian':")
        end = text.index("elif package_format == 'rpm':")
        debian = text[start:end]
        self.assertIn("subprocess.run(['chroot', str(root),", debian)
        self.assertNotIn('guest_command(root', debian)
        guest = source('tools/build_chroot.py')
        self.assertIn("'--pid'", guest)
        self.assertIn("'--mount-proc='", guest)
        devices = source('tools/build_release_rootfs.py')
        self.assertIn("subprocess.run(['mount', '-t', 'proc'", devices)


class FedoraOverlayDependencyTests(unittest.TestCase):
    def test_published_overlay_install_can_resolve_fedora_dependencies(self):
        text = source('tools/build_fedora_rootfs.py')
        self.assertIn("requires=('iio-sensor-proxy', 'systemd', 'python3', 'erofs-utils')", text)
        self.assertNotIn("'--repo=sunuefi', *pkg_specs", text)
        self.assertIn("_dnf_guest(rootfs, ['install', '--allowerasing', *pkg_specs], log)", text)
        self.assertIn("'priority=10\\n'", text)


class FedoraKdeFcitxDataTests(unittest.TestCase):
    def test_legacy_fcitx4_selection_includes_data_but_not_fcitx5(self):
        installed = ['fcitx', 'fcitx-data', 'fcitx-libs', 'fcitx-gtk2', 'fcitx-gtk3',
                     'fcitx5', 'fcitx5-data', 'fcitx5-chinese-addons-data', 'plasma-desktop']
        self.assertEqual(fedora.legacy_fcitx4_packages(installed),
                         ['fcitx', 'fcitx-data', 'fcitx-gtk2', 'fcitx-gtk3', 'fcitx-libs'])

    def test_kde_removes_remaining_fcitx4_before_installing_fcitx5(self):
        text = source('tools/build_fedora_rootfs.py')
        removal = text.index("remove_legacy_fcitx4(rootfs, log)")
        install = text.index("_dnf_guest(rootfs, cmd_args, log)", removal)
        self.assertLess(removal, install)
        self.assertIn("desktop == 'kde' and index == len(commands) - 1", text)


if __name__ == '__main__':
    unittest.main()
