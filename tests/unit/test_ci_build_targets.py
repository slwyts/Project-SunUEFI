"""Actual Git change lists select only affected product builds; full builds stay explicit."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
import ci_build_targets as targets

PRODUCTS = ['debian-gnome', 'debian-kde', 'ubuntu-26.10', 'fedora-gnome', 'fedora-kde',
            'nyarch-gnome', 'arch-kde', 'denial-os', 'steamos']


class CiBuildTargetsTests(unittest.TestCase):
    def test_native_recipe_changes_rebuild_all_users_of_each_patch(self):
        manifests = [ROOT / 'patches/debian-piano/series.json',
                     ROOT / 'patches/piano-sensors/5/series-rpm-pacman.json',
                     *(ROOT / 'linux/bsp/patches/mesa').glob('series-*.json')]
        users = {}
        for path in manifests:
            series = json.loads(path.read_text())
            for item in (path, *(path.parent / row['file'] for row in series['patches'])):
                users.setdefault(item, set()).update(series['targets'])
        for path, expected in users.items():
            with self.subTest(path=path):
                self.assertEqual(set(targets.select([path.relative_to(ROOT).as_posix()])), expected)
        self.assertEqual(targets.select(['linux/packaging/piano-sensors/Makefile']),
                         ['fedora-gnome', 'fedora-kde', 'nyarch-gnome', 'arch-kde', 'denial-os', 'steamos'])
        self.assertEqual(targets.select(['tools/build/arch_mesa.py']),
                         ['nyarch-gnome', 'arch-kde', 'denial-os', 'steamos'])

    def test_arch_images_share_two_abi_matched_provider_sets(self):
        for target in ('nyarch-gnome', 'arch-kde', 'denial-os', 'steamos'):
            selected = targets.select([], target)
            self.assertEqual(selected, [target])
            self.assertEqual(targets.overlay_targets(selected), ['nyarch-gnome', 'steamos'])
        self.assertEqual(targets.overlay_targets(['debian-kde']), ['debian-gnome'])
        self.assertEqual(targets.overlay_targets(['ubuntu-26.10']), ['ubuntu-26.10'])
        self.assertEqual(targets.overlay_targets(['fedora-kde']), ['fedora-gnome'])
        self.assertEqual(targets.overlay_targets(['fedora-gnome']), ['fedora-gnome'])
        self.assertEqual(targets.overlay_targets(['linux']), [])
        self.assertEqual(targets.overlay_targets(['uefi']), [])

    def test_incremental_routing_builds_only_affected_targets(self):
        # UEFI-only changes must not rebuild Linux or any distribution rootfs.
        self.assertEqual(targets.select(['uefi/core/product/PianoProductCore.c']), ['uefi'])
        self.assertEqual(targets.select(['uefi/platforms/pianoProductPkg/pianoProduct.dsc']), ['uefi'])
        self.assertEqual(targets.select(['uefi/platforms/pianoProductPkg/Setup.fdf.inc']), ['uefi'])
        self.assertEqual(targets.select(['tools/build_simpleinit.sh']), ['uefi'])
        self.assertEqual(targets.select(['patches/firmware/series.json']), ['uefi'])
        self.assertEqual(targets.shared_kinds(['uefi']), ['firmware'])

        # Kernel-only changes build only linux (kernel + repo packages), not all rootfs images.
        self.assertEqual(
            targets.select(['patches/linux/7.3/0665-LOCAL-arm64-dts-qcom-sm8750-piano-match-firmware-memory-reservations.patch']),
            ['linux'],
        )
        self.assertEqual(targets.select(['config/kernel-llvm.json']), ['linux'])
        self.assertEqual(targets.select(['tools/package/kernel-hooks/rpm/kernel.post.in']), ['linux'])
        self.assertEqual(targets.select(['tools/package/hooks.py']), PRODUCTS)
        self.assertEqual(targets.select(['tools/package/bsp-hooks/bsp.preinst.in']), PRODUCTS)
        self.assertEqual(targets.shared_kinds(['linux']), ['kernel'])

        # Combined UEFI + kernel change builds both shared layers without rebuilding distros.
        self.assertEqual(
            targets.select(['uefi/core/product/PianoProductCore.c', 'patches/linux/7.3/series.json']),
            ['uefi', 'linux'],
        )
        self.assertEqual(targets.shared_kinds(['uefi', 'linux']), ['firmware', 'kernel'])

        # Per-distro and per-desktop changes route strictly to affected distros.
        self.assertEqual(targets.select(['tools/build_gnome_shell_packages.py']), ['debian-gnome'])
        self.assertEqual(targets.select(['tools/build_control_center_packages.py']), ['debian-gnome'])
        self.assertEqual(targets.select(['tools/desktop/build_kwin_package.py']), ['debian-kde'])
        self.assertEqual(targets.select(['linux/desktops/gnome/defaults.ini.in']),
                         ['debian-gnome', 'ubuntu-26.10', 'fedora-gnome', 'nyarch-gnome'])
        self.assertEqual(targets.select(['config/ubuntu.json']), ['ubuntu-26.10'])
        self.assertEqual(targets.select(['tools/build_ubuntu_rootfs.py']), ['ubuntu-26.10'])
        self.assertEqual(targets.select(['config/fedora.json']), ['fedora-gnome', 'fedora-kde'])
        self.assertEqual(targets.select(['linux/bsp/fedora/selinux/piano-hardware.te']),
                         ['fedora-gnome', 'fedora-kde'])
        self.assertEqual(targets.select(['tools/build/distro_common.py']),
                         ['ubuntu-26.10', 'fedora-gnome', 'fedora-kde'])
        self.assertEqual(targets.select(['config/nyarch.json']), ['nyarch-gnome'])
        self.assertEqual(targets.select(['config/steamos.json']), ['steamos'])
        self.assertEqual(targets.select(['linux/bsp/steamos/kde/PKGBUILD.in']), ['steamos'])
        self.assertEqual(targets.select(['linux/bsp/arch/ffmpeg/PKGBUILD.in']),
                         ['nyarch-gnome', 'arch-kde', 'denial-os', 'steamos'])
        self.assertEqual(targets.select(['tools/build/policy-rc.d']),
                         ['debian-gnome', 'debian-kde', 'ubuntu-26.10'])
        self.assertEqual(targets.select(['patches/gamescope/series.json']), ['steamos'])
        self.assertEqual(targets.select(['tools/build_release_rootfs.py']), PRODUCTS)
        self.assertEqual(targets.select(['tools/build_nyarch_rootfs.py']),
                         ['nyarch-gnome', 'arch-kde', 'denial-os'])

    def test_desktop_defaults_rebuild_all_images_that_use_them(self):
        kde = ['debian-kde', 'fedora-kde', 'arch-kde', 'steamos']
        gnome = ['debian-gnome', 'ubuntu-26.10', 'fedora-gnome', 'nyarch-gnome']
        for name, images in (
            ('linux/desktops/gnome/autologin.conf.in', gnome),
            ('linux/desktops/gnome/nyarch/extensions.ini', ['nyarch-gnome']),
            ('linux/desktops/kde/config/kwinoutputconfig.json', kde),
            ('linux/desktops/kde/sddm.service.d/20-native-kms.conf',
             ['debian-kde', 'fedora-kde', 'arch-kde', 'denial-os', 'steamos']),
            ('linux/desktops/steamos/gamescope-wayland.desktop', ['steamos']),
            ('tools/prepare_steam_runtime.py', ['steamos']),
            ('tools/stage_steamos_desktop.py', ['steamos']),
            ('tools/prepare_debian_desktop.py', ['debian-gnome', 'debian-kde', 'arch-kde', 'steamos']),
            ('tools/stage_arch_piano.py', ['nyarch-gnome', 'arch-kde', 'denial-os', 'steamos']),
            ('tools/desktop/defaults.py', PRODUCTS),
            ('linux/desktops/catalog.json', PRODUCTS),
            ('linux/desktops/common/locale.conf', PRODUCTS),
            ('linux/rootfs/udev/release.rules', PRODUCTS),
        ):
            with self.subTest(name=name):
                self.assertEqual(targets.select([name]), images)

    def test_native_recipes_and_bootstrap_select_their_products(self):
        deb = ['debian-gnome', 'debian-kde', 'ubuntu-26.10']
        for name, images in (
            ('linux/packaging/kernel/debian/boot.control.in', ['linux']),
            ('linux/packaging/kernel/debian/v4l2loopback.control.in', ['linux']),
            ('linux/packaging/bsp/debian/control.in', deb),
            ('linux/packaging/camera/debian/control', deb),
            ('linux/packaging/keyboard-auth/debian/changelog.in', deb),
            ('linux/packaging/debian/service.rules', deb),
            ('linux/packaging/debian/initramfs.triggers', PRODUCTS),
            ('linux/packaging/rpm/payload.spec', PRODUCTS),
            ('tools/make_kernel_initramfs.py', PRODUCTS),
            ('tools/host/initramfs.c', PRODUCTS),
        ):
            with self.subTest(name=name):
                self.assertEqual(targets.select([name]), images)

    def test_denial_os_changes_do_not_select_unrelated_images(self):
        self.assertEqual(targets.overlay_targets(['denial-os']), ['nyarch-gnome', 'steamos'])
        self.assertEqual(targets.select(['config/denial-os.json']), ['denial-os'])
        self.assertEqual(targets.select(['config/keys/denial-repo-key.asc']), ['denial-os'])
        self.assertEqual(targets.select(['linux/desktops/denial/10-sunuefi.conf']), ['denial-os'])
        self.assertEqual(targets.select(['tools/build/denial.py']), ['denial-os'])
        self.assertEqual(targets.select(['linux/packaging/droidloom/build-debian.sh']), ['denial-os'])
        self.assertEqual(targets.select(['linux/packaging/droidloom/debian/changelog.in']), ['denial-os'])
        # Combining UEFI + a single distro stays incremental because kernel ABI is unchanged.
        self.assertEqual(targets.select(['config/denial-os.json', 'uefi/core/product/PianoProductCore.c']),
                         ['denial-os'])
        # Mixing kernel changes with any distro image rebuilds all distros so ESP and rootfs share one kernel ABI.
        self.assertEqual(targets.select(['config/denial-os.json', 'patches/linux/7.3/series.json']),
                         PRODUCTS)

    def test_shared_cross_cutting_inputs_and_manual_targets(self):
        self.assertEqual(targets.select(['tools/build/check_patch_series.py']), [])
        self.assertEqual(targets.select(['config/release.json']), PRODUCTS)
        self.assertEqual(targets.select(['sources.lock.json']), PRODUCTS)
        self.assertEqual(targets.select(['config/mesa.json']), PRODUCTS)
        self.assertEqual(targets.select(['patches/piano-sensors/import.patch']), PRODUCTS)
        self.assertEqual(targets.select(['linux/bsp/manifest.json']), PRODUCTS)
        self.assertEqual(targets.select(['android/native/piano-boot-request.c']), PRODUCTS)
        self.assertEqual(targets.select(['uefi/handoff/bootselect/BootRequest.h']), PRODUCTS)
        self.assertEqual(targets.select(['tools/export_installer.py']), PRODUCTS)
        self.assertEqual(targets.select(['docs/user/install-from-artifact.md']), PRODUCTS)
        self.assertEqual(targets.select(['README.md', 'docs/status.md']), [])
        self.assertEqual(targets.select([], 'all'), PRODUCTS)
        self.assertEqual(targets.select([], 'debian-gnome'), ['debian-gnome'])
        self.assertEqual(targets.select(['linux/config'], 'uefi'), ['uefi'])
        self.assertEqual(targets.select(['config/release.json'], 'linux'), ['linux'])
        with self.assertRaises(ValueError):
            targets.select([], 'unknown')

    def test_real_git_diff_and_new_push_fallback(self):
        with tempfile.TemporaryDirectory(prefix='ci-targets-') as temporary:
            root = Path(temporary)
            env = {**os.environ, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}
            def git(*args):
                return subprocess.check_output(['git', '-C', str(root), *args], env=env, text=True).strip()
            def commit(message):
                git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                    '-c', 'commit.gpgsign=false', 'commit', '-qm', message)
                return git('rev-parse', 'HEAD')

            def assert_changes(base, *paths):
                files = targets.changed_files(root, base)
                self.assertCountEqual(filter(None, files), paths)
                self.assertEqual(targets.select(files), PRODUCTS)

            git('init', '-q')
            git('config', 'diff.renames', 'true')
            (root / 'linux').mkdir(); (root / 'linux/config').write_text('base\n')
            (root / 'build.sh').write_text('shared\n'); git('add', '.')
            before = commit('base')
            (root / 'linux/config').write_text('new\n'); git('add', '.')
            modified = commit('Linux change')
            assert_changes(before, 'linux/config')
            self.assertEqual(targets.select(targets.changed_files(root, '0' * 40)), PRODUCTS)

            (root / 'docs').mkdir()
            git('mv', 'linux/config', 'docs/config')
            moved_out = commit('move out of product inputs')
            assert_changes(modified, 'linux/config', 'docs/config')
            (root / 'linux').mkdir(exist_ok=True)
            git('mv', 'docs/config', 'linux/settings')
            moved_in = commit('move into product inputs')
            assert_changes(moved_out, 'docs/config', 'linux/settings')

            git('rm', 'linux/settings')
            commit('remove product input')
            assert_changes(moved_in, 'linux/settings')

    def test_host_checks_changes_alone_do_not_select_products(self):
        check_files = ['.github/workflows/_checks.yml', 'tools/check_host.py',
                       'tests/unit/test_camera.py', 'tests/native/PianoBootOptionsTest.c']
        self.assertEqual(targets.select(check_files), [])
        self.assertEqual(targets.select([*check_files, '.github/workflows/_rootfs.yml']), PRODUCTS)
        self.assertEqual(targets.select([*check_files, 'tools/package/camera.py']), PRODUCTS)

    def test_download_publication_changes_do_not_rebuild_products(self):
        publication = [
            '.github/workflows/publish-release-images.yml', '.github/workflows/retry-downloads.yml',
            '.github/workflows/_downloads.yml', '.github/scripts/publish_build_downloads.py',
            '.github/scripts/publish_release_images.py', 'tools/ci_build_targets.py',
        ]
        self.assertEqual(targets.select(publication), [])
        self.assertEqual(targets.select([*publication, 'config/denial-os.json']),
                         ['denial-os'])
        self.assertEqual(targets.select([*publication, '.github/workflows/_rootfs.yml']), PRODUCTS)

    def test_linux_patch_documentation_does_not_rebuild_products(self):
        documentation = ['LICENSE.md', 'patches/linux/LICENSE', 'patches/linux/AGENTS.md',
                         'patches/linux/README.md', 'patches/linux/7.3/README.md']
        self.assertEqual(targets.select(documentation), [])
        self.assertEqual(targets.select([*documentation, 'patches/linux/7.3/series.json']), ['linux'])
        self.assertEqual(targets.select([*documentation, 'patches/linux/7.3/0001-LOCAL-fix.patch']),
                         ['linux'])

    def test_snapshot_refresh_workflow_changes_alone_do_not_rebuild_products(self):
        self.assertEqual(targets.select([
            '.github/workflows/refresh-debian-snapshot.yml',
            'tools/build/refresh_debian_snapshot.py',
        ]), [])

    def test_filter_publication_decouples_debian_and_arch_overlay_groups(self):
        all_overlays = targets.overlay_targets(PRODUCTS)
        # Arch failure must not block Debian, Ubuntu or Fedora publication/image builds.
        pub_ov, pub_root, skip_ov, skip_root = targets.filter_publication(
            all_overlays, PRODUCTS, ['debian-gnome', 'ubuntu-26.10', 'fedora-gnome', 'steamos']
        )
        self.assertEqual(pub_ov, ['debian-gnome', 'ubuntu-26.10', 'fedora-gnome'])
        self.assertEqual(pub_root, ['debian-gnome', 'debian-kde', 'ubuntu-26.10', 'fedora-gnome', 'fedora-kde'])
        self.assertEqual(skip_ov, ['nyarch-gnome', 'steamos'])
        self.assertEqual(skip_root, ['nyarch-gnome', 'arch-kde', 'denial-os', 'steamos'])

        # Debian, Ubuntu and Fedora failure must not block matched Arch + SteamOS publication.
        pub_ov, pub_root, skip_ov, skip_root = targets.filter_publication(
            all_overlays, PRODUCTS, ['nyarch-gnome', 'steamos']
        )
        self.assertEqual(pub_ov, ['nyarch-gnome', 'steamos'])
        self.assertEqual(pub_root, ['nyarch-gnome', 'arch-kde', 'denial-os', 'steamos'])
        self.assertEqual(skip_ov, ['debian-gnome', 'ubuntu-26.10', 'fedora-gnome'])
        self.assertEqual(skip_root, ['debian-gnome', 'debian-kde', 'ubuntu-26.10', 'fedora-gnome', 'fedora-kde'])

        # Total overlay failure still leaves an empty publishable list without raising.
        pub_ov, pub_root, skip_ov, skip_root = targets.filter_publication(all_overlays, PRODUCTS, [])
        self.assertEqual(pub_ov, [])
        self.assertEqual(pub_root, [])
        self.assertEqual(skip_ov, all_overlays)
        self.assertEqual(skip_root, PRODUCTS)


if __name__ == '__main__':
    unittest.main()
