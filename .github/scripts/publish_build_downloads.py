#!/usr/bin/env python3
"""Publish a completed Build products download set and expire older sets."""
import argparse
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from botocore.exceptions import ClientError
from publish_release_images import (
    DISTROS, PUBLIC_REPOSITORY_URL, SHA256, Store,
    already_uploaded, download_zip, gh_json, product_run, recoverable_targets, sha, upload_zip,
    verify_download,
)


BUILD_PREFIX = 'builds/'
INDEX = 'downloads.json'
FAILED_TARGETS_FILE = 'failed-targets.json'
KEEP_BUILDS = 3
FIRMWARE_ARCHIVES = {'SunUEFI-Module', 'SunUEFI-UEFI-Fastboot'}
# Distro names may carry a release number, such as ubuntu-26.10.
TARGET_NAME = r'[a-z0-9]+(?:[.-][a-z0-9]+)*'
PRODUCT_NAME = rf'SunUEFI-(?:Module|UEFI-Fastboot|ESP|Root-{TARGET_NAME})'
ESP_TARGET_ARCHIVE = re.compile(rf'SunUEFI-ESP-({TARGET_NAME})')
LOG_ARCHIVE = re.compile(r'logs-([1-9][0-9]*)')
BUILD_OBJECT = re.compile(
    rf'{BUILD_PREFIX}([1-9][0-9]*)/([1-9][0-9]*)/({re.escape(INDEX)}|(?:logs|{PRODUCT_NAME})(?:-[0-9a-f]{{8}})?\.zip)'
)
NOT_FOUND = ('404', 'NotFound', 'NoSuchKey')
SYSTEM_TITLES = {
    'debian-gnome': 'Debian GNOME',
    'debian-kde': 'Debian KDE',
    'ubuntu-26.10': 'Ubuntu 26.10（Stonking Stingray）',
    'fedora-gnome': 'Fedora 45 Workstation（GNOME）',
    'fedora-kde': 'Fedora 45 KDE Plasma',
    'nyarch-gnome': 'Arch Linux ARM + GNOME（Nyarch）',
    'arch-kde': 'Arch Linux ARM + KDE Plasma',
    'denial-os': 'Denial OS',
    'steamos': 'SteamOS（实验版）',
}


def artifact_names(targets):
    if len(set(targets)) != len(targets) or any(target not in DISTROS for target in targets):
        raise ValueError('The build did not select valid Linux distributions.')
    return FIRMWARE_ARCHIVES | {'logs'} | (
        {'SunUEFI-ESP', *(f'SunUEFI-Root-{target}' for target in targets)} if targets else set()
    )


def build_location(run_id, attempt):
    return f'{BUILD_PREFIX}{run_id}/{attempt}/'


def archive_filename(name, source_sha):
    return f'{name}-{source_sha[:8]}.zip'


def public_url(key):
    return f'{PUBLIC_REPOSITORY_URL}/{key}'


def artifact_origin(artifact, run_id, repository_id, source_sha):
    origin = artifact.get('workflow_run') or {}
    return (origin.get('id') == run_id and origin.get('repository_id') == repository_id
            and origin.get('head_repository_id') == repository_id
            and origin.get('head_branch') == 'main' and origin.get('head_sha') == source_sha)


def run_artifacts(repository, run_id):
    path = f'/repos/{repository}/actions/runs/{run_id}/artifacts?per_page=100'
    pages = gh_json(path, '--paginate', '--slurp')
    return [artifact for page in pages for artifact in page['artifacts']]


def completed_targets(repository, run_id, attempt, requested):
    """Split requested distros into succeeded vs failed/skipped build jobs."""
    if not requested:
        return [], []
    if len(set(requested)) != len(requested) or any(target not in DISTROS for target in requested):
        raise ValueError('The build did not select valid Linux distributions.')
    endpoint = f'/repos/{repository}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100'
    pages = gh_json(endpoint, '--paginate', '--slurp')
    jobs = {job['name']: job['conclusion'] for page in pages for job in page['jobs']}
    succeeded = [target for target in requested if jobs.get(f'build / build ({target})') == 'success']
    failed = [target for target in requested if target not in succeeded]
    return succeeded, failed


