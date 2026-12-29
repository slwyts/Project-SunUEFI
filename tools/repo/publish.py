#!/usr/bin/env python3
"""Build signed APT/pacman indexes and publish native packages to R2."""
import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
from types import SimpleNamespace
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
APT_REPOSITORIES = {'apt': 'sid', 'apt-ubuntu': 'stonking'}
RPM_REPOSITORIES = {'rpm-fedora45': 'rpm/fedora-45/aarch64'}
REPOSITORIES = ('apt', 'apt-ubuntu', 'rpm-fedora45', 'sunuefi', 'sunuefi-steamos')
APT_INDEXES = ('main/binary-arm64/Packages', 'main/binary-arm64/Packages.gz')
APT_INDEX_HASHES = ('SHA512', 'SHA256')
DEBIAN_ARCHIVE = re.compile(r'[A-Za-z0-9_.+~:%-]+\.deb')
PACMAN_ARCHIVE = re.compile(r'[A-Za-z0-9_.+~:%-]+\.pkg\.tar\.(zst|xz|gz)')
RPM_ARCHIVE = re.compile(r'[A-Za-z0-9_.+~:%-]+\.rpm')
PACMAN_V4L2_OWNERS = {'sunuefi': 'libpipewire', 'sunuefi-steamos': 'libpipewire'}
PACMAN_V4L2_LEGACY = 'pipewire-v4l2-source'
KERNEL_META_PACKAGES = {
    'apt': 'linux-image-piano',
    'apt-ubuntu': 'linux-image-piano',
    'rpm-fedora45': 'linux-piano',
    'sunuefi': 'linux-piano',
}
KERNEL_META_VERSION = re.compile(
    r'([0-9]+\.[0-9]+\.[0-9]+(?:~?rc[0-9]+)?)'
    r'\+([0-9]+)\.[0-9]+\.([0-9a-f]{12}(?:\.[0-9a-f]{12})?)-[1-9][0-9]*')


def sha(path, algorithm='sha256'):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, algorithm).hexdigest()


def apt_index_hashes(release, algorithm):
    """Read the Packages entries in one Release checksum section."""
    section = re.search(rf'^{algorithm}:\n((?:[ \t]+[^\n]+(?:\n|$))+)', release.read_text(), re.M)
    if not section:
        raise ValueError(f'APT Release has no {algorithm} section')
    width = hashlib.new(algorithm.lower()).digest_size * 2
    hashes = {}
    for line in section[1].splitlines():
        row = re.fullmatch(rf'\s+([0-9a-f]{{{width}}})\s+([0-9]+)\s+(\S+)', line)
        if not row or row[3] in hashes:
            raise ValueError(f'APT Release has a malformed {algorithm} section')
        hashes[row[3]] = (int(row[2]), row[1])
    if any(name not in hashes for name in APT_INDEXES):
        raise ValueError(f'APT Release is missing an ARM64 Packages index in {algorithm}')
    return {name: hashes[name] for name in APT_INDEXES}


def run(*args, **kwargs):
    return subprocess.run([str(value) for value in args], check=True, **kwargs)


def sign(path, key, *, clear=False, armor=False):
    suffix = '.asc' if armor else '.sig'
    output = path.parent / ('InRelease' if clear else path.name + suffix)
    flags = ['--clearsign'] if clear else (['--armor', '--detach-sign'] if armor else ['--detach-sign'])
    run('gpg', '--batch', '--yes', '--local-user', key, '--output', output, *flags, path)
    return output


def verify(path, signature, keyring):
    run('gpgv', '--keyring', keyring, signature, path)


def stanzas(data):
    return [row + '\n' for row in data.strip().split('\n\n') if row.strip()]


def field(stanza, name):
    match = re.search(r'^' + re.escape(name) + r': (.+)$', stanza, re.M)
    if not match:
        raise ValueError('Missing package metadata: ' + name)
    return match[1]


