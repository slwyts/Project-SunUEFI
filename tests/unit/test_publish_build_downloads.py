"""Build download selection and retention keep the requested product snapshots."""
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / '.github/scripts'))
import publish_build_downloads as downloads


COMMIT = 'ad' * 20
DIGEST = 'b9' * 32
ORIGIN = {
    'id': 100, 'repository_id': 5, 'head_repository_id': 5,
    'head_branch': 'main', 'head_sha': COMMIT,
}


class BuildBucket:
    bucket = 'test-downloads'

    def __init__(self):
        self.client = self
        self.objects = {}
        self.fail_delete = None

    def add_object(self, key, time, metadata=None, data=b''):
        self.objects[key] = (time, metadata or {}, data)

    def get_paginator(self, operation):
        if operation != 'list_objects_v2':
            raise AssertionError(operation)
        return self

    def paginate(self, *, Bucket, Prefix):
        if Bucket != self.bucket or Prefix != 'builds/':
            raise AssertionError((Bucket, Prefix))
        objects = [{'Key': key, 'LastModified': time}
                   for key, (time, _, _) in sorted(self.objects.items()) if key.startswith(Prefix)]
        for start in range(0, len(objects), 4):
            yield {'Contents': objects[start:start + 4]}

    def head_object(self, *, Bucket, Key):
        return {'Metadata': self.objects[Key][1]}

    def get_object(self, *, Bucket, Key):
        _, metadata, data = self.objects[Key]
        return {'Body': BytesIO(data), 'Metadata': metadata}

    def delete_objects(self, *, Bucket, Delete):
        if any(obj['Key'] == self.fail_delete for obj in Delete['Objects']):
            return {'Errors': [{'Key': self.fail_delete, 'Code': 'AccessDenied'}]}
        for obj in Delete['Objects']:
            del self.objects[obj['Key']]
        return {}

    def delete_object(self, *, Bucket, Key):
        del self.objects[Key]

    def build(self, run, attempt, time):
        prefix = f'builds/{run}/{attempt}/'
        metadata = {
            'build-run': str(run), 'build-attempt': str(attempt), 'source-commit': COMMIT,
        }
        files = {}
        for name in ('SunUEFI-Module', 'SunUEFI-UEFI-Fastboot', 'logs'):
            filename = f'{name}.zip'
            self.add_object(prefix + filename, time - 1, dict(metadata, sha256=DIGEST))
            files[name] = {
                'file': filename, 'size': 500, 'sha256': DIGEST,
                'url': f'https://sunuefi-repo.okassets.uk/{prefix}{filename}',
            }
        index = {
            'schema_version': 1, 'storage': 'Cloudflare R2', 'source_sha': COMMIT,
            'run_id': run, 'run_attempt': attempt, 'files': files,
        }
        data = json.dumps(index).encode()
        self.add_object(prefix + 'downloads.json', time,
                        dict(metadata, sha256=hashlib.sha256(data).hexdigest()), data)


def github_artifact(name, artifact_id, **changes):
    return {
        'name': name, 'id': artifact_id, 'expired': False, 'size_in_bytes': 500,
        'digest': f'sha256:{DIGEST}', 'workflow_run': ORIGIN, **changes,
    }


