"""Run the real storage planner on sparse files; never open an Android device."""
import json
import os
from pathlib import Path
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
import build_storage
import package_sparse_images
from test_install_piano import entry, fixture_bundle, fixture_gpt, install


class AndroidStorageSizeTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.TemporaryDirectory(prefix='piano-storage-sizes-')
        cls.directory = Path(cls.work.name)
        build_storage.build(cls.directory / 'bin', 'host')
        cls.binary = cls.directory / 'bin/piano-storage'

    @classmethod
    def tearDownClass(cls):
        cls.work.cleanup()

    def write_disk(self, folder, gpt):
        disk = folder / 'disk.img'
        with disk.open('wb') as stream:
            stream.truncate(gpt.disk_bytes)
            for offset, data in self.metadata(gpt):
                stream.seek(offset)
                stream.write(data)
        return disk

    @staticmethod
    def metadata(gpt):
        return ((4096, gpt.primary), (8192, gpt.primary_entries),
                (gpt.disk_bytes - 4096, gpt.backup),
                (gpt.backup_table_lba * 4096, gpt.backup_entries))

    def assert_metadata_equal(self, disk, gpt):
        with disk.open('rb') as stream:
            for offset, data in self.metadata(gpt):
                stream.seek(offset)
                self.assertEqual(stream.read(len(data)), data)

    def run_native(self, disk, *arguments):
        return subprocess.run([str(self.binary), *map(str, arguments),
                               '--offline', str(disk), '4096'],
                              capture_output=True, text=True)

    @staticmethod
    def with_table(gpt, table):
        import zlib
        checksum = zlib.crc32(table)
        return install.parse_gpt(install._new_header(gpt.primary, checksum), bytes(table),
                                 install._new_header(gpt.backup, checksum), bytes(table),
                                 gpt.disk_bytes)

    def apply_plan(self, disk, plan, original):
        run = self.run_native(disk, 'apply', plan, plan.with_suffix('.backup'), '--execute')
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertTrue(json.loads(run.stdout)['metadata_readback_equal'])
        with disk.open('rb') as stream:
            parts = []
            for offset, data in self.metadata(original):
                stream.seek(offset)
                parts.append(stream.read(len(data)))
        return install.parse_gpt(parts[0], parts[1], parts[2], parts[3], original.disk_bytes)

    def test_create_512_gib_preserves_other_entries_on_one_tib_disk(self):
        with tempfile.TemporaryDirectory(dir=self.directory) as folder:
            folder = Path(folder)
            original = fixture_gpt(1024)
            disk = self.write_disk(folder, original)
            plan = folder / 'create.plan'
            section = 2 << 20
            run = self.run_native(disk, 'plan', 'create', 512, plan,
                                  '--userdata-section-bytes', section)
            self.assertEqual(run.returncode, 0, run.stderr)
            description = json.loads(run.stdout)
            self.assertTrue(description['requires_userdata_shrink'])
            self.assertEqual(description['target_root_bytes'], 512 << 30)
            self.assertEqual(description['userdata_target_bytes'] % section, 0)
            self.assertGreater(description['userdata_target_bytes'], 1 << 32)
            self.assert_metadata_equal(disk, original)

            updated = self.apply_plan(disk, plan, original)
            before = {row['name']: row for row in original.partitions}
            after = {row['name']: row for row in updated.partitions}
            self.assertEqual(after['sunuefi_root']['bytes'], 512 << 30)
            self.assertEqual(after['sunuefi_esp']['bytes'], 512 << 20)
            self.assertEqual(after['userdata']['bytes'], description['userdata_target_bytes'])
            self.assertEqual(after['sunuefi_esp']['first'], after['userdata']['last'] + 1)
            self.assertEqual(after['sunuefi_root']['first'], after['sunuefi_esp']['last'] + 1)
            self.assertEqual((after['userdata']['first'], after['userdata']['guid'],
                              after['userdata']['attributes']),
                             (before['userdata']['first'], before['userdata']['guid'],
                              before['userdata']['attributes']))
            userdata_offset = before['userdata']['index'] * 128
            expected_userdata = bytearray(original.primary_entries[userdata_offset:userdata_offset + 128])
            struct.pack_into('<Q', expected_userdata, 40, after['userdata']['last'])
            self.assertEqual(updated.primary_entries[userdata_offset:userdata_offset + 128],
                             bytes(expected_userdata))
            changed = {after[name]['index'] for name in ('userdata', 'sunuefi_esp', 'sunuefi_root')}
            for index in range(original.geometry['count']):
                if index not in changed:
                    span = slice(index * 128, (index + 1) * 128)
                    self.assertEqual(updated.primary_entries[span], original.primary_entries[span])

    def test_create_reserve_android_allocates_remaining_space_to_linux(self):
        with tempfile.TemporaryDirectory(dir=self.directory) as folder:
            folder = Path(folder)
            original = fixture_gpt(512)
            disk = self.write_disk(folder, original)
            plan = folder / 'reserve.plan'
            section = 16 << 20
            run = self.run_native(disk, 'plan', 'create', 0, plan,
                                  '--userdata-section-bytes', section,
                                  '--reserve-android', 64)
            self.assertEqual(run.returncode, 0, run.stderr)
            description = json.loads(run.stdout)
            self.assertTrue(description['requires_userdata_shrink'])
            self.assertEqual(description['userdata_target_bytes'], 64 << 30)
            self.assertEqual(description['userdata_target_bytes'] % section, 0)
            # On a 512 GiB disk with 64 GiB reserved for Android, Linux gets > 400 GiB.
            self.assertGreater(description['target_root_bytes'], 400 << 30)
            self.assertEqual(description['target_root_bytes'] % (1 << 20), 0)
            updated = self.apply_plan(disk, plan, original)
            after = {row['name']: row for row in updated.partitions}
            self.assertEqual(after['userdata']['bytes'], 64 << 30)
            self.assertEqual(after['sunuefi_esp']['bytes'], 512 << 20)
            self.assertEqual(after['sunuefi_root']['bytes'], description['target_root_bytes'])
            self.assertEqual(after['sunuefi_esp']['first'], after['userdata']['last'] + 1)
            self.assertEqual(after['sunuefi_root']['first'], after['sunuefi_esp']['last'] + 1)

            # Reject invalid reserve values (too small, above 768 GiB cap, or larger than userdata).
            for bad in (8, 500, 769):
                bad_plan = folder / f'bad-{bad}.plan'
                res = self.run_native(disk, 'plan', 'create', 0, bad_plan,
                                      '--userdata-section-bytes', section,
                                      '--reserve-android', bad)
                self.assertNotEqual(res.returncode, 0)
                self.assertFalse(bad_plan.exists())

    def test_create_custom_root_gib_between_presets_on_512_gib_disk(self):
        with tempfile.TemporaryDirectory(dir=self.directory) as folder:
            folder = Path(folder)
            original = fixture_gpt(512)
            disk = self.write_disk(folder, original)
            plan = folder / 'custom.plan'
            run = self.run_native(disk, 'plan', 'create', 384, plan,
                                  '--userdata-section-bytes', 2 << 20)
            self.assertEqual(run.returncode, 0, run.stderr)
            description = json.loads(run.stdout)
            self.assertEqual(description['target_root_bytes'], 384 << 30)
            self.assertGreater(description['userdata_target_bytes'], 100 << 30)

    def test_create_512_gib_refuses_insufficient_userdata_on_one_tib_disk(self):
        with tempfile.TemporaryDirectory(dir=self.directory) as folder:
            folder = Path(folder)
            gpt = fixture_gpt(1024)
            table = bytearray(gpt.primary_entries)
            userdata_start = (600 << 30) // 4096
            struct.pack_into('<Q', table, 128 + 32, userdata_start)
            struct.pack_into('<Q', table, 7 * 128 + 40, userdata_start - 1)
            original = self.with_table(gpt, table)
            disk = self.write_disk(folder, original)
            plan = folder / 'create.plan'
            run = self.run_native(disk, 'plan', 'create', 512, plan,
                                  '--userdata-section-bytes', 2 << 20)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn('Android 数据分区没有足够空间可划分', run.stderr)
            self.assertFalse(plan.exists())
            self.assert_metadata_equal(disk, original)

    def test_resize_root_to_512_gib_keeps_start_and_refuses_overlap_or_disk_end(self):
        for root_start_gib, blocked in ((64, False), (64, True), (600, False)):
            with self.subTest(root_start_gib=root_start_gib, blocked=blocked), \
                    tempfile.TemporaryDirectory(dir=self.directory) as folder:
                folder = Path(folder)
                gpt = fixture_gpt(1024)
                table = bytearray(gpt.primary_entries)
                root_start = (root_start_gib << 30) // 4096
                esp_start = root_start - (512 << 20) // 4096
                struct.pack_into('<Q', table, 128 + 40, esp_start - 1)
                table[:128] = entry('sunuefi_esp', esp_start, root_start - 1,
                                    '00000000-0000-0000-0000-000000000100', install.ESP_TYPE)
                table[2 * 128:3 * 128] = entry('sunuefi_root', root_start,
                    root_start + (128 << 30) // 4096 - 1,
                    '00000000-0000-0000-0000-000000000101')
                if blocked:
                    start = root_start + (256 << 30) // 4096
                    table[3 * 128:4 * 128] = entry('keep-after-root', start, start + 511,
                                                  '00000000-0000-0000-0000-000000000102')
                original = self.with_table(gpt, table)
                disk = self.write_disk(folder, original)
                plan = folder / 'resize.plan'
                run = self.run_native(disk, 'plan', 'resize', 512, plan)
                self.assert_metadata_equal(disk, original)
                if blocked or root_start_gib == 600:
                    self.assertNotEqual(run.returncode, 0)
                    self.assertIn('相邻空闲空间' if blocked else '超出磁盘末尾', run.stderr)
                    self.assertFalse(plan.exists())
                    continue
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertEqual(json.loads(run.stdout)['target_root_bytes'], 512 << 30)
                updated = self.apply_plan(disk, plan, original)
                before = next(row for row in original.partitions if row['name'] == 'sunuefi_root')
                after = next(row for row in updated.partitions if row['name'] == 'sunuefi_root')
                self.assertEqual(after['bytes'], 512 << 30)
                self.assertEqual(after['first'], before['first'])
                expected = bytearray(original.primary_entries)
                struct.pack_into('<Q', expected, before['index'] * 128 + 40, after['last'])
                self.assertEqual(updated.primary_entries, bytes(expected))

    def test_mksh_plan_uses_native_64bit_section_bytes(self):
        shell = os.environ.get('MKSH') or shutil.which('mksh')
        if not shell:
            self.skipTest('Android-compatible mksh is needed for this regression')
        for capacity, section, choice in ((128, 2 << 20, 32),
                                          (256, 16 << 20, 64),
                                          (512, 8 << 30, 256),
                                          (1024, 2 << 20, 512)):
            with self.subTest(capacity=capacity, section=section), \
                    tempfile.TemporaryDirectory(dir=self.directory) as folder:
                folder = Path(folder)
                gpt = fixture_gpt(capacity)
                disk = folder / 'disk.img'
                with disk.open('wb') as stream:
                    stream.truncate(gpt.disk_bytes)
                    for offset, data in ((4096, gpt.primary),
                                         (8192, gpt.primary_entries),
                                         (gpt.disk_bytes - 4096, gpt.backup),
                                         (gpt.backup_table_lba * 4096, gpt.backup_entries)):
                        stream.seek(offset)
                        stream.write(data)
                module = folder / 'module'
                (module / 'bin').mkdir(parents=True)
                shutil.copyfile(ROOT / 'android/module/common.sh', module / 'common.sh')
                state = folder / 'state'
                script = (ROOT / 'android/module/storage-operations.sh').read_text()
                (module / 'storage-operations.sh').write_text(script.replace(
                    'STATE=/data/adb/piano-sunuefi/storage', 'STATE=' + shlex.quote(str(state))))
                wrappers = {
                    'piano-storage': '#!/bin/sh\nexec ' + shlex.quote(str(self.binary)) +
                        ' "$@" --offline ' + shlex.quote(str(disk)) + ' 4096\n',
                    'piano-resize-f2fs': '#!/bin/sh\nprintf \'%s\\n\' ' + shlex.quote(json.dumps({
                        'section_blocks': section // 4096, 'section_bytes': section}, separators=(',', ':'))) + '\n',
                    'getprop': '#!/bin/sh\ncase "$1" in ro.product.device) echo piano;; '
                        'ro.boot.flash.locked) echo 1;; esac\n',
                    'id': '#!/bin/sh\necho 0\n',
                }
                for name, text in wrappers.items():
                    path = module / 'bin' / name
                    path.write_text(text)
                    path.chmod(0o755)
                run = subprocess.run([shell, str(module / 'storage-operations.sh'),
                                      'plan', 'create', str(choice)], capture_output=True, text=True,
                                     env={**os.environ, 'PATH': str(module / 'bin') + ':' + os.environ['PATH']})
                self.assertEqual(run.returncode, 0, run.stderr)
                description = json.loads(run.stdout)
                self.assertTrue(description['requires_userdata_shrink'])
                self.assertEqual(description['userdata_target_bytes'] % section, 0)
                self.assertEqual(description['target_root_bytes'], choice << 30)
                facts = subprocess.check_output([str(self.binary), 'facts',
                    str(state / (description['plan_id'] + '.plan')), '--offline', str(disk), '4096'], text=True).split()
                self.assertEqual((len(facts), facts[8], facts[9]), (10, str(choice), '0'))
                with disk.open('rb') as stream:
                    stream.seek(4096)
                    self.assertEqual(stream.read(4096), gpt.primary)

    def flash_fixture(self, folder):
        """The real writer sees ordinary partition files, never block devices."""
        gpt = fixture_gpt(1)
        table = bytearray(gpt.primary_entries)
        esp_start = (64 << 20) // 4096
        root_start = (65 << 20) // 4096
        struct.pack_into('<Q', table, 128 + 40, esp_start - 1)
        table[:128] = entry('sunuefi_esp', esp_start, root_start - 1,
                            '00000000-0000-0000-0000-000000000100', install.ESP_TYPE)
        table[2 * 128:3 * 128] = entry('sunuefi_root', root_start,
                                     (67 << 20) // 4096 - 1,
                                     '00000000-0000-0000-0000-000000000101')
        original = self.with_table(gpt, table)
        disk = self.write_disk(folder, original)
        sources = fixture_bundle(folder / 'images')
        selections = folder / 'selection'
        selections.mkdir(mode=0o700)
        for kind, size in (('esp', 1 << 20), ('root', 2 << 20)):
            Path(str(disk) + '.' + kind).write_bytes(kind.encode().ljust(4096, b'!') * (size // 4096))
        return original, disk, sources, selections

    def with_sources(self, disk, sources, selections, *arguments):
        return self.run_native(disk, *arguments, '--source-root', sources,
                               '--selection-dir', selections)

    def select_source(self, disk, sources, selections, kind):
        source = sources / ('esp.img' if kind == 'esp' else 'root.ext4.img')
        result = self.with_sources(disk, sources, selections, 'select', kind,
                                   source.name.encode().hex(), source.stat().st_size)
        self.assertEqual(result.returncode, 0, result.stderr)
        return source

    def test_flash_only_selected_partition_preserves_other_partition_and_gpt(self):
        for selected, other in (('esp', 'root'), ('root', 'esp')):
            for unselected_source in ('missing', 'changed'):
                with self.subTest(selected=selected, unselected_source=unselected_source), \
                        tempfile.TemporaryDirectory(dir=self.directory) as folder:
                    folder = Path(folder)
                    original, disk, sources, selections = self.flash_fixture(folder)
                    image = self.select_source(disk, sources, selections, selected)
                    stale = self.select_source(disk, sources, selections, other)
                    if unselected_source == 'missing':
                        stale.unlink()
                    else:
                        stale.write_bytes(b'not a filesystem image')
                    targets = {kind: Path(str(disk) + '.' + kind) for kind in ('esp', 'root')}
                    before = {kind: path.read_bytes() for kind, path in targets.items()}
                    plan = folder / 'flash.plan'
                    result = self.with_sources(disk, sources, selections, 'plan', 'flash', 0,
                                               plan, '--images', selected)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    description = json.loads(result.stdout)
                    self.assertEqual(description['flash_images'], [selected])
                    self.assertEqual([row['kind'] for row in description['sources']], [selected])
                    self.assertEqual({kind: path.read_bytes() for kind, path in targets.items()}, before)
                    result = self.run_native(disk, 'flash', plan, '--execute')
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertTrue(json.loads(result.stdout)['readback_equal'])
                    written = targets[selected].read_bytes()
                    payload = image.read_bytes()
                    self.assertEqual(written[:len(payload)], payload)
                    self.assertEqual(written[len(payload):], before[selected][len(payload):])
                    self.assertEqual(targets[other].read_bytes(), before[other])
                    self.assert_metadata_equal(disk, original)
                    self.assertIn('progress:' + selected + ':', result.stderr)
                    self.assertNotIn('progress:' + other + ':', result.stderr)
                    self.assertTrue(result.stderr.rstrip().endswith(':95'), result.stderr)

    def test_esp_flash_does_not_open_unselected_root_target(self):
        with tempfile.TemporaryDirectory(dir=self.directory) as folder:
            folder = Path(folder)
            original, disk, sources, selections = self.flash_fixture(folder)
            self.select_source(disk, sources, selections, 'esp')
            Path(str(disk) + '.root').unlink()
            plan = folder / 'esp.plan'
            result = self.with_sources(disk, sources, selections, 'plan', 'flash', 0,
                                       plan, '--images', 'esp')
            self.assertEqual(result.returncode, 0, result.stderr)
            result = self.run_native(disk, 'flash', plan, '--execute')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(Path(str(disk) + '.root').exists())
            self.assert_metadata_equal(disk, original)

    def test_sparse_single_partition_flash_expands_zeros_and_preserves_other_data(self):
        for kind, other in (('esp', 'root'), ('root', 'esp')):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory(dir=self.directory) as folder:
                folder = Path(folder)
                original, disk, sources, selections = self.flash_fixture(folder)
                image = sources / ('esp.img' if kind == 'esp' else 'root.ext4.img')
                payload = image.read_bytes()
                sparse = folder / 'sparse.img'
                package_sparse_images.convert(image, sparse)
                sparse.replace(image)
                self.select_source(disk, sources, selections, kind)
                target = Path(str(disk) + '.' + kind)
                preserved = Path(str(disk) + '.' + other)
                before, other_before = target.read_bytes(), preserved.read_bytes()
                plan = folder / 'sparse.plan'
                result = self.with_sources(disk, sources, selections, 'plan', 'flash', 0,
                                           plan, '--images', kind)
                self.assertEqual(result.returncode, 0, result.stderr)
                result = self.run_native(disk, 'flash', plan, '--execute')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(target.read_bytes(), payload + before[len(payload):])
                self.assertEqual(preserved.read_bytes(), other_before)
                self.assert_metadata_equal(disk, original)
                self.assertTrue(result.stderr.rstrip().endswith(':95'), result.stderr)

    def test_both_flash_checks_all_sources_before_any_write(self):
        for scope in (None, 'both'):
            with self.subTest(scope=scope), tempfile.TemporaryDirectory(dir=self.directory) as folder:
                folder = Path(folder)
                original, disk, sources, selections = self.flash_fixture(folder)
                self.select_source(disk, sources, selections, 'esp')
                root = self.select_source(disk, sources, selections, 'root')
                targets = [Path(str(disk) + '.' + kind) for kind in ('esp', 'root')]
                before = [path.read_bytes() for path in targets]
                plan = folder / 'both.plan'
                option = ('--images', scope) if scope else ()
                result = self.with_sources(disk, sources, selections, 'plan', 'flash', 0, plan, *option)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)['flash_images'], ['esp', 'root'])
                root.write_bytes(root.read_bytes() + b'changed after confirmation')
                result = self.run_native(disk, 'flash', plan, '--execute')
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual([path.read_bytes() for path in targets], before)
                self.assert_metadata_equal(disk, original)

    def test_both_flash_writes_both_images_and_preserves_gpt(self):
        for scope in (None, 'both'):
            with self.subTest(scope=scope), tempfile.TemporaryDirectory(dir=self.directory) as folder:
                folder = Path(folder)
                original, disk, sources, selections = self.flash_fixture(folder)
                payloads = {}
                targets = {kind: Path(str(disk) + '.' + kind) for kind in ('esp', 'root')}
                before = {kind: path.read_bytes() for kind, path in targets.items()}
                for kind in ('esp', 'root'):
                    image = sources / ('esp.img' if kind == 'esp' else 'root.ext4.img')
                    payloads[kind] = image.read_bytes()
                    if scope == 'both' and kind == 'root':
                        sparse = folder / 'root-sparse.img'
                        package_sparse_images.convert(image, sparse)
                        sparse.replace(image)
                    self.select_source(disk, sources, selections, kind)
                plan = folder / 'both.plan'
                option = ('--images', scope) if scope else ()
                result = self.with_sources(disk, sources, selections, 'plan', 'flash', 0, plan, *option)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)['flash_images'], ['esp', 'root'])
                result = self.run_native(disk, 'flash', plan, '--execute')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(json.loads(result.stdout)['readback_equal'])
                for kind in ('esp', 'root'):
                    payload = payloads[kind]
                    self.assertEqual(targets[kind].read_bytes(), payload + before[kind][len(payload):])
                    self.assertIn('progress:' + kind + ':', result.stderr)
                self.assertLess(result.stderr.index('progress:esp:'), result.stderr.index('progress:root:'))
                self.assertTrue(result.stderr.rstrip().endswith(':95'), result.stderr)
                self.assert_metadata_equal(disk, original)

    def test_selected_image_change_and_invalid_scope_refuse_writes(self):
        with tempfile.TemporaryDirectory(dir=self.directory) as folder:
            folder = Path(folder)
            original, disk, sources, selections = self.flash_fixture(folder)
            image = self.select_source(disk, sources, selections, 'esp')
            target = Path(str(disk) + '.esp')
            before = target.read_bytes()
            for scope in ('', 'none', 'esp,root', 'ESP', 'esp;id'):
                with self.subTest(scope=scope):
                    plan = folder / 'invalid.plan'
                    result = self.with_sources(disk, sources, selections, 'plan', 'flash', 0,
                                               plan, '--images', scope)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertFalse(plan.exists())
            plan = folder / 'changed.plan'
            result = self.with_sources(disk, sources, selections, 'plan', 'flash', 0,
                                       plan, '--images', 'esp')
            self.assertEqual(result.returncode, 0, result.stderr)
            image.write_bytes(image.read_bytes() + b'changed after preview')
            result = self.run_native(disk, 'flash', plan, '--execute')
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(target.read_bytes(), before)
            self.assert_metadata_equal(disk, original)

    def test_esp_only_refuses_oversized_image_and_invalid_offline_destination(self):
        for invalid in ('oversized-image', 'wrong-target-size', 'symlink-target'):
            with self.subTest(invalid=invalid), tempfile.TemporaryDirectory(dir=self.directory) as folder:
                folder = Path(folder)
                original, disk, sources, selections = self.flash_fixture(folder)
                image = sources / 'esp.img'
                if invalid == 'oversized-image':
                    with image.open('r+b') as stream:
                        stream.truncate((1 << 20) + 4096)
                self.select_source(disk, sources, selections, 'esp')
                esp, root = (Path(str(disk) + '.' + kind) for kind in ('esp', 'root'))
                root_before = root.read_bytes()
                if invalid == 'wrong-target-size':
                    with esp.open('r+b') as stream:
                        stream.truncate(4096)
                elif invalid == 'symlink-target':
                    esp.unlink()
                    esp.symlink_to(root)
                esp_before = esp.read_bytes()
                plan = folder / 'invalid.plan'
                result = self.with_sources(disk, sources, selections, 'plan', 'flash', 0,
                                           plan, '--images', 'esp')
                if invalid == 'oversized-image':
                    self.assertNotEqual(result.returncode, 0)
                    self.assertFalse(plan.exists())
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    result = self.run_native(disk, 'flash', plan, '--execute')
                    self.assertNotEqual(result.returncode, 0)
                self.assertEqual(esp.read_bytes(), esp_before)
                self.assertEqual(root.read_bytes(), root_before)
                self.assert_metadata_equal(disk, original)

    def test_shell_forwards_explicit_flash_scope_to_real_native_planner(self):
        shell = os.environ.get('MKSH') or shutil.which('mksh') or shutil.which('sh')
        with tempfile.TemporaryDirectory(dir=self.directory) as folder:
            folder = Path(folder)
            original, disk, sources, selections = self.flash_fixture(folder)
            for kind in ('esp', 'root'):
                self.select_source(disk, sources, selections, kind)
            module = folder / 'module'
            (module / 'bin').mkdir(parents=True)
            shutil.copyfile(ROOT / 'android/module/common.sh', module / 'common.sh')
            state, invocation = folder / 'state', folder / 'native-arguments'
            script = (ROOT / 'android/module/storage-operations.sh').read_text()
            (module / 'storage-operations.sh').write_text(script.replace(
                'STATE=/data/adb/piano-sunuefi/storage', 'STATE=' + shlex.quote(str(state))))
            wrappers = {
                'piano-storage': '#!/bin/sh\nprintf \'%s\\n\' "$@" > ' + shlex.quote(str(invocation)) +
                    '\nexec ' + shlex.quote(str(self.binary)) + ' "$@" --source-root ' +
                    shlex.quote(str(sources)) + ' --selection-dir ' + shlex.quote(str(selections)) +
                    ' --offline ' + shlex.quote(str(disk)) + ' 4096\n',
                'getprop': '#!/bin/sh\ncase "$1" in ro.product.device) echo piano;; esac\n',
                'id': '#!/bin/sh\necho 0\n',
            }
            for name, text in wrappers.items():
                path = module / 'bin' / name
                path.write_text(text)
                path.chmod(0o755)
            env = {**os.environ, 'PATH': str(module / 'bin') + ':' + os.environ['PATH']}
            for scope, images in (('esp', ['esp']), ('root', ['root']), ('both', ['esp', 'root'])):
                with self.subTest(scope=scope):
                    result = subprocess.run([shell, str(module / 'storage-operations.sh'),
                                             'plan', 'flash', scope], capture_output=True, text=True, env=env)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    description = json.loads(result.stdout)
                    self.assertEqual(description['flash_images'], images)
                    self.assertEqual([row['kind'] for row in description['sources']], images)
                    args = invocation.read_text().splitlines()
                    self.assertEqual(args[:3], ['plan', 'flash', '0'])
                    self.assertEqual(args[4:], ['--images', scope])
                    self.assertTrue(Path(args[3]).is_file())
                    self.assert_metadata_equal(disk, original)
            for scope in ('none', '32', 'esp;id'):
                invocation.unlink(missing_ok=True)
                result = subprocess.run([shell, str(module / 'storage-operations.sh'),
                                         'plan', 'flash', scope], capture_output=True, text=True, env=env)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(invocation.exists())

    def test_unavailable_android_expansion_refuses_preview_and_saved_plan(self):
        shell = os.environ.get('MKSH') or shutil.which('mksh') or shutil.which('sh')
        with tempfile.TemporaryDirectory(dir=self.directory) as folder:
            folder = Path(folder)
            original, disk, _, _ = self.flash_fixture(folder)
            module, state = folder / 'module', folder / 'state'
            (module / 'bin').mkdir(parents=True)
            state.mkdir()
            shutil.copyfile(ROOT / 'android/module/common.sh', module / 'common.sh')
            script = (ROOT / 'android/module/storage-operations.sh').read_text()
            script = script.replace('STATE=/data/adb/piano-sunuefi/storage',
                                    'STATE=' + shlex.quote(str(state)))
            (module / 'storage-operations.sh').write_text(script)
            invocation = folder / 'native-arguments'
            wrappers = {
                'piano-storage': '#!/bin/sh\nprintf "%s\\n" "$1" >> ' + shlex.quote(str(invocation)) +
                    '\nexec ' + shlex.quote(str(self.binary)) + ' "$@" --offline ' +
                    shlex.quote(str(disk)) + ' 4096\n',
                'piano-boot-request': '#!/bin/sh\nprintf \'{"target":0}\\n\'\n',
                'piano-resize-f2fs': '#!/bin/sh\n[ "$1" != early-status ] || exit 1\nprintf \'{"mapping_verified":true}\\n\'\n',
                'getprop': '#!/bin/sh\ncase "$1" in ro.product.device) echo piano;; '
                    'ro.boot.slot_suffix) echo _a;; esac\n',
                'id': '#!/bin/sh\necho 0\n',
            }
            for name, text in wrappers.items():
                path = module / 'bin' / name
                path.write_text(text)
                path.chmod(0o755)
            env = {**os.environ, 'PATH': str(module / 'bin') + ':' + os.environ['PATH']}
            # This module has no installed early expansion path. The real
            # shell must refuse before asking the native planner to run.
            preview = subprocess.run([shell, str(module / 'storage-operations.sh'),
                                      'plan', 'delete-return'], env=env,
                                     capture_output=True, text=True)
            self.assertNotEqual(preview.returncode, 0)
            self.assertIn('不能删除并归还空间', preview.stderr)
            self.assertFalse(invocation.exists())
            self.assert_metadata_equal(disk, original)

            # A plan created by an older module cannot bypass the execution check.
            job = 'a' * 32
            plan = state / (job + '.plan')
            planned = self.run_native(disk, 'plan', 'delete-return', 0, plan)
            self.assertEqual(planned.returncode, 0, planned.stderr)
            (state / 'lock').mkdir()
            (state / 'lock/job').write_text(job)
            run = subprocess.run([shell, str(module / 'storage-operations.sh'),
                                  'work', job], env=env, capture_output=True, text=True)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn('未删除独立分区', run.stderr)
            self.assertNotIn('apply', invocation.read_text().splitlines())
            self.assertFalse((state / (job + '.gpt-backup')).exists())
            self.assert_metadata_equal(disk, original)

    def test_shell_select_auto_unwraps_single_and_nested_zip_images(self):
        shell = os.environ.get('MKSH') or shutil.which('mksh') or shutil.which('sh')
        if not shutil.which('unzip'):
            self.skipTest('unzip is required for ZIP fallback test')
        with tempfile.TemporaryDirectory(dir=self.directory) as folder:
            folder = Path(folder)
            original, disk, sources, _ = self.flash_fixture(folder)
            esp_payload = (sources / 'esp.img').read_bytes()

            single_zip = sources / 'SunUEFI-ESP.zip'
            with ZipFile(single_zip, 'w') as zf:
                zf.writestr('esp.img', esp_payload)

            nested_zip = sources / 'SunUEFI-ESP-nested.zip'
            with ZipFile(nested_zip, 'w') as zf:
                zf.writestr('SunUEFI-ESP.zip', single_zip.read_bytes())

            multi_zip = sources / 'multi.zip'
            with ZipFile(multi_zip, 'w') as zf:
                zf.writestr('esp.img', esp_payload)
                zf.writestr('extra.txt', b'nope')

            wrong_ext_zip = sources / 'wrong.zip'
            with ZipFile(wrong_ext_zip, 'w') as zf:
                zf.writestr('readme.txt', b'not an image')

            module, state = folder / 'module', folder / 'state'
            (module / 'bin').mkdir(parents=True)
            state.mkdir(mode=0o700)
            shutil.copyfile(ROOT / 'android/module/common.sh', module / 'common.sh')
            script = (ROOT / 'android/module/storage-operations.sh').read_text()
            (module / 'storage-operations.sh').write_text(script.replace(
                'STATE=/data/adb/piano-sunuefi/storage', 'STATE=' + shlex.quote(str(state))))
            wrappers = {
                'piano-storage': '#!/bin/sh\nexec ' + shlex.quote(str(self.binary)) +
                    ' "$@" --source-root ' + shlex.quote(str(sources)) +
                    ' --selection-dir ' + shlex.quote(str(state)) +
                    ' --offline ' + shlex.quote(str(disk)) + ' 4096\n',
                'getprop': '#!/bin/sh\ncase "$1" in ro.product.device) echo piano;; esac\n',
                'id': '#!/bin/sh\necho 0\n',
            }
            for name, text in wrappers.items():
                path = module / 'bin' / name
                path.write_text(text)
                path.chmod(0o755)
            env = {**os.environ, 'PATH': str(module / 'bin') + ':' + os.environ['PATH']}

            for archive in (single_zip, nested_zip):
                with self.subTest(archive=archive.name):
                    sel = subprocess.run(
                        [shell, str(module / 'storage-operations.sh'), 'select', 'esp',
                         archive.name.encode().hex(), str(archive.stat().st_size)],
                        capture_output=True, text=True, env=env)
                    self.assertEqual(sel.returncode, 0, sel.stderr)
                    info = json.loads(sel.stdout)
                    self.assertEqual(info['source']['name'], 'esp.img')
                    self.assertEqual(info['source']['bytes'], len(esp_payload))
                    # Intermediate nested directories must be cleaned up.
                    self.assertEqual(list((state / 'unpacked-esp').glob('nested-*')), [])
                    # The unwrapped image must plan and flash cleanly.
                    plan = folder / f'{archive.stem}.plan'
                    planned = self.with_sources(disk, sources, state, 'plan', 'flash', 0,
                                                plan, '--images', 'esp')
                    self.assertEqual(planned.returncode, 0, planned.stderr)
                    flashed = self.run_native(disk, 'flash', plan, '--execute')
                    self.assertEqual(flashed.returncode, 0, flashed.stderr)
                    self.assertEqual(Path(str(disk) + '.esp').read_bytes()[:len(esp_payload)],
                                     esp_payload)
                    self.assert_metadata_equal(disk, original)

            for bad in (multi_zip, wrong_ext_zip):
                with self.subTest(bad=bad.name):
                    sel = subprocess.run(
                        [shell, str(module / 'storage-operations.sh'), 'select', 'esp',
                         bad.name.encode().hex(), str(bad.stat().st_size)],
                        capture_output=True, text=True, env=env)
                    self.assertNotEqual(sel.returncode, 0)
                    self.assertFalse((state / 'selected-esp.bin').exists())

    def test_custom_non_linux_images_emit_warnings_and_flash_cleanly(self):
        with tempfile.TemporaryDirectory(dir=self.directory) as folder:
            folder = Path(folder)
            original, disk, sources, selections = self.flash_fixture(folder)

            # 1. Windows NTFS image in root slot -> custom_fs warning, still flashes cleanly.
            ntfs = bytearray(65536)
            ntfs[3:11] = b'NTFS    '
            ntfs[510:512] = b'\x55\xaa'
            (sources / 'root.ext4.img').write_bytes(ntfs)
            self.select_source(disk, sources, selections, 'root')
            plan = folder / 'ntfs.plan'
            res = self.with_sources(disk, sources, selections, 'plan', 'flash', 0,
                                    plan, '--images', 'root')
            self.assertEqual(res.returncode, 0, res.stderr)
            desc = json.loads(res.stdout)
            self.assertTrue(desc['has_warnings'])
            self.assertEqual(desc['warnings'], [{
                'kind': 'root', 'code': 'custom_fs', 'fs': 'ntfs', 'label': '',
            }])
            flashed = self.run_native(disk, 'flash', plan, '--execute')
            self.assertEqual(flashed.returncode, 0, flashed.stderr)
            self.assertEqual(Path(str(disk) + '.root').read_bytes()[:len(ntfs)], bytes(ntfs))

            # 2. Custom-label FAT32 ESP -> custom_label warning, still flashes cleanly.
            esp_custom = bytearray((sources / 'esp.img').read_bytes())
            esp_custom[71:82] = b'WIN_ARM_ESP'
            (sources / 'esp.img').write_bytes(esp_custom)
            self.select_source(disk, sources, selections, 'esp')
            plan2 = folder / 'custom-esp.plan'
            res2 = self.with_sources(disk, sources, selections, 'plan', 'flash', 0,
                                     plan2, '--images', 'esp')
            self.assertEqual(res2.returncode, 0, res2.stderr)
            desc2 = json.loads(res2.stdout)
            self.assertEqual(desc2['warnings'], [{
                'kind': 'esp', 'code': 'custom_label', 'fs': 'fat32', 'label': 'WIN_ARM_ESP',
            }])
            flashed2 = self.run_native(disk, 'flash', plan2, '--execute')
            self.assertEqual(flashed2.returncode, 0, flashed2.stderr)
            self.assertEqual(Path(str(disk) + '.esp').read_bytes()[:len(esp_custom)], bytes(esp_custom))

            # 3. Putting an NTFS system image into ESP slot -> swapped warning (not silent!).
            (sources / 'esp.img').write_bytes(ntfs)
            self.select_source(disk, sources, selections, 'esp')
            plan3 = folder / 'swapped.plan'
            res3 = self.with_sources(disk, sources, selections, 'plan', 'flash', 0,
                                     plan3, '--images', 'esp')
            self.assertEqual(res3.returncode, 0, res3.stderr)
            desc3 = json.loads(res3.stdout)
            self.assertEqual(desc3['warnings'], [{
                'kind': 'esp', 'code': 'swapped', 'fs': 'ntfs', 'label': '',
            }])
            self.assert_metadata_equal(disk, original)
