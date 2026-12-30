"""Release policy and dry planning with disposable trees; no APT/device/root calls."""
import copy
from contextlib import nullcontext
import importlib.util
from importlib.machinery import SourceFileLoader
import json
import os
from pathlib import Path
import subprocess
import stat
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT / 'tools'))
SPEC = importlib.util.spec_from_file_location('release_rootfs', PROJECT / 'tools/build_release_rootfs.py')
builder = importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(builder)
CONFIG = json.loads((PROJECT / 'config/release.json').read_text())
BOOT = (PROJECT / 'linux/userspace/disk-bootstrap').read_text()
LOADER = SourceFileLoader('canonical_label_adapter', str(PROJECT / 'linux/userspace/piano-ram-hardware-prepare'))
ADAPTER_SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
adapter = importlib.util.module_from_spec(ADAPTER_SPEC); LOADER.exec_module(adapter)


class ReleaseRootTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(); self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.output = self.root / 'build/distros/release'; self.rootfs = self.output / 'rootfs'
        self.kernel = self.root / 'artifacts/kernels/release'; self.source = self.root / 'build/kernel-worktrees/release-kernel'
        for path in (self.kernel, self.source, self.root / 'config'):
            path.mkdir(parents=True)
        (self.kernel / 'manifest.json').write_text('{}'); (self.source / 'Makefile').write_text('fixture')
        (self.root / 'config/release.json').write_text(json.dumps(CONFIG))
        series = self.root / CONFIG['kernel']['patch_series']
        series.parent.mkdir(parents=True)
        series.write_text(json.dumps({'target_tree': 'd' * 40}))
        debug = self.root / 'linux/userspace/piano-debug-bootstrap'
        debug.parent.mkdir(parents=True); debug.write_text('#!/bin/sh\nexit 0\n')
        (debug.parent / 'piano-boot-request').write_text('#!/bin/sh\nexit 0\n')
        self.m = {'source_commit': 'a' * 40, 'source_clean': True, 'root_policy': 'LABEL=PIANOROOT',
                  'command_line': 'rdinit=/pianoinit piano.root=LABEL=PIANOROOT', 'kernel_release': 'fixture-release'}

    def planned(self, desktop='gnome'):
        with patch.object(builder.modules, 'inspect', return_value=(self.m, 'b' * 64)), patch.object(builder, 'repository', return_value='a' * 40):
            return builder.plan(self.kernel, self.source, self.output, root=self.root, desktop=desktop)

    def test_static_helpers_use_the_build_toolchain_and_the_target_pen_calibration(self):
        cross = self.root / 'cross-sysroot'
        cross.mkdir()
        for machine, sysroot in [('aarch64', Path('/')), ('x86_64', cross)]:
            with self.subTest(machine=machine), patch.object(builder.platform, 'machine', return_value=machine), \
                    patch.object(builder, 'capture', return_value=str(cross)) as query, \
                    patch.object(builder.runtime, 'stage') as stage, \
                    patch.object(builder, 'native_boot_request') as boot_request:
                commands = []
                builder.stage_static_helpers(self.rootfs, self.output, self.kernel, self.source,
                                             self.root / 'kernel-build', commands.append)
                command, = commands
                self.assertEqual(command[1], PROJECT / 'tools/build_release_helpers.py')
                self.assertEqual(command[command.index('--sysroot') + 1], sysroot)
                self.assertEqual(command[command.index('--firmware-root') + 1], self.rootfs)
                if machine == 'x86_64':
                    query.assert_called_once_with(['aarch64-linux-gnu-gcc', '-print-sysroot'])
                else:
                    query.assert_not_called()
                stage.assert_called_once_with(self.output / 'runtime', self.rootfs)
                boot_request.assert_called_once_with(self.rootfs, self.output, sysroot=sysroot)

    def test_kde_selects_its_desktop_packages(self):
        config = copy.deepcopy(CONFIG)
        (self.root / 'config/release.json').write_text(json.dumps(config))
        packages = self.planned('kde')['config']['debian']['extra_packages']
        self.assertTrue({'kde-standard', 'kinfocenter', 'powerdevil', 'upower', 'chromium'} <= set(packages))
        self.assertFalse(any(p.startswith('ibus') or p.startswith('gnome') for p in packages))

    def test_every_release_desktop_requires_native_power_profiles(self):
        for desktop, packages in (('gnome', {'gnome-shell', 'gdm3'}),
                                  ('kde', {'plasma-workspace', 'sddm', 'powerdevil'})):
            with self.subTest(desktop=desktop):
                config = self.planned(desktop)['config']
                installed = dict.fromkeys(
                    {*packages, 'systemd-sysv', 'pipewire', 'network-manager', 'wireless-regdb',
                     'tuned', 'tuned-ppd',
                     *config['debian']['extra_packages']}, 'fixture')
                with self.assertRaisesRegex(ValueError, 'packages are not installed: piano-power-profiles$'):
                    builder.default_system_record(self.rootfs, installed, config, desktop)

    def policy_tree(self):
        for name in ('usr/lib/piano', 'etc/systemd/system', 'etc/ssh', 'home/piano/.ssh', 'root/.ssh', 'dev', 'proc', 'sys', 'run'):
            (self.rootfs / name).mkdir(parents=True, exist_ok=True)
        (self.rootfs / 'usr/lib/piano/piano-ram-hardware-prepare').write_text('real adapter fixture')
        for name in ('piano-display.service', 'piano-touch.service', 'piano-keyboard.service', 'piano-audio.service'):
            (self.rootfs / 'etc/systemd/system' / name).write_text('hardware fixture ' + name)

    def test_plan_does_not_create_output_or_execute_commands(self):
        with patch.object(builder.subprocess, 'run', side_effect=AssertionError('plan executed a command')):
            result = self.planned()
        self.assertEqual(result['status'], 'PLAN_ONLY'); self.assertEqual(result['root_policy'], 'LABEL=PIANOROOT')
        self.assertNotIn('mesa_dir', result)
        self.assertIsNone(result['sensors_dir'])
        self.assertIsNone(result['ffmpeg_dir'])
        self.assertEqual(result['config']['debian']['suite'], 'sid')
        self.assertTrue(any('build-rootfs.sh' in step for step in result['steps']))
        self.assertFalse(self.output.exists())

    def test_package_phase_uses_a_separate_builder_and_has_no_image_inputs(self):
        packages = self.root / 'artifacts/packages/overlays/debian-gnome'
        with patch.object(builder.modules, 'inspect', return_value=(self.m, 'b' * 64)), \
                patch.object(builder, 'repository', return_value=self.m['source_commit']):
            result = builder.plan(self.kernel, self.source, self.output, root=self.root,
                                  packages_only=packages)
            self.assertEqual(result['packages_only'], str(packages))
            self.assertEqual(Path(result['output']), self.root / 'build/distros/overlays/debian-gnome')
            self.assertNotIn('firmware', result['missing_inputs'])
            self.assertNotIn('public rootfs builder', result['missing_inputs'])
            self.assertNotIn('AudioReach topology macros', result['missing_inputs'])
            with self.assertRaisesRegex(ValueError, 'separate .* directory'):
                builder.plan(self.kernel, self.source, self.output.parent / 'product-image',
                             root=self.root, packages_only=packages)
        self.assertFalse(packages.exists())
        self.assertFalse(Path(result['output']).exists())
        self.assertIn('public rootfs builder', self.planned()['missing_inputs'])

    def test_package_phase_resume_requires_a_package_build_root(self):
        packages = self.root / 'artifacts/packages/overlays/debian-gnome'
        output = self.root / 'build/distros/overlays/debian-gnome'
        output.mkdir(parents=True)
        (output / 'COMPLETE').touch()
        manifest = output / 'build-manifest.txt'
        manifest.write_text('suite=sid arch=arm64 desktop=gnome firmware=not-included\n')
        with patch.object(builder.modules, 'inspect', return_value=(self.m, 'b' * 64)), \
                patch.object(builder, 'repository', return_value=self.m['source_commit']):
            with self.assertRaisesRegex(ValueError, 'completed sid package build root'):
                builder.plan(self.kernel, self.source, self.output, root=self.root,
                             packages_only=packages, resume=True)
            manifest.write_text('suite=sid arch=arm64 desktop=gnome type=package-build\n')
            result = builder.plan(self.kernel, self.source, self.output, root=self.root,
                                  packages_only=packages, resume=True)
            self.assertTrue(result['resume'])

    def test_local_overlay_build_keeps_image_sources_out_of_compilation(self):
        from desktop import debian_package

        source = self.rootfs / 'etc/apt/sources.list.d/sunuefi.sources'
        source.parent.mkdir(parents=True)
        source.write_text('Origin: SunUEFI\n')
        record = {'output': str(self.output), 'desktop': 'kde', 'resume': True}
        prepared = []

        def prepare(output, desktop, run):
            self.assertEqual(desktop, 'kde')
            root = output / 'rootfs'
            root.mkdir(parents=True)
            prepared.append(root)

        def verify(root):
            self.assertEqual(root, prepared[0])
            self.assertNotEqual(root, self.rootfs)
            return {'signed': 'Debian'}

        def build(record, root, kernel, run, directory):
            archive.assert_called_once_with(root)
            self.assertEqual(directory, self.output / 'packages')
            self.assertEqual(os.environ[debian_package.BUILD_ARCHIVE],
                             debian_package.archive_digest({'signed': 'Debian'}))
            return {'package': 'result'}

        with patch.object(builder, 'prepare_package_build_root', side_effect=prepare), \
                patch.object(debian_package, 'archive_inputs', side_effect=verify) as archive, \
                patch.object(builder, 'build_overlays', side_effect=build):
            self.assertEqual(builder.build_local_overlays(record, self.m, None),
                             {'package': 'result'})
        self.assertFalse(prepared[0].exists())
        self.assertEqual(source.read_text(), 'Origin: SunUEFI\n')

    def test_local_overlays_use_existing_indexes_after_installing_boot_configuration(self):
        archive = self.root / 'piano-camera_1.0-1_arm64.deb'
        archive.write_bytes(b'test camera package')
        source = self.rootfs / 'etc/apt/sources.list.d/sunuefi.sources'
        source.parent.mkdir(parents=True)
        source.write_text('Types: deb\nURIs: https://unavailable.example.invalid/apt\n'
                          'Suites: sid\nComponents: main\n')
        commands = []

        def run(command):
            commands.append(command)
            self.assertNotIn('update', command)
            staged = self.rootfs / command[-1].lstrip('/')
            self.assertEqual(staged.read_bytes(), archive.read_bytes())

        with patch.object(builder, 'build_devices', return_value=nullcontext()), \
                patch.object(builder, 'build_resolver', return_value=nullcontext()):
            builder.install_overlays(self.rootfs, run, {
                archive.name: (archive, {'sha256': builder.digest(archive)}),
            }, desktop='gnome')
        self.assertEqual(len(commands), 1)
        self.assertIn('install', commands[0])
        self.assertIn('--allow-downgrades', commands[0])
        self.assertTrue(source.is_file())

    def test_pipewire_upgrade_replaces_the_old_v4l2_plugin_without_adding_test_packages(self):
        archives = {}
        for name, component in (('libpipewire-0.3-modules', 'pipewire'),
                                ('pipewire-v4l2-source', 'pipewire'),
                                ('pipewire-jack', 'pipewire'),
                                ('pipewire-tests', 'pipewire'),
                                ('piano-camera', 'camera')):
            path = self.root / f'{name}_1_arm64.deb'
            path.write_bytes(name.encode())
            archives[path.name] = (path, {'component': component, 'name': name,
                                          'sha256': builder.digest(path)})
        installed = 'pipewire-v4l2-source\tinstalled\npipewire-jack\tinstalled\n'
        commands = []
        with patch.object(builder, 'build_devices', return_value=nullcontext()), \
                patch.object(builder, 'build_resolver', return_value=nullcontext()), \
                patch.object(builder, 'capture', return_value=installed):
            builder.install_overlays(self.rootfs, commands.append, archives, desktop='gnome')
        self.assertEqual(len(commands), 1)
        arguments = commands[0]
        self.assertIn('pipewire-v4l2-source-', arguments)
        self.assertEqual({Path(arg).name for arg in arguments if str(arg).endswith('.deb')},
                         {'libpipewire-0.3-modules_1_arm64.deb', 'pipewire-jack_1_arm64.deb',
                          'piano-camera_1_arm64.deb'})

    def test_plan_checks_the_kernel_tree_from_the_series(self):
        with patch.object(builder.modules, 'inspect', return_value=(self.m, 'b' * 64)), \
             patch.object(builder, 'repository', return_value=self.m['source_commit']) as repository:
            builder.plan(self.kernel, self.source, self.output, root=self.root)
        repository.assert_any_call(self.source, tree='d' * 40)

    def test_existing_output_and_path_outside_project_are_refused(self):
        self.output.mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, 'new project'):
            self.planned()
        with self.assertRaisesRegex(ValueError, 'new project'):
            builder.plan(self.kernel, self.source, self.root / 'old-root', root=self.root)

    def test_kernel_uuid_userdata_and_wrong_actual_commit_are_refused(self):
        for policy, command in (('PARTUUID=fixture', 'piano.root=PARTUUID=fixture'),
                                ('LABEL=PIANOROOT', 'piano.root=LABEL=PIANOROOT root=PARTLABEL=userdata'),
                                ('LABEL=PIANOROOT', 'piano.root=LABEL=PIANOROOT root=/dev/sda'),
                                ('LABEL=PIANOROOT', 'piano.root=LABEL=PIANOROOT piano.root=LABEL=PIANOROOT')):
            self.m.update(root_policy=policy, command_line=command)
            with self.subTest(policy=policy), self.assertRaisesRegex(ValueError, 'never Android'):
                self.planned()
        self.m.update(root_policy='LABEL=PIANOROOT', command_line='piano.root=LABEL=PIANOROOT', source_commit='c' * 40)
        with self.assertRaisesRegex(ValueError, 'prepared release source'):
            self.planned()

    def test_missing_inputs_cannot_be_reported_as_a_real_build(self):
        record = self.planned()
        with patch.object(builder.subprocess, 'run', side_effect=AssertionError('missing input installed something')):
            with self.assertRaisesRegex(ValueError, 'Missing inputs'):
                builder.execute(record)
        self.assertFalse(self.output.exists())

    def test_nonroot_runner_is_refused_before_host_build(self):
        with patch.object(builder.os, 'geteuid', return_value=1000), self.assertRaisesRegex(ValueError, 'requires root'):
            builder.require_host()

    def test_label_policy_preserves_hardware_and_protects_android(self):
        self.policy_tree()
        before = {p.name: p.read_bytes() for p in (self.rootfs / 'etc/systemd/system').glob('piano-*.service')}
        with patch.object(builder, 'ROOT', self.root):
            builder.apply_policy(self.rootfs, self.output, CONFIG)
            self.assertEqual((self.rootfs / 'etc/fstab').read_text(),
                             'LABEL=PIANOROOT / ext4 defaults,noatime,x-systemd.growfs 0 1\n'
                             'LABEL=SUNUEFI_ESP /boot/efi vfat umask=0077,nofail 0 2\n')
            builder.apply_policy(self.rootfs, self.output, CONFIG, pacman=True)
        self.assertEqual((self.rootfs / 'etc/fstab').read_text(),
                         'LABEL=PIANOROOT / ext4 defaults,noatime,x-systemd.growfs 0 1\n'
                         'LABEL=SUNUEFI_ESP /boot vfat umask=0077,nofail 0 2\n')
        self.assertEqual((self.rootfs / 'etc/kernel/entry-token').read_text(), 'linux\n')
        for name, data in before.items(): self.assertEqual((self.rootfs / 'etc/systemd/system' / name).read_bytes(), data)
        for name in CONFIG['storage']['masked_units']:
            self.assertEqual(os.readlink(self.rootfs / 'etc/systemd/system' / name), '/dev/null')
        rules = (self.rootfs / 'etc/udev/rules.d/01-piano-protect-android.rules').read_text()
        root_rule = next(line for line in rules.splitlines() if 'PIANOROOT' in line)
        self.assertIn('ID_PART_ENTRY_NAME}=="sunuefi_root"', root_rule)
        self.assertIn('ID_FS_TYPE}=="ext4"', root_rule)
        esp_rule = next(line for line in rules.splitlines() if 'SUNUEFI_ESP' in line)
        self.assertIn('ID_PART_ENTRY_NAME}=="sunuefi_esp"', esp_rule)
        self.assertIn('ID_FS_TYPE}=="vfat"', esp_rule)
        self.assertNotIn('ID_PART_ENTRY_UUID', rules)
        self.assertNotIn('KERNELS!=', rules)
        self.assertIn('KERNELS=="1d84000.*", GOTO=', rules)
        self.assertIn('blockdev --setro', rules); self.assertNotIn('userdata', (self.rootfs / 'etc/fstab').read_text())

    def test_unknown_storage_or_hardware_mask_cannot_change_root(self):
        self.policy_tree()
        for field, value in (('root_label', 'userdata'), ('masked_units', ['piano-touch.service'])):
            config = copy.deepcopy(CONFIG); config['storage'][field] = value
            with patch.object(builder, 'ROOT', self.root), self.assertRaises(ValueError):
                builder.apply_policy(self.rootfs, self.output, config)
        self.assertFalse((self.rootfs / 'etc/fstab').exists())

    def test_sanitize_removes_only_new_generated_identity_and_sets_default_password(self):
        self.policy_tree(); old = self.root / 'old-root'; old.mkdir(); (old / 'keep').write_text('unchanged')
        for name in ('root/.ssh/authorized_keys', 'home/piano/.ssh/authorized_keys', 'etc/ssh/ssh_host_ed25519_key'):
            (self.rootfs / name).write_text('synthetic fixture')
        for name in ('access-key', 'access-key.pub', 'login.txt'): (self.output / name).write_text('synthetic fixture')
        (self.rootfs / 'etc/shadow-').write_text('synthetic old password backup')
        with patch.object(builder, 'ROOT', self.root), patch.object(builder.subprocess, 'run') as run:
            builder.sanitize(self.rootfs, self.output)
        self.assertEqual((self.rootfs / 'etc/machine-id').read_bytes(), b'')
        self.assertFalse(list((self.rootfs / 'etc/ssh').glob('ssh_host_*')))
        self.assertFalse((self.output / 'login.txt').exists()); self.assertEqual((old / 'keep').read_text(), 'unchanged')
        self.assertFalse((self.rootfs / 'etc/shadow-').exists())
        self.assertEqual(run.call_args.args[0], ['chroot', str(self.rootfs), '/usr/sbin/chpasswd'])
        self.assertEqual(run.call_args.kwargs['input'], CONFIG['login']['user'] + ':' + CONFIG['login']['password'] + '\n')
        with patch.object(builder, 'ROOT', self.root), self.assertRaises(ValueError): builder.sanitize(old, old.parent)

    def test_guest_symlink_cannot_redirect_policy_to_an_old_tree(self):
        self.policy_tree(); old = self.root / 'old-root'; old.mkdir()
        (self.rootfs / 'etc/piano').symlink_to(old)
        with patch.object(builder, 'ROOT', self.root), self.assertRaisesRegex(ValueError, 'symlink'):
            builder.apply_policy(self.rootfs, self.output, CONFIG)
        self.assertFalse((old / 'root-policy.json').exists())

    def test_policy_helpers_follow_fedora_merged_local_sbin_inside_the_guest(self):
        self.policy_tree(); old = self.root / 'old-root'; old.mkdir()
        (self.rootfs / 'usr/local/bin').mkdir(parents=True)
        (self.rootfs / 'usr/local/sbin').symlink_to('bin')
        with patch.object(builder, 'ROOT', self.root):
            builder.apply_policy(self.rootfs, self.output, CONFIG)
        self.assertEqual(os.readlink(self.rootfs / 'usr/local/sbin'), 'bin')
        for name in ('piano-debug-bootstrap', 'piano-boot-request'):
            path = self.rootfs / 'usr/local/bin' / name
            self.assertFalse(path.is_symlink())
            self.assertEqual(path.read_text(), '#!/bin/sh\nexit 0\n')
        self.assertEqual(stat.S_IMODE((self.rootfs / 'usr/local/bin/piano-boot-request').stat().st_mode), 0o755)

        # An absolute link names a guest path, never a host directory.
        (self.rootfs / 'usr/local/sbin').unlink()
        (self.rootfs / 'usr/local/sbin').symlink_to(old)
        guest = self.rootfs / str(old).lstrip('/')
        guest.mkdir(parents=True)
        (guest / 'piano-debug-bootstrap').symlink_to(old / 'debug')
        with patch.object(builder, 'ROOT', self.root):
            builder.apply_policy(self.rootfs, self.output, CONFIG)
        self.assertEqual(list(old.iterdir()), [])
        for name in ('piano-debug-bootstrap', 'piano-boot-request'):
            self.assertFalse((guest / name).is_symlink())
            self.assertTrue((guest / name).is_file())

    def test_snapshot_claim_without_implemented_snapshot_runner_is_rejected(self):
        config = copy.deepcopy(CONFIG); config['debian']['apt_policy'] = 'snapshot'; config['debian']['snapshot'] = 'unverified'
        (self.root / 'config/release.json').write_text(json.dumps(config))
        with self.assertRaisesRegex(ValueError, 'Unsupported Debian apt_policy'):
            self.planned()

    def test_signed_snapshot_policy_is_accepted_and_bad_timestamp_is_rejected(self):
        config = copy.deepcopy(CONFIG)
        config['debian']['apt_policy'] = 'signed-snapshot'
        config['debian']['snapshot'] = '20261224T083628Z'
        (self.root / 'config/release.json').write_text(json.dumps(config))
        planned = self.planned()
        self.assertEqual(planned['config']['debian']['apt_policy'], 'signed-snapshot')
        self.assertEqual(planned['config']['debian']['snapshot'], '20261224T083628Z')
        config['debian']['snapshot'] = 'invalid-timestamp'
        (self.root / 'config/release.json').write_text(json.dumps(config))
        with self.assertRaisesRegex(ValueError, 'YYYYMMDDTHHMMSSZ'):
            self.planned()

    def test_retired_debian_suite_is_not_a_product_target(self):
        config = copy.deepcopy(CONFIG)
        config['debian']['suite'] = 'trixie'
        (self.root / 'config/release.json').write_text(json.dumps(config))
        with self.assertRaisesRegex(ValueError, 'only sid'):
            self.planned()

    def test_resume_accepts_a_completed_sid_base_without_assembly_artifacts(self):
        self.output.mkdir(parents=True)
        (self.output / 'COMPLETE').touch()
        manifest = self.output / 'build-manifest.txt'
        with patch.object(builder.modules, 'inspect', return_value=(self.m, 'b' * 64)), \
                patch.object(builder, 'repository', return_value='a' * 40):
            for desktop in ('gnome', 'kde'):
                manifest.write_text(f'suite=sid arch=arm64 desktop={desktop} firmware=not-included\n')
                result = builder.plan(self.kernel, self.source, self.output, root=self.root,
                                      desktop=desktop, resume=True)
                self.assertTrue(result['resume'])
            for header in ('suite=trixie arch=arm64 desktop=gnome firmware=not-included',
                           'suite=sid arch=arm64 desktop=kde firmware=not-included'):
                manifest.write_text(header + '\n')
                with self.subTest(header=header), self.assertRaisesRegex(ValueError, 'completed sid base'):
                    builder.plan(self.kernel, self.source, self.output, root=self.root, resume=True)

    def test_archive_identity_uses_apt_not_testing_os_release_codename(self):
        (self.rootfs / 'etc').mkdir(parents=True)
        (self.rootfs / 'etc/os-release').write_text(
            'ID=debian\nVERSION_CODENAME=forky\nPRETTY_NAME="Debian GNU/Linux forky/sid"\n')
        for indexes, accepted in (
                ('sid unstable Debian Packages\nsid unstable Debian Sources\n', True),
                ('sid unstable Debian Packages\nsid sid SunUEFI Packages\n', True),
                ('trixie stable Debian Packages\n', False),
                ('sid unstable Debian Packages\ntrixie stable Debian Packages\n', False),
                ('', False)):
            with self.subTest(indexes=indexes), patch.object(builder, 'capture', return_value=indexes):
                if accepted:
                    self.assertEqual(builder.debian_archive(self.rootfs)['suite'], 'sid')
                else:
                    with self.assertRaisesRegex(ValueError, 'sid only'):
                        builder.debian_archive(self.rootfs)

    def test_real_shell_selector_rejects_android_uuid_and_duplicates(self):
        guard = BOOT[BOOT.index('selected=0'):BOOT.index('dma_routes() {')]
        harness = 'root_identity=LABEL=PIANOROOT\nfail() { exit 7; }\ncat() { printf "%s\\n" "$TEST_CMDLINE"; }\n'
        for command, code in (('piano.root=LABEL=PIANOROOT', 0), ('piano.root=PARTUUID=old', 7),
                              ('piano.root=LABEL=PIANOROOT root=PARTLABEL=userdata', 7),
                              ('piano.root=LABEL=PIANOROOT piano.root=LABEL=PIANOROOT', 7)):
            result = subprocess.run(['sh', '-c', harness + guard], env={**os.environ, 'TEST_CMDLINE': command}, capture_output=True)
            self.assertEqual(result.returncode, code, command)
        self.assertIn('PARTNAME=sunuefi_root', BOOT)
        self.assertLess(BOOT.index("verify_device || fail 'Root identity/PARTNAME/TYPE mismatch'"), BOOT.index('mount -t ext4'))

    def canonical_label(self, answers):
        proc, run = self.root / 'proc-fixture', self.root / 'run-fixture'
        proc.mkdir(); run.mkdir()
        (proc / 'cmdline').write_text('piano.root=LABEL=PIANOROOT')
        (proc / 'mounts').write_text('/dev/sda4 / ext4 rw 0 0\n')
        (run / 'piano-root-mode').write_text('LABEL=PIANOROOT'); (run / 'piano-root-device').write_text('/dev/sda4')
        real_read, real_stat, real_dir = Path.read_text, os.stat, Path.is_dir
        def read(path, *args, **kwargs):
            if str(path) == '/etc/piano/root-policy.json':
                return json.dumps({'mode': 'label', 'root_label': 'PIANOROOT', 'root_partlabel': 'sunuefi_root'})
            return real_read(path, *args, **kwargs)
        def info(path, *args, **kwargs):
            if str(path) == '/dev/sda4': return SimpleNamespace(st_mode=stat.S_IFBLK | 0o600, st_rdev=7)
            if str(path) == '/': return SimpleNamespace(st_dev=7)
            return real_stat(path, *args, **kwargs)
        def directory(path):
            return True if str(path) == '/usr/lib/modules/fixture-release' else real_dir(path)
        with patch.object(Path, 'read_text', read), patch.object(Path, 'is_dir', directory), \
             patch.object(adapter.os, 'stat', info), patch.object(adapter.os, 'uname', return_value=SimpleNamespace(release='fixture-release')), \
             patch.object(adapter.subprocess, 'check_output', side_effect=answers) as blkid:
            adapter.require_ram(proc, run)
        self.assertEqual(blkid.call_count, 2)
        self.assertEqual(blkid.call_args.args[0], ['/usr/sbin/blkid', '-p', '-o', 'export', '/dev/sda4'])

    def test_canonical_adapter_accepts_stable_label_partname_and_ext4(self):
        value = 'LABEL=PIANOROOT\nPART_ENTRY_NAME=sunuefi_root\nTYPE=ext4\n'
        self.canonical_label([value, value])

    def test_canonical_adapter_rejects_userdata_even_with_matching_label(self):
        value = 'LABEL=PIANOROOT\nPART_ENTRY_NAME=userdata\nTYPE=ext4\n'
        with self.assertRaisesRegex(adapter.Refused, 'partition name'):
            self.canonical_label([value, value])

    def test_canonical_adapter_rejects_identity_readback_drift(self):
        value = 'LABEL=PIANOROOT\nPART_ENTRY_NAME=sunuefi_root\nTYPE=ext4\n'
        with self.assertRaisesRegex(adapter.Refused, 'changed during inspection'):
            self.canonical_label([value, value.replace('PIANOROOT', 'OTHER')])