def _verified_artifact(artifact, name, run_id, repository_id, source_sha):
    if (artifact['expired'] or artifact['size_in_bytes'] <= 0
            or not re.fullmatch(f'sha256:{SHA256}', artifact.get('digest') or '')
            or not artifact_origin(artifact, run_id, repository_id, source_sha)):
        raise ValueError(f'Cannot verify this build’s {name} archive.')
    return artifact


def select_artifacts(artifacts, expected, log_id, run_id, repository_id, source_sha, *, targets=None):
    selected = {}
    esp_by_target = {}
    for artifact in artifacts:
        name = artifact['name']
        if artifact['id'] == log_id and LOG_ARCHIVE.fullmatch(name):
            name = 'logs'
        elif name == 'logs':
            continue
        if match := ESP_TARGET_ARCHIVE.fullmatch(name):
            target = match[1]
            if target in esp_by_target:
                raise ValueError(f'Cannot verify this build’s {name} archive.')
            esp_by_target[target] = artifact
            continue
        if name not in expected:
            continue
        if name in selected:
            raise ValueError(f'Cannot verify this build’s {name} archive.')
        selected[name] = _verified_artifact(artifact, name, run_id, repository_id, source_sha)
    if 'SunUEFI-ESP' in expected and 'SunUEFI-ESP' not in selected:
        order = [t for t in DISTROS if targets is None or t in targets]
        for target in order:
            if target in esp_by_target:
                selected['SunUEFI-ESP'] = _verified_artifact(
                    esp_by_target[target], f'SunUEFI-ESP-{target}',
                    run_id, repository_id, source_sha,
                )
                break
    if missing := expected - selected.keys():
        raise ValueError('The build is missing: ' + ', '.join(sorted(missing)))
    return selected


def latest_log_id(artifacts, attempt):
    # A rerun of only the failed jobs keeps the logs from the original attempt.
    logs = [(int(match[1]), artifact['id']) for artifact in artifacts
            if (match := LOG_ARCHIVE.fullmatch(artifact['name']))
            and int(match[1]) <= attempt and not artifact['expired']]
    return max(logs, default=(0, 0))[1]


def make_index(artifacts, run_id, attempt, source_sha, *, inherited=None):
    prefix = build_location(run_id, attempt)
    files = {}
    for name, artifact in sorted(artifacts.items()):
        filename = archive_filename(name, source_sha)
        files[name] = {
            'file': filename, 'url': public_url(prefix + filename),
            'sha256': artifact['digest'].removeprefix('sha256:'), 'size': artifact['size_in_bytes'],
        }
    for name, entry in sorted((inherited or {}).items()):
        if name not in files:
            files[name] = dict(entry)
    return {
        'schema_version': 1, 'storage': 'Cloudflare R2', 'source_sha': source_sha,
        'run_id': run_id, 'run_attempt': attempt, 'files': files,
    }


def inherited_entries(previous, requested, built=()):
    """Carry forward untouched distro/ESP archives from the previous build index."""
    if not previous:
        return {}
    requested_set = set(requested)
    prev_origin = {
        'run_id': previous['run_id'],
        'run_attempt': previous['run_attempt'],
        'source_sha': previous['source_sha'],
    }
    carried = {}
    for name, entry in previous.get('files', {}).items():
        if name.startswith('SunUEFI-Root-'):
            target = name.removeprefix('SunUEFI-Root-')
            if target in DISTROS and target not in requested_set:
                carried[name] = {**entry, 'inherited_from': entry.get('inherited_from', prev_origin)}
    if not built and carried and 'SunUEFI-ESP' in previous.get('files', {}):
        esp = previous['files']['SunUEFI-ESP']
        carried['SunUEFI-ESP'] = {**esp, 'inherited_from': esp.get('inherited_from', prev_origin)}
    return carried


