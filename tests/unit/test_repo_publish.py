"""Sign real package indexes, merge releases and reject changed package bytes."""
from contextlib import redirect_stdout
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/repo'))
import products
import publish as repo


class KernelVersionTests(unittest.TestCase):
    def test_debian_revision_preserves_abi_epoch_check(self):
        previous = '7.3.3+1794995840.1794995840.aaaaaaaaaaaa-1'
        revision = '7.3.3+1794995840.1794995840.aaaaaaaaaaaa-2'
        another_abi = '7.3.3+1794995840.1794995840.bbbbbbbbbbbb-2'
        repo.check_kernel_epoch('linux-image-piano', revision, [previous])
        with self.assertRaisesRegex(ValueError, 'uses ABI epoch 1794995840'):
            repo.check_kernel_epoch('linux-image-piano', another_abi, [previous, revision])


class MemoryStore:
    def __init__(self):
        self.objects = {}
        self.writes = []
        self.deletions = []
        self.modified = {}
        self.timestamp = 1

    def get(self, key, path):
        if key not in self.objects:
            return False
        path.write_bytes(self.objects[key])
        return True

    def put(self, key, path, *, immutable=False):
        data = path.read_bytes()
        if immutable and key in self.objects and self.objects[key] != data:
            raise ValueError('Published filename has different bytes: ' + key)
        if key not in self.objects or not immutable:
            self.objects[key] = data
            self.modified[key] = self.timestamp
        self.writes.append((key, immutable))

    def list_objects(self, prefix):
        return [(key, self.modified.get(key, 1)) for key in self.objects if key.startswith(prefix)]

    def delete(self, keys):
        for key in sorted(keys):
            self.deletions.append(key)
            del self.objects[key]


class R2Error(Exception):
    """The response fields of botocore's ClientError; the builder has no botocore."""

    def __init__(self, code, status, operation='DeleteObjects'):
        super().__init__(f'An error occurred ({code}) when calling the {operation} operation')
        self.response = {'Error': {'Code': code, 'Message': code},
                         'ResponseMetadata': {'HTTPStatusCode': status}}
        self.operation_name = operation


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.store = object.__new__(repo.Store)
        self.store.bucket = 'fixture-repo'
        self.store.client = Mock()

    def test_lists_every_r2_page_with_object_timestamps(self):
        paginator = self.store.client.get_paginator.return_value
        paginator.paginate.return_value = [
            {'Contents': [{'Key': 'apt/older', 'LastModified': datetime.fromtimestamp(1, timezone.utc)}]},
            {},
            {'Contents': [{'Key': 'apt/newer', 'LastModified': datetime.fromtimestamp(2, timezone.utc)}]},
        ]
        self.assertEqual(list(self.store.list_objects('apt/')), [('apt/older', 1), ('apt/newer', 2)])
        self.store.client.get_paginator.assert_called_once_with('list_objects_v2')
        paginator.paginate.assert_called_once_with(Bucket='fixture-repo', Prefix='apt/')

    def test_batches_r2_deletes_and_reports_object_errors(self):
        delete = self.store.client.delete_objects
        delete.side_effect = [{}, {'Errors': [{'Key': 'object-1000', 'Code': 'AccessDenied'}]}]
        with self.assertRaisesRegex(ValueError, 'object-1000: AccessDenied'):
            self.store.delete(f'object-{i:04}' for i in range(1001))
        requests = [call.kwargs for call in delete.call_args_list]
        self.assertEqual([len(request['Delete']['Objects']) for request in requests], [1000, 1])
        self.assertEqual(requests[1]['Delete']['Objects'], [{'Key': 'object-1000'}])
        self.assertTrue(all(request['Bucket'] == 'fixture-repo' for request in requests))

    def test_only_r2_service_failures_count_as_transient(self):
        self.assertTrue(repo.transient_store_error(R2Error('InternalError', 500)))
        self.assertTrue(repo.transient_store_error(R2Error('SlowDown', 503)))
        self.assertFalse(repo.transient_store_error(R2Error('AccessDenied', 403)))
        self.assertFalse(repo.transient_store_error(R2Error('NoSuchBucket', 404)))
        self.assertFalse(repo.transient_store_error(ValueError('R2 could not delete key')))


class PruneTests(unittest.TestCase):
    def test_r2_cleanup_access_errors_still_fail_the_publication(self):
        history = Mock()
        history.prune.side_effect = R2Error('AccessDenied', 403)
        with self.assertRaises(R2Error):
            products.prune_histories({'apt': history})

    def test_r2_cleanup_object_errors_still_fail_the_publication(self):
        history = Mock()
        history.prune.side_effect = ValueError('R2 could not delete apt/pool/main/a.deb: AccessDenied')
        with self.assertRaisesRegex(ValueError, 'AccessDenied'):
            products.prune_histories({'apt': history})


