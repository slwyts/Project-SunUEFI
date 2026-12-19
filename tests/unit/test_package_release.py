import gzip
import json
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import package_release as pr
from make_kernel_initramfs import make_newc
from prepare_boot_files import LOAD_LIMIT


class ReleasePackageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.root = self.base / 'rootfs'
        (self.root / 'lib/modules/6.6-fixture').mkdir(parents=True)
        (self.root / 'etc').mkdir()
        (self.root / 'etc/machine-id').touch()
        (self.root / 'etc/os-release').write_text('FIXTURE ONLY\n')
        for name in ('dev', 'proc', 'sys', 'run'):
            (self.root / name).mkdir()
        self.kernel = self.base / 'kernel'
        self.kernel.mkdir()
        data = bytearray(256)
        data[:2] = b'MZ'
        data[56:60] = b'ARM\x64'
        struct.pack_into('<I', data, 60, 128)
        data[128:132] = b'PE\0\0'
        struct.pack_into('<H', data, 132, 0xaa64)
        struct.pack_into('<H', data, 152, 0x20b)
        struct.pack_into('<H', data, 220, 10)
        (self.kernel / 'Image').write_bytes(data)
        self.uefi = self.base / 'uefi/PianoUEFI-product.img'
        self.uefi.parent.mkdir()
        self.uefi.write_bytes(b'ANDROID!' + b'FIXTURE ONLY')
        efi = bytearray(data)
        efi[56:60] = bytes(4)  # EFI application fixture, not a Linux kernel.
        self.stub = self.base / 'linuxaa64.efi.stub'
        self.stub.write_bytes(efi)
        self.dtb = self.base / 'dtb/board.dtb'
        self.dtb.parent.mkdir()
        self.dtb.write_bytes(struct.pack('>10I', 0xd00dfeed, 72, 56, 72, 40, 17, 16, 0, 0, 16)
                            + b'\0' * 16 + struct.pack('>I4sII', 1, b'\0' * 4, 2, 9))
        self.initrd = self.base / 'initrd/initramfs.cpio.gz'
        self.initrd.parent.mkdir()
        self.initrd.write_bytes(gzip.compress(make_newc([
            {'name': 'init', 'mode': stat.S_IFREG | 0o755, 'data': b'#!/bin/sh\n'},
            {'name': 'etc/piano/kernel-release', 'mode': stat.S_IFREG | 0o644, 'data': b'6.6-fixture\n'}]), mtime=0))
        self.write_manifest(self.uefi.parent, {'files': {self.uefi.name: {'sha256': pr.sha(self.uefi)}}})
        self.write_manifest(self.kernel, {'kernel_release': '6.6-fixture', 'root_policy': 'LABEL=PIANOROOT',
                                         'command_line': 'rdinit=/pianoinit piano.root=LABEL=PIANOROOT console=tty0',
                                         'source_clean': True, 'image': {'sha256': pr.sha(self.kernel / 'Image')}})
        self.write_manifest(self.dtb.parent, {'output': 'board.dtb', 'output_sha256': pr.sha(self.dtb)})
        self.write_manifest(self.initrd.parent, {'kernel_release': '6.6-fixture', 'initramfs_sha256': pr.sha(self.initrd)})
        self.args = pr.parser().parse_args(['--uefi', str(self.uefi), '--kernel', str(self.kernel), '--dtb', str(self.dtb),
                                          '--initramfs', str(self.initrd), '--rootfs', str(self.root), '--output', str(self.base / 'bundle')])
        self.args.stub = self.stub
        self.args.systemd_boot = self.stub
        self.args.ukify = Path(__file__)

    def tearDown(self):
        self.temp.cleanup()

    def write_manifest(self, folder, data):
        (folder / 'manifest.json').write_text(json.dumps(data))

    def test_extract_thermal_zones_preserves_comments_and_strings(self):
        node = '''thermal-zones {
            /* { These braces are not nodes. } */
            cpu-thermal {
                description = "a } and an escaped \\"{\\"";
                // } This brace is not a node either.
                trips { critical { temperature = <125000>; }; };
            };
        };'''
        source = '/ {\n        ' + node + '\n        timer {};\n};\n'
        self.assertEqual(pr.extract_thermal_zones(source), node + '\n')
        for invalid in ('/ { timer {}; };', 'thermal-zones {', 'thermal-zones {}'):
            with self.subTest(source=invalid), self.assertRaises(ValueError):
                pr.extract_thermal_zones(invalid)

    @unittest.skipUnless(all(shutil.which(t) for t in ('cpp', 'dtc', 'fdtoverlay')), 'DT tools unavailable')
    def test_piano_tsens_overlay_resolves_sensors_and_gpu(self):
        record = pr.ROOT / 'build/release/source-manifest.json'
        if not record.is_file():
            self.skipTest('Prepared release kernel source is required')
        kernel = json.loads(record.read_text())
        source = Path(kernel['worktree'])
        if not source.is_dir():
            self.skipTest('Prepared release kernel source is required')
        includes, metadata = pr.prepare_dtb_includes(source, kernel['actual_commit'], self.base)
        soc = (source / 'arch/arm64/boot/dts/qcom/sm8750.dtsi').read_text()
        self.assertTrue((self.base / 'sm8750-thermal-zones.dtsi').read_text().endswith(
            pr.extract_thermal_zones(soc)))
        self.assertEqual(metadata['kernel_commit'], kernel['actual_commit'])
        shutil.copyfile(pr.ROOT / 'vendor/piano-linux/board.dtb', self.dtb)
        pr.apply_cpu_model_overlay(self.dtb, pr.ROOT / 'linux/dts/piano-battery.dtso', self.base, cpu_only=False)
        before = pr.read_fdt(self.dtb.read_bytes())['tree']
        pr.apply_cpu_model_overlay(self.dtb, pr.ROOT / 'linux/dts/piano-tsens.dtso', self.base,
                                   cpu_only=False, include_dirs=includes)
        after = pr.read_fdt(self.dtb.read_bytes())
        zones = {name: props for name, props in after['tree'].items()
                 if name.startswith('/thermal-zones/') and name.count('/') == 2
                 and name != '/thermal-zones/piano-skin'}
        expected = re.findall(r'thermal-sensors\s*=\s*<&(tsens\d+)\s+(\d+)>',
                              pr.extract_thermal_zones(soc))
        actual = []
        for props in zones.values():
            handle, sensor = struct.unpack('>II', props['thermal-sensors'])
            actual.append((after['phandles'][handle].rsplit('/', 1)[-1].split('@')[0], str(sensor)))
        self.assertCountEqual(actual, expected)
        gpu = '/soc/gpu@3d00000'
        self.assertEqual(after['tree'][gpu]['#cooling-cells'], struct.pack('>I', 2))
        maps = [props for name, props in after['tree'].items()
                if name.startswith('/thermal-zones/') and 'cooling-device' in props]
        self.assertEqual(len(maps), 17)
        gpu_maps = cpu_maps = 0
        for props in maps:
            handle, lower, upper = struct.unpack('>III', props['cooling-device'])
            self.assertEqual((lower, upper), (0xffffffff, 0xffffffff))
            device = after['phandles'][handle]
            if device == gpu:
                gpu_maps += 1
            else:
                self.assertIn(device, ('/cpus/cpu@0', '/cpus/cpu@10000'))
                cpu_maps += 1
                trip, = struct.unpack('>I', props['trip'])
                trip_path = after['phandles'][trip]
                self.assertEqual(after['tree'][trip_path]['temperature'], struct.pack('>I', 95000))
                self.assertEqual(after['tree'][trip_path]['hysteresis'], struct.pack('>I', 8000))
                self.assertEqual(after['tree'][trip_path]['type'], b'passive\0')
        self.assertEqual((gpu_maps, cpu_maps), (8, 9))
        for name, props in before.items():
            if name in ('/__symbols__', gpu):
                continue
            self.assertEqual(after['tree'][name], props, name)
        with self.assertRaisesRegex(ValueError, 'does not match'):
            pr.prepare_dtb_includes(source, '0' * 40, self.base)

    def test_unused_dynamic_pools_preserve_firmware_reservations(self):
        pool = {'compatible': b'shared-dma-pool\0', 'reusable': b'',
                'size': struct.pack('>Q', 64 * pr.MIB)}
        tree = {'/': {}, '/reserved-memory': {},
                '/reserved-memory/qseecom_region': dict(pool),
                '/reserved-memory/cnss_wlan_region': {
                    **pool, 'reg': struct.pack('>QQ', 0xf1800000, 32 * pr.MIB)},
                '/reserved-memory/secure_cdsp_region': {**pool, 'no-map': b''},
                '/reserved-memory/linux,cma': {**pool, 'linux,cma-default': b''}}
        self.dtb.write_bytes(pr.write_fdt({'tree': tree, 'reservations': [], 'boot_cpu': 0}))
        result = pr.normalize_mainline_bindings(self.dtb)
        after = pr.read_fdt(self.dtb.read_bytes())['tree']
        self.assertEqual(result['changes'], ['/reserved-memory/qseecom_region:status'])
        self.assertEqual(after['/reserved-memory/qseecom_region']['status'], b'disabled\0')
        for path, props in tree.items():
            if path != '/reserved-memory/qseecom_region':
                self.assertEqual(after[path], props, path)

    def test_fastrpc_heap_is_reserved_for_the_dsp(self):
        shutil.copyfile(pr.ROOT / 'vendor/piano-linux/board.dtb', self.dtb)
        path = '/reserved-memory/adsp_heap_region'
        before = pr.read_fdt(self.dtb.read_bytes())['tree']
        pr.normalize_mainline_bindings(self.dtb)
        after = pr.read_fdt(self.dtb.read_bytes())['tree']
        expected = dict(before[path])
        expected.pop('reusable', None)
        expected['no-map'] = b''
        self.assertEqual(after[path], expected)
        self.assertEqual(after['/reserved-memory/linux,cma'], before['/reserved-memory/linux,cma'])

    def test_folded_dt_normalizes_zero_bias_flags_and_empty_pci_placeholder(self):
        pci = '/soc/pcie@1c00000/pcie0_rp/cnss_pci0'
        tree = {'/': {}, '/pins': {},
                '/pins/zero': {'bias-disable': bytes(4)},
                '/pins/flag': {'bias-disable': b''},
                '/pins/other': {'bias-disable': struct.pack('>I', 1)},
                '/soc': {}, '/soc/pcie@1c00000': {},
                '/soc/pcie@1c00000/pcie0_rp': {'ranges': b''},
                pci: {'reg': b'', 'memory-region': struct.pack('>I', 1)},
                '/reserved-memory': {},
                '/reserved-memory/wifi': {'phandle': struct.pack('>I', 1),
                                          'reg': struct.pack('>QQ', 0x90000000, pr.MIB)}}
        self.dtb.write_bytes(pr.write_fdt({'tree': tree, 'reservations': [], 'boot_cpu': 0}))
        result = pr.normalize_mainline_bindings(self.dtb)
        after = pr.read_fdt(self.dtb.read_bytes())['tree']
        self.assertEqual(set(result['changes']), {'/pins/zero:bias-disable', pci + ':reg'})
        self.assertEqual(after['/pins/zero']['bias-disable'], b'')
        self.assertNotIn('reg', after[pci])
        self.assertEqual(after[pci]['memory-region'], tree[pci]['memory-region'])
        for path, props in tree.items():
            if path not in ('/pins/zero', pci):
                self.assertEqual(after[path], props, path)
        for address in (struct.pack('>5I', 0, 0, 0, 0, 0), struct.pack('>5I', 0x100, 0, 0, 0, 0)):
            tree[pci]['reg'] = address
            self.dtb.write_bytes(pr.write_fdt({'tree': tree, 'reservations': [], 'boot_cpu': 0}))
            pr.normalize_mainline_bindings(self.dtb)
            self.assertEqual(pr.read_fdt(self.dtb.read_bytes())['tree'][pci]['reg'], address)

    def test_folded_board_uses_linux_chosen_framebuffer_without_moving_memory(self):
        shutil.copyfile(pr.ROOT / 'vendor/piano-linux/board.dtb', self.dtb)
        before = pr.read_fdt(self.dtb.read_bytes())
        node, = (path for path, props in before['tree'].items()
                 if props.get('compatible') == b'simple-framebuffer\0')
        pr.normalize_mainline_bindings(self.dtb)
        after = pr.read_fdt(self.dtb.read_bytes())
        self.assertNotIn(node, after['tree'])
        self.assertEqual(after['tree']['/chosen' + node], before['tree'][node])
        for prop in ('#address-cells', '#size-cells'):
            self.assertEqual(after['tree']['/chosen'][prop], before['tree']['/'][prop])
        self.assertEqual(after['tree']['/chosen']['ranges'], b'')
        self.assertEqual(after['tree']['/reserved-memory/splash_region'],
                         before['tree']['/reserved-memory/splash_region'])
        self.assertEqual(after['reservations'], before['reservations'])
        self.assertEqual(pr.normalize_mainline_bindings(self.dtb)['changes'], [])

    def test_folded_board_keeps_adc_channels_without_requesting_protected_pin(self):
        shutil.copyfile(pr.ROOT / 'vendor/piano-linux/board.dtb', self.dtb)
        before = pr.read_fdt(self.dtb.read_bytes())['tree']
        spmi = '/soc/qcom,spmi@c42d000/'
        adc = spmi + 'qcom,pmk8550@0/vadc@9000'
        state = spmi + 'qcom,pmih010x@7/pinctrl@8800/charger1_therm/charger1_therm_default'
        protected, = struct.unpack('>I', before[state]['phandle'])
        original = [value for value, in struct.iter_unpack('>I', before[adc]['pinctrl-0'])]
        self.assertIn(protected, original)

        pr.normalize_mainline_bindings(self.dtb)
        after = pr.read_fdt(self.dtb.read_bytes())['tree']
        expected = [value for value in original if value != protected]
        self.assertEqual(after[adc], {**before[adc],
                                      'pinctrl-0': struct.pack(f'>{len(expected)}I', *expected)})
        self.assertEqual(after[state], before[state])
        for path in before:
            if path.startswith(adc + '/'):
                self.assertEqual(after[path], before[path], path)

    def test_panel_can_release_both_bias_supplies_after_boot(self):
        shutil.copyfile(pr.ROOT / 'vendor/piano-linux/board.dtb', self.dtb)
        pr.normalize_mainline_bindings(self.dtb)
        tree = pr.read_fdt(self.dtb.read_bytes())['tree']
        panel = tree['/soc/display-subsystem@ae00000/dsi@ae94000/panel@0']
        backlight = tree['/soc/qcom,qupv3_i2c_geni_se@9c0000/i2c@98c000/backlight@11']
        for name, supply in (('avdd', 'vddpos-supply'), ('avee', 'vddneg-supply')):
            rail = tree['/panel-' + name + '-ml']
            self.assertEqual(panel[name + '-supply'], rail['phandle'])
            self.assertIn('regulator-boot-on', rail)
            self.assertNotIn('regulator-always-on', rail)
            self.assertNotIn(supply, backlight)

    def test_custom_backlight_supply_preserves_both_bias_connections(self):
        board = pr.read_fdt((pr.ROOT / 'vendor/piano-linux/board.dtb').read_bytes())
        tree = board['tree']
        backlight = '/soc/qcom,qupv3_i2c_geni_se@9c0000/i2c@98c000/backlight@11'
        handle = struct.pack('>I', max(int.from_bytes(p['phandle'], 'big') for p in tree.values()
                                      if 'phandle' in p) + 1)
        tree['/backlight-vddneg'] = {'compatible': b'regulator-fixed\0', 'phandle': handle,
                                     'regulator-name': b'backlight_vddneg\0',
                                     'regulator-min-microvolt': struct.pack('>I', 5800000),
                                     'regulator-max-microvolt': struct.pack('>I', 5800000)}
        tree[backlight]['vddneg-supply'] = handle
        self.dtb.write_bytes(pr.write_fdt(board))

        pr.normalize_mainline_bindings(self.dtb)
        after = pr.read_fdt(self.dtb.read_bytes())['tree']
        for node in (backlight, '/panel-avdd-ml', '/panel-avee-ml'):
            self.assertEqual(after[node], tree[node], node)

    def test_folded_board_keeps_ap_power_suppliers_and_disables_unbound_clients(self):
        shutil.copyfile(pr.ROOT / 'vendor/piano-linux/board.dtb', self.dtb)
        before = pr.read_fdt(self.dtb.read_bytes())['tree']
        rsc = '/soc/rsc@16500000'
        ss3 = '/soc/psci/cluster-pd2'
        port = '/soc/pcie@1c00000/pcie0_rp'
        wlan = port + '/wifi@0'

        pr.normalize_mainline_bindings(self.dtb)
        after = pr.read_fdt(self.dtb.read_bytes())['tree']
        self.assertEqual(after[rsc], {**before[rsc], 'power-domains': after[ss3]['phandle']})
        self.assertEqual(after[ss3], before[ss3])
        expected_port = before[port].copy()
        wake_gpio = expected_port.pop('wake-gpios')
        self.assertEqual(wake_gpio, before['/soc/pinctrl@f100000']['phandle'] + struct.pack('>II', 104, 1))
        self.assertEqual(after[port], expected_port)
        self.assertEqual(after[wlan], {**before[wlan], 'wake-gpios': wake_gpio})

        disabled = (
            '/soc/rpmhpd-hold-ml',
            '/soc/cluster-device0', '/soc/cluster-device1', '/soc/cluster-device2',
            '/soc/qcom,cnss-peach@b0000000', '/soc/qcedev@1de0000',
            '/soc/qcom,dcvs', '/soc/qcom,ddr-cdev',
            '/soc/remoteproc-soccp@a3380000', '/soc/remoteproc-spss@1880000',
            '/soc/kgsl-smmu@3da0000', '/soc/qcom,gdsc@adf134c',
            '/soc/clock-controller@1760000', '/soc/clock-controller@3d90000',
            '/soc/clock-controller@aaf0000', '/soc/clock-controller@abf0000',
            '/soc/clock-controller@ade0000', '/soc/clock-controller@af00000',
            '/soc/qcom,cc-debug', '/soc/qcom,gmu@3d37000',
            '/soc/qcom,gdsc@abf8034', '/soc/qcom,gdsc@abf8068',
            '/soc/qcom,gdsc@adf00c8', '/soc/qcom,gdsc@adf017c',
            '/soc/qcom,gdsc@adf1004', '/soc/qcom,gdsc@adf1084',
            '/soc/qcom,gdsc@adf10ec',
            '/soc/interconnect@7e40000', '/soc/interconnect@7400000', '/soc/interconnect@7420000',
            '/soc/qcom,qupv3_1_geni_se@ac0000/i2c@a8c000',
            '/soc/qcom,qupv3_2_geni_se@8c0000/i2c@888000',
        )
        for node in disabled:
            self.assertEqual(after[node], {**before[node], 'status': b'disabled\0'}, node)

        for node in (rsc + '/power-controller-ml', '/soc/interconnect@1',
                     '/soc/interconnect@24100000',
                     '/soc/iommu@3da0000', '/soc/gmu@3d6c000',
                     '/soc/clock-controller-ml@1760000', '/soc/clock-controller-ml@3d90000',
                     '/soc/clock-controller-ml@aaf0000', '/soc/clock-controller-ml@ade0000',
                     '/soc/clock-controller-ml@af00000'):
            self.assertEqual(after[node], before[node], node)
        self.assertEqual(pr.normalize_mainline_bindings(self.dtb)['changes'], [])

    def test_folded_dt_keeps_legacy_camera_domains_if_replacement_is_unavailable(self):
        legacy = '/soc/qcom,gdsc@adf1004'
        replacement = '/soc/clock-controller-ml@ade0000'
        tree = {'/': {}, '/soc': {}, legacy: {'compatible': b'qcom,gdsc\0'}}
        for substitute in ({}, {replacement: {'status': b'disabled\0'}}):
            with self.subTest(substitute=substitute):
                nodes = {**tree, **substitute}
                self.dtb.write_bytes(pr.write_fdt({'tree': nodes, 'reservations': [], 'boot_cpu': 0}))
                self.assertEqual(pr.normalize_mainline_bindings(self.dtb)['changes'], [])
                self.assertEqual(pr.read_fdt(self.dtb.read_bytes())['tree'], nodes)

    def test_folded_board_keeps_an_explicit_wlan_wake_gpio(self):
        port = '/soc/pcie@1c00000/pcie0_rp'
        wlan = port + '/wifi@0'
        parsed = pr.read_fdt((pr.ROOT / 'vendor/piano-linux/board.dtb').read_bytes())
        tree = parsed['tree']
        tlmm = tree['/soc/pinctrl@f100000']['phandle']
        tree[wlan]['wake-gpios'] = tlmm + struct.pack('>II', 105, 1)
        self.dtb.write_bytes(pr.write_fdt(parsed))
        pr.normalize_mainline_bindings(self.dtb)
        after = pr.read_fdt(self.dtb.read_bytes())['tree']
        self.assertEqual(after[port], tree[port])
        self.assertEqual(after[wlan], tree[wlan])

    def test_llcc_rebind_matches_stock_resources_and_preserves_references(self):
        old = '/soc/cache-controller@24800000'
        new = '/soc/system-cache-controller@24800000'
        perfmon = old + '/llcc_perfmon'
        heuristics = old + '/scid_heuristics'
        clock = '/soc/clock-controller@c2a0000'
        reg = struct.pack('>12I', 0x24800000, 0x200000, 0x25800000, 0x200000,
                          0x24c00000, 0x200000, 0x25c00000, 0x200000,
                          0x26800000, 0x200000, 0x26c00000, 0x200000)
        irq = struct.pack('>III', 0, 266, 4)
        tree = {'/': {}, '/soc': {
                    '#address-cells': struct.pack('>I', 1),
                    '#size-cells': struct.pack('>I', 1)},
                '/aliases': {}, clock: {'phandle': struct.pack('>I', 3)},
                old: {'compatible': b'qcom,sun-llcc\0', 'reg': reg,
                      'reg-names': b'llcc0_base\0llcc1_base\0llcc2_base\0llcc3_base\0'
                                   b'llcc_broadcast_or_base\0llcc_broadcast_and_base\0',
                      'interrupts': irq, 'cap-based-alloc-and-pwr-collapse': b''},
                perfmon: {'compatible': b'qcom,llcc-perfmon\0',
                          'clocks': struct.pack('>II', 3, 0)},
                heuristics: {'compatible': b'qcom,scid-heuristics\0'}}

        for path, prop, value in ((perfmon, 'phandle', struct.pack('>I', 5)),
                                  ('/aliases', 'llcc', old.encode() + b'\0'),
                                  (old, 'interrupts', struct.pack('>III', 0, 265, 4))):
            with self.subTest(path=path, prop=prop):
                altered = {node: dict(props) for node, props in tree.items()}
                altered[path][prop] = value
                self.dtb.write_bytes(pr.write_fdt({'tree': altered, 'reservations': [], 'boot_cpu': 0}))
                self.assertEqual(pr.normalize_mainline_bindings(self.dtb)['changes'], [])
                self.assertEqual(pr.read_fdt(self.dtb.read_bytes())['tree'], altered)

        self.dtb.write_bytes(pr.write_fdt({'tree': tree, 'reservations': [], 'boot_cpu': 0}))
        self.assertEqual(pr.normalize_mainline_bindings(self.dtb)['changes'], [new + ':compatible'])
        after = pr.read_fdt(self.dtb.read_bytes())['tree']
        self.assertEqual(after.pop(new), {'compatible': b'qcom,sm8750-llcc\0', 'reg': reg,
                                        'reg-names': b'llcc0_base\0llcc1_base\0llcc2_base\0llcc3_base\0'
                                                     b'llcc_broadcast_base\0llcc_broadcast_and_base\0',
                                        'interrupts': irq})
        self.assertEqual(after, {node: props for node, props in tree.items()
                                 if node not in (old, perfmon, heuristics)})
        self.assertEqual(pr.normalize_mainline_bindings(self.dtb)['changes'], [])

    def test_rpmh_stats_keeps_qmp_and_the_board_register_window(self):
        node = '/soc/ram@c3f0000'
        props = {'compatible': b'qcom,rpmh-stats-v4\0',
                 'reg': struct.pack('>II', 0x0c3f0000, 0x400),
                 'qcom,qmp': struct.pack('>I', 1),
                 'ss-name': b'apss\0'}
        tree = {'/': {}, '/soc': {}, node: props}
        self.dtb.write_bytes(pr.write_fdt({'tree': tree, 'reservations': [], 'boot_cpu': 0}))
        pr.normalize_mainline_bindings(self.dtb)
        actual = pr.read_fdt(self.dtb.read_bytes())['tree'][node]
        self.assertEqual(actual, {'compatible': b'qcom,rpmh-stats\0',
                                  'reg': props['reg'], 'qcom,qmp': props['qcom,qmp']})

        props['reg'] = struct.pack('>II', 0x0c3f0000, 0x200)
        self.dtb.write_bytes(pr.write_fdt({'tree': tree, 'reservations': [], 'boot_cpu': 0}))
        pr.normalize_mainline_bindings(self.dtb)
        self.assertEqual(pr.read_fdt(self.dtb.read_bytes())['tree'][node], props)

    def test_component_hash_cannot_override_manifest(self):
        with self.assertRaisesRegex(ValueError, 'disagrees'):
            pr.component(self.uefi, pr.record(self.uefi.parent / 'manifest.json'), '0' * 64, 'uefi')
        self.uefi.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'mismatch'):
            pr.package(self.args)
        self.assertFalse(self.args.output.exists())

    def test_release_and_root_policy_must_match(self):
        for change, reason in (({'kernel_release': 'other'}, 'release mismatch'),
                               ({'root_policy': 'PARTUUID=old-test-machine'}, 'selector mismatch'),
                               ({'command_line': 'piano.root=ram'}, 'another root'),
                               ({'source_clean': False}, 'clean build')):
            with self.subTest(change=change):
                meta = {'kernel_release': '6.6-fixture', 'root_policy': 'LABEL=PIANOROOT',
                        'command_line': 'rdinit=/pianoinit piano.root=LABEL=PIANOROOT console=tty0',
                        'image': {'sha256': pr.sha(self.kernel / 'Image')}}
                meta.update(change)
                self.write_manifest(self.kernel, meta)
                with self.assertRaisesRegex(ValueError, reason):
                    pr.package(self.args)

    def test_nonempty_identity_detected_without_reading_credentials(self):
        for name in ('etc/machine-id', 'root/.ssh/custom-key', 'etc/ssh/ssh_host_ed25519_key'):
            with self.subTest(name=name):
                p = self.root / name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b'NOT A CREDENTIAL; FIXTURE')
                with patch.object(Path, 'read_bytes', side_effect=AssertionError('Do not read credentials')):
                    with self.assertRaisesRegex(ValueError, 'identity/SSH'):
                        pr.scan_root(self.root, '6.6-fixture')
                p.unlink()

    def test_guest_absolute_links_and_empty_machine_id_alias(self):
        (self.root / 'var/lib/dbus').mkdir(parents=True)
        (self.root / 'var/lib/dbus/machine-id').symlink_to('/etc/machine-id')
        (self.root / 'bin').symlink_to('/usr/bin')
        (self.root / 'usr/bin').mkdir(parents=True)
        (self.root / 'usr/lib').mkdir(parents=True)
        optional = self.root / 'usr/lib/libopenvr_api.so'
        optional.symlink_to('/opt/steamvr/bin/linuxarm64/libopenvr_api.so')
        (self.root / 'boot').mkdir()
        (self.root / 'boot/efi').symlink_to('../efi')
        pr.scan_root(self.root, '6.6-fixture')
        self.assertEqual(os.readlink(optional), '/opt/steamvr/bin/linuxarm64/libopenvr_api.so')

    def test_usr_module_fallback_resolves_inside_guest(self):
        (self.root / 'opt').mkdir()
        shutil.move(self.root / 'lib', self.root / 'opt/lib')
        (self.root / 'usr').symlink_to('/opt')
        pr.scan_root(self.root, '6.6-fixture')

    def test_runtime_contents_escape_and_host_hardlinks_refused(self):
        runtime = self.root / 'proc/version'
        runtime.write_text('FIXTURE')
        with self.assertRaisesRegex(ValueError, 'Runtime tree'):
            pr.scan_root(self.root, '6.6-fixture')
        runtime.unlink()
        link = self.root / 'etc/escape'
        link.symlink_to('../../outside')
        with self.assertRaisesRegex(ValueError, 'escapes rootfs'):
            pr.scan_root(self.root, '6.6-fixture')
        link.unlink()
        outside = self.base / 'outside'
        outside.write_text('FIXTURE')
        os.link(outside, link)
        with self.assertRaisesRegex(ValueError, 'Hardlink outside'):
            pr.scan_root(self.root, '6.6-fixture')

    def test_old_modules_can_coexist_but_selected_release_is_required(self):
        (self.root / 'lib/modules/old').mkdir()
        pr.scan_root(self.root, '6.6-fixture')
        (self.root / 'lib/modules/6.6-fixture').rmdir()
        with self.assertRaisesRegex(ValueError, 'modules/release'):
            pr.scan_root(self.root, '6.6-fixture')

    def test_missing_tools_fail_before_creating_output(self):
        with patch.object(pr.shutil, 'which', return_value=None):
            with self.assertRaisesRegex(ValueError, 'Missing host tools'):
                pr.package(self.args)
        self.assertFalse(self.args.output.exists())

    def test_stub_requires_arm64_efi(self):
        for path in (self.stub,):
            original = path.read_bytes()
            for malformed in (b'NOT AN EFI APPLICATION',
                              original[:132] + struct.pack('<H', 0x8664) + original[134:]):
                with self.subTest(path=path.name, header=malformed[:2]):
                    path.write_bytes(malformed)
                    with self.assertRaises(ValueError):
                        pr.package(self.args)
                    self.assertFalse(self.args.output.exists())
            path.write_bytes(original)
            path.unlink()
            with self.assertRaisesRegex(ValueError, 'regular EFI application'):
                pr.package(self.args)
            self.assertFalse(self.args.output.exists())
            path.write_bytes(original)

    def test_missing_ukify_is_reported_before_output(self):
        self.args.boot_layout = 'uki'
        self.args.ukify = self.base / 'missing-ukify'
        with self.assertRaisesRegex(ValueError, 'systemd-ukify'):
            pr.package(self.args)
        self.assertFalse(self.args.output.exists())

    def use_systemd_tools(self):
        self.args.boot_layout = 'uki'
        roots = (Path('/'), pr.ROOT / 'build/gsd/builder/rootfs')
        candidates = [(root / 'usr/lib/systemd/ukify',
                       root / 'usr/lib/systemd/boot/efi/linuxaa64.efi.stub') for root in roots]
        candidates += [(Path('/usr/lib/systemd/ukify'), stub)
                       for stub in (pr.ROOT / 'build/source-cache/efi-stub').glob('*.efi.stub')]
        for tool, stub in candidates:
            if tool.is_file() and stub.is_file():
                try:
                    import pefile
                except ImportError:
                    self.skipTest('systemd ukify needs python-pefile')
                self.args.ukify = tool
                shutil.copyfile(stub, self.stub)
                return
        self.skipTest('ARM64 systemd stub and ukify are required')

    @unittest.skipUnless(all(shutil.which(t) for t in ('mkfs.vfat', 'mmd', 'mcopy')), 'FAT tools unavailable')
    def test_real_default_bls_entry_uses_separate_kernel_initrd_and_dtb(self):
        self.use_systemd_tools()
        self.args.boot_layout = 'bls'
        self.args.ukify = self.base / 'not-required'
        self.args.esp_only = True
        self.args.esp_size_mib = 512
        result = pr.package(self.args)
        self.assertEqual(result['boot_layout'], 'bls')
        self.assertIsNone(result['uki'])
        base = '/linux/6.6-fixture/'
        for target, source in (('linux', self.kernel / 'Image'),
                               ('initrd', self.initrd), ('board.dtb', self.dtb)):
            readback = self.base / ('bls-' + target)
            pr.run(['mcopy', '-i', self.args.output / 'esp.img', '::' + base + target, readback])
            self.assertEqual(readback.read_bytes(), source.read_bytes())
        entry = self.base / 'entry.conf'
        pr.run(['mcopy', '-i', self.args.output / 'esp.img',
                '::/loader/entries/linux-6.6-fixture.conf', entry])
        self.assertIn('linux ' + base + 'linux\n', entry.read_text())
        self.assertIn('initrd ' + base + 'initrd\n', entry.read_text())
        self.assertIn('devicetree ' + base + 'board.dtb\n', entry.read_text())
        config = self.base / 'loader.conf'
        pr.run(['mcopy', '-i', self.args.output / 'esp.img', '::/loader/loader.conf', config])
        self.assertIn('timeout 3\n', config.read_text())
        self.assertFalse(any(path.startswith('/EFI/Linux/') for path in result['esp_files']))

    @unittest.skipUnless(all(shutil.which(t) for t in ('mkfs.vfat', 'mmd', 'mcopy', 'bootctl')),
                         'FAT and systemd-boot tools unavailable')
    def test_installed_distribution_entry_takes_priority_over_initial_image(self):
        self.use_systemd_tools()
        self.args.esp_only = True
        self.args.esp_size_mib = 512
        upgraded = 'linux-6.7-fixture.conf'
        for layout, suffix in (('bls', 'conf'), ('uki', 'efi')):
            with self.subTest(layout=layout):
                bootctl = ['bootctl']
                if layout == 'uki' and platform.machine() not in ('aarch64', 'arm64'):
                    # bootctl only enumerates UKIs matching its own architecture.
                    arm_root = pr.ROOT / 'build/distros/package-arch'
                    arm_bootctl = arm_root / 'usr/bin/bootctl'
                    emulator = shutil.which('qemu-aarch64-static')
                    if not emulator or not arm_bootctl.is_file():
                        self.skipTest('ARM64 bootctl required to enumerate an ARM64 UKI')
                    bootctl = [emulator, '-L', arm_root, arm_bootctl]
                root = self.base / layout
                esp = root / 'esp'
                esp.mkdir(parents=True)
                self.args.output = root / 'bundle'
                self.args.boot_layout = layout
                pr.package(self.args)
                pr.run(['mcopy', '-s', '-i', self.args.output / 'esp.img', '::*', esp])
                initial = f'linux-6.6-fixture.{suffix}'
                command = [*bootctl, '--root', root, '--no-pager', '--json=short', 'list']
                env = dict(os.environ, SYSTEMD_ESP_PATH='/esp', SYSTEMD_XBOOTLDR_PATH='/esp')

                def entries():
                    return json.loads(pr.run(command, env=env).stdout)

                self.assertEqual([entry['id'] for entry in entries() if entry['isDefault']], [initial])
                kernel = esp / 'linux/6.7-fixture/linux'
                kernel.parent.mkdir(parents=True)
                shutil.copyfile(self.kernel / 'Image', kernel)
                entry = esp / 'loader/entries' / upgraded
                entry.parent.mkdir(exist_ok=True)
                # An installed distro's ID may sort after the shared image's title.
                entry.write_text('title SteamOS\nsort-key steamos\nversion 6.7-fixture\n'
                                 'linux /linux/6.7-fixture/linux\n')
                actual = entries()
                self.assertEqual([entry['id'] for entry in actual if entry['isDefault']], [upgraded])
                self.assertIn(initial, {entry['id'] for entry in actual})

    @unittest.skipUnless(all(shutil.which(t) for t in ('mkfs.vfat', 'mmd', 'mcopy')), 'FAT tools unavailable')
    def test_real_esp_boot_chain_defaults_overrides_and_root_unchanged(self):
        self.use_systemd_tools()
        default_stub = self.root / 'usr/lib/systemd/boot/efi/linuxaa64.efi.stub'
        default_stub.parent.mkdir(parents=True)
        shutil.copyfile(self.stub, default_stub)
        self.args.esp_only = True
        self.args.esp_size_mib = 512
        # Even explicit root export options must not rebuild a root in this mode.
        self.args.root_size_mib = 64
        self.args.root_archive = True
        before = {p.relative_to(self.root).as_posix(): (p.stat().st_size, pr.sha(p))
                  for p in self.root.rglob('*') if p.is_file()}
        for overrides in (False, True):
            with self.subTest(overrides=overrides):
                self.args.output = self.base / ('bundle-override' if overrides else 'bundle-default')
                if overrides:
                    self.args.stub = self.stub
                else:
                    self.args.stub = None
                with patch.object(pr, 'archive_root', side_effect=AssertionError('ESP must not archive root')), \
                     patch.object(pr, 'ext4', side_effect=AssertionError('ESP must not rebuild root')):
                    result = pr.package(self.args)
                self.assertEqual(set(result['files']), {'PianoUEFI-product.img', 'esp.img'})
                self.assertIsNone(result['partitions']['root']['capacity_bytes'])
                self.assertIsNone(result['metadata']['archive'])
                self.assertIsNone(result['metadata']['ext4'])
                self.assertEqual(result['esp_files'], [
                    '/EFI/Linux/linux-6.6-fixture.efi',
                    '/EFI/systemd/systemd-bootaa64.efi', '/EFI/BOOT/BOOTAA64.EFI',
                    '/loader/loader.conf'])
                readback = self.base / 'fat-readback.efi'
                pr.run(['mcopy', '-i', self.args.output / 'esp.img', '::/EFI/Linux/linux-6.6-fixture.efi', readback])
                sections = {'.linux': (self.kernel / 'Image').read_bytes(),
                            '.initrd': self.initrd.read_bytes(), '.dtb': self.dtb.read_bytes(),
                            '.cmdline': b'rdinit=/pianoinit piano.root=LABEL=PIANOROOT console=tty0',
                            '.uname': b'6.6-fixture', '.osrel': b'PRETTY_NAME="Linux"\n'}
                self.assertEqual(pr.verify_uki(readback, sections), result['uki']['sections'])
                if not overrides:
                    # Increase the file size without changing its PE sections.
                    os.truncate(readback, LOAD_LIMIT)
                    with self.assertRaisesRegex(ValueError, 'outside SimpleInit load bounds'):
                        pr.image_info(readback, kernel=False)
                    self.assertEqual(pr.verify_uki(readback, sections), result['uki']['sections'])
                readback.unlink()
                self.assertFalse((self.args.output / '.incomplete').exists())
                self.assertTrue((self.args.output / 'SHA256SUMS').is_file())
        self.assertEqual(before, {p.relative_to(self.root).as_posix(): (p.stat().st_size, pr.sha(p))
                                 for p in self.root.rglob('*') if p.is_file()})
        self.assertEqual(pr.sha(self.base / 'bundle-default/esp.img'),
                         pr.sha(self.base / 'bundle-override/esp.img'))

    @unittest.skipUnless(all(shutil.which(t) for t in ('mkfs.vfat', 'mmd', 'mcopy')), 'FAT tools unavailable')
    def test_corrupt_efi_readback_cannot_complete_esp(self):
        self.use_systemd_tools()
        self.args.esp_only = True
        actual_run = pr.run

        def corrupt_readback(argv, **kwargs):
            result = actual_run(argv, **kwargs)
            if str(argv[0]) == 'mcopy' and str(argv[-2]) == '::/EFI/Linux/linux-6.6-fixture.efi':
                Path(argv[-1]).write_bytes(b'CORRUPT FIXTURE')
            return result

        with patch.object(pr, 'run', side_effect=corrupt_readback):
            with self.assertRaisesRegex(ValueError, 'ESP file readback differs: linux-6.6-fixture.efi'):
                pr.package(self.args)
        self.assertTrue((self.args.output / '.incomplete').is_file())
        self.assertFalse((self.args.output / 'manifest.json').exists())
        self.assertFalse((self.args.output / 'SHA256SUMS').exists())

    def test_cross_manifest_kernel_binding_refused(self):
        self.write_manifest(self.initrd.parent, {'kernel_release': '6.6-fixture', 'initramfs_sha256': pr.sha(self.initrd),
                                               'kernel_manifest_sha256': '0' * 64})
        with self.assertRaisesRegex(ValueError, 'another kernel manifest'):
            pr.package(self.args)
        self.assertFalse(self.args.output.exists())

    def test_external_failure_never_marks_package_complete(self):
        with patch.object(pr.shutil, 'which', return_value='/fixture/tool'), \
             patch.object(pr, 'run', side_effect=subprocess.CalledProcessError(1, ['fixture-tool'])):
            with self.assertRaises(subprocess.CalledProcessError):
                pr.package(self.args)
        self.assertTrue((self.args.output / '.incomplete').is_file())
        self.assertFalse((self.args.output / 'manifest.json').exists())
        self.assertFalse((self.args.output / 'SHA256SUMS').exists())

    @unittest.skipUnless(shutil.which('tar') and shutil.which('zstd'), 'tar/zstd unavailable')
    def test_real_archive_preserves_numeric_owner_mode_and_link(self):
        source = self.root / 'etc/os-release'
        source.chmod(0o640)
        (self.root / 'etc/release-link').symlink_to('os-release')
        target = self.base / 'root.tar.zst'
        pr.archive_root(self.root, target, 100)
        import tarfile
        tar = subprocess.check_output(['zstd', '-q', '-d', '-c', target])
        import io
        with tarfile.open(fileobj=io.BytesIO(tar)) as archive:
            member = archive.getmember('./etc/os-release')
            self.assertEqual((member.uid, member.gid, member.mode, member.mtime), (source.stat().st_uid, source.stat().st_gid, 0o640, 100))
            self.assertEqual(archive.getmember('./etc/release-link').linkname, 'os-release')

    @unittest.skipUnless(shutil.which('mke2fs') and shutil.which('debugfs'), 'ext4 tools unavailable')
    def test_real_ext4_owner_modes_epoch_and_xattr(self):
        path = self.root / 'etc/os-release'
        path.chmod(0o640)
        try:
            os.setxattr(path, 'user.fixture', b'fixture metadata')
            acl = struct.pack('<I', 2) + b''.join(struct.pack('<HHI', tag, perm, uid) for tag, perm, uid in
                  ((1, 6, 0xffffffff), (2, 4, 1001), (4, 0, 0xffffffff), (16, 4, 0xffffffff), (32, 0, 0xffffffff)))
            os.setxattr(path, 'system.posix_acl_access', acl)
        except OSError:
            pass
        self.root.chmod(0o700)
        work = self.base / 'work'
        work.mkdir()
        target = self.base / 'root.ext4.img'
        pr.ext4(self.root, target, 64, 'PIANOROOT', 100, pr.scan_root(self.root, '6.6-fixture'), work)
        self.assertEqual(target.stat().st_size, 64 * pr.MIB)
        superblock = pr.run(['debugfs', '-R', 'stats', target]).stdout
        self.assertIn('PIANOROOT', superblock)


if __name__ == '__main__':
    unittest.main()