def valid_index(index, run_id, attempt):
    if (not isinstance(index, dict) or index.get('schema_version') != 1
            or index.get('storage') != 'Cloudflare R2'
            or type(index.get('run_id')) is not int or type(index.get('run_attempt')) is not int
            or index.get('run_id') != run_id or index.get('run_attempt') != attempt
            or not isinstance(index.get('source_sha'), str)
            or not re.fullmatch(r'[0-9a-f]{40}', index['source_sha'])):
        return False
    files = index.get('files')
    if not isinstance(files, dict) or not (FIRMWARE_ARCHIVES | {'logs'}) <= files.keys():
        return False
    if ('SunUEFI-ESP' in files) != any(name.startswith('SunUEFI-Root-') for name in files):
        return False
    prefix = build_location(run_id, attempt)
    for name, file in files.items():
        if (not re.fullmatch(rf'logs|{PRODUCT_NAME}', name) or not isinstance(file, dict)
                or not isinstance(file.get('file'), str)
                or not isinstance(file.get('sha256'), str) or not re.fullmatch(SHA256, file['sha256'])
                or type(file.get('size')) is not int or file['size'] <= 0):
            return False
        if 'actions_sha256' in file or 'actions_size' in file:
            if (not isinstance(file.get('actions_sha256'), str)
                    or not re.fullmatch(SHA256, file['actions_sha256'])
                    or type(file.get('actions_size')) is not int or file['actions_size'] <= 0):
                return False
        origin = file.get('inherited_from')
        if origin is not None:
            if (name in FIRMWARE_ARCHIVES or name == 'logs'
                    or not isinstance(origin, dict)
                    or type(origin.get('run_id')) is not int or origin['run_id'] < 1
                    or type(origin.get('run_attempt')) is not int or origin['run_attempt'] < 1
                    or not isinstance(origin.get('source_sha'), str)
                    or not re.fullmatch(r'[0-9a-f]{40}', origin['source_sha'])):
                return False
            allowed_files = {archive_filename(name, origin['source_sha']), f'{name}.zip'}
            expected_url = public_url(build_location(origin['run_id'], origin['run_attempt']) + file['file'])
        else:
            allowed_files = {archive_filename(name, index['source_sha']), f'{name}.zip'}
            expected_url = public_url(f"{prefix}{file['file']}")
        if file['file'] not in allowed_files or file.get('url') != expected_url:
            return False
    return True


def object_metadata(index, digest):
    return {
        'sha256': digest, 'source-commit': index['source_sha'],
        'build-run': str(index['run_id']), 'build-attempt': str(index['run_attempt']),
    }


def unwrap_nested_zip(path):
    """Unwrap an Actions artifact ZIP that wraps a single inner .zip archive."""
    unwrapped = False
    for _ in range(3):
        with ZipFile(path) as archive:
            members = [info for info in archive.infolist() if not info.is_dir()]
            if len(members) != 1 or not members[0].filename.lower().endswith('.zip'):
                break
            inner_name = members[0].filename
            if '/' in inner_name or '\\' in inner_name or inner_name in ('', '.', '..'):
                raise ValueError(f'Unsafe nested ZIP entry in {path.name}: {inner_name}')
            extracted = path.with_name(path.name + '.unwrapped')
            try:
                with archive.open(members[0]) as src, extracted.open('wb') as dst:
                    shutil.copyfileobj(src, dst)
                with ZipFile(extracted) as inner:
                    if inner.testzip() is not None:
                        raise ValueError(f'Corrupt nested ZIP in {path.name}: {inner_name}')
            except Exception:
                extracted.unlink(missing_ok=True)
                raise
        extracted.replace(path)
        unwrapped = True
    return unwrapped


def stage_downloads(store, index_path, index, artifacts, repository):
    prefix = build_location(index['run_id'], index['run_attempt'])
    with TemporaryDirectory(dir=index_path.parent) as directory:
        for name, file in index['files'].items():
            if file.get('inherited_from') is not None:
                print(f"Inheriting {file['file']} from {file['url']}", flush=True)
                continue
            location = {'Bucket': store.bucket, 'Key': prefix + file['file']}
            metadata = object_metadata(index, file['sha256'])
            if name != 'SunUEFI-Module' and already_uploaded(store.client, location, file['size'], metadata):
                print(f"Reusing {file['file']}", flush=True)
                continue
            path = Path(directory) / file['file']
            download_zip(repository, artifacts[name], path)
            if unwrap_nested_zip(path):
                print(f"Unwrapped nested ZIP inside {file['file']}", flush=True)
                file['actions_sha256'] = file['sha256']
                file['actions_size'] = file['size']
                file['sha256'] = sha(path)
                file['size'] = path.stat().st_size
                metadata = object_metadata(index, file['sha256'])
            if already_uploaded(store.client, location, file['size'], metadata):
                print(f"Reusing {file['file']}", flush=True)
                path.unlink()
                continue
            print(f"Uploading {file['file']}", flush=True)
            upload_zip(store.client, location, path, metadata, cache_control='public, max-age=300')
            path.unlink()
    for file in index['files'].values():
        print(f"Checking {file['file']}", flush=True)
        verify_download(file['url'], file['size'])
    index_path.write_text(json.dumps(index, indent=2) + '\n')