def check_kernel_epoch(name, version, previous):
    """Do not let an ABI digest set the upgrade order within one generation."""
    built = KERNEL_META_VERSION.fullmatch(version)
    if not built:
        return
    for indexed_version in previous:
        indexed = KERNEL_META_VERSION.fullmatch(indexed_version)
        if indexed and indexed.group(1, 2) == built.group(1, 2) and indexed[3] != built[3]:
            raise ValueError(f'{name} uses ABI epoch {built[2]} for both {indexed_version} '
                             f'and {version}. Advance the kernel abi_epoch and package_epoch '
                             'in config/release.json before publishing a different ABI.')


class Store:
    def __init__(self):
        import boto3
        from botocore.config import Config
        self.bucket = os.environ['R2_BUCKET']
        self.client = boto3.client(
            's3', endpoint_url=os.environ['R2_ENDPOINT'], region_name='auto',
            aws_access_key_id=os.environ['R2_ACCESS_KEY_ID'],
            aws_secret_access_key=os.environ['R2_SECRET_ACCESS_KEY'],
            config=Config(signature_version='s3v4',
                          request_checksum_calculation='when_required',
                          response_checksum_validation='when_required',
                          retries={'mode': 'standard', 'max_attempts': 5}))

    def get(self, key, path):
        from botocore.exceptions import ClientError
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=key)
        except ClientError as error:
            if error.response['Error']['Code'] in ('NoSuchKey', '404'):
                return False
            raise
        with response['Body'] as source, path.open('wb') as target:
            shutil.copyfileobj(source, target)
        return True

    def put(self, key, path, *, immutable=False):
        from botocore.exceptions import ClientError
        digest = sha(path)

        def already_published():
            try:
                previous = self.client.head_object(Bucket=self.bucket, Key=key)
            except ClientError as error:
                if error.response['Error']['Code'] not in ('NoSuchKey', '404', 'NotFound'):
                    raise
                return False
            if (previous.get('Metadata', {}).get('sha256') != digest or
                    previous.get('ContentLength') != path.stat().st_size):
                raise ValueError('Published filename has different bytes: ' + key)
            return True

        if immutable and already_published():
            return
        condition = {'IfNoneMatch': '*'} if immutable else {}
        with path.open('rb') as source:
            try:
                self.client.put_object(
                    Bucket=self.bucket, Key=key, Body=source,
                    ContentLength=path.stat().st_size, Metadata={'sha256': digest},
                    CacheControl=('public, max-age=31536000, immutable' if immutable else
                                  'no-cache, max-age=0, must-revalidate'), **condition)
            except ClientError as error:
                # A retry can race the original upload after its response was lost.
                if (not immutable or error.response['Error']['Code'] not in (
                        'PreconditionFailed', '412') or not already_published()):
                    raise

    def list_objects(self, prefix):
        paginator = self.client.get_paginator('list_objects_v2')
        for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
            for row in page.get('Contents', ()):
                yield row['Key'], row['LastModified'].timestamp()

    def delete(self, keys):
        keys = sorted(keys)
        for start in range(0, len(keys), 1000):
            batch = keys[start:start + 1000]
            result = self.client.delete_objects(
                Bucket=self.bucket,
                Delete={'Objects': [{'Key': key} for key in batch], 'Quiet': True})
            if errors := result.get('Errors'):
                error = errors[0]
                raise ValueError(f'R2 could not delete {error["Key"]}: {error["Code"]}')


def transient_store_error(error):
    """Return whether R2 rejected a request with a server-side failure.

    botocore has already retried the request when its ClientError reaches us.
    Only the response fields are read, so callers do not need botocore.
    """
    response = getattr(error, 'response', None)
    if not hasattr(error, 'operation_name') or not isinstance(response, dict):
        return False
    status = response.get('ResponseMetadata', {}).get('HTTPStatusCode', 0)
    code = response.get('Error', {}).get('Code')
    return status >= 500 or code in ('InternalError', 'ServiceUnavailable', 'SlowDown')


def copy_package(package, destination, digests):
    shutil.copyfile(package, destination)
    if digests is not None and sha(destination) != digests[package.name]:
        raise ValueError('Package changed while preparing publication: ' + package.name)


