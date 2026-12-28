"""Prevent regressions from Build products #52229255624 image failures.

* ubuntu-26.10: piano-boot-config ships /etc/apt/sources.list.d/sunuefi.sources (sid)
  as a conffile, while the Ubuntu rootfs pre-seeds the same path with stonking.
* fedora-gnome: Fedora 45 ships rpm 6, which refuses unsigned local RPMs.
* fedora-kde: KDE groups installed with --with-optional pull fcitx 4, which
  conflicts with the fcitx5 packages installed afterwards.
"""
import ast
from pathlib import Path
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


if __name__ == '__main__':
    unittest.main()
