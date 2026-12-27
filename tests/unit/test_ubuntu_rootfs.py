"""Verify Ubuntu 26.10 (stonking) policy, APT sources, planning, and repo isolation."""
from functools import partial
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tools/repo'))
import build_ubuntu_rootfs as ubuntu
import publish as repo_publish


class UbuntuRootfsTests(unittest.TestCase):
    def test_package_download_can_read_the_guest_account_and_log_other_commands(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / 'build.log'
            run = partial(ubuntu._run, log=log)
            result = run(['getent', 'passwd', str(os.getuid())], capture_output=True, text=True)
            self.assertEqual(int(result.stdout.split(':')[2]), os.getuid())
            self.assertNotIn(result.stdout, log.read_text())
            run(['cat'], input_text='package output\n')
            self.assertIn('package output\n', log.read_text())

    def test_policy_selects_full_ubuntu_26_10_desktop_and_signed_sources(self):
        cfg = ubuntu.policy(ROOT)
        self.assertEqual(cfg['suite'], 'stonking')
        self.assertEqual(cfg['version'], '26.10')
        self.assertEqual(cfg['apt_repository']['name'], 'apt-ubuntu')
        self.assertEqual(cfg['apt_repository']['suite'], 'stonking')
        pkgs = set(cfg['desktop_packages'])
        self.assertTrue({
            'ubuntu-desktop', 'language-pack-zh-hans', 'language-pack-gnome-zh-hans',
            'fonts-noto-cjk', 'ibus-libpinyin', 'flatpak', 'gnome-software-plugin-flatpak',
            'epiphany-browser', 'tuned-ppd', 'fprintd', 'snapd', 'initramfs-tools',
        } <= pkgs)
        # Snap-transition stubs are excluded during chroot install without removing snapd.
        args = ubuntu.desktop_install_args(cfg)
        self.assertIn('--install-recommends', args)
        self.assertIn('ubuntu-desktop', args)
        self.assertIn('firefox-', args)
        self.assertIn('thunderbird-', args)
        self.assertIn('snapd', args)

    def test_sources_deb822_uses_signed_ports_and_isolated_apt_ubuntu_suite(self):
        cfg = ubuntu.policy(ROOT)
        src = ubuntu.ubuntu_sources_deb822(cfg)
        self.assertIn('URIs: https://ports.ubuntu.com/ubuntu-ports', src)
        self.assertIn('Suites: stonking stonking-updates stonking-security', src)
        self.assertIn('Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg', src)
        sun = ubuntu.sunuefi_ubuntu_sources(cfg)
        self.assertIn('URIs: https://sunuefi-repo.okassets.uk/apt-ubuntu', sun)
        self.assertIn('Suites: stonking', sun)
        self.assertIn('Signed-By: /usr/share/keyrings/sunuefi-archive-keyring.gpg', sun)
        self.assertEqual(repo_publish.APT_REPOSITORIES['apt-ubuntu'], 'stonking')

    def test_plan_dry_runs_both_packages_only_and_full_image_modes(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for rel in ('config', 'artifacts/kernels/release', 'build/kernel-worktrees/release-kernel',
                        'vendor/firmware/piano-touch', 'upstream/piano-sensors-current/piano-sensors'):
                (root / rel).mkdir(parents=True)
            (root / 'config/ubuntu.json').write_bytes((ROOT / 'config/ubuntu.json').read_bytes())
            (root / 'config/release.json').write_bytes((ROOT / 'config/release.json').read_bytes())
            (root / 'artifacts/kernels/release/manifest.json').write_text('{}')
            (root / 'build/kernel-worktrees/release-kernel/Makefile').write_text('x')
            (root / 'vendor/firmware/piano-touch/manifest.json').write_text('{}')

            pkg_out = root / 'artifacts/packages/overlays/ubuntu-26.10'
            rec_pkg = ubuntu.plan(
                root / 'artifacts/kernels/release',
                root / 'build/kernel-worktrees/release-kernel',
                root / 'build/distros/ubuntu-26.10-piano',
                root=root,
                packages_only=pkg_out,
            )
            self.assertEqual(rec_pkg['missing_inputs'], [])
            self.assertEqual(Path(rec_pkg['output']), root / 'build/distros/overlays/ubuntu-26.10')

            manifest = root / 'ubuntu-ov.json'
            manifest.write_text(json.dumps({
                'schema_version': 1, 'target': 'ubuntu-26.10', 'repo': 'apt-ubuntu',
                'packages': {'mesa_1_arm64.deb': {'name': 'mesa', 'version': '1', 'architecture': 'arm64', 'sha256': '0' * 64}},
            }))
            rec_img = ubuntu.plan(
                root / 'artifacts/kernels/release',
                root / 'build/kernel-worktrees/release-kernel',
                root / 'build/distros/ubuntu-26.10-piano',
                root=root,
                published_packages=manifest,
            )
            self.assertEqual(rec_img['missing_inputs'], [])
            self.assertEqual(rec_img['suite'], 'stonking')



    def test_bootstrap_uses_sha512_debootstrap_and_mirror_list(self):
        cfg = ubuntu.policy(ROOT)
        self.assertEqual(cfg['mirrors'][0], cfg['mirror'])
        self.assertGreaterEqual(len(cfg['mirrors']), 3)
        self.assertTrue((ROOT / 'vendor/debootstrap/functions').is_file())
        self.assertIn('SHA512:', (ROOT / 'vendor/debootstrap/functions').read_text())
        self.assertTrue((ROOT / 'vendor/debootstrap/scripts/debian-common').is_file())
        sources = ubuntu.ubuntu_sources_deb822(cfg)
        for mirror in cfg['mirrors']:
            self.assertIn(mirror, sources)

    def test_vendored_gutsy_mounts_proc_before_rust_coreutils_true(self):
        gutsy = (ROOT / 'vendor/debootstrap/scripts/gutsy').read_text()
        second_stage = gutsy.split('second_stage_install () {', 1)[1]
        self.assertLess(second_stage.index('\tsetup_proc\n'), second_stage.index('\tin_target /bin/true\n'))
        source = (ROOT / 'tools/build_ubuntu_rootfs.py').read_text()
        self.assertIn("vendored / 'scripts' / configured_script.name", source)
        self.assertIn("rootfs / 'debootstrap/debootstrap.log'", source)


if __name__ == '__main__':
    unittest.main()