def apt_index(work, packages, key, store=None, *, digests=None, history=None,
              prefix='apt', suite='sid'):
    """Merge the previous signed package list and publish by-hash before InRelease."""
    keyring = ROOT / 'config/keys/sunuefi-archive-keyring.gpg'
    pool = work / 'pool/main'
    pool.mkdir(parents=True)
    old = []
    if store:
        signed_release, release = work / 'old-InRelease', work / 'old-Release'
        if store.get(f'{prefix}/dists/{suite}/InRelease', signed_release):
            run('gpgv', '--keyring', keyring, '--output', release, signed_release)
            index = work / 'old-Packages'
            # Previous generations may only have the SHA256 by-hash objects.
            size, digest = apt_index_hashes(release, 'SHA256')[APT_INDEXES[0]]
            if not store.get(f'{prefix}/dists/{suite}/main/binary-arm64/by-hash/SHA256/{digest}', index):
                raise ValueError('Published APT by-hash index is missing')
            if sha(index) != digest or index.stat().st_size != size:
                raise ValueError('Published APT Packages digest differs')
            old = stanzas(index.read_text())
            if history is not None:
                history.observe_apt(old, release)
    for package in packages:
        architecture = run('dpkg-deb', '-f', package, 'Architecture',
                           capture_output=True, text=True).stdout.strip()
        if architecture not in ('arm64', 'all'):
            raise ValueError('APT package must be arm64 or all: ' + package.name)
        copy_package(package, pool / package.name, digests)
    data = run('dpkg-scanpackages', '--multiversion', 'pool', '/dev/null', cwd=work,
               capture_output=True, text=True).stdout
    new = stanzas(data)
    if digests is not None:
        name = KERNEL_META_PACKAGES[prefix]
        previous = [field(row, 'Version') for row in old if field(row, 'Package') == name]
        for row in new:
            if field(row, 'Package') == name:
                check_kernel_epoch(name, field(row, 'Version'), previous)
    entries = {}
    for row in old + new:
        identity = tuple(field(row, name) for name in ('Package', 'Version', 'Architecture'))
        if identity in entries and field(entries[identity], 'SHA256') != field(row, 'SHA256'):
            raise ValueError('Package version was rebuilt with different bytes: ' + str(identity))
        entries[identity] = row
    if history is not None:
        entries = history.apt_entries(entries)
    target = work / 'dists' / suite
    binary = target / 'main/binary-arm64'
    binary.mkdir(parents=True)
    (binary / 'Packages').write_text('\n'.join(entries[key] for key in sorted(entries)) + '\n')
    (binary / 'Packages.gz').write_bytes(gzip.compress((binary / 'Packages').read_bytes(), mtime=0))
    # Generate Release before adding by-hash files, avoiding recursive listings.
    release = target / 'Release'
    release.write_bytes(run(
        'apt-ftparchive', '-o', 'APT::FTPArchive::Release::Origin=SunUEFI',
        '-o', f'APT::FTPArchive::Release::Suite={suite}',
        '-o', f'APT::FTPArchive::Release::Codename={suite}',
        '-o', 'APT::FTPArchive::Release::Architectures=arm64',
        '-o', 'APT::FTPArchive::Release::Components=main',
        '-o', 'APT::FTPArchive::Release::Acquire-By-Hash=yes',
        'release', '.', cwd=target, capture_output=True).stdout)
    immutable = list(pool.iterdir())
    for algorithm in APT_INDEX_HASHES:
        for name, (size, digest) in apt_index_hashes(release, algorithm).items():
            index = target / name
            if index.stat().st_size != size or sha(index, algorithm.lower()) != digest:
                raise ValueError(f'APT Release digest differs for {name} ({algorithm})')
            hashed = index.parent / 'by-hash' / algorithm / digest
            hashed.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(index, hashed)
            immutable.append(hashed)
    detached = sign(release, key).rename(target / 'Release.gpg')
    inrelease = sign(release, key, clear=True)
    if store:
        run('gpgv', '--keyring', keyring, inrelease)
        verify(release, detached, keyring)
    # InRelease is the APT commit point. Release and detached signature remain
    # for older clients; separate objects cannot be switched atomically.
    mutable = [binary / 'Packages', binary / 'Packages.gz', release, detached, inrelease]
    return prefix, immutable, mutable


