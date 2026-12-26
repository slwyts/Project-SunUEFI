"""Check conditional R2 copies and public range verification."""
import hashlib
import json
from pathlib import Path
from subprocess import CompletedProcess
import sys
import tempfile
import unittest
from unittest.mock import Mock, call, patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / '.github/scripts'))
import publish_release_images as release


class ReleaseImagesTests(unittest.TestCase):
    @patch.object(release, 'gh_json')
    def test_retry_accepts_a_complete_build_only_if_downloads_failed(self, gh):
        run = {'id': 10, 'run_attempt': 2, 'status': 'completed', 'conclusion': 'failure'}
        jobs = {'checks / check': 'success', 'shared / shared (firmware)': 'success',
                'shared / shared (kernel)': 'success', 'repository / publish': 'success',
                'logs': 'success', 'downloads / publish': 'failure', 'downloads / prune': 'skipped',
                **{f'build / build ({target})': 'success' for target in release.DISTROS}}

        def page(changes):
            return [{'jobs': [{'name': name, 'conclusion': conclusion}
                              for name, conclusion in {**jobs, **changes}.items()]}]

        gh.return_value = page({})
        self.assertEqual(release.recoverable_targets('owner/repo', run), release.DISTROS)
        gh.assert_called_once_with('/repos/owner/repo/actions/runs/10/attempts/2/jobs?per_page=100',
                                   '--paginate', '--slurp')
        gh.return_value = page({'downloads / publish': 'success', 'downloads / prune': 'failure'})
        self.assertEqual(release.recoverable_targets('owner/repo', run), release.DISTROS)
        gh.return_value = page({'build / build (steamos)': 'failure'})
        with self.assertRaisesRegex(ValueError, 'failed before'):
            release.recoverable_targets('owner/repo', run)
        gh.return_value = page({'repository / publish': 'skipped'})
        with self.assertRaisesRegex(ValueError, 'signed package repository'):
            release.recoverable_targets('owner/repo', run)

    def test_copy_completes_conditionally_without_unsupported_copy_conditions(self):
        src = {'Bucket': 'images', 'Key': 'builds/10/1/SunUEFI-ESP.zip'}
        dest = {'Bucket': 'images', 'Key': 'releases/v1.0.0/SunUEFI-ESP.zip'}
        metadata = {'sha256': 'ab' * 32, 'source-commit': 'cd' * 20}
        part_size = 8 * 1024 ** 2
        cases = (
            (4096, [[]]),
            (2 * part_size + 4, [
                [('CopySourceRange', f'bytes=0-{part_size - 1}')],
                [('CopySourceRange', f'bytes={part_size}-{2 * part_size - 1}')],
                [('CopySourceRange', f'bytes={2 * part_size}-{2 * part_size + 3}')],
            ]),
        )
        for size, extents in cases:
            with self.subTest(size=size), patch.object(release, 'PART_BYTES', part_size):
                client = Mock()
                client.head_object.return_value = {'ContentLength': size, 'Metadata': metadata}
                client.create_multipart_upload.return_value = {'UploadId': 'origin'}
                client.upload_part_copy.side_effect = [
                    {'CopyPartResult': {'ETag': str(i)}} for i in range(len(extents))
                ]
                release.copy_zip(client, src, dest, size, metadata)
                client.head_object.assert_called_once_with(**src)
                self.assertEqual(client.upload_part_copy.call_args_list, [
                    call(**dest, UploadId='origin', CopySource=src, PartNumber=i + 1, **dict(extent))
                    for i, extent in enumerate(extents)
                ])
                client.complete_multipart_upload.assert_called_once_with(
                    **dest, UploadId='origin', IfNoneMatch='*', MultipartUpload={
                        'Parts': [{'ETag': str(i), 'PartNumber': i + 1} for i in range(len(extents))],
                    },
                )

    @patch.object(release.time, 'sleep')
    @patch.object(release.subprocess, 'run')
    def test_range_retries_without_downloading_the_whole_file(self, run, sleep):
        run.side_effect = (
            CompletedProcess([], 63, '200\n\n0\n', 'Maximum file size exceeded'),
            CompletedProcess([], 0, '206\nbytes 4095-4095/4096\n1\n', ''),
        )
        release.verify_download('https://example.com/image.zip', 4096)
        self.assertEqual(run.call_count, 2)
        for probe in run.call_args_list:
            command = probe.args[0]
            self.assertEqual(command[command.index('--range') + 1], '4095-4095')
            self.assertEqual(command[command.index('--max-filesize') + 1], '1')
        sleep.assert_called_once()

    @patch.object(release.time, 'sleep')
    @patch.object(release.subprocess, 'run')
    def test_range_rejects_wrong_content_length_after_retries(self, run, sleep):
        run.return_value = CompletedProcess([], 0, '206\nbytes 4095-4095/4097\n1\n', '')
        with self.assertRaisesRegex(ValueError, r'received.*4095-4095/4097'):
            release.verify_download('https://example.com/image.zip', 4096)
        self.assertEqual(run.call_count, len(release.RANGE_RETRY_DELAYS) + 1)
        self.assertEqual(sleep.call_count, len(release.RANGE_RETRY_DELAYS))

    def test_build_manifest_and_verify_image_accept_commit_hashed_and_legacy_names(self):
        sha_full = 'a1b2c3d4' + '0' * 32
        short_sha = sha_full[:8]
        digest = 'ef' * 32
        run = {'id': 42, 'run_attempt': 1}
        for hashed in (True, False):
            with self.subTest(hashed=hashed), tempfile.TemporaryDirectory() as folder:
                folder = Path(folder)
                files = {}
                for name in release.REQUIRED_ARTIFACTS:
                    filename = f'{name}-{short_sha}.zip' if hashed else f'{name}.zip'
                    files[name] = {
                        'file': filename,
                        'url': f'{release.PUBLIC_REPOSITORY_URL}/builds/42/1/{filename}',
                        'size': 1234,
                        'sha256': digest,
                    }
                record = {
                    'schema_version': 1, 'storage': 'Cloudflare R2',
                    'source_sha': sha_full, 'run_id': 42, 'run_attempt': 1, 'files': files,
                }
                store = Mock()

                def fake_get(key, dest):
                    if key == 'builds/42/1/downloads.json':
                        dest.write_text(json.dumps(record))
                        return True
                    return False

                store.get.side_effect = fake_get
                prefix, attempt, manifest_files = release.build_manifest(
                    store, run, sha_full, folder / 'downloads.json'
                )
                self.assertEqual((prefix, attempt), ('builds/42/1', 1))
                self.assertEqual(
                    manifest_files['SunUEFI-ESP']['file'],
                    f'SunUEFI-ESP-{short_sha}.zip' if hashed else 'SunUEFI-ESP.zip',
                )

                # Verify inner sparse image with or without short commit hash.
                img_name = f'esp-{short_sha}.sparse.img' if hashed else 'esp.sparse.img'
                payload = b'sparse-image-bytes'
                img_sha = hashlib.sha256(payload).hexdigest()
                archive = folder / 'esp.zip'
                with ZipFile(archive, 'w') as zf:
                    zf.writestr(img_name, payload)
                matched = release.verify_image(
                    archive, (f'esp-{short_sha}.sparse.img', 'esp.sparse.img'), img_sha
                )
                self.assertEqual(matched, img_name)


if __name__ == '__main__':
    unittest.main()
