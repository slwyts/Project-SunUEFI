"""Verify Fedora 45 ARM64 (GNOME Workstation & KDE Plasma) configuration, SELinux policy and RPM tooling."""
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
import build_fedora_rootfs as fedora
from package import camera, keyboard_auth, rpm_builder


class FedoraRootfsTests(unittest.TestCase):
    def test_policy_verifies_signed_fedora_45_mirrors_key_and_full_desktops(self):
        cfg = fedora.policy()
        self.assertEqual(cfg['releasever'], '45')
        self.assertEqual(cfg['arch'], 'aarch64')
        self.assertEqual(cfg['rpm_repository']['name'], 'rpm-fedora45')
        self.assertEqual(cfg['selinux']['mode'], 'enforcing')
        self.assertTrue((ROOT / cfg['selinux']['policy_source']).is_file())
        self.assertTrue((ROOT / cfg['gpg_key']['path']).is_file())

        gnome_groups, gnome_pkgs = fedora.desktop_install_specs(cfg, 'gnome')
        self.assertIn('@workstation-product-environment', gnome_groups)
        self.assertIn('gnome-shell', gnome_pkgs)
        self.assertIn('ibus-libpinyin', gnome_pkgs)
        self.assertIn('langpacks-zh_CN', gnome_pkgs)
        self.assertIn('selinux-policy-targeted', gnome_pkgs)

        kde_groups, kde_pkgs = fedora.desktop_install_specs(cfg, 'kde')
        self.assertIn('@kde-desktop-environment', kde_groups)
        self.assertIn('@kde-apps', kde_groups)
        self.assertIn('@kde-media', kde_groups)
        self.assertIn('plasma-desktop', kde_pkgs)
        self.assertIn('plasma-camera', kde_pkgs)
        self.assertIn('fcitx5-chinese-addons', kde_pkgs)

    def test_repo_config_enforces_gpgcheck_and_signed_sunuefi_rpm_repo(self):
        cfg = fedora.policy()
        text = fedora.fedora_repo_config(cfg, '/etc/pki/rpm-gpg/RPM-GPG-KEY-fedora-45-primary',
                                         include_sunuefi=True)
        self.assertIn('gpgcheck=1', text)
        self.assertIn('repo_gpgcheck=1', text)
        self.assertIn('https://dl.fedoraproject.org/pub/fedora/linux/releases/45/Everything/aarch64/os', text)
        self.assertIn('https://sunuefi-repo.okassets.uk/rpm/fedora-45/aarch64/', text)
        # Fedora's own repositories keep package signature checks; the SunUEFI
        # repository ships unsigned RPMs and relies on signed repodata checksums.
        fedora_sections, sunuefi_section = text.split('[sunuefi]')
        self.assertNotIn('gpgcheck=0', fedora_sections)
        self.assertIn('gpgcheck=0', sunuefi_section)
        self.assertIn('repo_gpgcheck=1', sunuefi_section)

    def test_plan_dry_runs_gnome_kde_and_packages_only_modes(self):
        with tempfile.TemporaryDirectory(prefix='sunuefi-fedora-plan-') as tmp:
            root = Path(tmp)
            for rel in ('config', 'linux/bsp/fedora/selinux', 'config/keys',
                        'artifacts/kernels/release', 'build/kernel-worktrees/src',
                        'vendor/firmware/piano-touch'):
                (root / rel).mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / 'config/fedora.json', root / 'config/fedora.json')
            shutil.copy2(ROOT / 'config/release.json', root / 'config/release.json')
            shutil.copy2(ROOT / 'config/keys/fedora-45-primary.asc',
                         root / 'config/keys/fedora-45-primary.asc')
            shutil.copy2(ROOT / 'linux/bsp/fedora/selinux/piano-hardware.te',
                         root / 'linux/bsp/fedora/selinux/piano-hardware.te')
            (root / 'artifacts/kernels/release/manifest.json').write_text('{}')
            (root / 'build/kernel-worktrees/src/Makefile').write_text('')
            (root / 'vendor/firmware/piano-touch/manifest.json').write_text('{}')

            gnome_plan = fedora.plan(
                'gnome', root / 'artifacts/kernels/release', root / 'build/kernel-worktrees/src',
                root / 'build/distros/fedora-gnome-piano', root=root)
            self.assertEqual(gnome_plan['target'], 'fedora-gnome')
            self.assertEqual(gnome_plan['selinux_mode'], 'enforcing')
            self.assertEqual(gnome_plan['missing_inputs'], [])

            kde_plan = fedora.plan(
                'kde', root / 'artifacts/kernels/release', root / 'build/kernel-worktrees/src',
                root / 'build/distros/fedora-kde-piano', root=root)
            self.assertEqual(kde_plan['target'], 'fedora-kde')
            self.assertEqual(kde_plan['missing_inputs'], [])

            ov_plan = fedora.plan(
                'gnome', root / 'artifacts/kernels/release', root / 'build/kernel-worktrees/src',
                root / 'build/distros/fedora-gnome-piano', root=root,
                packages_only=root / 'artifacts/packages/overlays/fedora-gnome')
            self.assertEqual(ov_plan['output'], str(root / 'build/distros/overlays/fedora-gnome'))

            with self.assertRaisesRegex(ValueError, 'fedora-gnome'):
                fedora.plan(
                    'kde', root / 'artifacts/kernels/release', root / 'build/kernel-worktrees/src',
                    root / 'build/distros/fedora-kde-piano', root=root,
                    packages_only=root / 'artifacts/packages/overlays/fedora-kde')

    def test_rpm_filenames_and_version_helpers(self):
        self.assertEqual(camera.filename('rpm', '1.0-1'), 'piano-camera-1.0-1.aarch64.rpm')
        self.assertEqual(keyboard_auth.filename('rpm', '1.0-1'), 'xiaomi-keyboard-auth-1.0-1.aarch64.rpm')
        self.assertEqual(rpm_builder.split_rpm_version('1:1.94.100-2.fc45'), ('1', '1.94.100', '2.fc45'))
        self.assertEqual(rpm_builder.split_rpm_version('27.0.0~devel-1'), (None, '27.0.0~devel', '1'))


    def test_updates_repository_uses_the_published_path_and_fallback_mirrors(self):
        cfg = fedora.policy()
        text = fedora.fedora_repo_config(cfg, '/etc/pki/rpm-gpg/RPM-GPG-KEY-fedora-45-primary')
        self.assertIn('https://dl.fedoraproject.org/pub/fedora/linux/updates/45/Everything/aarch64', text)
        self.assertNotIn('updates/45/Everything/aarch64/os', text)
        self.assertIn('https://mirrors.ustc.edu.cn/fedora/updates/45/Everything/aarch64', text)
        self.assertIn('retries=10', text)


    def test_mesa_build_deps_use_fedora_45_package_names(self):
        source = (ROOT / 'tools/build_fedora_rootfs.py').read_text()
        self.assertIn("'lm_sensors-devel'", source)
        self.assertIn("'libclc'", source)
        self.assertNotIn("'libsensors-devel'", source)
        self.assertNotIn("'libclc-devel'", source)


    def test_host_dnf_rejects_comps_group_install_and_bootstrap_uses_guest_dnf5(self):
        from contextlib import nullcontext
        from unittest import mock

        cfg = fedora.policy()
        with self.assertRaisesRegex(ValueError, 'comps group installs'):
            fedora._dnf_host(Path('/tmp/rootfs'), Path('/tmp/dnf.conf'), cfg,
                             ['group', 'install', '--with-optional', '@workstation-product-environment'],
                             Path('/tmp/build.log'))

        for desktop, expected_ids in (
            ('gnome', ['workstation-product-environment']),
            ('kde', ['kde-desktop-environment', 'kde-apps', 'kde-media']),
        ):
            cmds = fedora.guest_desktop_install_commands(cfg, desktop)
            self.assertEqual(len(cmds), 2)
            group_cmd, pkg_cmd = cmds
            self.assertIn('group', group_cmd)
            self.assertIn('--with-optional', group_cmd)
            for gid in expected_ids:
                self.assertIn(gid, group_cmd)
                self.assertNotIn('@' + gid, group_cmd)
            self.assertIn('install', pkg_cmd)

            with tempfile.TemporaryDirectory(prefix=f'sunuefi-fedora-bs-{desktop}-') as tmp:
                root = Path(tmp)
                rootfs = root / 'rootfs'
                work = root / 'work'
                work.mkdir()
                (rootfs / 'usr/bin').mkdir(parents=True)
                events = []

                def fake_host(rf, conf, c, args, log):
                    events.append(('host', list(args)))

                def fake_guest(rf, args, log):
                    self.assertFalse((rf / 'etc/yum.repos.d/sunuefi.repo').exists(),
                                     'sunuefi.repo should be written after desktop bootstrap')
                    events.append(('guest', list(args)))

                with mock.patch.object(fedora, '_run'), \
                     mock.patch.object(fedora, '_dnf_host', side_effect=fake_host), \
                     mock.patch.object(fedora, '_dnf_guest', side_effect=fake_guest), \
                     mock.patch.object(fedora.release, 'build_devices', return_value=nullcontext()), \
                     mock.patch.object(fedora.release, 'build_resolver', return_value=nullcontext()), \
                     mock.patch.object(fedora.platform, 'machine', return_value='aarch64'):
                    fedora.bootstrap_fedora(rootfs, work, cfg, desktop, root / 'build.log',
                                            builder_only=False)

                self.assertEqual(events[0], ('host', ['install', *fedora.MINIMAL_BOOTSTRAP_PACKAGES]))
                self.assertEqual([kind for kind, _ in events], ['host', 'guest', 'guest'])
                self.assertEqual(events[1][1], cmds[0])
                self.assertEqual(events[2][1], cmds[1])
                self.assertTrue((rootfs / 'etc/yum.repos.d/sunuefi.repo').is_file())


    def test_desktop_login_preserves_fedora_display_manager_and_autologin(self):
        import configparser
        import subprocess
        from unittest import mock

        cfg = fedora.policy()
        _, kde_packages = fedora.desktop_install_specs(cfg, 'kde')
        self.assertIn('plasma-login-manager', kde_packages)
        self.assertNotIn('sddm', kde_packages)
        self.assertNotIn('sddm-wayland-plasma', kde_packages)

        for desktop, manager, login_path in (
            ('kde', 'plasmalogin.service', 'etc/plasmalogin.conf.d/10-piano-autologin.conf'),
            ('gnome', 'gdm.service', 'etc/gdm/custom.conf'),
        ):
            with self.subTest(desktop=desktop), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                root = base / 'rootfs'
                units = root / 'usr/lib/systemd/system'
                enabled = root / 'etc/systemd/system'
                units.mkdir(parents=True)
                enabled.mkdir(parents=True)
                for unit in (manager, 'NetworkManager.service', 'sshd.service', 'bluetooth.service',
                             'tuned-ppd.service', 'piano-camerad.service', 'xiaomi-keyboard-auth.service',
                             'adsprpcd-sensorspd.service', 'systemd-boot-update.service'):
                    (units / unit).write_text('[Service]\n')
                display = enabled / 'display-manager.service'
                display.symlink_to('/usr/lib/systemd/system/' + manager)

                def run(argv, log, **kwargs):
                    args = list(map(str, argv))
                    self.assertEqual(args[:2], ['chroot', str(root)])
                    if args[2:] == ['dconf', 'update']:
                        return
                    self.assertEqual(args[2], 'systemctl')
                    if args[3] == 'enable':
                        for name in args[4:]:
                            unit = name if name.endswith('.service') else name + '.service'
                            target = '/usr/lib/systemd/system/' + unit
                            if not (units / unit).exists():
                                raise subprocess.CalledProcessError(1, args)
                            if unit in ('gdm.service', 'sddm.service', 'plasmalogin.service'):
                                if not display.is_symlink():
                                    display.symlink_to(target)
                                elif str(display.readlink()) != target:
                                    raise subprocess.CalledProcessError(1, args)
                            else:
                                (enabled / unit).symlink_to(target)
                    elif args[3:] == ['set-default', 'graphical.target']:
                        (enabled / 'default.target').symlink_to('/usr/lib/systemd/system/graphical.target')
                    else:
                        self.fail('Unexpected command: ' + repr(args))

                if desktop == 'kde':
                    fedora.release.put(root, 'etc/sddm.conf.d/10-piano-autologin.conf', '[Autologin]\n')
                with mock.patch.object(fedora, '_run', side_effect=run):
                    fedora.configure_desktop_services(root, cfg, desktop, base / 'build.log')

                self.assertEqual(str(display.readlink()), '/usr/lib/systemd/system/' + manager)
                self.assertTrue((enabled / 'systemd-boot-update.service').is_symlink())
                self.assertEqual(str((enabled / 'default.target').readlink()),
                                 '/usr/lib/systemd/system/graphical.target')
                login = configparser.ConfigParser()
                login.optionxform = str
                login.read(root / login_path)
                if desktop == 'kde':
                    self.assertEqual(login['Autologin']['User'], 'piano')
                    self.assertIn(login['Autologin']['Session'], ('plasma', 'plasma.desktop'))
                    self.assertFalse(login['Autologin'].getboolean('Relogin'))
                    self.assertFalse((root / 'etc/sddm.conf.d/10-piano-autologin.conf').exists())
                else:
                    self.assertTrue(login['daemon'].getboolean('AutomaticLoginEnable'))
                    self.assertEqual(login['daemon']['AutomaticLogin'], 'piano')

if __name__ == '__main__':
    unittest.main()
