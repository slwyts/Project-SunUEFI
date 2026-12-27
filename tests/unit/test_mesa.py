"""Check the shared official Mesa source and native recipe generation."""
from contextlib import contextmanager, redirect_stdout
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import re
import subprocess
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
from build import mesa
from ci_build_targets import DISTROS


@contextmanager
def archive_server(responses):
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            index = len(calls)
            calls.append(self.path)
            status, body, length = responses[min(index, len(responses) - 1)]
            self.send_response(status)
            self.send_header('Content-Length', length)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01})
        worker.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}/source.tar.gz', calls
        finally:
            server.shutdown()
            worker.join()


class MesaTests(unittest.TestCase):
    def test_official_pin_is_shared_and_has_no_chip_backport(self):
        data = mesa.policy()
        self.assertEqual(data['source']['version'], '27.0.0-devel')
        self.assertEqual(len(data['source']['commit']), 40)
        self.assertTrue(data['source']['url'].startswith(data['source']['repository'][:-4]))
        self.assertFalse((mesa.ROOT / 'patches/mesa/26.2.6/series.json').exists())

    def test_height_alignment_is_shared_by_every_mesa_target(self):
        series = json.loads((mesa.ROOT / mesa.policy()['patch_series']).read_text())
        self.assertEqual(set(series['targets']), set(DISTROS))
        patches = mesa.patch_proof()
        self.assertIn('0001-freedreno-renderonly-height-alignment.patch',
                      {Path(row['path']).name for row in patches})

    def test_native_recipes_keep_drivers_and_verify_resumed_install_lists(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            original = root / 'debian'
            original.mkdir()
            (original / 'rules').write_text(
                'EGL_PLATFORMS = x11\nGALLIUM_DEFAULTS = softpipe\nGALLIUM_DRIVERS = softpipe\n'
                'GALLIUM_DRIVERS += freedreno llvmpipe\n'
                '\tVULKAN_LAYERS += anti-lag device-select intel-nullhw overlay screenshot\n'
                'override_dh_auto_install:\n'
                '\tdh_auto_install\n')
            (original / 'changelog').write_text('mesa (26.2.7-1) unstable; urgency=medium\n')
            (original / 'control').write_text('Source: mesa\n')
            (original / 'mesa-vulkan-drivers.install').write_text(
                'usr/share/vulkan/explicit_layer.d/*.json\nusr/share/vulkan/icd.d/*.json\n'
                'usr/share/vulkan/implicit_layer.d/*.json\n')
            (original / 'mesa-drm-shim.install').write_text('usr/lib/*/lib*_drm_shim.so\n')
            archive = root / 'mesa.debian.tar.xz'
            with tarfile.open(archive, 'w:xz') as stream:
                stream.add(original, arcname='debian')
            work = root / 'work'
            work.mkdir()
            args = (work, archive, mesa.package_version(), mesa.patch_proof())
            series = mesa.prepare_debian(*args, reset=True)
            self.assertEqual(series, mesa.prepare_debian(*args, reset=False))
            changed = (work / 'debian/rules').read_text()
            self.assertIn('GALLIUM_DRIVERS += freedreno llvmpipe', changed)
            self.assertNotIn('GALLIUM_DEFAULTS = softpipe', changed)
            self.assertIn('vram-report-limit', changed)
            self.assertIn('meson install -C build --destdir "$(CURDIR)/debian/tmp" ', changed)
            self.assertIn('--skip-subprojects', changed)
            self.assertNotIn('dh_auto_install -- --skip-subprojects', changed)
            self.assertNotIn('anti-lag', changed)
            mesa.patch_debian_recipe(root, 'ubuntu')
            self.assertEqual((original / 'rules').read_text(), changed)
            install = work / 'debian/mesa-vulkan-drivers.install'
            self.assertIn('usr/share/drirc.d/01-radv-performance.conf', install.read_text().splitlines())
            self.assertIn('usr/bin/amdgpu_list_devices',
                          (work / 'debian/mesa-drm-shim.install').read_text().splitlines())
            install.write_text('usr/lib/*.so\n')
            with self.assertRaisesRegex(ValueError, 'Mesa recipe changed'):
                mesa.prepare_debian(*args, reset=False)

    def test_arch_recipe_drops_unused_fragile_drivers(self):
        """earthqaic and the WSL-only d3d12 driver broke Arch builds against fresh distro packages."""
        patch_text = (mesa.ROOT / 'linux/bsp/patches/mesa/PKGBUILD.patch').read_text()
        added = [line[1:] for line in patch_text.splitlines()
                 if line.startswith('+') and not line.startswith('+++')]
        gallium = [line for line in added if '-D gallium-drivers=' in line]
        self.assertEqual(len(gallium), 1)
        drivers = gallium[0].split('-D gallium-drivers=', 1)[1].strip().split(',')
        self.assertNotIn('all', drivers)
        for unused in ('earthqaic', 'd3d12'):
            self.assertNotIn(unused, drivers)
        # The tablet drivers and the split-package drivers stay enabled.
        for kept in ('freedreno', 'panfrost', 'zink', 'llvmpipe', 'softpipe'):
            self.assertIn(kept, drivers)
        validator = (mesa.ROOT / 'tools/build/arch_mesa.py').read_text()
        expected = re.search(r"'gallium-drivers': \[(.*?)\]", validator, re.S)
        self.assertIsNotNone(expected)
        self.assertEqual(re.findall(r"'([^']+)'", expected[1]), drivers)

    def test_debian_rules_install_skips_subprojects_through_meson(self):
        """dh_auto_install passes extra arguments to ninja, which rejects --skip-subprojects."""
        rules_patch = mesa.ROOT / 'linux/bsp/patches/mesa/debian-rules.patch'
        install_patch = mesa.ROOT / 'linux/bsp/patches/mesa/debian-install.patch'
        for distribution in ('debian', 'ubuntu'):
            series = json.loads(
                (mesa.ROOT / f'linux/bsp/patches/mesa/series-{distribution}.json').read_text())
            recorded = {row['file']: row['sha256'] for row in series['patches']}
            for item in (rules_patch, install_patch):
                self.assertEqual(recorded.get(item.name),
                                 hashlib.sha256(item.read_bytes()).hexdigest())
        added = [line[1:] for line in rules_patch.read_text().splitlines()
                 if line.startswith('+') and not line.startswith('+++')]
        self.assertFalse(
            any('dh_auto_install' in line and '--skip-subprojects' in line for line in added))

        # Debian 26.2.7-1 and Ubuntu 26.2.4-1ubuntu1 share this override_dh_auto_install block.
        rules = (
            '#!/usr/bin/make -f\n'
            '\n'
            'override_dh_auto_install:\n'
            '\tdh_auto_install\n'
            '\tfor file in debian/*.links.in; \\\n'
            '\tdo \\\n'
            '\t\tsed -e"s,\\$${DEB_HOST_MULTIARCH},$(DEB_HOST_MULTIARCH),g" \\\n'
            '\t\t\t$${file} > $${file%%.in}; \\\n'
            '\tdone\n'
            '\n'
            '%:\n'
            '\tdh $@ \\\n'
            '\t\t--builddirectory=build/ \\\n'
            '\t\t--buildsystem=meson\n'
        )
        text = rules_patch.read_text()
        header = ''.join(line + '\n' for line in text.splitlines()[:2])
        hunk = text[text.index('@@ -233'):]
        with tempfile.TemporaryDirectory() as temporary:
            debian = Path(temporary) / 'debian'
            debian.mkdir()
            (debian / 'rules').write_text(rules)
            partial = Path(temporary) / 'install-only.patch'
            partial.write_text(header + hunk)
            subprocess.run(['patch', '--batch', '--forward', '--fuzz=0', '-p1', '-i', partial],
                           cwd=temporary, check=True, capture_output=True)
            patched = (debian / 'rules').read_text()
        block = patched[patched.index('override_dh_auto_install:'):patched.index('\n%:')]
        commands = [line for line in block.splitlines()[1:] if line.startswith('\t')]
        self.assertEqual(
            commands[0],
            '\tmeson install -C build --destdir "$(CURDIR)/debian/tmp" '
            '--no-rebuild --skip-subprojects')
        self.assertIn('\tfor file in debian/*.links.in; \\', commands)

    def test_debian_recipe_uses_pinned_archive_without_live_source_index(self):
        recipe = {'debian/rules': b'#!/usr/bin/make -f\n',
                  'debian/control': b'Source: mesa\n'}
        payload = io.BytesIO()
        with tarfile.open(fileobj=payload, mode='w:xz') as archive:
            for name, data in recipe.items():
                member = tarfile.TarInfo(name)
                member.size = len(data)
                archive.addfile(member, io.BytesIO(data))
        data = payload.getvalue()
        with (archive_server([(200, data, len(data))]) as (url, calls),
              tempfile.TemporaryDirectory() as temporary,
              patch.object(mesa, 'policy', return_value={'debian': {'recipe': {
                  'version': '26.2.7-1', 'url': url, 'size': len(data),
                  'sha256': hashlib.sha256(data).hexdigest()}}})):
            path, origin = mesa.packaging_source(Path(temporary))
            self.assertEqual(origin['recipe'], {key: hashlib.sha256(value).hexdigest()
                                                for key, value in recipe.items()})
            self.assertTrue(mesa.packaging_matches(origin))
            self.assertFalse(mesa.packaging_matches({**origin, 'recipe_patches': {}}))
            self.assertEqual(path.name, 'mesa_26.2.7-1.debian.tar.xz')
            self.assertEqual(mesa.packaging_source(Path(temporary))[1], origin)
            self.assertEqual(len(calls), 1)

    def test_official_source_integrity_refuses_local_edits(self):
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            source = work / 'meson.build'
            source.write_text('official source\n')
            proof = {'official_source': mesa.policy()['source'],
                     'files': {'meson.build': mesa.package_build.sha(source)}}
            mesa.verify_official_source(work, proof)
            source.write_text('modified source\n')
            with self.assertRaisesRegex(ValueError, 'Official Mesa source changed'):
                mesa.verify_official_source(work, proof)

    def test_subproject_retries_http_500_and_reuses_verified_archive(self):
        archive = b'fixed source bytes'
        responses = [(500, b'', 0), (200, archive, len(archive))]
        with (archive_server(responses) as (url, calls),
              tempfile.TemporaryDirectory() as temporary,
              patch.object(mesa.time, 'sleep') as wait,
              redirect_stdout(io.StringIO()) as output):
            root = Path(temporary)
            recipe = root / 'recipe'
            recipe.mkdir()
            pin = {'url': url, 'sha256': hashlib.sha256(archive).hexdigest()}
            with patch.object(mesa, 'ROOT', root):
                staged = mesa.subproject_archive(pin, recipe)
                cached = mesa.subproject_archive(pin)
                self.assertEqual(staged.read_bytes(), archive)
                self.assertEqual(cached.read_bytes(), archive)
                self.assertEqual(list(cached.parent.iterdir()), [cached])
                cached.write_bytes(b'corrupt cache')
                with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
                    mesa.subproject_archive(pin)
            self.assertEqual(calls, ['/source.tar.gz'] * 2)
            self.assertEqual(wait.call_count, 1)
            self.assertGreaterEqual(wait.call_args.args[0], 15)
            self.assertLessEqual(wait.call_args.args[0], 18)
            self.assertIn(url, output.getvalue())

    def test_download_retries_truncated_http_body(self):
        archive = b'fixed source bytes'
        responses = [(200, archive[:-1], len(archive)), (200, archive, len(archive))]
        with (archive_server(responses) as (url, calls),
              tempfile.TemporaryDirectory() as temporary,
              patch.object(mesa.time, 'sleep') as wait,
              redirect_stdout(io.StringIO())):
            destination = Path(temporary) / 'archive'
            mesa.download(url, destination, hashlib.sha256(archive).hexdigest(), len(archive))
            self.assertEqual(destination.read_bytes(), archive)
            self.assertEqual(calls, ['/source.tar.gz'] * 2)
            self.assertEqual(wait.call_count, 1)
            self.assertGreaterEqual(wait.call_args.args[0], 15)
            self.assertLessEqual(wait.call_args.args[0], 18)

    def test_download_attempts_are_bounded_and_permanent_errors_are_terminal(self):
        for status, requests in ((500, 3), (403, 1), (404, 1)):
            with (self.subTest(status=status),
                  archive_server([(status, b'', 0)]) as (url, calls),
                  tempfile.TemporaryDirectory() as temporary,
                  patch.object(mesa.time, 'sleep') as wait,
                  redirect_stdout(io.StringIO())):
                destination = Path(temporary) / 'archive'
                with self.assertRaisesRegex(OSError, f'HTTP Error {status}') as caught:
                    mesa.download(url, destination, 'a' * 64)
                self.assertIn(url, str(caught.exception))
                self.assertEqual(calls, ['/source.tar.gz'] * requests)
                self.assertEqual(wait.call_count, requests - 1)
                self.assertEqual(list(destination.parent.iterdir()), [])

    def test_download_rejects_wrong_checksum_or_size_without_keeping_the_archive(self):
        archive = b'fixed source bytes'
        digest = hashlib.sha256(archive).hexdigest()
        for wanted_hash, wanted_size in (('a' * 64, len(archive)), (digest, len(archive) + 1)):
            with (self.subTest(digest=wanted_hash, size=wanted_size),
                  archive_server([(200, archive, len(archive))]) as (url, calls),
                  tempfile.TemporaryDirectory() as temporary,
                  patch.object(mesa.time, 'sleep') as wait,
                  patch.object(mesa, 'random_jitter', return_value=0),
                  redirect_stdout(io.StringIO())):
                destination = Path(temporary) / 'archive'
                with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
                    mesa.download(url, destination, wanted_hash, wanted_size)
                self.assertEqual(calls, ['/source.tar.gz'] * 3)
                self.assertEqual(list(destination.parent.iterdir()), [])
                self.assertEqual(wait.call_count, 2)

    def test_download_uses_the_next_mirror_after_http_429(self):
        archive = b'fixed source bytes'
        with (archive_server([(429, b'', 0)]) as (bad, bad_calls),
              archive_server([(200, archive, len(archive))]) as (good, good_calls),
              tempfile.TemporaryDirectory() as temporary,
              patch.object(mesa.time, 'sleep') as wait,
              redirect_stdout(io.StringIO())):
            destination = Path(temporary) / 'archive'
            mesa.download(bad, destination, hashlib.sha256(archive).hexdigest(), mirrors=[good])
            self.assertEqual(destination.read_bytes(), archive)
            self.assertEqual(bad_calls, ['/source.tar.gz'])
            self.assertEqual(good_calls, ['/source.tar.gz'])
            wait.assert_not_called()


    def test_arch_mesa_recipe_includes_flatbuffers_and_directx_headers_subproject(self):
        policy = mesa.policy()
        self.assertIn('DirectX-Headers', policy['subprojects'])
        self.assertIn('v1.620.2', policy['subprojects']['DirectX-Headers']['url'])
        patch_text = (mesa.ROOT / 'linux/bsp/patches/mesa/PKGBUILD.patch').read_text()
        self.assertIn('+  flatbuffers\n', patch_text)
        series = json.loads((mesa.ROOT / 'linux/bsp/patches/mesa/series-arch.json').read_text())
        digest = hashlib.sha256((mesa.ROOT / 'linux/bsp/patches/mesa/PKGBUILD.patch').read_bytes()).hexdigest()
        self.assertEqual(series['patches'][0]['sha256'], digest)


    def test_subprojects_extracts_wayland_protocols_and_flatcc_wraps(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            work = root / 'mesa'
            sub = work / 'subprojects'
            pkgfiles = sub / 'packagefiles' / 'flatcc'
            pkgfiles.mkdir(parents=True)
            (pkgfiles / 'meson.build').write_text("project('flatcc', 'c')\n")

            def make_tar(top_dir, filename, mode):
                src_dir = root / ('src_' + top_dir)
                (src_dir / top_dir).mkdir(parents=True)
                (src_dir / top_dir / 'README').write_text(top_dir + '\n')
                tar_path = root / filename
                with tarfile.open(tar_path, mode) as stream:
                    stream.add(src_dir / top_dir, arcname=top_dir)
                return tar_path, hashlib.sha256(tar_path.read_bytes()).hexdigest()

            wp_tar, wp_sha = make_tar('wayland-protocols-1.50', 'wayland-protocols-1.50.tar.xz', 'w:xz')
            fc_tar, fc_sha = make_tar('flatcc-0.6.4', 'flatcc-0.6.4.tar.gz', 'w:gz')
            (sub / 'wayland-protocols.wrap').write_text(
                '[wrap-file]\n'
                'directory = wayland-protocols-1.50\n'
                'source_url = https://example.invalid/wayland-protocols-1.50.tar.xz\n'
                'source_filename = wayland-protocols-1.50.tar.xz\n'
                f'source_hash = {wp_sha}\n'
            )
            (sub / 'flatcc.wrap').write_text(
                '[wrap-file]\n'
                'directory = flatcc-0.6.4\n'
                'source_url = https://example.invalid/flatcc-0.6.4.tar.gz\n'
                'source_filename = flatcc-0.6.4.tar.gz\n'
                f'source_hash = {fc_sha}\n'
                'patch_directory = flatcc\n'
            )

            archives = {
                'wayland-protocols-1.50.tar.xz': wp_tar,
                'flatcc-0.6.4.tar.gz': fc_tar,
            }

            def fake_download(url, destination, sha256, *args, **kwargs):
                return archives[Path(destination).name]

            with (patch.object(mesa, 'policy', return_value={'subprojects': {}}),
                  patch.object(mesa, 'download', side_effect=fake_download)):
                mesa.subprojects(work)

            self.assertTrue((sub / 'wayland-protocols-1.50' / 'README').is_file())
            self.assertTrue((sub / 'flatcc-0.6.4' / 'README').is_file())
            self.assertTrue((sub / 'flatcc-0.6.4' / 'meson.build').is_file())

        arch_src = (mesa.ROOT / 'tools/build/arch_mesa.py').read_text()
        self.assertIn("name == 'flatcc'", arch_src)

if __name__ == '__main__':
    unittest.main()