def download_summary(index, index_url, *, failed_targets=()):
    files = index['files']

    def link(name, title):
        suffix = '（沿用上轮成品）' if files[name].get('inherited_from') else ''
        return f'[{title}]({files[name]["url"]}){suffix}'

    lines = ['## 成品下载（Cloudflare R2）', '']
    module = link('SunUEFI-Module', '引导助手')
    if 'SunUEFI-ESP' in files:
        boot = link('SunUEFI-ESP', '启动镜像')
        lines.extend([f'安装时下载{module}、{boot}，再选一个系统：', ''])
        for target in DISTROS:
            name = f'SunUEFI-Root-{target}'
            if name in files:
                lines.append('- ' + link(name, SYSTEM_TITLES.get(target, target)))
    else:
        lines.append(f'本轮没有系统镜像。可下载{module}。')
    if failed_targets:
        titles = '、'.join(SYSTEM_TITLES.get(target, target) for target in failed_targets)
        lines.extend(['', f'本轮未完成的系统镜像：{titles}（其他成品已正常发布，详情请查看构建日志）。'])
    other = [
        link('SunUEFI-UEFI-Fastboot', '临时启动 UEFI'),
        link('logs', '构建日志'),
        f'[下载清单（{INDEX}）]({index_url})',
    ]
    lines.extend(['', '其他下载：' + ' · '.join(other), ''])
    return '\n'.join(lines)


def publish_index(store, index_path, run_id, attempt, source_sha, *, failed_targets=()):
    data = index_path.read_bytes()
    index = json.loads(data)
    if not valid_index(index, run_id, attempt) or index['source_sha'] != source_sha:
        raise ValueError('The download list does not match this build attempt.')
    key = build_location(run_id, attempt) + INDEX
    location = {'Bucket': store.bucket, 'Key': key}
    metadata = object_metadata(index, hashlib.sha256(data).hexdigest())
    if not already_uploaded(store.client, location, len(data), metadata):
        try:
            store.client.put_object(
                **location, Body=data, ContentLength=len(data), ContentType='application/json',
                CacheControl='no-cache, must-revalidate', Metadata=metadata, IfNoneMatch='*',
            )
        except ClientError as error:
            if (error.response['Error']['Code'] not in ('412', 'PreconditionFailed')
                    or not already_uploaded(store.client, location, len(data), metadata)):
                raise
    url = public_url(key)
    verify_download(url, len(data), metadata['sha256'])
    with Path(os.environ['GITHUB_OUTPUT']).open('a') as outputs:
        outputs.write(f'attempt={attempt}\n')
        outputs.write(f"partial={'true' if failed_targets else 'false'}\n")
    with Path(os.environ['GITHUB_STEP_SUMMARY']).open('a') as summary:
        summary.write(download_summary(index, url, failed_targets=failed_targets))


def read_index(store, key, run_id, attempt):
    result = store.client.get_object(Bucket=store.bucket, Key=key)
    with result['Body'] as stream:
        data = stream.read()
    index = json.loads(data)
    if (not valid_index(index, run_id, attempt)
            or result.get('Metadata') != object_metadata(index, hashlib.sha256(data).hexdigest())):
        raise ValueError(f'The ordinary build download list is invalid: {key}')
    return index


def ordinary_objects(store):
    groups = defaultdict(dict)
    pages = store.client.get_paginator('list_objects_v2').paginate(Bucket=store.bucket, Prefix=BUILD_PREFIX)
    for page in pages:
        for item in page.get('Contents', []):
            if match := BUILD_OBJECT.fullmatch(item['Key']):
                run_id, attempt, filename = match.groups()
                groups[int(run_id), int(attempt)][filename] = item['LastModified']
    return groups


def owned_build_object(store, key, run_id, attempt, *, expected=None):
    try:
        result = store.client.head_object(Bucket=store.bucket, Key=key)
    except ClientError as error:
        if error.response['Error']['Code'] in NOT_FOUND:
            return False
        raise
    metadata = result.get('Metadata') or {}
    if expected is not None:
        return metadata == expected
    return (metadata.get('build-run') == str(run_id) and metadata.get('build-attempt') == str(attempt)
            and re.fullmatch(SHA256, metadata.get('sha256', ''))
            and re.fullmatch(r'[0-9a-f]{40}', metadata.get('source-commit', '')))