def pacman_has_relation(record, field, name, version):
    section = re.search(rf'^%{field}%\n(.+?)(?:\n\n|\Z)', record, re.M | re.S)
    if section is None:
        return False
    for entry in section[1].splitlines():
        if entry == name:
            return True
        if match := re.fullmatch(re.escape(name) + r'(>=|<=|=|<|>)(\S+)', entry):
            result, = run('vercmp', version, match[2], capture_output=True, text=True).stdout.split()
            if int(result) in {'>=': (0, 1), '<=': (-1, 0), '=': (0,), '<': (-1,), '>': (1,)}[match[1]]:
                return True
    return False


def pacman_metadata(database, *, records=None):
    # The builder's Python tarfile cannot read this zstd archive directly.
    data = run('bsdtar', '-cf', '-', '@' + str(database), capture_output=True).stdout
    owner = PACMAN_V4L2_OWNERS.get(database.name.split('.', 1)[0])
    legacy = PACMAN_V4L2_LEGACY
    selected, replacement = {}, None
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:') as archive:
        for member in archive:
            if not member.name.endswith('/desc'):
                continue
            if not member.isfile():
                raise ValueError('Invalid pacman index entry: ' + member.name)
            record = archive.extractfile(member).read().decode()
            fields = []
            for field in ('NAME', 'VERSION', 'FILENAME', 'SHA256SUM'):
                values = re.findall(rf'^%{field}%\n(\S+)$', record, re.M)
                if len(values) != 1:
                    raise ValueError(f'{database.name}: invalid {field} in {member.name}')
                fields.append(values[0])
            name, version, filename, digest = fields
            if name in selected:
                raise ValueError(f'{database.name}: multiple entries for {name}')
            selected[name] = (version, filename, digest)
            if records is not None:
                records[name] = record
            if name == owner:
                replacement = record
    retired = set()
    if replacement is not None and legacy in selected:
        version = selected[legacy][0]
        if all(pacman_has_relation(replacement, field, legacy, version)
               for field in ('REPLACES', 'CONFLICTS')):
            retired.add(legacy)
    return selected, retired


def check_pacman_selection(database, expected):
    """Check the archives pacman will select from the generated database."""
    selected, _ = pacman_metadata(database)
    for name, (version, filename, digest) in expected.items():
        if name not in selected:
            raise ValueError(f'{database.name}: {name} {version} is missing from the index')
        indexed_version, indexed_file, indexed_digest = selected[name]
        if indexed_version != version:
            raise ValueError(f'{database.name}: {name} {version} is required for this build, '
                             f'but the index selects {indexed_version}. '
                             'Use a build with a package version newer than the indexed version.')
        if (indexed_file, indexed_digest) != (filename, digest):
            raise ValueError(f'{database.name}: {name} {version} does not match the sealed '
                             f'filename and SHA-256 for {filename}')


def pacman_index_paths(work, name):
    return tuple((path, path.with_name(path.name + '.sig'))
                 for path in (work / (name + '.db.tar.zst'), work / (name + '.files.tar.zst')))


def load_pacman_index(work, name, store):
    """Restore the last complete signed indexes, not the independently served aliases."""
    prefix = 'pacman/' + name + '/os/aarch64'
    committed = work / 'index.json'
    if not store or not store.get(prefix + '/' + committed.name, committed):
        return False
    archives = pacman_index_paths(work, name)
    sources = [path for pair in archives for path in pair]
    keyring = ROOT / 'config/keys/sunuefi-archive-keyring.gpg'
    index = json.loads(committed.read_text())
    if not isinstance(index, dict) or set(index) != {path.name for path in sources}:
        raise ValueError('Published pacman index has unexpected files')
    for path in sources:
        digest = index[path.name]
        if not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest):
            raise ValueError('Published pacman index has an invalid digest: ' + path.name)
        if not store.get(prefix + '/by-hash/SHA256/' + digest, path) or sha(path) != digest:
            raise ValueError('Published pacman index is missing or damaged: ' + path.name)
    for archive, signature in archives:
        verify(archive, signature, keyring)
    return True


