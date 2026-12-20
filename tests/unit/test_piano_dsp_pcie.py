"""Check Linux DMA context verification for DSP and PCI devices."""
import errno
from pathlib import Path
import unittest
from unittest import mock
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
import check_piano_kernel_contexts as contexts
import test_piano_ram_hardware as base


class DspPcieTests(unittest.TestCase):
    def setUp(self):
        self.fixture = base.RamHardwareTests('runTest')
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.fixture.fixture()
        self.contexts = self.fixture.context_fixture()
        self.sysfs = self.fixture.sysfs

    def directory(self, scope):
        device, node, mode, pairs = contexts.SCOPES[scope]
        if device is None:
            device = 'created-child-' + scope
        return self.sysfs / ('bus/pci/devices' if scope == 'radio' else 'bus/platform/devices') / device

    def test_actual_dynamic_platform_consumers_and_thirteen_rpc_two_audio_pairs(self):
        result = base.hardware.prove(self.fixture.module, 'adsp', self.sysfs, self.contexts)
        self.assertEqual(len(result['contexts']), 6)
        self.assertEqual(sum(len(part['routes']) for part in result['contexts']), 13)
        self.assertEqual(len(contexts.read_scope('audio', self.sysfs)['routes']), 2)
        self.assertEqual(contexts.read_scope('fastrpc-7', self.sysfs)['consumer'], 'created-child-fastrpc-7')
        duplicate = self.sysfs / 'bus/platform/devices/duplicate-audio'
        duplicate.mkdir()
        (duplicate / 'of_node').symlink_to(self.directory('audio') / 'of_node')
        with self.assertRaisesRegex(ValueError, 'exactly one'):
            contexts.read_scope('audio', self.sysfs)
        duplicate.rename(self.fixture.path / 'out-of-platform')
        (self.directory('audio') / 'driver').unlink()
        with self.assertRaises(OSError):
            contexts.read_scope('audio', self.sysfs)

    def test_exact_eagain_identity_fallback_and_no_other_fault_fallback(self):
        directory = self.directory('audio')
        rows = (directory / 'piano_dma_context').read_text().splitlines()
        identity = 'piano-dma-route-v1 domain=identity ids=2\n'
        for row in rows[1:]:
            identity += ' '.join(token for token in row.replace('sctlr=00000001', 'sctlr=00000000').split()
                                  if token.split('=')[0] not in contexts.CONTEXT_FIELDS) + '\n'
        (directory / 'piano_dma_route').write_text(identity)
        original = contexts.read_sysfs_text
        for code in (errno.EAGAIN, errno.EIO, errno.EPERM, errno.ESTALE, errno.EOPNOTSUPP, errno.ENODATA, errno.ENOENT):
            calls = []
            def read(path, *args, **kwargs):
                calls.append(path)
                if path == directory / 'piano_dma_context':
                    raise OSError(code, 'actual getter error fixture')
                return original(path, *args, **kwargs)
            with mock.patch.object(contexts, 'read_sysfs_text', new=read):
                if code == errno.EAGAIN:
                    proof = contexts.read_scope('audio', self.sysfs)
                    self.assertEqual(proof['domain'], 'identity')
                    self.assertFalse(proof['dma_transfer_verified'])
                    self.assertEqual(calls.count(directory / 'piano_dma_route'), 2)
                else:
                    with self.assertRaises(OSError):
                        contexts.read_scope('audio', self.sysfs)
                    self.assertNotIn(directory / 'piano_dma_route', calls)

        for code in (errno.EAGAIN, errno.EIO, errno.ESTALE):
            calls = []
            def unavailable_identity(path):
                calls.append(path)
                if path == directory / 'piano_dma_context':
                    raise OSError(errno.EAGAIN, 'not stage1 or group unavailable')
                if path == directory / 'piano_dma_route':
                    raise OSError(code, 'identity domain evidence unavailable')
                return original(path)
            with self.subTest(identity_errno=code), mock.patch.object(contexts, 'read_sysfs_text', new=unavailable_identity):
                with self.assertRaises(OSError) as caught:
                    contexts.read_scope('audio', self.sysfs)
                self.assertEqual(caught.exception.errno, code)
                self.assertEqual(calls.count(directory / 'piano_dma_route'), 1)

    def test_real_pci_endpoint_mapping_vendor_and_no_parf_or_dma_claim(self):
        proof = contexts.read_scope('radio', self.sysfs)
        self.assertEqual(proof['consumer'], '0000:01:00.0')
        self.assertEqual(proof['routes'][0]['sid'], '1401')
        self.assertFalse(proof['pci_parf_hardware_table_verified'])
        self.assertFalse(proof['dma_transfer_verified'])
        vendor = self.directory('radio') / 'vendor'
        vendor.write_text('0x1234\n')
        with self.assertRaisesRegex(ValueError, 'WCN7861'):
            contexts.read_scope('radio', self.sysfs)
        vendor.write_text('0x17cb\n')
        mapping = self.sysfs / 'firmware/devicetree/base/soc@0/pcie@1c00000/iommu-map'
        original = mapping.read_bytes()
        mapping.write_bytes(original[:12] + (0x7f).to_bytes(4, 'big') + original[16:])
        with self.assertRaisesRegex(ValueError, 'RID/SID'):
            contexts.read_scope('radio', self.sysfs)

    def test_all_fifteen_pairs_required_and_wrong_provider_rejected(self):
        cb = self.directory('fastrpc-7') / 'piano_dma_context'
        text = cb.read_text()
        cb.write_text('\n'.join(text.splitlines()[:-1]) + '\n')
        with self.assertRaises(ValueError):
            base.hardware.prove(self.fixture.module, 'adsp', self.sysfs, self.contexts)
        cb.write_text(text)
        node = self.sysfs / ('firmware/devicetree/base' + contexts.SCOPES['audio'][1]) / 'iommus'
        raw = node.read_bytes()
        gpu_smmu = self.fixture.tree['/soc@0/iommu@3da0000']['phandle']
        node.write_bytes(gpu_smmu + raw[4:])
        with self.assertRaisesRegex(ValueError, 'real IOMMU provider'):
            contexts.read_scope('audio', self.sysfs)

    def test_bounded_creation_wait_does_not_retry_fault_or_changed_configuration(self):
        clock = [0]
        calls = []
        def now(): return clock[0]
        def sleep(seconds): clock[0] += seconds
        for code in (errno.ENOENT, errno.ENODEV, errno.EAGAIN):
            clock[0] = 0
            calls.clear()
            def read(module, scope):
                calls.append(scope)
                if clock[0] < 2:
                    raise OSError(code, 'normal consumer unavailable or group busy')
                return contexts.read_scope('audio', self.sysfs)
            result = base.hardware.wait_proof(None, 'audio', 3, read, now, sleep)
            self.assertEqual(result['domain'], 'stage1')
            self.assertEqual(len(calls), 3)
        for error in (*(OSError(code, 'kernel refusal') for code in
                       (errno.EIO, errno.EPERM, errno.ESTALE, errno.ENODATA, errno.EOPNOTSUPP)),
                      ValueError('changed context')):
            calls.clear()
            def fail(module, scope):
                calls.append(scope)
                raise error
            with self.assertRaises(type(error)):
                base.hardware.wait_proof(None, 'audio', 30, fail, now, sleep)
            self.assertEqual(len(calls), 1)

        clock[0] = 0
        calls.clear()
        def unavailable(module, scope):
            calls.append(scope)
            raise OSError(errno.EAGAIN, 'actual domain still unavailable')
        with self.assertRaises(OSError) as caught:
            base.hardware.wait_proof(None, 'radio', 3, unavailable, now, sleep)
        self.assertEqual(caught.exception.errno, errno.EAGAIN)
        self.assertEqual(clock[0], 3)
        self.assertEqual(len(calls), 4)


if __name__ == '__main__':
    unittest.main()
