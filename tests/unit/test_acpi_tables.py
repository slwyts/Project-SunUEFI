"""Check the compiled ACPI tables against the independently stored board DT."""
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from fdt import read_fdt


def cells(value):
    return struct.unpack('>%dI' % (len(value) // 4), value)


def gsi(irq):
    kind, number, _ = irq
    if kind == 0:
        return 32 + number
    if kind == 1:
        return 16 + number
    raise AssertionError(f'Unexpected GIC interrupt type {kind}')


ACPI_ASLC_TABLES = (
    ('Bgrt', b'BGRT'),
    ('Dbg2', b'DBG2'),
    ('Fadt', b'FACP'),
    ('Gtdt', b'GTDT'),
    ('Iort', b'IORT'),
    ('Madt', b'APIC'),
    ('Mcfg', b'MCFG'),
    ('Pptt', b'PPTT'),
    ('Spcr', b'SPCR'),
)


class AcpiTablesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        include = ROOT / 'upstream/Mu-Silicium/Mu_Basecore/MdePkg/Include'
        arch = {'aarch64': 'AArch64', 'x86_64': 'X64'}.get(platform.machine())
        if not (arch and include.is_dir() and shutil.which('cc') and shutil.which('objcopy')):
            raise unittest.SkipTest('Native compiler, objcopy and the pinned MdePkg headers are required')
        source = ROOT / 'uefi/components/acpi'
        dtb = ROOT / 'vendor/piano/dtb/piano.dtb'
        cls.source = source
        cls.board = read_fdt(dtb.read_bytes())['tree']
        cls.tables = {}
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            for name, signature in ACPI_ASLC_TABLES:
                subprocess.run(['cc', '-c', '-x', 'c', '-nostdinc', '-fshort-wchar', '-Wall', '-Werror',
                                '-include', 'Uefi.h', '-I', include, '-I', include / arch,
                                source / (name + '.aslc'), '-o', work / 'table.o'], check=True)
                subprocess.run(['objcopy', '-j', '.data', '-O', 'binary', work / 'table.o',
                                work / 'table.bin'], check=True)
                data = (work / 'table.bin').read_bytes()
                if struct.unpack_from('<4sI', data) != (signature, len(data)):
                    raise AssertionError(f'Unexpected ACPI table signature or size for {name}')
                cls.tables[name] = data

    def node(self, compatible):
        node, = (props for props in self.board.values()
                 if compatible in props.get('compatible', b'').split(b'\0'))
        return node

    def test_inf_lists_all_acpi_sources(self):
        inf_text = (self.source / 'AcpiTables.inf').read_text()
        expected = {p.name for p in self.source.iterdir() if p.suffix in ('.asl', '.aslc', '.h')}
        for filename in expected:
            self.assertIn(filename, inf_text)

    def test_dsdt_compiles_cleanly_when_iasl_is_available(self):
        iasl = shutil.which('iasl')
        if not iasl:
            self.skipTest('iasl not installed')
        with tempfile.TemporaryDirectory() as folder:
            out_prefix = Path(folder) / 'Dsdt'
            res = subprocess.run([iasl, '-p', str(out_prefix), str(self.source / 'Dsdt.asl')],
                                 capture_output=True, text=True, check=True)
            self.assertTrue((Path(folder) / 'Dsdt.aml').is_file())
            self.assertIn('0 Errors', res.stdout + res.stderr)

    def test_fadt_advertises_psci_and_hardware_reduced_acpi(self):
        fadt = self.tables['Fadt']
        self.assertEqual(self.node(b'arm,psci-1.0')['method'], b'smc\0')
        self.assertEqual(struct.unpack_from('<I', fadt, 112), (1 << 20,))
        self.assertEqual(struct.unpack_from('<H', fadt, 129), (1,))

    def test_gtdt_uses_the_board_timer_ppis(self):
        gtdt = self.tables['Gtdt']
        timer = self.node(b'arm,armv8-timer')
        rows = tuple(struct.iter_unpack('>III', timer['interrupts']))
        self.assertEqual(len(rows), 4)
        expected = []
        for irq in rows:
            sense = irq[2] & 15
            self.assertIn(sense, (1, 2, 4, 8))
            flags = (sense in (1, 2)) | ((sense in (2, 8)) << 1) | (('always-on' in timer) << 2)
            expected += [gsi(irq), flags]
        self.assertEqual(struct.unpack_from('<8I', gtdt, 48), tuple(expected))
        self.assertEqual(struct.unpack_from('<Q', gtdt, 36), (2**64 - 1,))
        self.assertEqual(struct.unpack_from('<Q', gtdt, 80), (2**64 - 1,))

    def test_madt_describes_all_cpu_affinities_and_interrupt_interfaces(self):
        madt = self.tables['Madt']
        gic = self.node(b'arm,gic-v3')
        distributor, _, redistributors, length = cells(gic['reg'])
        stride = int.from_bytes(gic['redistributor-stride'], 'big')
        pmu = gsi(cells(self.node(b'arm,armv8-pmuv3')['interrupts']))
        maintenance = gsi(cells(gic['interrupts']))
        cpus = sorted(int.from_bytes(p['reg'], 'big') for path, p in self.board.items()
                      if path.startswith('/cpus/cpu@') and p.get('device_type') == b'cpu\0')
        its_address = cells(self.node(b'arm,gic-v3-its')['reg'])[0]
        actual = []
        distributor_count = its_count = 0
        pos = 44
        while pos < len(madt):
            kind, size = struct.unpack_from('<BB', madt, pos)
            self.assertGreaterEqual(size, 2)
            if kind == 11:
                uid, flags, _, performance_irq = struct.unpack_from('<IIII', madt, pos + 8)
                gicr, mpidr = struct.unpack_from('<QQ', madt, pos + 60)
                self.assertEqual(flags, 1)
                self.assertEqual(performance_irq, pmu)
                self.assertEqual(struct.unpack_from('<I', madt, pos + 56), (maintenance,))
                self.assertEqual(gicr, redistributors + uid * stride)
                self.assertLess(gicr, redistributors + length)
                actual.append((uid, mpidr))
            elif kind == 12:
                distributor_count += 1
                self.assertEqual(struct.unpack_from('<Q', madt, pos + 8), (distributor,))
                self.assertEqual(madt[pos + 20], 3)
            elif kind == 15:
                its_count += 1
                self.assertEqual(struct.unpack_from('<Q', madt, pos + 8), (its_address,))
            else:
                self.fail(f'Unexpected MADT entry type {kind}')
            pos += size
        self.assertEqual(pos, len(madt))
        self.assertEqual(distributor_count, 1)
        self.assertEqual(its_count, 1)
        self.assertEqual(sorted(actual), list(enumerate(cpus)))

    def test_pptt_matches_six_plus_two_cpu_clusters(self):
        pptt = self.tables['Pptt']
        pos = 36
        leaf_uids = []
        cluster_counts = {}
        while pos < len(pptt):
            kind, size = struct.unpack_from('<BB', pptt, pos)
            self.assertGreaterEqual(size, 4)
            if kind == 0:
                flags, parent, uid, num_res = struct.unpack_from('<IIII', pptt, pos + 4)
                if flags & (1 << 3):  # NodeIsALeaf
                    self.assertTrue(flags & (1 << 1))  # AcpiProcessorIdValid
                    leaf_uids.append(uid)
                    cluster_counts[parent] = cluster_counts.get(parent, 0) + 1
            pos += size
        self.assertEqual(pos, len(pptt))
        self.assertEqual(sorted(leaf_uids), list(range(8)))
        self.assertEqual(sorted(cluster_counts.values()), [2, 6])

    def test_mcfg_matches_pcie0_ecam_region(self):
        mcfg = self.tables['Mcfg']
        pcie = self.board['/soc/pcie@1c00000']
        reg = cells(pcie['reg'])
        names = [n.decode() for n in pcie['reg-names'].split(b'\0') if n]
        by_name = {name: (reg[2 * i], reg[2 * i + 1]) for i, name in enumerate(names)}
        base, seg, start_bus, end_bus, reserved = struct.unpack_from('<QHBBI', mcfg, 44)
        self.assertEqual(base, by_name['dm_core'][0])
        self.assertEqual(base + 0x100000, by_name['conf'][0])
        self.assertEqual((seg, start_bus, end_bus, reserved), (0, 0, 1, 0))

    def test_iort_matches_smmu_and_stream_ids(self):
        iort = self.tables['Iort']
        self.assertEqual(len(iort) % 4, 0)
        num_nodes, node_offset = struct.unpack_from('<II', iort, 36)
        self.assertEqual(num_nodes, 6)
        smmu = self.board['/soc/apps-smmu@15000000']
        smmu_base, smmu_span = cells(smmu['reg'])
        smmu_irqs = tuple(struct.iter_unpack('>III', smmu['interrupts']))
        ufs_sid = cells(self.board['/soc/ufshc@1d84000']['iommus'])[1]
        usb_sid = cells(self.board['/soc/ssusb@a600000/dwc3@a600000']['iommus'])[1]
        qup1_sid = cells(self.board['/soc/qcom,qupv3_1_geni_se@ac0000']['iommus'])[1]
        pcie_map = cells(self.board['/soc/pcie@1c00000']['iommu-map'])
        expected_pcie = {(pcie_map[i], pcie_map[i + 2]) for i in range(0, len(pcie_map), 4)}

        pos = node_offset
        seen_named = {}
        seen_pcie = set()
        seen_smmu = False
        for _ in range(num_nodes):
            ntype, length, _, _, num_maps, id_ref = struct.unpack_from('<BHBIII', iort, pos)
            self.assertEqual(length % 4, 0)
            if ntype == 3:  # SMMUv1/v2
                seen_smmu = True
                base, span, model = struct.unpack_from('<QQI', iort, pos + 16)
                nsg_irpt = struct.unpack_from('<I', iort, pos + 60)[0]
                self.assertEqual((base, span, model), (smmu_base, smmu_span, 3))
                self.assertEqual(nsg_irpt, gsi(smmu_irqs[0]))
            elif ntype == 2:  # Root Complex
                for m in range(num_maps):
                    in_base, _, out_base, _, _ = struct.unpack_from('<IIIII', iort, pos + id_ref + m * 20)
                    seen_pcie.add((in_base, out_base))
            elif ntype == 1:  # Named Component
                name_end = iort.index(b'\0', pos + 29)
                obj_name = iort[pos + 29:name_end].decode()
                _, _, out_base, _, _ = struct.unpack_from('<IIIII', iort, pos + id_ref)
                seen_named[obj_name] = out_base
            pos += length
        self.assertEqual(pos, len(iort))
        self.assertTrue(seen_smmu)
        self.assertEqual(seen_pcie, expected_pcie)
        self.assertEqual(seen_named, {
            '\\_SB.UFS0': ufs_sid,
            '\\_SB.USB0': usb_sid,
            '\\_SB.QUP1': qup1_sid,
        })

    def test_spcr_and_dbg2_match_console_uart(self):
        uart_path = self.board['/aliases']['serial0'].rstrip(b'\0').decode()
        uart = self.board[uart_path]
        uart_base, uart_size = cells(uart['reg'])
        uart_gsi = gsi(cells(uart['interrupts']))

        spcr = self.tables['Spcr']
        spcr_addr = struct.unpack_from('<Q', spcr, 44)[0]
        spcr_gsi = struct.unpack_from('<I', spcr, 54)[0]
        self.assertEqual(spcr_addr, uart_base)
        self.assertEqual(spcr_gsi, uart_gsi)

        dbg2 = self.tables['Dbg2']
        dev_off, dev_cnt = struct.unpack_from('<II', dbg2, 36)
        self.assertEqual(dev_cnt, 1)
        gas_off, size_off = struct.unpack_from('<HH', dbg2, dev_off + 18)
        dbg2_addr = struct.unpack_from('<Q', dbg2, dev_off + gas_off + 4)[0]
        dbg2_size = struct.unpack_from('<I', dbg2, dev_off + size_off)[0]
        self.assertEqual((dbg2_addr, dbg2_size), (uart_base, uart_size))

    def test_bgrt_header_and_fields(self):
        bgrt = self.tables['Bgrt']
        version, status, img_type, img_addr = struct.unpack_from('<HBBQ', bgrt, 36)
        self.assertEqual((version, status, img_type, img_addr), (1, 0, 0, 0))