def seal_pacman_index(work, name, immutable, store):
    archives = pacman_index_paths(work, name)
    if store:
        keyring = ROOT / 'config/keys/sunuefi-archive-keyring.gpg'
        for archive, signature in archives:
            verify(archive, signature, keyring)
    mutable = []
    index = {}
    for source in (path for pair in archives for path in pair):
        alias = work / source.name.replace('.tar.zst', '')
        if alias.is_symlink():
            alias.unlink()
        shutil.copyfile(source, alias)
        mutable.extend((source, alias))
        digest = sha(source)
        hashed = work / 'by-hash/SHA256' / digest
        hashed.parent.mkdir(parents=True, exist_ok=True)
        if not hashed.exists():
            shutil.copyfile(source, hashed)
            immutable.append(hashed)
        index[source.name] = digest
    # libalpm reads the standard aliases. The next publisher reads only a
    # complete generation, even if an upload stopped between the aliases.
    committed = work / 'index.json'
    committed.write_text(json.dumps(index, sort_keys=True) + '\n')
    return 'pacman/' + name + '/os/aarch64', immutable, [*mutable, committed]


def pacman_index(work, packages, name, key, store=None, *, digests=None, history=None):
    db = work / (name + '.db.tar.zst')
    keyring = ROOT / 'config/keys/sunuefi-archive-keyring.gpg'
    if load_pacman_index(work, name, store) and history is not None:
        history.observe_pacman(work)
    prefix = 'pacman/' + name + '/os/aarch64'
    immutable, expected = [], {}
    for package in packages:
        target = work / package.name
        copy_package(package, target, digests)
        info = run('bsdtar', '-xOf', target, '.PKGINFO', capture_output=True, text=True).stdout
        if not re.search(r'^arch = (aarch64|any)$', info, re.M):
            raise ValueError('pacman package must be aarch64 or any: ' + package.name)
        if digests is not None:
            names = re.findall(r'^pkgname = (\S+)$', info, re.M)
            versions = re.findall(r'^pkgver = (\S+)$', info, re.M)
            if len(names) != 1 or len(versions) != 1:
                raise ValueError('Missing or repeated package name or version: ' + package.name)
            if names[0] in expected:
                raise ValueError(f'{name}: multiple packages for {names[0]} in the build')
            expected[names[0]] = (versions[0], package.name, digests[package.name])
        signature = target.with_name(target.name + '.sig')
        # Reuse the signature for an unchanged package; GPG signatures carry time.
        if not store or not store.get(prefix + '/' + signature.name, signature):
            sign(target, key)
        verify(target, signature, keyring)
        immutable.extend((target, signature))
    kernel_meta = KERNEL_META_PACKAGES['sunuefi']
    if digests is not None and db.is_file() and kernel_meta in expected:
        previous, _ = pacman_metadata(db)
        indexed = previous.get(kernel_meta)
        if indexed:
            check_kernel_epoch(kernel_meta, expected[kernel_meta][0], [indexed[0]])
    run('repo-add', '--prevent-downgrade', '--include-sigs', '--sign', '--key', key, db,
        *[work / package.name for package in packages])
    records = {} if history is not None else None
    selected, retired = pacman_metadata(db, records=records)
    if history is not None:
        retired.update(history.pacman_retired_kernels(selected, records))
    # Arch users upgrade to the distribution's fprintd. Leaving the older
    # package here would shadow [extra]. SteamOS still ships its own daemon.
    if (name == 'sunuefi' and 'libfprint' in expected and
            'fprintd' in selected and 'fprintd' not in expected):
        retired.add('fprintd')
    if retired:
        # Keep its archive and prior signed indexes available for rollback.
        run('repo-remove', '--sign', '--key', key, db, *sorted(retired))
    if digests is not None:
        check_pacman_selection(db, expected)
    return (*seal_pacman_index(work, name, immutable, store), retired)


def prepare_pacman_v4l2_withdrawal(work, key, store, *, check_existing):
    """Withdraw the old common plugin without publishing any new Arch packages."""
    name = 'sunuefi'
    work.mkdir()
    if not load_pacman_index(work, name, store):
        return None
    db = work / (name + '.db.tar.zst')
    selected, _ = pacman_metadata(db)
    changed = PACMAN_V4L2_LEGACY in selected
    if not changed and not check_existing:
        return None
    if changed:
        run('repo-remove', '--sign', '--key', key, db, PACMAN_V4L2_LEGACY)
    prefix, immutable, mutable = seal_pacman_index(work, name, [], store)
    return SimpleNamespace(repo=name, output=work, prefix=prefix,
                           immutable=immutable if changed else (),
                           mutable=mutable if changed else (), packages={})