class SignedSidPackageTests(unittest.TestCase):
    INDEX = (
        'Package: busybox-static\n'
        'Architecture: arm64\n'
        'Version: 1.38.0-4\n'
        'Filename: pool/main/b/busybox/busybox-static_1.38.0-4_arm64.deb\n'
        'SHA256: ' + 'a' * 64 + '\n'
        '\n'
        'Package: busybox-static\n'
        'Architecture: amd64\n'
        'Version: 1.38.0-4\n'
        'Filename: pool/main/b/busybox/busybox-static_1.38.0-4_amd64.deb\n'
        'SHA256: ' + 'b' * 64 + '\n'
    )

    def test_arm64_record_wins_over_other_architectures(self):
        records = builder.select_sid_packages(self.INDEX, ['busybox-static'])
        self.assertEqual(records['busybox-static'], {
            'filename': 'busybox-static_1.38.0-4_arm64.deb',
            'url': builder.DEBIAN_MIRROR + '/pool/main/b/busybox/busybox-static_1.38.0-4_arm64.deb',
            'version': '1.38.0-4',
            'sha256': 'a' * 64,
        })

    def test_missing_package_is_reported(self):
        with self.assertRaisesRegex(ValueError, 'no ARM64 package: libc6'):
            builder.select_sid_packages(self.INDEX, ['busybox-static', 'libc6'])

    def test_conflicting_duplicate_is_rejected(self):
        duplicate = self.INDEX + ('\nPackage: busybox-static\nArchitecture: arm64\nVersion: 1.38.0-5\n'
                                  'Filename: pool/main/b/busybox/busybox-static_1.38.0-5_arm64.deb\n'
                                  'SHA256: ' + 'c' * 64 + '\n')
        with self.assertRaisesRegex(ValueError, 'more than once'):
            builder.select_sid_packages(duplicate, ['busybox-static'])

    def test_bootstrap_configuration_names_packages_without_versions(self):
        config = json.loads((PROJECT / 'config/release.json').read_text())
        self.assertEqual(config['bootstrap_packages'], [
            'busybox-static', 'util-linux', 'libblkid1', 'libmount1',
            'libc6', 'libselinux1', 'libsystemd0', 'libpcre2-8-0',
        ])

    def test_signed_release_supplies_the_index_and_package(self):
        import hashlib
        import lzma
        index = ('Package: busybox-static\nArchitecture: arm64\nVersion: 1:1.38.0-4\n'
                 'Filename: pool/main/b/busybox/busybox-static_1.38.0-4_arm64.deb\n'
                 'SHA256: ' + 'a' * 64 + '\n')
        data = lzma.compress(index.encode())
        release = ('SHA256:\n ' + hashlib.sha256(data).hexdigest() + ' ' + str(len(data)) +
                   ' main/binary-arm64/Packages.xz\n')
        commands = []

        def fetch(path, limit):
            return b'signed-inrelease' if path == 'InRelease' else data

        def gpgv(command, **kwargs):
            commands.append(command)
            Path(command[command.index('--output') + 1]).write_text(release)

        with tempfile.TemporaryDirectory() as folder:
            keyring = Path(folder) / 'debian-archive-keyring.gpg'
            keyring.write_bytes(b'keyring')
            with patch.object(builder, 'DEBIAN_KEYRING', keyring), \
                    patch.object(builder, 'fetch_sid', side_effect=fetch), \
                    patch.object(builder.subprocess, 'run', side_effect=gpgv):
                records = builder.signed_sid_packages(['busybox-static'])
        self.assertEqual(commands[0][0], 'gpgv')
        self.assertEqual(records['busybox-static']['version'], '1:1.38.0-4')
        self.assertEqual(records['busybox-static']['sha256'], 'a' * 64)

    def test_missing_host_keyring_is_reported(self):
        with patch.object(builder, 'DEBIAN_KEYRING', Path('/nonexistent/keyring.gpg')):
            with self.assertRaisesRegex(ValueError, 'Debian archive keyring'):
                builder.signed_sid_packages(['busybox-static'])

if __name__ == '__main__': unittest.main()