@unittest.skipUnless(shutil.which('gpg') and shutil.which('gpgv'), 'GnuPG required')
class RepoPublishTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='sunuefi-repository-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        gnupg = self.root / 'gnupg'
        gnupg.mkdir(mode=0o700)
        environment = patch.dict(os.environ, GNUPGHOME=str(gnupg))
        environment.start()
        self.addCleanup(environment.stop)
        self.key = self.signing_key('Repository fixture <test@example.invalid>')
        keys = self.root / 'config/keys'
        keys.mkdir(parents=True)
        for suffix, flags in (('gpg', []), ('asc', ['--armor'])):
            (keys / ('sunuefi-archive-keyring.' + suffix)).write_bytes(
                subprocess.check_output(['gpg', *flags, '--export', self.key]))
        root_patch = patch.object(repo, 'ROOT', self.root)
        root_patch.start()
        self.addCleanup(root_patch.stop)
        self.store = MemoryStore()

    def signing_key(self, user):
        subprocess.run(['gpg', '--batch', '--pinentry-mode', 'loopback', '--passphrase', '',
                        '--quick-generate-key', user, 'ed25519', 'sign', '1d'],
                       check=True, capture_output=True)
        records = subprocess.check_output(
            ['gpg', '--batch', '--with-colons', '--list-secret-keys', user], text=True)
        return next(row.split(':')[9] for row in records.splitlines() if row.startswith('fpr:'))

    def args(self, name, packages, generation):
        return SimpleNamespace(repo=name, packages=packages, key=self.key,
                               output=self.root / generation)

    def debian(self, version, name='fixture', *, depends=None):
        tree = self.root / f'package-{name}-{version}'
        control = tree / 'DEBIAN/control'
        control.parent.mkdir(parents=True)
        control.write_text(f'Package: {name}\nVersion: {version}\nArchitecture: all\n'
                           'Maintainer: Fixture <test@example.invalid>\nDescription: Fixture\n' +
                           (f'Depends: {depends}\n' if depends else ''))
        package = self.root / (name + '_' + version + '_all.deb')
        subprocess.run(['dpkg-deb', '--build', '--root-owner-group', tree, package],
                       check=True, capture_output=True)
        return package

    def pacman(self, version, name='fixture', *, replaces=(), conflicts=(), depends=()):
        path = self.root / (name + '-' + version + '-1-any.pkg.tar.gz')
        with tarfile.open(path, 'w:gz') as archive:
            relations = ''.join(f'{field} = {target}\n'
                                for field, targets in (('replaces', replaces), ('conflict', conflicts),
                                                       ('depend', depends))
                                for target in targets)
            data = (f'pkgname = {name}\npkgbase = {name}\npkgver = {version}-1\n'
                    'pkgdesc = Fixture\nurl = https://example.invalid\n'
                    'builddate = 1\npackager = Fixture\nsize = 8\n'
                    'arch = any\nlicense = MIT\n' + relations).encode()
            info = tarfile.TarInfo('.PKGINFO')
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
            data = b'fixture\n'
            info = tarfile.TarInfo('usr/share/' + name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
        return path

    def publish_run(self, run, batches, *, path=None, tick=None, verify=None):
        tick = tick if tick is not None else run * 10
        self.store.timestamp = tick
        expected = len(self.store.deletions)

        def read_indexes(_, repository, output):
            self.assertEqual(len(self.store.deletions), expected, 'deleted before the public check')
            if verify is not None:
                return verify(repository, output)

        with patch.object(products.time, 'time', return_value=tick), \
                patch.object(products, 'verify_public', side_effect=read_indexes):
            products.publish_products(
                {name: {package: repo.sha(package) for package in archives}
                 for name, archives in batches.items()},
                self.key, self.root / (path or f'run-{run}'), self.store,
                publication_id=str(run))

    def history(self, prefix):
        return json.loads(self.store.objects[prefix + 'package-history.json'])['publications']

    def snapshot_objects(self, publications):
        return {key for publication in publications for snapshot in publication['snapshots']
                for key in snapshot}

    def kernel_cohort(self, format, run):
        release = f'7.3.3-piano-b{run + 1}-g123456789abc'
        if format == 'apt':
            image = 'linux-image-' + release
            dtb = 'linux-piano-dtb-' + release
            return [self.debian('1', image), self.debian('1', 'linux-headers-' + release),
                    self.debian('1', dtb), self.debian(
                        str(run), 'linux-image-piano', depends=f'{image} (= 1), {dtb} (= 1)')]
        image = 'linux-piano-' + release
        dtb = 'linux-piano-dtb-' + release
        return [self.pacman('1', image), self.pacman('1', image + '-headers'),
                self.pacman('1', dtb), self.pacman(
                    str(run), 'linux-piano', depends=(image + '=1-1', dtb + '=1-1'))]

    @unittest.skipUnless(all(shutil.which(name) for name in
                            ('dpkg-deb', 'dpkg-scanpackages', 'apt-ftparchive')), 'APT tools required')
    def test_apt_retention_expires_packages_and_their_old_hash_indexes(self):
        index = 'apt/dists/sid/main/binary-arm64/'
        pool = 'apt/pool/main/'
        firmware = self.debian('1', 'piano-firmware', depends='fixture-dependency (= 1)')
        needed = [firmware, self.debian('1', 'fixture-dependency'),
                  self.debian('2', 'fixture-dependency')]
        old = [self.debian('0'), *self.kernel_cohort('apt', 0)]
        repo.publish(self.args('apt', [*needed, *old], 'before'), self.store)
        legacy = set(self.store.objects)
        cohorts = []
        for run in range(1, 10):
            cohorts.append([self.debian(str(run)), *self.kernel_cohort('apt', run)])
            if run == 6:
                old_index = [key for key in self.history('apt/')[-1]['snapshots'][0]
                             if '/by-hash/' in key]
                # Even if storage metadata is newer, the recorded release expires.
                for package in cohorts[0]:
                    self.store.modified[pool + package.name] = 65
            self.publish_run(run, {'apt': cohorts[-1]})
            if run < 5:
                self.assertTrue(legacy <= set(self.store.objects))
                self.assertEqual(self.store.deletions, [])
            if run in (6, 9):
                current = self.store.objects[index + 'Packages']
                for archive in (*old, *(package for cohort in cohorts[:-5] for package in cohort)):
                    key = pool + archive.name
                    self.assertNotIn(key, self.store.objects)
                    self.assertNotIn(archive.name.encode(), current)
                for archive in (*needed, *(package for cohort in cohorts[-5:] for package in cohort)):
                    self.assertIn(pool + archive.name, self.store.objects)
                    self.assertIn(archive.name.encode(), current)
        history = self.history('apt/')
        self.assertEqual([row['run'] for row in history], ['5', '6', '7', '8', '9'])
        self.assertFalse(history[0]['snapshots'])
        self.assertTrue(self.snapshot_objects(history) <= set(self.store.objects))
        self.assertTrue(old_index)
        for key in old_index:
            self.assertNotIn(key, self.store.objects)
            self.assertLess(self.store.deletions.index(key),
                            self.store.deletions.index(pool + cohorts[0][1].name))
        self.assertIn(index + 'Packages.gz', self.store.objects)
        self.assertIn('apt/dists/sid/InRelease', self.store.objects)

    @unittest.skipUnless(all(shutil.which(name) for name in ('repo-add', 'repo-remove', 'bsdtar')),
                         'pacman tools required')
    def test_pacman_retention_expires_distinct_old_kernel_package_names(self):
        prefix = 'pacman/sunuefi/os/aarch64/'
        cohorts = []
        for run in range(1, 10):
            cohorts.append(self.kernel_cohort('sunuefi', run))
            self.publish_run(run, {'sunuefi': cohorts[-1]})
            if run not in (6, 9):
                continue
            current, _ = repo.pacman_metadata(self.root / f'run-{run}/sunuefi/sunuefi.db')
            files = {filename for _, filename, _ in current.values()}
            for package in (package for cohort in cohorts[:-5] for package in cohort):
                self.assertNotIn(prefix + package.name, self.store.objects)
                self.assertNotIn(prefix + package.name + '.sig', self.store.objects)
                self.assertNotIn(package.name, files)
            for package in (package for cohort in cohorts[-5:] for package in cohort):
                self.assertIn(prefix + package.name, self.store.objects)
                self.assertIn(prefix + package.name + '.sig', self.store.objects)
            self.assertEqual(files, {cohort[index].name for cohort in cohorts[-5:]
                                     for index in range(3)} | {cohorts[-1][-1].name})

    @unittest.skipUnless(all(shutil.which(name) for name in ('repo-add', 'repo-remove', 'bsdtar')),
                         'pacman tools required')
    def test_pacman_retention_counts_only_successes_for_each_repository(self):
        base, valve = 'sunuefi', 'sunuefi-steamos'
        prefix = f'pacman/{base}/os/aarch64/'
        valve_prefix = f'pacman/{valve}/os/aarch64/'
        release = '7.3.3-piano-b10-g123456789abc'
        kernel_names = [f'linux-piano-{release}', f'linux-piano-{release}-headers',
                        f'linux-piano-dtb-{release}']
        kernel = [self.pacman('1', name) for name in kernel_names]
        meta = self.pacman('1', 'linux-piano', depends=(kernel_names[0] + '=1-1',))
        firmware = self.pacman('1', 'piano-firmware')
        old_release = '7.3.3-piano-b1-g123456789abc'
        old_kernel = self.pacman('1', f'linux-piano-{old_release}')
        repo.publish(self.args(base, [old_kernel, firmware, meta, *kernel], 'before'), self.store)
        legacy = set(self.store.objects)
        unrelated = (f'{prefix}nested/{old_kernel.name}', 'builds/old.pkg.tar.zst',
                     'releases/v1.0.0/piano.pkg.tar.zst', 'keys/project-archive.gpg')
        for name in unrelated:
            self.store.objects[name] = b'unrelated'
        rp = self.pacman('1', 'valve-fixture')
        self.publish_run(1, {base: [self.pacman('1')], valve: [rp]})
        before = self.history(valve_prefix)
        for run in range(2, 6):
            self.publish_run(run, {base: [self.pacman(str(run))]})
            if run < 5:
                self.assertTrue(legacy <= set(self.store.objects))
                self.assertEqual(self.store.deletions, [])
        self.assertEqual(self.history(valve_prefix), before)
        first = self.history(prefix)[0]
        self.assertNotIn(prefix + old_kernel.name, self.store.objects)
        for package in (firmware, *kernel):
            self.assertIn(prefix + package.name, self.store.objects)
            self.assertIn(prefix + package.name + '.sig', self.store.objects)
        self.assertTrue(set(unrelated) <= set(self.store.objects))
        version6 = self.pacman('6')
        valve2 = self.pacman('2', 'valve-fixture')
        batches = {base: [version6], valve: [valve2]}
        history = self.history(prefix)
        broken = history[-2]
        missing, = broken['packages']
        del self.store.objects[prefix + missing]
        missing_indexes = {key for key in self.snapshot_objects([broken]) if '/by-hash/' in key}

        def fail(repository, _):
            if repository == base:
                raise ValueError('Public index not yet visible')

        with self.assertRaisesRegex(ValueError, 'Public index not yet visible'):
            self.publish_run(6, batches, path='run-6-interrupted', verify=fail)
        self.assertEqual(self.history(prefix), history)
        self.assertEqual(self.history(valve_prefix), before)
        self.assertTrue(self.snapshot_objects([first]) <= set(self.store.objects))

        self.publish_run(6, batches, tick=61)
        self.assertEqual([row['run'] for row in self.history(prefix)], ['2', '3', '4', '5', '6'])
        self.assertEqual([row['run'] for row in self.history(valve_prefix)], ['1', '6'])
        expired = self.snapshot_objects([first]) - self.snapshot_objects(self.history(prefix))
        self.assertTrue(expired)
        self.assertFalse(expired & set(self.store.objects))
        self.assertTrue(missing_indexes)
        self.assertFalse(missing_indexes & set(self.store.objects))
        self.assertFalse(missing_indexes & self.snapshot_objects(self.history(prefix)))
        self.assertIn(valve_prefix + rp.name + '.sig', self.store.objects)
        prior = self.history(prefix)[-1]
        rebuilt = self.pacman('7')
        self.publish_run(6, {base: [rebuilt]}, path='run-6-retry', tick=62)
        history = self.history(prefix)
        self.assertEqual([row['run'] for row in history], ['2', '3', '4', '5', '6'])
        self.assertEqual(history[-1]['started_at'], prior['started_at'])
        self.assertTrue(self.snapshot_objects([prior]) <= self.snapshot_objects([history[-1]]))
        self.assertEqual(set(history[-1]['packages']), {version6.name, rebuilt.name})
        self.assertTrue(self.snapshot_objects(history) <= set(self.store.objects))

    @unittest.skipUnless(all(shutil.which(name) for name in ('repo-add', 'repo-remove', 'bsdtar')),
                         'pacman tools required')
    def test_r2_cleanup_failure_keeps_the_publication_and_is_retried_next_run(self):
        base, valve = 'sunuefi', 'sunuefi-steamos'
        prefix = f'pacman/{base}/os/aarch64/'
        valve_prefix = f'pacman/{valve}/os/aarch64/'
        packages = {}
        for run in range(1, 7):
            packages[run] = (self.pacman(str(run)), self.pacman(str(run), 'valve-fixture'))
        for run in range(1, 6):
            self.publish_run(run, {base: [packages[run][0]], valve: [packages[run][1]]})
        self.assertEqual(self.store.deletions, [])
        delete = self.store.delete

        def r2_delete(keys):
            keys = set(keys)
            if any(key.startswith(valve_prefix) for key in keys):
                raise R2Error('InternalError', 500)
            delete(keys)

        output = io.StringIO()
        with patch.object(self.store, 'delete', side_effect=r2_delete), redirect_stdout(output):
            self.publish_run(6, {base: [packages[6][0]], valve: [packages[6][1]]})
        self.assertIn('::warning title=Package cleanup postponed::', output.getvalue())
        self.assertIn(valve, output.getvalue())
        valve_history = self.history(valve_prefix)
        self.assertEqual([row['run'] for row in valve_history], ['2', '3', '4', '5', '6'])
        self.assertTrue(self.snapshot_objects(valve_history) <= set(self.store.objects))
        self.assertIn(valve_prefix + packages[6][1].name, self.store.objects)
        self.assertIn(valve_prefix + packages[1][1].name, self.store.objects)
        # A cleanup failure in one repository does not stop the others.
        self.assertNotIn(prefix + packages[1][0].name, self.store.objects)
        self.assertFalse(any(key.startswith(valve_prefix) for key in self.store.deletions))

        packages[7] = (self.pacman('7'), self.pacman('7', 'valve-fixture'))
        self.publish_run(7, {base: [packages[7][0]], valve: [packages[7][1]]})
        for run in (1, 2):
            self.assertNotIn(valve_prefix + packages[run][1].name, self.store.objects)
            self.assertNotIn(valve_prefix + packages[run][1].name + '.sig', self.store.objects)
        valve_history = self.history(valve_prefix)
        self.assertEqual({key for key in self.store.objects
                          if key.startswith(valve_prefix + 'by-hash/')},
                         {key for key in self.snapshot_objects(valve_history) if '/by-hash/' in key})

    @unittest.skipUnless(shutil.which('repo-add') and shutil.which('bsdtar'), 'pacman tools required')
    def test_pacman_retains_old_packages_and_reuses_signature(self):
        first, second = self.pacman('1'), self.pacman('2')
        repo.publish(self.args('sunuefi', [first], 'first'), self.store)
        prefix = 'pacman/sunuefi/os/aarch64/'
        signature = self.store.objects[prefix + first.name + '.sig']
        repo.publish(self.args('sunuefi', [second], 'second'), self.store)
        self.assertIn(prefix + first.name, self.store.objects)
        repo.publish(self.args('sunuefi', [first], 'third'), self.store)
        self.assertEqual(self.store.objects[prefix + first.name + '.sig'], signature)
        self.assertEqual(self.store.objects[prefix + 'sunuefi.db'],
                         self.store.objects[prefix + 'sunuefi.db.tar.zst'])
        immutable = [index for index, (_, fixed) in enumerate(self.store.writes) if fixed]
        self.assertLess(immutable[-1], len(self.store.writes) - 1)

    @unittest.skipUnless(all(shutil.which(tool) for tool in ('repo-add', 'repo-remove', 'bsdtar')),
                         'pacman tools required')
    def test_pacman_retires_replaced_index_entries_without_removing_archives(self):
        base, overlay = 'sunuefi', 'sunuefi-steamos'
        prefix = f'pacman/{base}/os/aarch64/'
        overlay_prefix = f'pacman/{overlay}/os/aarch64/'
        plugin = self.pacman('2', 'pipewire-v4l2-source')
        lib = self.pacman('2', 'libpipewire', replaces=('pipewire-v4l2-source',),
                          conflicts=('pipewire-v4l2-source',))
        profiles = self.pacman('1', 'power-profiles-daemon')
        tuned_ppd = self.pacman('2', 'tuned-ppd', replaces=('power-profiles-daemon',),
                                conflicts=('power-profiles-daemon',))
        repo.publish(self.args(base, [plugin, profiles, tuned_ppd], 'before'), self.store)
        repo.publish(self.args(overlay, [plugin], 'overlay'), self.store)
        old_index = self.store.objects[prefix + base + '.db']
        old_signature = self.store.objects[prefix + plugin.name + '.sig']
        overlay_index = self.store.objects[overlay_prefix + overlay + '.db']

        with patch.object(products, 'verify_public'):
            products.publish_products({base: {lib: repo.sha(lib)}}, self.key,
                                      self.root / 'after', self.store)
            for suffix in ('.db', '.files'):
                path = self.root / 'after' / base / (base + suffix)
                entries, _ = repo.pacman_metadata(path)
                self.assertEqual(set(entries), {'libpipewire', 'power-profiles-daemon', 'tuned-ppd'})
            before_replay = list(self.store.writes)
            with self.assertRaisesRegex(ValueError, 'pipewire-v4l2-source .* missing from the index'):
                products.publish_products({base: {plugin: repo.sha(plugin)}}, self.key,
                                          self.root / 'replay', self.store)
            self.assertEqual(self.store.writes, before_replay)

        self.assertEqual(self.store.objects[prefix + plugin.name], plugin.read_bytes())
        self.assertEqual(self.store.objects[prefix + plugin.name + '.sig'], old_signature)
        self.assertEqual(self.store.objects[prefix + 'by-hash/SHA256/' +
                                           hashlib.sha256(old_index).hexdigest()], old_index)
        self.assertEqual(self.store.objects[overlay_prefix + overlay + '.db'], overlay_index)
        server = self.pacman('3', 'libpipewire', replaces=('pipewire-v4l2-source',),
                             conflicts=('pipewire-v4l2-source',))
        scoped_base = self.store.objects[prefix + base + '.db']
        valve = self.args(overlay, [server], 'valve-native')
        repo.publish(valve, self.store)
        for suffix in ('.db', '.files'):
            entries, _ = repo.pacman_metadata(valve.output / (overlay + suffix))
            self.assertEqual(set(entries), {'libpipewire'})
        self.assertEqual(self.store.objects[overlay_prefix + plugin.name], plugin.read_bytes())
        self.assertEqual(self.store.objects[prefix + base + '.db'], scoped_base)

    @unittest.skipUnless(all(shutil.which(tool) for tool in ('repo-add', 'repo-remove', 'bsdtar', 'vercmp')),
                         'pacman tools required')
    def test_arch_libfprint_returns_fprintd_to_extra_without_touching_steamos(self):
        shared, valve = 'sunuefi', 'sunuefi-steamos'
        prefix = f'pacman/{shared}/os/aarch64/'
        valve_prefix = f'pacman/{valve}/os/aarch64/'
        daemon = self.pacman('1.94.5', 'fprintd')
        lib = self.pacman('1.94.100', 'libfprint')
        kernel = self.pacman('1', 'linux-piano')
        repo.publish(self.args(shared, [daemon], 'before'), self.store)
        repo.publish(self.args(valve, [daemon], 'valve'), self.store)
        original_db = self.store.objects[prefix + shared + '.db']
        valve_db = self.store.objects[valve_prefix + valve + '.db']
        signature = self.store.objects[prefix + daemon.name + '.sig']
        with patch.object(products, 'verify_public'):
            products.publish_products({shared: {kernel: repo.sha(kernel)}}, self.key,
                                      self.root / 'kernel', self.store)
            selected, _ = repo.pacman_metadata(self.root / 'kernel' / shared / (shared + '.db'))
            self.assertEqual(set(selected), {'fprintd', 'linux-piano'})
            products.publish_products({shared: {lib: repo.sha(lib)}}, self.key,
                                      self.root / 'lib', self.store)
        for suffix in ('.db', '.files'):
            selected, _ = repo.pacman_metadata(self.root / 'lib' / shared / (shared + suffix))
            self.assertEqual(set(selected), {'libfprint', 'linux-piano'})
        self.assertEqual(self.store.objects[prefix + daemon.name], daemon.read_bytes())
        self.assertEqual(self.store.objects[prefix + daemon.name + '.sig'], signature)
        self.assertEqual(self.store.objects[valve_prefix + valve + '.db'], valve_db)
        self.assertEqual(self.store.objects[prefix + 'by-hash/SHA256/' +
                                           hashlib.sha256(original_db).hexdigest()], original_db)

    @unittest.skipUnless(all(shutil.which(tool) for tool in ('repo-add', 'repo-remove', 'bsdtar', 'vercmp')),
                         'pacman tools required')
    def test_pacman_only_retires_an_entry_matched_by_the_versioned_replacement(self):
        name = 'pipewire-v4l2-source'
        valve = self.pacman('1:1.6.8', name)
        arch = self.pacman('1:1.6.11', name)
        native = self.pacman('1:1.6.11', 'libpipewire', replaces=(name + '>=1:1.6.11-1',),
                             conflicts=(name,))
        repo.publish(self.args('sunuefi', [valve, native], 'before'), self.store)
        selected, retired = repo.pacman_metadata(self.root / 'before/sunuefi.db')
        self.assertEqual(selected[name][0], '1:1.6.8-1')
        self.assertFalse(retired)
        repo.publish(self.args('sunuefi', [arch], 'after'), self.store)
        selected, retired = repo.pacman_metadata(self.root / 'after/sunuefi.db')
        self.assertNotIn(name, selected)
        self.assertFalse(retired)
        self.assertIn('pacman/sunuefi/os/aarch64/' + arch.name, self.store.objects)

    @unittest.skipUnless(all(shutil.which(tool) for tool in ('repo-add', 'repo-remove', 'bsdtar', 'vercmp')),
                         'pacman tools required')
    def test_shared_v4l2_withdrawal_is_verified_before_the_native_steamos_index(self):
        base, valve = 'sunuefi', 'sunuefi-steamos'
        legacy = 'pipewire-v4l2-source'
        common_prefix = f'pacman/{base}/os/aarch64/'
        valve_prefix = f'pacman/{valve}/os/aarch64/'
        old_arch = self.pacman('1:1.6.11', legacy)
        old_valve = self.pacman('1:1.6.8', legacy)
        kernel = self.pacman('1', 'linux-piano')
        repo.publish(self.args(base, [kernel, old_arch], 'old-arch'), self.store)
        repo.publish(self.args(valve, [old_valve], 'old-valve'), self.store)
        old_db = self.store.objects[common_prefix + base + '.db']
        old_steam_db = self.store.objects[valve_prefix + valve + '.db']
        libpipewire = self.pacman('1:1.6.11', 'libpipewire',
                                  replaces=(legacy + '>=1:1.6.11-1',), conflicts=(legacy,))
        pipewire = self.pacman('1:1.6.9', 'libpipewire', replaces=(legacy,), conflicts=(legacy,))
        inputs = {base: {libpipewire: repo.sha(libpipewire)}, valve: {pipewire: repo.sha(pipewire)}}
        keyring = self.root / 'config/keys/sunuefi-archive-keyring.gpg'
        checked = []
        withdrawal_folder = self.root / 'resumed' / 'sunuefi-v4l2-withdrawal'

        def verify_indexes(_, repository, directory):
            prefix = f'pacman/{repository}/os/aarch64/'
            database = directory / (repository + '.db')
            repo.verify(database, directory / (repository + '.db.sig'), keyring)
            self.assertEqual(self.store.objects[prefix + database.name], database.read_bytes())
            indexed, _ = repo.pacman_metadata(database)
            self.assertNotIn(legacy, indexed)
            checked.append((repository, sorted(indexed)))
            if list(indexed) == ['linux-piano']:
                self.assertEqual(self.store.objects[valve_prefix + valve + '.db'], old_steam_db)
            if repository == valve:
                self.assertEqual(self.store.objects[common_prefix + base + '.db'],
                                 (withdrawal_folder / (base + '.db')).read_bytes())

        # The upload has finished but the public domain has not caught up.
        with patch.object(products, 'verify_public', side_effect=ValueError('withdrawal not visible')):
            with self.assertRaisesRegex(ValueError, 'withdrawal not visible'):
                products.publish_products(inputs, self.key, self.root / 'interrupted', self.store)
        self.assertEqual(self.store.objects[valve_prefix + valve + '.db'], old_steam_db)
        self.assertNotIn(common_prefix + libpipewire.name, self.store.objects)
        intermediate = self.store.objects[common_prefix + base + '.db']
        self.assertEqual(intermediate, (self.root / 'interrupted' / 'sunuefi-v4l2-withdrawal'
                                        / (base + '.db')).read_bytes())
        with patch.object(products, 'verify_public', side_effect=verify_indexes):
            products.publish_products(inputs, self.key, self.root / 'resumed', self.store)
        self.assertEqual(checked, [(base, ['linux-piano']), (valve, ['libpipewire']),
                                   (base, ['libpipewire', 'linux-piano'])])
        self.assertEqual(self.store.objects[common_prefix + old_arch.name], old_arch.read_bytes())
        self.assertEqual(self.store.objects[common_prefix + 'by-hash/SHA256/' +
                                            hashlib.sha256(old_db).hexdigest()], old_db)

    @unittest.skipUnless(shutil.which('repo-add') and shutil.which('bsdtar'), 'pacman tools required')
    def test_product_rejects_older_pacman_version_before_updating_any_index(self):
        base, overlay = 'sunuefi', 'sunuefi-steamos'
        old, newer = self.pacman('1'), self.pacman('2')
        common = self.pacman('1', 'device')
        with patch.object(products, 'verify_public') as verify_public:
            for package, output in ((old, 'first'), (newer, 'second')):
                products.publish_products({overlay: {package: repo.sha(package)}},
                                          self.key, self.root / output, self.store)
            before = self.store.objects.copy()
            writes = self.store.writes.copy()
            verify_public.reset_mock()
            batches = {base: {common: repo.sha(common)}, overlay: {old: repo.sha(old)}}
            with self.assertRaisesRegex(ValueError, r'fixture 1-1 .*index selects 2-1'):
                products.publish_products(batches, self.key, self.root / 'stale', self.store)
            verify_public.assert_not_called()
        self.assertEqual(self.store.objects, before)
        self.assertEqual(self.store.writes, writes)

    @unittest.skipUnless(shutil.which('repo-add') and shutil.which('bsdtar'), 'pacman tools required')
    def test_shared_sensors_wait_for_the_signed_steamos_index(self):
        base, overlay = 'sunuefi', 'sunuefi-steamos'
        base_prefix = f'pacman/{base}/os/aarch64/'
        provider = self.pacman('3.9', 'iio-sensor-proxy')
        sensors = self.pacman('5', 'piano-sensors')
        previous = self.pacman('4', 'piano-sensors')
        repo.publish(self.args(base, [previous], 'previous'), self.store)
        before = {key: value for key, value in self.store.objects.items()
                  if key.startswith(base_prefix)}
        batches = {overlay: {provider: repo.sha(provider)}, base: {sensors: repo.sha(sensors)}}

        def verify_overlay(_, repository, directory):
            self.assertEqual(repository, overlay)
            index = directory / f'{overlay}.db'
            repo.verify(index, directory / f'{overlay}.db.sig',
                        self.root / 'config/keys/sunuefi-archive-keyring.gpg')
            self.assertEqual(self.store.objects[f'pacman/{overlay}/os/aarch64/{overlay}.db'],
                             index.read_bytes())
            raise ValueError('The client-facing index still serves the previous generation')

        with patch.object(products, 'verify_public', side_effect=verify_overlay) as verify_public:
            with self.assertRaisesRegex(ValueError, 'still serves the previous generation'):
                products.publish_products(batches, self.key, self.root / 'deferred', self.store)
            verify_public.assert_called_once()
        after = {key: value for key, value in self.store.objects.items()
                 if key.startswith(base_prefix)}
        self.assertEqual(after, before)

    @unittest.skipUnless(shutil.which('repo-add') and shutil.which('bsdtar'), 'pacman tools required')
    def test_product_accepts_republishing_the_same_pacman_generation(self):
        package = self.pacman('2')
        digest = repo.sha(package)
        batches = {'sunuefi': {package: digest}}
        prefix = 'pacman/sunuefi/os/aarch64/'
        with patch.object(products, 'verify_public'):
            products.publish_products(batches, self.key, self.root / 'first', self.store)
            signature = self.store.objects[prefix + package.name + '.sig']
            products.publish_products(batches, self.key, self.root / 'again', self.store)
        self.assertEqual(self.store.objects[prefix + package.name + '.sig'], signature)
        entry = repo.run('bsdtar', '-xOf', self.root / 'again/sunuefi/sunuefi.db',
                         'fixture-2-1/desc', capture_output=True, text=True).stdout
        self.assertIn('%NAME%\nfixture\n', entry)
        self.assertIn('%VERSION%\n2-1\n', entry)
        self.assertIn(f'%SHA256SUM%\n{digest}\n', entry)

    @unittest.skipUnless(all(shutil.which(tool) for tool in
                             ('dpkg-deb', 'dpkg-scanpackages', 'apt-ftparchive', 'repo-add', 'bsdtar')),
                         'native repository tools required')
    def test_product_rejects_different_kernel_abis_with_the_same_epoch(self):
        formats = {
            'apt': lambda version: self.debian(version + '-1', 'linux-image-piano'),
            'sunuefi': lambda version: self.pacman(version, 'linux-piano'),
        }
        versions = {
            'first': '7.3.3+1794995840.1794995840.aaaaaaaaaaaa',
            'metadata': '7.3.3+1794995840.1794996428.aaaaaaaaaaaa',
            'changed-abi': '7.3.3+1794995840.1794996428.bbbbbbbbbbbb',
            'new-abi': '7.3.3+1794997000.1794997000.bbbbbbbbbbbb',
        }
        with patch.object(products, 'verify_public'):
            for repository, package in formats.items():
                with self.subTest(repository=repository):
                    for stage, version in versions.items():
                        archive = package(version)
                        batches = {repository: {archive: repo.sha(archive)}}
                        output = self.root / f'{repository}-{stage}'
                        if stage == 'changed-abi':
                            before = list(self.store.writes)
                            with self.assertRaisesRegex(ValueError, 'uses ABI epoch 1794995840'):
                                products.publish_products(batches, self.key, output, self.store)
                            self.assertEqual(self.store.writes, before)
                        else:
                            products.publish_products(batches, self.key, output, self.store)

    @unittest.skipUnless(shutil.which('repo-add') and shutil.which('bsdtar'), 'pacman tools required')
    def test_pacman_selection_requires_the_sealed_filename_and_digest(self):
        package = self.pacman('2')
        output = self.args('sunuefi', [package], 'hash')
        repo.publish(output)
        for filename, digest in ((package.name, '0' * 64), ('different.pkg.tar.zst', repo.sha(package))):
            with self.subTest(filename=filename), self.assertRaisesRegex(
                    ValueError, 'does not match the sealed filename and SHA-256'):
                repo.check_pacman_selection(output.output / 'sunuefi.db',
                                            {'fixture': ('2-1', filename, digest)})

    def test_product_rechecks_package_bytes_before_indexing(self):
        package = self.pacman('2')
        batches = {'sunuefi': {package: repo.sha(package)}}
        package.write_bytes(b'changed after verifying the manifest')
        with self.assertRaisesRegex(ValueError, 'Package changed while preparing publication'):
            products.publish_products(batches, self.key, self.root / 'changed', self.store)
        self.assertFalse(self.store.writes)

    @unittest.skipUnless(shutil.which('repo-add') and shutil.which('bsdtar'), 'pacman tools required')
    def test_changed_package_cannot_overwrite_a_published_filename(self):
        package = self.pacman('1')
        repo.publish(self.args('sunuefi', [package], 'first'), self.store)
        before = dict(self.store.objects)
        package.write_bytes(package.read_bytes() + b'changed bytes')
        with self.assertRaises((ValueError, subprocess.CalledProcessError)):
            repo.publish(self.args('sunuefi', [package], 'second'), self.store)
        self.assertEqual(before, self.store.objects)

    @unittest.skipUnless(shutil.which('repo-add') and shutil.which('bsdtar'), 'pacman tools required')
    def test_pacman_can_resume_after_incomplete_public_index_upload(self):
        base = 'sunuefi'
        prefix = 'pacman/sunuefi/os/aarch64/'
        repo.publish(self.args(base, [self.pacman('1')], 'first'), self.store)
        for name in ('sunuefi.db', 'sunuefi.db.tar.zst', 'sunuefi.files.tar.zst.sig'):
            self.store.objects[prefix + name] = b'interrupted upload'
        output = self.args(base, [self.pacman('2', 'device')], 'second')
        repo.publish(output, self.store)
        self.assertEqual(self.store.writes[-1][0], prefix + 'index.json')
        entries = repo.run('bsdtar', '-tf', output.output / 'sunuefi.db',
                           capture_output=True, text=True).stdout.splitlines()
        self.assertIn('fixture-1-1/desc', entries)
        self.assertIn('device-2-1/desc', entries)

    @unittest.skipUnless(all(shutil.which(name) for name in ('pacman', 'repo-add', 'bsdtar')),
                         'pacman tools required')
    def test_pacman_prefers_steamos_overlay_and_uses_base_for_other_packages(self):
        base, overlay = 'sunuefi', 'sunuefi-steamos'
        repo.publish(self.args(base, [self.pacman('2'), self.pacman('2', 'device')], base))
        repo.publish(self.args(overlay, [self.pacman('1')], overlay))
        dbpath = self.root / 'pacman-db'
        sync = dbpath / 'sync'
        sync.mkdir(parents=True)
        configs = self.root / 'pacman.conf'
        for name in (base, overlay):
            for suffix in ('.db', '.db.sig'):
                filename = name + suffix
                shutil.copyfile(self.root / name / filename, sync / filename)

        for names, expected in (
                ((base,), {f'{base}/fixture=2-1', f'{base}/device=2-1'}),
                ((overlay, base), {f'{overlay}/fixture=1-1', f'{base}/device=2-1'})):
            with self.subTest(repositories=names):
                configs.write_text('[options]\nArchitecture = aarch64\nSigLevel = Required\n'
                                   + ''.join(f'[{name}]\nServer = file://{self.root / name}\n'
                                             for name in names))
                result = repo.run('pacman', '--config', configs, '--dbpath', dbpath,
                                  '--gpgdir', self.root / 'gnupg', '-Sp',
                                  '--print-format', '%r/%n=%v', 'fixture', 'device',
                                  capture_output=True, text=True)
                self.assertEqual(set(result.stdout.splitlines()), expected)

    @unittest.skipUnless(all(shutil.which(name) for name in
                            ('dpkg-deb', 'dpkg-scanpackages', 'apt-ftparchive')), 'APT tools required')
    def test_apt_inrelease_commit_and_old_versions_remain_fetchable(self):
        packages = []
        for version in ('1', '2'):
            if version == '2':
                # A failed upload may have written one of the fallback files.
                self.store.objects['apt/dists/sid/Release'] = b'incomplete next release'
                for name in list(self.store.objects):
                    if '/by-hash/SHA512/' in name:
                        del self.store.objects[name]
            package = self.debian(version)
            packages.append(package)
            repo.publish(self.args('apt', [package], 'generation-' + version), self.store)
        self.assertEqual(self.store.writes[-1][0], 'apt/dists/sid/InRelease')
        index = self.store.objects['apt/dists/sid/main/binary-arm64/Packages']
        self.assertIn(b'Version: 1', index)
        self.assertIn(b'Version: 2', index)
        for package in packages:
            self.assertIn('apt/pool/main/' + package.name, self.store.objects)
        path = 'apt/dists/sid/main/binary-arm64/'
        for algorithm in ('SHA512', 'SHA256'):
            for name in ('Packages', 'Packages.gz'):
                content = self.store.objects[path + name]
                digest = hashlib.new(algorithm.lower(), content).hexdigest()
                key = path + 'by-hash/' + algorithm + '/' + digest
                self.assertEqual(self.store.objects[key], content)
                self.assertIn((key, True), self.store.writes)

    def test_apt_accepts_last_signed_index_without_a_final_newline(self):
        release = self.root / 'Release'
        digest = 'a' * 128
        indexes = ('main/binary-arm64/Packages', 'main/binary-arm64/Packages.gz')
        release.write_text('SHA512:\n' + '\n'.join(f' {digest} 17 {name}' for name in indexes))
        self.assertEqual(repo.apt_index_hashes(release, 'SHA512'),
                         {name: (17, digest) for name in indexes})

    def assert_no_upload_for_untrusted_signer(self, args):
        previous_objects = self.store.objects.copy()
        previous_writes = self.store.writes.copy()
        with self.assertRaises(subprocess.CalledProcessError) as failure:
            repo.publish(args, self.store)
        self.assertEqual(failure.exception.cmd[0], 'gpgv')
        self.assertEqual(self.store.objects, previous_objects)
        self.assertEqual(self.store.writes, previous_writes)

    @unittest.skipUnless(all(shutil.which(name) for name in
                            ('dpkg-deb', 'dpkg-scanpackages', 'apt-ftparchive')), 'APT tools required')
    def test_apt_rejects_untrusted_release_signer_before_any_upload(self):
        repo.publish(self.args('apt', [self.debian('1')], 'first'), self.store)
        package = self.debian('2')
        key = self.signing_key('Other archive <other@example.invalid>')
        args = self.args('apt', [package], 'second')
        args.key = key
        self.assert_no_upload_for_untrusted_signer(args)

        local = self.args('apt', [package], 'local')
        local.key = key
        self.assertFalse(repo.publish(local)['published'])

    @unittest.skipUnless(shutil.which('repo-add') and shutil.which('bsdtar'), 'pacman tools required')
    def test_pacman_rejects_untrusted_index_signer_even_with_existing_package_signature(self):
        package = self.pacman('1')
        repo.publish(self.args('sunuefi', [package], 'first'), self.store)
        # The valid signature on this previously published package is reused.
        args = self.args('sunuefi', [package], 'second')
        args.key = self.signing_key('Other archive <other@example.invalid>')
        self.assert_no_upload_for_untrusted_signer(args)

    def test_duplicate_or_wrong_format_inputs_fail_before_creating_output(self):
        package = self.pacman('1')
        for packages in ([package, package], [package]):
            args = self.args('apt', packages, 'bad')
            with self.assertRaises(ValueError):
                repo.publish(args)
            self.assertFalse(args.output.exists())

    def test_unrecognized_repository_is_rejected_before_signing(self):
        args = self.args('../outside', [self.pacman('1')], 'bad')
        with self.assertRaisesRegex(ValueError, 'Unknown package repository'):
            repo.publish(args, self.store)
        self.assertFalse(args.output.exists())
        self.assertFalse(self.store.writes)


if __name__ == '__main__':
    unittest.main()