def rpm_repomd_entries(repomd_path):
    """Return {data_type: (href, sha256, size)} from a repomd.xml file."""
    ns = {'r': 'http://linux.duke.edu/metadata/repo'}
    root = ET.fromstring(Path(repomd_path).read_bytes())
    entries = {}
    for data in root.findall('r:data', ns):
        dtype = data.attrib.get('type')
        loc = data.find('r:location', ns)
        csum = data.find('r:checksum', ns)
        size = data.find('r:size', ns)
        if not dtype or loc is None or csum is None or csum.attrib.get('type') != 'sha256':
            continue
        entries[dtype] = (loc.attrib['href'], csum.text.strip(),
                          int(size.text.strip()) if size is not None else None)
    if 'primary' not in entries:
        raise ValueError('RPM repomd.xml is missing a primary metadata entry')
    return entries


def rpm_primary_packages(primary_path):
    """Parse primary.xml(.gz|.zst) and return [(name, evr, href, sha256)]."""
    raw = Path(primary_path).read_bytes()
    name_str = Path(primary_path).name
    if name_str.endswith('.gz'):
        raw = gzip.decompress(raw)
    elif name_str.endswith('.zst'):
        raw = run('zstd', '-qdc', input=raw, capture_output=True).stdout
    ns = {'c': 'http://linux.duke.edu/metadata/common'}
    root = ET.fromstring(raw)
    rows = []
    for pkg in root.findall('c:package', ns):
        name = pkg.findtext('c:name', namespaces=ns)
        ver = pkg.find('c:version', ns)
        loc = pkg.find('c:location', ns)
        csum = pkg.find('c:checksum', ns)
        if not name or ver is None or loc is None or csum is None:
            continue
        epoch = ver.attrib.get('epoch', '0')
        evr = f"{ver.attrib['ver']}-{ver.attrib['rel']}"
        if epoch and epoch != '0':
            evr = f'{epoch}:{evr}'
        rows.append((name, evr, loc.attrib['href'], csum.text.strip()))
    return rows


def rpm_index(work, packages, repo_name, key, store=None, *, digests=None, history=None):
    """Build signed createrepo_c metadata for an RPM repository."""
    import sys as _sys
    if str(ROOT / 'tools') not in _sys.path:
        _sys.path.insert(0, str(ROOT / 'tools'))
    from package.archive import rpm_identity

    keyring = ROOT / 'config/keys/sunuefi-archive-keyring.gpg'
    prefix = RPM_REPOSITORIES[repo_name]
    pool = work / 'Packages'
    pool.mkdir(parents=True)
    new_names = set()
    new_identities = {}
    for package in packages:
        name, version, arch = rpm_identity(package)
        if arch not in ('aarch64', 'noarch'):
            raise ValueError('RPM package must be aarch64 or noarch: ' + package.name)
        copy_package(package, pool / package.name, digests)
        new_names.add(package.name)
        new_identities[name] = version

    previous_kernel_versions = []
    if store:
        old_repomd = work / 'old-repomd.xml'
        old_sig = work / 'old-repomd.xml.asc'
        if (store.get(prefix + '/repodata/repomd.xml', old_repomd) and
                store.get(prefix + '/repodata/repomd.xml.asc', old_sig)):
            verify(old_repomd, old_sig, keyring)
            entries = rpm_repomd_entries(old_repomd)
            primary_href, primary_sha, _ = entries['primary']
            old_primary = work / Path(primary_href).name
            if not store.get(prefix + '/' + primary_href, old_primary) or sha(old_primary) != primary_sha:
                raise ValueError('Published RPM primary metadata is missing or damaged')
            old_rows = rpm_primary_packages(old_primary)
            if history is not None:
                history.observe_rpm(entries, old_rows)
            kernel_meta = KERNEL_META_PACKAGES[repo_name]
            for pkg_name, pkg_ver, href, pkg_sha in old_rows:
                if pkg_name == kernel_meta:
                    previous_kernel_versions.append(pkg_ver)
                filename = Path(href).name
                if filename in new_names or pkg_name in new_identities:
                    continue
                if not RPM_ARCHIVE.fullmatch(filename):
                    continue
                dest = pool / filename
                if store.get(prefix + '/' + href, dest):
                    if sha(dest) != pkg_sha:
                        raise ValueError('Published RPM archive digest mismatch: ' + filename)
            old_repomd.unlink(missing_ok=True)
            old_sig.unlink(missing_ok=True)
            old_primary.unlink(missing_ok=True)

    if digests is not None:
        kernel_meta = KERNEL_META_PACKAGES[repo_name]
        if kernel_meta in new_identities:
            check_kernel_epoch(kernel_meta, new_identities[kernel_meta], previous_kernel_versions)

    run('createrepo_c', '--no-database', '--checksum', 'sha256', work)
    repodata = work / 'repodata'
    repomd = repodata / 'repomd.xml'
    sig = sign(repomd, key, armor=True)
    if store:
        verify(repomd, sig, keyring)
    immutable = list(pool.iterdir()) + [
        path for path in repodata.iterdir()
        if path.is_file() and path.name not in ('repomd.xml', 'repomd.xml.asc')
    ]
    mutable = [repomd, sig]
    return prefix, immutable, mutable