class BuildDownloadsTests(unittest.TestCase):
    def test_single_distro_uses_the_selected_attempt_logs_and_exact_set(self):
        expected = downloads.artifact_names(['denial-os'])
        self.assertEqual(expected, {'SunUEFI-ESP', 'SunUEFI-Module', 'SunUEFI-UEFI-Fastboot',
                                    'SunUEFI-Root-denial-os', 'logs'})
        artifacts = [github_artifact(name, artifact_id)
                     for artifact_id, name in enumerate(sorted(expected - {'logs'}), 10)]
        artifacts.extend([github_artifact('logs-1', 1), github_artifact('logs-2', 2),
                          github_artifact('SunUEFI-Root-steamos', 3)])
        selected = downloads.select_artifacts(artifacts, expected, 2, 100, 5, COMMIT)
        self.assertEqual(set(selected), expected)
        self.assertEqual(selected['logs']['id'], 2)
        with self.assertRaisesRegex(ValueError, 'missing: logs'):
            downloads.select_artifacts(artifacts, expected, 3, 100, 5, COMMIT)
        with self.assertRaisesRegex(ValueError, 'Cannot verify'):
            downloads.select_artifacts(artifacts, expected, 2, 100, 5, '0' * 40)

    def test_retry_uses_the_latest_available_logs_from_the_source_attempts(self):
        artifacts = [github_artifact('logs-1', 99), github_artifact('logs-2', 10),
                     github_artifact('logs-3', 11, expired=True), github_artifact('logs-4', 12)]
        self.assertEqual(downloads.latest_log_id(artifacts, 3), 10)
        self.assertEqual(downloads.latest_log_id(artifacts, 1), 99)

    def test_index_cannot_point_at_another_attempt_or_at_a_release(self):
        archives = {name: github_artifact(name, artifact_id)
                    for artifact_id, name in enumerate(downloads.artifact_names([]), 1)}
        index = downloads.make_index(archives, 100, 2, COMMIT)
        self.assertTrue(downloads.valid_index(index, 100, 2))
        self.assertFalse(downloads.valid_index(index, 100, 3))
        self.assertEqual(index['files']['SunUEFI-Module']['file'], f'SunUEFI-Module-{COMMIT[:8]}.zip')
        self.assertEqual(index['files']['SunUEFI-Module']['url'],
                         f'https://sunuefi-repo.okassets.uk/builds/100/2/SunUEFI-Module-{COMMIT[:8]}.zip')
        wrong_sha = dict(index['files']['SunUEFI-Module'],
                         file='SunUEFI-Module-00000000.zip',
                         url='https://sunuefi-repo.okassets.uk/builds/100/2/SunUEFI-Module-00000000.zip')
        self.assertFalse(downloads.valid_index({**index, 'files': {**index['files'], 'SunUEFI-Module': wrong_sha}}, 100, 2))
        index['files']['logs']['url'] = 'https://sunuefi-repo.okassets.uk/releases/v1.0.0/logs.zip'
        self.assertFalse(downloads.valid_index(index, 100, 2))

    def test_every_distro_name_is_a_valid_download_and_retention_object(self):
        for target in downloads.DISTROS:
            with self.subTest(target=target):
                artifacts = [
                    github_artifact('SunUEFI-Module', 10),
                    github_artifact('SunUEFI-UEFI-Fastboot', 11),
                    github_artifact(f'SunUEFI-ESP-{target}', 12),
                    github_artifact(f'SunUEFI-Root-{target}', 13),
                    github_artifact('logs-1', 14),
                ]
                selected = downloads.select_artifacts(
                    artifacts, downloads.artifact_names([target]), 14, 100, 5, COMMIT, targets=[target]
                )
                self.assertEqual(selected['SunUEFI-ESP']['id'], 12)
                index = downloads.make_index(selected, 100, 1, COMMIT)
                self.assertTrue(downloads.valid_index(index, 100, 1))
                key = 'builds/100/1/' + index['files'][f'SunUEFI-Root-{target}']['file']
                self.assertTrue(downloads.BUILD_OBJECT.fullmatch(key))
        archives = {name: github_artifact(name, artifact_id)
                    for artifact_id, name in enumerate(downloads.artifact_names(downloads.DISTROS), 1)}
        self.assertTrue(downloads.valid_index(downloads.make_index(archives, 100, 1, COMMIT), 100, 1))

    def test_download_summary_links_only_this_builds_downloads(self):
        url = downloads.public_url('builds/100/2/downloads.json')
        for targets in ([], ['denial-os'], downloads.DISTROS):
            with self.subTest(targets=targets):
                archives = {name: github_artifact(name, artifact_id)
                            for artifact_id, name in enumerate(downloads.artifact_names(targets), 1)}
                index = downloads.make_index(archives, 100, 2, COMMIT)
                summary = downloads.download_summary(index, url)
                links = re.findall(r'\]\(([^)]+)\)', summary)
                self.assertCountEqual(links, [url, *(file['url'] for file in index['files'].values())])
                self.assertIn('Cloudflare R2', summary)
                self.assertIn('[引导助手]', summary)
                self.assertIn('其他下载：[临时启动 UEFI]', summary)
                if targets:
                    self.assertIn('[启动镜像]', summary)
                    self.assertEqual(sum(line.startswith('- ') for line in summary.splitlines()),
                                     len(targets))
                else:
                    self.assertIn('本轮没有系统镜像', summary)

    def test_prune_keeps_three_valid_attempts_by_completion_and_ignores_other_objects(self):
        store = BuildBucket()
        for run, attempt, time in ((100, 1, 10), (103, 1, 20), (102, 1, 30), (100, 2, 40)):
            store.build(run, attempt, time)
        failed = 'builds/104/1/SunUEFI-Module.zip'
        store.add_object(failed, 50, {'build-run': '104', 'build-attempt': '1',
                                     'source-commit': COMMIT, 'sha256': DIGEST})
        foreign = {'builds/104/1/SunUEFI-UEFI-Fastboot.zip', 'builds/999/1/downloads.json',
                   'builds/100/1/README.txt', 'releases/v1.0.0/SunUEFI-Module.zip',
                   'apt/pool/main/linux-piano.deb', 'builds/1000/01/logs.zip'}
        for key in foreign:
            store.add_object(key, 60)
        downloads.prune_builds(store, (100, 2))
        for prefix in ('builds/100/2/', 'builds/102/1/', 'builds/103/1/'):
            self.assertEqual(sum(key.startswith(prefix) for key in store.objects), 4)
        self.assertEqual({key for key in store.objects if key.startswith('builds/100/1/')},
                         {'builds/100/1/README.txt'})
        self.assertNotIn(failed, store.objects)
        self.assertTrue(foreign <= store.objects.keys())

    def test_prune_keeps_index_when_archive_deletion_fails(self):
        store = BuildBucket()
        for run in range(100, 104):
            store.build(run, 1, run)
        store.fail_delete = 'builds/100/1/SunUEFI-Module.zip'
        with self.assertRaisesRegex(ValueError, 'AccessDenied'):
            downloads.prune_builds(store, (103, 1))
        self.assertIn('builds/100/1/downloads.json', store.objects)

    def test_cleanup_needs_actions_index_and_wont_remove_new_artifact_bytes(self):
        module = github_artifact('SunUEFI-Module', 1)
        archives = {'SunUEFI-Module': module}
        index = downloads.make_index(archives, 100, 2, COMMIT)
        with patch.object(downloads, 'run_artifacts', return_value=[module]):
            with self.assertRaisesRegex(ValueError, 'download list is missing'):
                downloads.temporary_artifact_ids('owner/repo', 5, index, 100, COMMIT)
        keep = github_artifact('downloads.json', 2)
        different = dict(module, digest='sha256:' + '0' * 64)
        with patch.object(downloads, 'run_artifacts', return_value=[keep, different]):
            with self.assertRaisesRegex(ValueError, 'changed after publication'):
                downloads.temporary_artifact_ids('owner/repo', 5, index, 100, COMMIT)
        objects = [keep, module, github_artifact('build-input-kernel', 3),
                   github_artifact('logs-2', 4), github_artifact('extra', 5),
                   github_artifact('logs-3', 6, workflow_run=dict(ORIGIN, id=101))]
        with patch.object(downloads, 'run_artifacts', return_value=objects):
            self.assertEqual(downloads.temporary_artifact_ids('owner/repo', 5, index, 100, COMMIT),
                             [1, 3, 4])

        retry_sha = 'ea' * 20
        keep = github_artifact('downloads.json', 7,
                               workflow_run=dict(ORIGIN, id=101, head_sha=retry_sha))
        with patch.object(downloads, 'run_artifacts', side_effect=[objects, [keep]]):
            self.assertEqual(downloads.temporary_artifact_ids('owner/repo', 5, index, 101, retry_sha),
                             [1, 3, 4])

    def test_per_target_esp_and_partial_distro_completion(self):
        jobs = [{'jobs': [
            {'name': 'build / build (debian-gnome)', 'conclusion': 'failure'},
            {'name': 'build / build (debian-kde)', 'conclusion': 'success'},
            {'name': 'build / build (steamos)', 'conclusion': 'success'},
        ]}]
        with patch.object(downloads, 'gh_json', return_value=jobs):
            succeeded, failed = downloads.completed_targets(
                'owner/repo', 100, 1, ['debian-gnome', 'debian-kde', 'steamos']
            )
        self.assertEqual(succeeded, ['debian-kde', 'steamos'])
        self.assertEqual(failed, ['debian-gnome'])

        expected = downloads.artifact_names(succeeded)
        artifacts = [
            github_artifact('SunUEFI-Module', 10),
            github_artifact('SunUEFI-UEFI-Fastboot', 11),
            github_artifact('SunUEFI-ESP-debian-kde', 12),
            github_artifact('SunUEFI-ESP-steamos', 13, digest='sha256:' + 'c8' * 32),
            github_artifact('SunUEFI-Root-debian-kde', 14),
            github_artifact('SunUEFI-Root-steamos', 15),
            github_artifact('logs-1', 16),
        ]
        selected = downloads.select_artifacts(
            artifacts, expected, 16, 100, 5, COMMIT, targets=succeeded
        )
        # First succeeded target in canonical DISTROS order supplies SunUEFI-ESP.
        self.assertEqual(selected['SunUEFI-ESP']['id'], 12)
        index = downloads.make_index(selected, 100, 1, COMMIT)
        self.assertTrue(downloads.valid_index(index, 100, 1))
        summary = downloads.download_summary(
            index, downloads.public_url('builds/100/1/downloads.json'), failed_targets=failed
        )
        self.assertIn('本轮未完成的系统镜像：Debian GNOME', summary)
        self.assertIn('Debian KDE', summary)
        self.assertIn('SteamOS', summary)

        # Pruning removes every SunUEFI-ESP-<target> archive after verifying the published one.
        keep = github_artifact('downloads.json', 20)
        with patch.object(downloads, 'run_artifacts', return_value=[keep, *artifacts]):
            removed = downloads.temporary_artifact_ids('owner/repo', 5, index, 100, COMMIT)
        self.assertCountEqual(removed, [10, 11, 12, 13, 14, 15, 16])

        # Partial builds preserve build-input-* artifacts so GitHub "Re-run failed jobs" works.
        build_input = github_artifact('build-input-kernel', 30)
        with patch.object(downloads, 'run_artifacts', return_value=[keep, build_input, *artifacts]):
            removed_partial = downloads.temporary_artifact_ids(
                'owner/repo', 5, index, 100, COMMIT, preserve_inputs=True
            )
            removed_full = downloads.temporary_artifact_ids(
                'owner/repo', 5, index, 100, COMMIT, preserve_inputs=False
            )
        self.assertNotIn(30, removed_partial)
        self.assertIn(30, removed_full)

        tampered = [keep, *(
            dict(a, digest='sha256:' + '0' * 64) if a['id'] == 12 else a for a in artifacts
        )]
        with patch.object(downloads, 'run_artifacts', return_value=tampered):
            with self.assertRaisesRegex(ValueError, 'changed after publication: SunUEFI-ESP'):
                downloads.temporary_artifact_ids('owner/repo', 5, index, 100, COMMIT)

    def test_incremental_inheritance_preserves_untouched_distros_and_protects_referenced_objects(self):
        store = BuildBucket()
        # Run 100 produced a full set (with debian-gnome + steamos + ESP).
        prev_prefix = 'builds/100/1/'
        prev_meta = {'build-run': '100', 'build-attempt': '1', 'source-commit': COMMIT}
        prev_files = {}
        for name in ('SunUEFI-Module', 'SunUEFI-UEFI-Fastboot', 'logs',
                     'SunUEFI-ESP', 'SunUEFI-Root-debian-gnome', 'SunUEFI-Root-steamos'):
            filename = f'{name}.zip'
            store.add_object(prev_prefix + filename, 10, dict(prev_meta, sha256=DIGEST))
            prev_files[name] = {
                'file': filename, 'size': 500, 'sha256': DIGEST,
                'url': f'https://sunuefi-repo.okassets.uk/{prev_prefix}{filename}',
            }
        prev_index = {
            'schema_version': 1, 'storage': 'Cloudflare R2', 'source_sha': COMMIT,
            'run_id': 100, 'run_attempt': 1, 'files': prev_files,
        }
        prev_bytes = json.dumps(prev_index).encode()
        store.add_object(prev_prefix + 'downloads.json', 11,
                         dict(prev_meta, sha256=hashlib.sha256(prev_bytes).hexdigest()), prev_bytes)

        # Case 1: UEFI-only incremental run 101 inherits ESP + all distros.
        latest = downloads.latest_published_index(store, exclude=(101, 1))
        carried_uefi = downloads.inherited_entries(latest, requested=[], built=[])
        self.assertEqual(set(carried_uefi), {'SunUEFI-ESP', 'SunUEFI-Root-debian-gnome', 'SunUEFI-Root-steamos'})
        fresh_uefi = {name: github_artifact(name, i)
                      for i, name in enumerate(downloads.artifact_names([]), 1)}
        idx_uefi = downloads.make_index(fresh_uefi, 101, 1, COMMIT, inherited=carried_uefi)
        self.assertTrue(downloads.valid_index(idx_uefi, 101, 1))
        summary = downloads.download_summary(idx_uefi, downloads.public_url('builds/101/1/downloads.json'))
        self.assertIn('沿用上轮成品', summary)

        # Case 2: Single-distro incremental run 102 where requested debian-gnome FAILED
        # still inherits steamos + ESP, but does NOT inherit failed debian-gnome.
        carried_fail = downloads.inherited_entries(latest, requested=['debian-gnome'], built=[])
        self.assertEqual(set(carried_fail), {'SunUEFI-ESP', 'SunUEFI-Root-steamos'})
        idx_fail = downloads.make_index(fresh_uefi, 102, 1, COMMIT, inherited=carried_fail)
        self.assertTrue(downloads.valid_index(idx_fail, 102, 1))

        # Case 3: Prune keeps referenced objects from expired run 100 while deleting unreferenced ones.
        for run, t in ((101, 20), (102, 30), (103, 40)):
            prefix = f'builds/{run}/1/'
            meta = {'build-run': str(run), 'build-attempt': '1', 'source-commit': COMMIT}
            for name in ('SunUEFI-Module', 'SunUEFI-UEFI-Fastboot', 'logs'):
                store.add_object(prefix + f'{name}.zip', t - 1, dict(meta, sha256=DIGEST))
            idx = downloads.make_index(fresh_uefi, run, 1, COMMIT, inherited=carried_uefi)
            data = json.dumps(idx).encode()
            store.add_object(prefix + 'downloads.json', t,
                             dict(meta, sha256=hashlib.sha256(data).hexdigest()), data)

        downloads.prune_builds(store, (103, 1))
        # Expired run 100's unreferenced archives (Module/Fastboot/logs/downloads.json) are deleted,
        # while its inherited archives (ESP, Root-debian-gnome, Root-steamos) remain intact!
        self.assertNotIn('builds/100/1/SunUEFI-Module.zip', store.objects)
        self.assertNotIn('builds/100/1/downloads.json', store.objects)
        self.assertIn('builds/100/1/SunUEFI-ESP.zip', store.objects)
        self.assertIn('builds/100/1/SunUEFI-Root-debian-gnome.zip', store.objects)
        self.assertIn('builds/100/1/SunUEFI-Root-steamos.zip', store.objects)

    def test_stage_downloads_unwraps_nested_module_zip_and_preserves_actions_digest(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            inner_path = folder / 'inner.zip'
            with ZipFile(inner_path, 'w') as zf:
                zf.writestr('module.prop', 'id=sunuefi-piano\nversion=1.0.0\n')
                zf.writestr('customize.sh', 'echo ok\n')
            inner_bytes = inner_path.read_bytes()
            inner_sha = hashlib.sha256(inner_bytes).hexdigest()

            outer_path = folder / 'outer.zip'
            with ZipFile(outer_path, 'w') as zf:
                zf.writestr('SunUEFI-Piano-1.0.0.zip', inner_bytes)
            outer_bytes = outer_path.read_bytes()
            outer_sha = hashlib.sha256(outer_bytes).hexdigest()

            # Unsafe nested member name must be rejected.
            bad_path = folder / 'bad.zip'
            with ZipFile(bad_path, 'w') as zf:
                zf.writestr('../evil.zip', inner_bytes)
            with self.assertRaisesRegex(ValueError, 'Unsafe nested ZIP'):
                downloads.unwrap_nested_zip(bad_path)

            module_artifact = github_artifact(
                'SunUEFI-Module', 10,
                size_in_bytes=len(outer_bytes),
                digest=f'sha256:{outer_sha}',
            )
            fastboot_artifact = github_artifact('SunUEFI-UEFI-Fastboot', 11)
            logs_artifact = github_artifact('logs-1', 12)
            selected = {
                'SunUEFI-Module': module_artifact,
                'SunUEFI-UEFI-Fastboot': fastboot_artifact,
                'logs': logs_artifact,
            }
            index = downloads.make_index(selected, 100, 1, COMMIT)
            store = BuildBucket()
            uploaded = {}

            def fake_download(_repo, artifact, destination):
                if artifact['name'] == 'SunUEFI-Module':
                    destination.write_bytes(outer_bytes)
                else:
                    with ZipFile(destination, 'w') as zf:
                        zf.writestr('boot.img', b'dummy')

            def fake_upload(_client, location, path, metadata, **_kwargs):
                uploaded[location['Key']] = (path.read_bytes(), dict(metadata))

            index_path = folder / 'downloads.json'
            with patch.object(downloads, 'download_zip', side_effect=fake_download), \
                    patch.object(downloads, 'already_uploaded', return_value=False), \
                    patch.object(downloads, 'upload_zip', side_effect=fake_upload), \
                    patch.object(downloads, 'verify_download'):
                downloads.stage_downloads(store, index_path, index, selected, 'owner/repo')

            # Uploaded module ZIP is the directly-flashable inner ZIP, NOT nested, with short commit hash.
            mod_bytes, mod_meta = uploaded[f'builds/100/1/SunUEFI-Module-{COMMIT[:8]}.zip']
            self.assertEqual(mod_bytes, inner_bytes)
            self.assertEqual(mod_meta['sha256'], inner_sha)

            # Index records unwrapped sha256/size plus original actions_sha256/actions_size.
            mod_entry = index['files']['SunUEFI-Module']
            self.assertEqual(mod_entry['file'], f'SunUEFI-Module-{COMMIT[:8]}.zip')
            self.assertEqual(mod_entry['sha256'], inner_sha)
            self.assertEqual(mod_entry['size'], len(inner_bytes))
            self.assertEqual(mod_entry['actions_sha256'], outer_sha)
            self.assertEqual(mod_entry['actions_size'], len(outer_bytes))
            self.assertTrue(downloads.valid_index(index, 100, 1))

            # Artifact pruning still verifies against GitHub's outer Actions digest/size.
            keep = github_artifact('downloads.json', 20)
            with patch.object(downloads, 'run_artifacts',
                              return_value=[keep, module_artifact, fastboot_artifact, logs_artifact]):
                removed = downloads.temporary_artifact_ids('owner/repo', 5, index, 100, COMMIT)
            self.assertCountEqual(removed, [10, 11, 12])

            tampered = dict(module_artifact, digest='sha256:' + '0' * 64)
            with patch.object(downloads, 'run_artifacts',
                              return_value=[keep, tampered, fastboot_artifact, logs_artifact]):
                with self.assertRaisesRegex(ValueError, 'changed after publication: SunUEFI-Module'):
                    downloads.temporary_artifact_ids('owner/repo', 5, index, 100, COMMIT)


if __name__ == '__main__':
    unittest.main()