def latest_published_index(store, *, exclude=None):
    groups = ordinary_objects(store)
    completed = []
    for (run_id, attempt), files in groups.items():
        if (run_id, attempt) == exclude or INDEX not in files:
            continue
        key = build_location(run_id, attempt) + INDEX
        if owned_build_object(store, key, run_id, attempt):
            completed.append((files[INDEX], run_id, attempt, key))
    if not completed:
        return None
    _, run_id, attempt, key = max(completed)
    return read_index(store, key, run_id, attempt)


def prune_builds(store, current):
    groups = ordinary_objects(store)
    indexes = {}
    for (run_id, attempt), files in groups.items():
        if INDEX in files:
            key = build_location(run_id, attempt) + INDEX
            if owned_build_object(store, key, run_id, attempt):
                indexes[run_id, attempt] = read_index(store, key, run_id, attempt)
    completed = sorted(
        (groups[run_id, attempt][INDEX], run_id, attempt) for run_id, attempt in indexes
    )
    kept = {(run_id, attempt) for _, run_id, attempt in completed[-KEEP_BUILDS:]}
    referenced_keys = set()
    public_prefix = PUBLIC_REPOSITORY_URL + '/'
    for build_id in kept | {current}:
        if build_id in indexes:
            for file in indexes[build_id]['files'].values():
                if file['url'].startswith(public_prefix):
                    referenced_keys.add(file['url'].removeprefix(public_prefix))
    for (run_id, attempt), files in groups.items():
        if (run_id, attempt) in kept or (run_id, attempt) == current:
            continue
        prefix = build_location(run_id, attempt)
        if INDEX in files:
            index = indexes.get((run_id, attempt))
            if index is None:
                continue
            archives = {
                file['file']: object_metadata(index, file['sha256'])
                for file in index['files'].values()
                if file.get('inherited_from') is None
            }
        else:
            archives = dict.fromkeys(files)
        keys = [prefix + name for name in sorted(archives.keys() & files.keys())
                if (prefix + name) not in referenced_keys
                and owned_build_object(store, prefix + name, run_id, attempt, expected=archives[name])]
        if keys:
            result = store.client.delete_objects(
                Bucket=store.bucket, Delete={'Objects': [{'Key': key} for key in keys]},
            )
            if result.get('Errors'):
                raise ValueError(f'Could not remove expired downloads: {result["Errors"]}')
        if INDEX in files:
            store.client.delete_object(Bucket=store.bucket, Key=prefix + INDEX)
        if keys or INDEX in files:
            print(f'Removed expired build downloads from {prefix}', flush=True)


def temporary_artifact_ids(repository, repository_id, index, publication_run, publication_sha,
                           *, preserve_inputs=False):
    run_id, source_sha = index['run_id'], index['source_sha']
    artifacts = run_artifacts(repository, run_id)
    publication = artifacts if publication_run == run_id else run_artifacts(repository, publication_run)
    indexes = [artifact for artifact in publication if artifact['name'] == INDEX
               and not artifact['expired']
               and artifact_origin(artifact, publication_run, repository_id, publication_sha)]
    if len(indexes) != 1:
        raise ValueError('The Actions download list is missing or duplicated; keep the build archives.')
    temporary = []
    esp_candidates = []
    for artifact in artifacts:
        name = artifact['name']
        if not artifact_origin(artifact, run_id, repository_id, source_sha):
            continue
        if name == 'SunUEFI-ESP' or ESP_TARGET_ARCHIVE.fullmatch(name):
            esp_candidates.append(artifact)
            continue
        if name in index['files'] and name != 'logs':
            expected = index['files'][name]
            if expected.get('inherited_from') is not None:
                continue
            expected_sha = expected.get('actions_sha256', expected['sha256'])
            expected_size = expected.get('actions_size', expected['size'])
            if (artifact.get('digest') != f'sha256:{expected_sha}'
                    or artifact['size_in_bytes'] != expected_size):
                raise ValueError(f'The Actions archive changed after publication: {name}')
            temporary.append(artifact['id'])
        elif name.startswith('build-input-'):
            if not preserve_inputs:
                temporary.append(artifact['id'])
        elif name.startswith('build-logs-') or LOG_ARCHIVE.fullmatch(name):
            temporary.append(artifact['id'])
    if ('SunUEFI-ESP' in index['files']
            and index['files']['SunUEFI-ESP'].get('inherited_from') is None
            and esp_candidates):
        expected = index['files']['SunUEFI-ESP']
        legacy = [a for a in esp_candidates if a['name'] == 'SunUEFI-ESP']
        matched = any(
            a.get('digest') == f"sha256:{expected['sha256']}" and a['size_in_bytes'] == expected['size']
            for a in (legacy or esp_candidates)
        )
        if not matched:
            raise ValueError('The Actions archive changed after publication: SunUEFI-ESP')
        temporary.extend(a['id'] for a in esp_candidates)
    return temporary