def prepare_publication(args, store=None, *, digests=None, history=None):
    """Build and verify local indexes before making any repository writes."""
    if args.repo not in REPOSITORIES:
        raise ValueError('Unknown package repository: ' + args.repo)
    packages = [path.resolve() for path in args.packages]
    names = {path.name for path in packages}
    if not packages or len(names) != len(packages):
        raise ValueError('Pass a nonempty package list with unique filenames')
    if digests is not None and set(digests) != names:
        raise ValueError('Package checksums do not match the files selected for publication')
    if args.repo in APT_REPOSITORIES:
        pattern = DEBIAN_ARCHIVE
    elif args.repo in RPM_REPOSITORIES:
        pattern = RPM_ARCHIVE
    else:
        pattern = PACMAN_ARCHIVE
    for path in packages:
        if not path.is_file() or not pattern.fullmatch(path.name):
            raise ValueError('Invalid package filename: ' + path.name)
    if args.output.exists():
        raise ValueError('Use a fresh output directory')
    args.output.mkdir(parents=True)
    work = args.output.resolve()
    retired = set()
    if args.repo in APT_REPOSITORIES:
        prefix, immutable, mutable = apt_index(
            work, packages, args.key, store, digests=digests, history=history,
            prefix=args.repo, suite=APT_REPOSITORIES[args.repo])
    elif args.repo in RPM_REPOSITORIES:
        prefix, immutable, mutable = rpm_index(
            work, packages, args.repo, args.key, store, digests=digests, history=history)
    else:
        prefix, immutable, mutable, retired = pacman_index(
            work, packages, args.repo, args.key, store, digests=digests, history=history)
    if digests is None:
        digests = {path.name: sha(path) for path in packages}
    return SimpleNamespace(repo=args.repo, output=work, prefix=prefix, immutable=immutable,
                           mutable=mutable, packages=digests, retired=retired)


def upload_publication(publication, store=None):
    if store:
        for name in ('sunuefi-archive-keyring.gpg', 'sunuefi-archive-keyring.asc'):
            store.put('keys/' + name, ROOT / 'config/keys' / name)
        prefix = publication.prefix + '/'
        for path in publication.immutable:
            store.put(prefix + path.relative_to(publication.output).as_posix(), path, immutable=True)
        for path in publication.mutable:
            store.put(prefix + path.relative_to(publication.output).as_posix(), path)
    return {'repo': publication.repo, 'published': store is not None,
            'packages': publication.packages}


def publish(args, store=None):
    return upload_publication(prepare_publication(args, store), store)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', choices=REPOSITORIES, required=True)
    parser.add_argument('--key', required=True, help='GPG signing key fingerprint')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--publish', action='store_true', help='Merge and upload the R2 repository')
    parser.add_argument('packages', type=Path, nargs='+')
    args = parser.parse_args()
    try:
        print(json.dumps(publish(args, Store() if args.publish else None), indent=2))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        parser.exit(2, str(error) + '\n')


if __name__ == '__main__':
    main()