def remove_temporary_artifacts(repository, artifact_ids):
    for artifact_id in artifact_ids:
        subprocess.run(
            ['gh', 'api', '--method', 'DELETE', f'/repos/{repository}/actions/artifacts/{artifact_id}'],
            check=True,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('stage', 'publish-index', 'prune'))
    args = parser.parse_args()
    repository = os.environ['GITHUB_REPOSITORY']
    repository_id = int(os.environ['GITHUB_REPOSITORY_ID'])
    publication_run = int(os.environ['GITHUB_RUN_ID'])
    publication_sha = os.environ['GITHUB_SHA']
    source_run = os.environ.get('SOURCE_RUN')
    requested_sha = os.environ.get('SOURCE_SHA')
    if bool(source_run) != bool(requested_sha):
        raise ValueError('Supply both the source run and its commit.')
    run_id = int(source_run) if source_run else publication_run
    source_sha = requested_sha or publication_sha
    attempt_var = 'PUBLISHED_ATTEMPT' if args.action == 'prune' else 'GITHUB_RUN_ATTEMPT'
    attempt = int(os.environ[attempt_var])
    if (os.environ['GITHUB_REF'] != 'refs/heads/main' or run_id < 1 or attempt < 1
            or not re.fullmatch(r'[0-9a-f]{40}', source_sha)):
        raise ValueError('Publish downloads only for main Build products attempts.')
    run = None
    if source_run or args.action != 'publish-index':
        run = product_run(repository, repository_id, run_id, source_sha)
    if source_run:
        if args.action == 'prune' and run['run_attempt'] != attempt:
            raise ValueError('The source build attempt changed; keep its Actions archives.')
        attempt = run['run_attempt']
    index_path = Path(os.environ['RUNNER_TEMP']) / INDEX
    failed_path = Path(os.environ['RUNNER_TEMP']) / FAILED_TARGETS_FILE
    store = Store()
    if args.action == 'stage':
        failed = []
        if source_run:
            targets = recoverable_targets(repository, run)
            requested = targets
        else:
            requested = json.loads(os.environ['ROOTFS_MATRIX'])['target']
            targets, failed = completed_targets(repository, run_id, attempt, requested)
        available = run_artifacts(repository, run_id)
        log_id = (latest_log_id(available, attempt) if source_run
                  else int(os.environ['LOG_ARTIFACT_ID']))
        artifacts = select_artifacts(
            available, artifact_names(targets), log_id, run_id, repository_id, source_sha,
            targets=targets,
        )
        previous = latest_published_index(store, exclude=(run_id, attempt)) if set(requested) != set(DISTROS) else None
        carried = inherited_entries(previous, requested, built=targets)
        index = make_index(artifacts, run_id, attempt, source_sha, inherited=carried)
        stage_downloads(store, index_path, index, artifacts, repository)
        failed_path.write_text(json.dumps(failed))
    elif args.action == 'publish-index':
        failed = json.loads(failed_path.read_text()) if failed_path.is_file() else []
        publish_index(store, index_path, run_id, attempt, source_sha, failed_targets=failed)
    else:
        index = read_index(store, build_location(run_id, attempt) + INDEX, run_id, attempt)
        if index['source_sha'] != source_sha:
            raise ValueError('The published downloads came from a different commit.')
        preserve_inputs = os.environ.get('PARTIAL_BUILD') == 'true'
        temporary = temporary_artifact_ids(
            repository, repository_id, index, publication_run, publication_sha,
            preserve_inputs=preserve_inputs,
        )
        prune_builds(store, (run_id, attempt))
        remove_temporary_artifacts(repository, temporary)


if __name__ == '__main__':
    main()
