#!/usr/bin/env python3
"""Build an offline Piano bundle with real FAT/ext4 tools; never access a device."""
import argparse
from collections import Counter
import gzip
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile

from make_kernel_initramfs import inspect_newc
from build_piano_ram_bootstrap import guest_resolve
from prepare_boot_files import fdt_info, image_info, initramfs_info
from compose_piano_dtb import read_fdt, write_fdt

ROOT = Path(__file__).resolve().parents[1]
MIB = 1024 * 1024
CLOCK_EPOCH = 'usr/lib/clock-epoch'


def normalize_boot_framebuffer(tree):
    """Put the folded boot framebuffer where Linux expects the handoff."""
    root_framebuffers = []
    for path, props in tree.items():
        if b'simple-framebuffer' not in props.get('compatible', b'').split(b'\0'):
            continue
        if path.startswith('/chosen/') and path.count('/') == 2:
            return []
        if (path.startswith('/framebuffer@') and path.count('/') == 1 and
                props.get('status', b'okay\0') in (b'ok\0', b'okay\0')):
            root_framebuffers.append(path)
    if len(root_framebuffers) != 1:
        return []

    path = root_framebuffers[0]
    target = '/chosen' + path
    if target in tree or any(node.startswith(path + '/') for node in tree):
        return []
    address_cells = tree['/'].get('#address-cells', struct.pack('>I', 2))
    size_cells = tree['/'].get('#size-cells', struct.pack('>I', 1))
    if len(address_cells) != 4 or len(size_cells) != 4:
        return []
    address_count, size_count = (int.from_bytes(cells, 'big')
                                 for cells in (address_cells, size_cells))
    reg = tree[path].get('reg', b'')
    if address_count not in (1, 2) or size_count not in (1, 2):
        return []
    if len(reg) != 4 * (address_count + size_count) or not any(reg[4 * address_count:]):
        return []
    chosen = tree.get('/chosen', {})
    bus_props = {'#address-cells': address_cells, '#size-cells': size_cells, 'ranges': b''}
    if any(chosen.get(name, value) != value for name, value in bus_props.items()):
        return []

    # The /chosen simplefb registration also suppresses the matching EFI
    # sysfb instance. Keep the original framebuffer memory and properties.
    tree['/chosen'] = chosen
    chosen.update(bus_props)
    tree[target] = tree.pop(path)
    old, new = path.encode(), target.encode()
    for table in ('/__symbols__', '/aliases'):
        for name, value in tree.get(table, {}).items():
            if value == old + b'\0':
                tree[table][name] = new + b'\0'
    for name in ('stdout-path', 'linux,stdout-path'):
        value = chosen.get(name, b'')
        if value == old + b'\0' or value.startswith(old + b':'):
            chosen[name] = new + value[len(old):]
    return [path + ' -> ' + target]


def preserve_charger_thermistor_pin(tree):
    spmi = '/soc/qcom,spmi@c42d000/'
    adc = spmi + 'qcom,pmk8550@0/vadc@9000'
    gpio = spmi + 'qcom,pmih010x@7/pinctrl@8800'
    pin = tree.get(gpio + '/charger1_therm/charger1_therm_default', {})
    phandle = pin.get('phandle', b'')
    adc_props = tree.get(adc, {})
    states = adc_props.get('pinctrl-0', b'')
    if (pin.get('pins') != b'gpio12\0' or pin.get('bias-high-impedance') != b'' or
            len(phandle) != 4 or len(states) < 8 or len(states) % 4 or
            adc_props.get('compatible') != b'qcom,spmi-adc5-gen3\0' or
            adc_props.get('pinctrl-names') != b'default\0'):
        return []
    cells = [states[i:i + 4] for i in range(0, len(states), 4)]
    if cells.count(phandle) != 1:
        return []

    # The PMIC arbiter permits observation of GPIO12 but rejects AP writes.
    # Keep its firmware configuration and apply the other thermistor states.
    cells.remove(phandle)
    adc_props['pinctrl-0'] = b''.join(cells)
    return [adc + ':pinctrl-0']


def normalize_llcc(tree):
    """Fit the Piano stock LLCC resources to the SM8750 mainline binding."""
    path = '/soc/cache-controller@24800000'
    target = '/soc/system-cache-controller@24800000'
    props = tree.get(path, {})
    if props.get('compatible') != b'qcom,sun-llcc\0' or target in tree:
        return []

    soc = tree['/soc']
    if any(soc.get(key) != struct.pack('>I', 1) for key in ('#address-cells', '#size-cells')):
        return []
    reg = struct.pack('>12I', 0x24800000, 0x200000, 0x25800000, 0x200000,
                      0x24c00000, 0x200000, 0x25c00000, 0x200000,
                      0x26800000, 0x200000, 0x26c00000, 0x200000)
    names = (b'llcc0_base\0llcc1_base\0llcc2_base\0llcc3_base\0'
             b'llcc_broadcast_or_base\0llcc_broadcast_and_base\0')
    expected = {'compatible': b'qcom,sun-llcc\0', 'reg': reg, 'reg-names': names,
                'interrupts': struct.pack('>III', 0, 266, 4),
                'cap-based-alloc-and-pwr-collapse': b''}
    if props != expected:
        return []

    children = {
        path + '/llcc_perfmon': b'qcom,llcc-perfmon\0',
        path + '/scid_heuristics': b'qcom,scid-heuristics\0',
    }
    if {node for node in tree if node.startswith(path + '/')} != children.keys():
        return []
    if any(tree[node].get('compatible') != compatible or
           {'phandle', 'linux,phandle'} & tree[node].keys()
           for node, compatible in children.items()):
        return []
    # Removing the downstream monitor and heuristic nodes must leave no DT references.
    if any(path.encode() + suffix in prop for node, node_props in tree.items()
           if node not in children and node != path for prop in node_props.values()
           for suffix in (b'\0', b'/', b':')):
        return []

    del tree[path]
    for node in children:
        del tree[node]
    tree[target] = {'compatible': b'qcom,sm8750-llcc\0', 'reg': reg,
                    'reg-names': names.replace(b'_or_base\0', b'_base\0'),
                    'interrupts': props['interrupts']}
    return [target + ':compatible']


def normalize_panel_bias(tree):
    panel = tree.get('/soc/display-subsystem@ae00000/dsi@ae94000/panel@0', {})
    backlight_path = '/soc/qcom,qupv3_i2c_geni_se@9c0000/i2c@98c000/backlight@11'
    backlight = tree.get(backlight_path, {})
    tlmm = tree.get('/soc/pinctrl@f100000', {}).get('phandle', b'')
    if (len(tlmm) != 4 or b'novatek,nt36532' not in panel.get('compatible', b'').split(b'\0') or
            backlight.get('compatible') != b'kinetic,ktz8866\0' or 'phandle' not in backlight or
            panel.get('backlight') != backlight.get('phandle')):
        return []

    # VSP and VSN power the LCD. Preserve boards with separate backlight supplies.
    has_bias_supplies = 'vddpos-supply' in backlight or 'vddneg-supply' in backlight
    rails = []
    for name, gpio, supply in (('avdd', 117, 'vddpos-supply'), ('avee', 118, 'vddneg-supply')):
        path = '/panel-' + name + '-ml'
        rail = tree.get(path, {})
        handle = rail.get('phandle', b'')
        if (len(handle) != 4 or panel.get(name + '-supply') != handle or
                rail.get('compatible') != b'regulator-fixed\0' or
                rail.get('enable-active-high') != b'' or
                rail.get('gpios') != tlmm + struct.pack('>II', gpio, 0) or
                (has_bias_supplies and backlight.get(supply) != handle)):
            return []
        rails.append((path, rail, supply))

    changes = []
    for path, rail, supply in rails:
        if 'regulator-always-on' in rail:
            del rail['regulator-always-on']
            changes.append(path + ':regulator-always-on')
        if 'startup-delay-us' not in rail and 'regulator-enable-ramp-delay' not in rail:
            rail['startup-delay-us'] = struct.pack('>I', 233)
            changes.append(path + ':startup-delay-us')
        if has_bias_supplies:
            del backlight[supply]
            changes.append(backlight_path + ':' + supply)
    return changes


def normalize_mainline_bindings(board):
    """Adapt the folded Android DT to the active Linux bindings."""
    parsed = read_fdt(board.read_bytes())
    tree = parsed['tree']
    changes = normalize_boot_framebuffer(tree)
    changes.extend(preserve_charger_thermistor_pin(tree))
    changes.extend(normalize_llcc(tree))
    changes.extend(normalize_panel_bias(tree))
    # Unbound downstream devices keep their suppliers waiting for sync_state.
    inactive_compatibles = {
        b'arm,coresight-static-funnel', b'arm,coresight-static-replicator',
        b'qcom,spmi-temp-alarm',
        # The Linux RPMh and PSCI drivers own these resources directly.
        b'piano,rpmhpd-hold', b'qcom,lpm-cluster-dev',
        # ath12k replaces CNSS. The other vendor consumers have no Linux driver.
        b'qcom,cnss-peach', b'qcom,qcedev', b'qcom,dcvs',
        b'qcom,ddr-cooling-device', b'qcom,sun-soccp-pas', b'qcom,sun-spss-pas',
        # These have no Linux clients and would keep ICC's provider count open.
        b'qcom,sun-lpass_ag_noc', b'qcom,sun-lpass_lpiaon_noc',
        b'qcom,sun-lpass_lpicx_noc',
        # Linux has no clients for the vendor EVA clock or debug muxes.
        b'qcom,sun-evacc-v2', b'qcom,sun-debugcc',
    }
    # The legacy FSA4480 and NTAG buses have no bound clients in this tree.
    legacy_i2c = {
        '/soc/qcom,qupv3_1_geni_se@ac0000/i2c@a8c000',
        '/soc/qcom,qupv3_2_geni_se@8c0000/i2c@888000',
    }
    trace_peripheral_ids = {0xbb908, 0xbb909, 0xbb961, 0xbb962, 0xbb922}

    def enabled(path):
        while path:
            if tree[path].get('status', b'okay\0') not in (b'ok\0', b'okay\0'):
                return False
            path = path.rsplit('/', 1)[0]
        return True

    rsc_path = '/soc/rsc@16500000'
    rsc = tree.get(rsc_path, {})
    system_domain = tree.get('/soc/psci/cluster-pd2', {})
    ss3 = tree.get('/cpus/idle-states/cluster-ss3', {})
    domain_handle = system_domain.get('phandle', b'')
    if (rsc.get('compatible') == b'qcom,rpmh-rsc\0' and
            rsc.get('label') == b'apps_rsc\0' and rsc.get('power-domains') == b'' and
            enabled(rsc_path) and len(domain_handle) == 4 and
            system_domain.get('#power-domain-cells') == bytes(4) and
            system_domain.get('domain-idle-states') == ss3.get('phandle') and
            ss3.get('arm,psci-suspend-param') == struct.pack('>I', 0x0200c354)):
        # The stock and mainline SM8750 both attach APPS RSC to the SS3 domain.
        # This lets the RSC driver flush sleep and wake votes on domain suspend.
        rsc['power-domains'] = domain_handle
        changes.append(rsc_path + ':power-domains')

    root_port = '/soc/pcie@1c00000/pcie0_rp'
    wlan_path = root_port + '/wifi@0'
    port = tree.get(root_port, {})
    wlan = tree.get(wlan_path, {})
    tlmm = tree.get('/soc/pinctrl@f100000', {}).get('phandle', b'')
    wake_gpio = tlmm + struct.pack('>II', 104, 1)  # GPIO_ACTIVE_LOW
    if (len(tlmm) == 4 and port.get('wake-gpios') == wake_gpio and
            wlan.get('compatible') == b'pci17cb,110e\0' and
            wlan.get('wake-gpios', wake_gpio) == wake_gpio):
        # This line is dedicated to WLAN. Its IRQ follows the endpoint's
        # system wake policy, including changes made through WoWLAN.
        wlan['wake-gpios'] = port.pop('wake-gpios')
        changes.extend((root_port + ':wake-gpios', wlan_path + ':wake-gpios'))

    legacy = (
        '/soc/qcom,sde_cesta@0x0af30000',
        '/soc/qcom,mdss_mdp@ae00000',
        '/soc/qcom,cam-cpas@ac13000',
        '/soc/qcom,cvp@ab00000',
        '/soc/qcom,vidc@aa00000',
        '/soc/spf_core_platform',
    )
    for path, props in tree.items():
        if props.get('iommus') == b'':
            del props['iommus']
            changes.append(path + ':iommus')
        if props.get('bias-disable') == bytes(4):
            # The standard property is a flag. Its default pinconf argument
            # is zero, so removing the old zero cell preserves its meaning.
            props['bias-disable'] = b''
            changes.append(path + ':bias-disable')
        if (path == '/soc/pcie@1c00000/pcie0_rp/cnss_pci0' and
                props.get('reg') == b'' and 'compatible' not in props):
            # This downstream placeholder has no PCI address. Keep its
            # resources without presenting an empty address to DT decoders.
            del props['reg']
            changes.append(path + ':reg')
        if path == '/soc/remoteproc-adsp@03000000' and 'qcom,no-auto-boot' in props:
            del props['qcom,no-auto-boot']
            changes.append(path + ':qcom,no-auto-boot')
        if (path == '/soc/ram@c3f0000' and
                props.get('compatible') == b'qcom,rpmh-stats-v4\0' and
                props.get('reg') == struct.pack('>II', 0x0c3f0000, 0x400)):
            # Piano's AOP uses the same RPMh sleep and DDR record layout as
            # mainline SM8750. The Linux driver selects SMEM subsystems itself.
            props['compatible'] = b'qcom,rpmh-stats\0'
            changes.append(path + ':compatible')
            if 'ss-name' in props:
                del props['ss-name']
                changes.append(path + ':ss-name')
        if (path == '/soc/xiaomi_fingerprint' and
                props.get('compatible') == b'xiaomi,piano-goodix-control\0'):
            # The new controller uses the real mainline supply and GPIOs.
            # Retained vendor suppliers would make fw_devlink wait forever
            # for downstream-only pinctrl and regulator drivers.
            for key in ('fp_3v3_vreg-supply', 'pinctrl-1', 'pinctrl-2',
                        'xiaomi,gpio_irq', 'xiaomi,vendor_names', 'netlink-event'):
                if key in props:
                    del props[key]
                    changes.append(path + ':' + key)
        if (path == '/soc/isp-ml@ad27000' and
                props.get('reg-names', b'').startswith(b'top\0')):
            # Standalone CSI PHYs own their supplies. The old CAMSS links
            # point at Android-only regulator nodes and can delay probing.
            for key in tuple(props):
                if re.fullmatch(r'vdd-csiphy[0-5]-(?:0p9|1p2)-supply', key):
                    del props[key]
                    changes.append(path + ':' + key)
        downstream = any(path == root or path.startswith(root + '/') for root in legacy)
        # qcom_q6v5 consumes a standard ICC path during DSP startup. Keep
        # the converted CDSP path when its NSP provider has the mainline
        # binding; discard only the inherited downstream paths. QTB nodes
        # belong to the old qsmmuv500 binding, not the active ARM SMMU.
        mainline_cdsp = (path == '/soc/remoteproc-cdsp@32300000' and
                        tree.get('/soc/interconnect@320c0000', {}).get('compatible') ==
                        b'qcom,sm8750-nsp-noc\0')
        old_icc = downstream or path in (
            '/soc/remoteproc-adsp@03000000', '/soc/remoteproc-cdsp@32300000'
        ) or (path.startswith('/soc/apps-smmu@15000000/') and '_qtb@' in path)
        if old_icc and not mainline_cdsp:
            for key in ('interconnects', 'interconnect-names'):
                if key in props:
                    del props[key]
                    changes.append(path + ':' + key)
        if path == '/soc/spf_core_platform/lpass-cdc/va-macro@7660000':
            # These are an Android flag and pinctrl handle, not GPIO
            # specifiers. The active codec@7660000 uses its own binding.
            for key in ('qcom,is-used-swr-gpio', 'qcom,va-swr-gpios'):
                if key in props:
                    del props[key]
                    changes.append(path + ':' + key)
        if path in legacy and props.get('status') != b'disabled\0':
            props['status'] = b'disabled\0'
            changes.append(path + ':status')
    disabled = (
        # Display/camera hardware voters are not the AP's RPMh controller.
        # The actual AP supplier is rsc@16500000.
        '/soc/rsc@adc8000', '/soc/rsc@af20000',
        # These optional PMICs also fail probe on this board's stock
        # HyperOS 4. None supplies the active Piano mainline peripherals.
        '/soc/qcom,spmi@c42d000/qcom,pmr735d@a',
        '/soc/qcom,spmi@c42d000/qcom,pmd802x@4',
        '/soc/qcom,spmi@c42d000/qcom,pm8010@c',
        '/soc/qcom,spmi@c42d000/qcom,pm8010@d',
    )
    for path in disabled:
        if path in tree and tree[path].get('status') != b'disabled\0':
            tree[path]['status'] = b'disabled\0'
            changes.append(path + ':status')
    # The matching Linux device owns these resources when it is enabled.
    replaced = {
        '/soc/display_gpio_regulator_vsp': '/panel-avdd-ml',
        '/soc/display_gpio_regulator_vsn': '/panel-avee-ml',
        '/soc/gpio-regulator@0': '/cam-wide-avdd-ml',
        '/soc/gpio-regulator@1': '/cam-front-avdd-ml',
        '/soc/qcom,cci0@ac7b000': '/soc/cci-ml@ac7b000',
        '/soc/qcom,dsi-display-primary': '/soc/display-subsystem@ae00000',
        '/soc/kgsl-smmu@3da0000': '/soc/iommu@3da0000',
        '/soc/clock-controller@1760000': '/soc/clock-controller-ml@1760000',
        '/soc/clock-controller@3d90000': '/soc/clock-controller-ml@3d90000',
        '/soc/clock-controller@aaf0000': '/soc/clock-controller-ml@aaf0000',
        '/soc/clock-controller@ade0000': '/soc/clock-controller-ml@ade0000',
        '/soc/clock-controller@af00000': '/soc/clock-controller-ml@af00000',
        '/soc/qcom,gmu@3d37000': '/soc/gmu@3d6c000',
        '/soc/qcom,gdsc@adf00c8': '/soc/clock-controller-ml@ade0000',
        '/soc/qcom,gdsc@adf017c': '/soc/clock-controller-ml@ade0000',
        '/soc/qcom,gdsc@adf1004': '/soc/clock-controller-ml@ade0000',
        '/soc/qcom,gdsc@adf1084': '/soc/clock-controller-ml@ade0000',
        '/soc/qcom,gdsc@adf10ec': '/soc/clock-controller-ml@ade0000',
        '/soc/qcom,gdsc@adf134c': '/soc/clock-controller-ml@ade0000',
    }
    unused = (
        '/soc/qcom,cci1@ac7c000', '/soc/qcom,cci2@ac7d000',
        '/soc/qcom,qupv3_1_geni_se@ac0000/qcom,qup_uart@a9c000',
        '/soc/touch_avdd_vreg', '/soc/usb_nop_phy',
        # EVA domains have no Linux consumer.
        '/soc/qcom,gdsc@abf8034', '/soc/qcom,gdsc@abf8068',
    )
    for path in (*replaced, *unused):
        replacement = tree.get(replaced.get(path))
        if path in replaced and (replacement is None or
                replacement.get('status', b'okay\0') not in (b'ok\0', b'okay\0')):
            continue
        if path in tree and tree[path].get('status') != b'disabled\0':
            tree[path]['status'] = b'disabled\0'
            changes.append(path + ':status')
    for path in ('/reserved-memory/demura_region_0',
                 '/reserved-memory/demura_region_1'):
        props = tree.get(path, {})
        # Zero-length placeholders are not reserved memory. Leave any real
        # allocation supplied by the bootloader intact.
        if props.get('reg') == bytes(16) and props.get('status') != b'disabled\0':
            props['status'] = b'disabled\0'
            changes.append(path + ':status')
    # FastRPC hands the entire ADSP heap to the DSP at probe. Linux can
    # no longer access those pages, even if CMA considers them free.
    path = '/reserved-memory/adsp_heap_region'
    props = tree.get(path, {})
    if (props.get('compatible') == b'shared-dma-pool\0' and
            'reusable' in props and enabled(path)):
        del props['reusable']
        props['no-map'] = b''
        changes.extend((path + ':reusable', path + ':no-map'))
    # These reusable pools belong to downstream CNSS, DMA heaps, CVP,
    # minidump, memshare and secure-VM loaders, not their mainline replacements.
    # Reserving them first can exhaust low RAM before linux,cma is allocated.
    # Never release a fixed allocation or a no-map firmware reservation.
    unused_pools = (
        'cnss_wlan_region', 'sp_region', 'qseecom_region', 'qseecom_ta_region',
        'non_secure_display_region', 'secure_cdsp_region', 'cdsp_eva_region',
        'va_md_mem_region', 'vm_comm_mem_region', 'qmc_dma_region',
    )
    for name in unused_pools:
        path = '/reserved-memory/' + name
        props = tree.get(path, {})
        if (props.get('compatible') == b'shared-dma-pool\0' and
                'size' in props and 'reusable' in props and
                'reg' not in props and 'no-map' not in props and enabled(path)):
            props['status'] = b'disabled\0'
            changes.append(path + ':status')
    path = '/soc/qcom,spmi@c42d000/qcom,pmk8550@0/sdam@7000/sm1510_present@5d'
    props = tree.get(path, {})
    if (props.get('reg') == struct.pack('>II', 0x5d, 1) and
            props.get('bits') == struct.pack('>II', 5, 5)):
        # The captured field exceeds its one-byte cell (5 + 5 > 8).
        # No mainline consumer uses this vendor flag. Keep the raw byte
        # readable without guessing a bit width; otherwise the invalid
        # slice prevents registration of the entire SDAM, including OCP.
        del props['bits']
        changes.append(path + ':bits')
    for path, props in tree.items():
        compatibles = props.get('compatible', b'').split(b'\0')
        peripheral_id = props.get('arm,primecell-periphid', b'')
        trace = (b'arm,primecell' in compatibles and len(peripheral_id) == 4 and
                 struct.unpack('>I', peripheral_id)[0] & 0x000fffff in trace_peripheral_ids)
        old_i2c = path in legacy_i2c and b'qcom,i2c-geni' in compatibles
        if (inactive_compatibles.intersection(compatibles) or trace or old_i2c) and enabled(path):
            props['status'] = b'disabled\0'
            changes.append(path + ':status')
    if changes:
        board.write_bytes(write_fdt(parsed))
    return {'changes': changes, 'sha256': sha(board)}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def run(argv, **kwargs):
    return subprocess.run([str(x) for x in argv], check=True, capture_output=True, text=True, **kwargs)


def extract_thermal_zones(source):
    """Keep the SoC node intact, ignoring braces in comments and strings."""
    node = re.search(r'^\s*thermal-zones\s*\{', source, re.M)
    require(node is not None, 'SoC source has no thermal-zones node')
    start = source.index('thermal-zones', node.start())
    tokens = re.finditer(r'/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\])*"|[{}]',
                         source[start:], re.S)
    depth = 0
    for token in tokens:
        if token.group() == '{':
            depth += 1
        elif token.group() == '}':
            depth -= 1
            if depth == 0:
                end = start + token.end()
                terminator = re.match(r'\s*;', source[end:])
                require(terminator is not None, 'SoC thermal-zones node has no terminator')
                return source[start:end + terminator.end()] + '\n'
    raise ValueError('SoC thermal-zones node has unbalanced braces')


def prepare_dtb_includes(kernel_source, kernel_commit, work):
    """Extract SM8750 zones from the same tracked source as the kernel."""
    commit = run(['git', '-C', kernel_source, 'rev-parse', 'HEAD']).stdout.strip()
    require(commit == kernel_commit, 'DT include source does not match the kernel commit')
    sources = {}
    for name in ('arch/arm64/boot/dts/qcom/sm8750.dtsi',
                 'include/dt-bindings/thermal/thermal.h'):
        path = kernel_source / name
        data = path.read_bytes()
        tracked = subprocess.check_output(['git', '-C', str(kernel_source), 'show', commit + ':' + name])
        require(data == tracked, 'DT include source differs from its commit: ' + name)
        sources[name] = hashlib.sha256(data).hexdigest()
    source = (kernel_source / 'arch/arm64/boot/dts/qcom/sm8750.dtsi').read_text()
    # Preserve the SoC file's license and copyright with the generated include.
    header = source[:source.index('#include')]
    (work / 'sm8750-thermal-zones.dtsi').write_text(header + extract_thermal_zones(source))
    return (work, kernel_source / 'include'), {'kernel_commit': commit, 'sources': sources}


def apply_cpu_model_overlay(board, overlay, work, cpu_only=True, include_dirs=()):
    """Apply declared board properties to a copy of the captured input."""
    parsed = read_fdt(board.read_bytes())
    before = parsed['tree']
    compiled, derived = work / 'cpu-model.dtbo', work / 'board-with-cpu-model.dtb'
    source = overlay
    if include_dirs:
        source = work / 'overlay.pp.dts'
        command = ['cpp', '-nostdinc', '-undef', '-x', 'assembler-with-cpp']
        for directory in include_dirs:
            command += ['-I', directory]
        run([*command, overlay, '-o', source])
    run(['dtc', '-@', '-I', 'dts', '-O', 'dtb', '-o', compiled, source])
    overlay_fdt = read_fdt(compiled.read_bytes())
    fragments = overlay_fdt['tree']
    next_phandle = max(parsed['phandles'], default=0) + 1
    expected = {}
    for path, properties in fragments.items():
        if path.count('/') == 1 and path.startswith('/fragment@'):
            target = properties['target-path'].rstrip(b'\0').decode()
            payload = fragments[path + '/__overlay__']
            require(target in before, 'Board overlay must target an existing node')
            if cpu_only:
                require(set(payload) == {'model'} and target.startswith('/cpus/cpu@'),
                        'CPU model overlay must only add CPU model properties')
            else:
                # libfdt treats an addressless path component as a partial
                # match: led-controller can select led-controller@ee00 even
                # when the exact addressless node also exists. Resolve the
                # declared path in our exact node dictionary, then use a
                # base-tree phandle so fdtoverlay cannot pick its sibling.
                handle = before[target].get('phandle', before[target].get('linux,phandle'))
                if handle is None:
                    require(next_phandle < 0xffffffff, 'Board phandle space is exhausted')
                    handle = struct.pack('>I', next_phandle)
                    next_phandle += 1
                    before[target]['phandle'] = handle
                properties.pop('target-path')
                properties['target'] = handle
            expected[target] = payload
    require(expected, 'Board overlay has no targets')
    overlay_input = board
    if not cpu_only:
        overlay_input = work / 'board-with-exact-targets.dtb'
        overlay_input.write_bytes(write_fdt(parsed))
        # Preserve __symbols__ and __local_fixups__: fdtoverlay must still
        # relocate child phandles and references within the overlay normally.
        compiled.write_bytes(write_fdt(overlay_fdt))
    run(['fdtoverlay', '-i', overlay_input, '-o', derived, compiled])
    output_fdt = read_fdt(derived.read_bytes())
    require(output_fdt['reservations'] == parsed['reservations'] and
            output_fdt['boot_cpu'] == parsed['boot_cpu'],
            'Board overlay changed reserved memory or boot CPU')
    after = output_fdt['tree']
    if cpu_only:
        for target, payload in expected.items():
            for key, value in payload.items():
                require(after[target].get(key) == value, 'CPU model overlay did not apply')
                if key in before[target]: after[target][key] = before[target][key]
                else: after[target].pop(key, None)
    # The CPU model helper changes only existing properties. General board
    # overlays also add standard child nodes and relocate their phandles and
    # __symbols__; fdtoverlay performs that merge. Both new child nodes and
    # references such as flash-leds have relocated phandles, so raw property
    # bytes are not comparable with the independently compiled overlay.
    if cpu_only:
        require(after == before, 'CPU model overlay changed undeclared properties')
    fdt_info(derived)
    result = {'input_sha256': sha(board), 'overlay_sha256': sha(overlay),
              'output_sha256': sha(derived), 'cpu_nodes' if cpu_only else 'nodes': sorted(expected)}
    derived.replace(board)
    return result


def select_panel_vendor(board, requested='auto'):
    parsed = read_fdt(board.read_bytes())
    panels = [(name, props) for name, props in parsed['tree'].items()
              if any(value in props.get('compatible', b'').split(b'\0')
                     for value in (b'xiaomi,piano-boe-nt36532', b'xiaomi,piano-csot-nt36532'))]
    require(len(panels) == 1, 'Input DTB must identify one supported Piano panel; supply the device-specific board DTB')
    node, properties = panels[0]
    original = 'boe' if b'xiaomi,piano-boe-nt36532' in properties['compatible'] else 'csot'
    # A factory capture identifies its donor tablet, not every future device.
    # The shared firmware selects the actual panel from ABL at Linux handoff.
    selected = original if requested == 'auto' else requested
    if selected != original:
        properties['compatible'] = properties['compatible'].replace(
            ('xiaomi,piano-' + original + '-nt36532').encode(),
            ('xiaomi,piano-' + selected + '-nt36532').encode())
        board.write_bytes(write_fdt(parsed))
    return {'requested': requested, 'input_vendor': original, 'selected': selected,
            'panel_node': node, 'selection_source': 'runtime-ABL-selection' if requested == 'auto' else 'explicit-owner-selection',
            'fallback_vendor': original,
            'hardware_tested': False, 'csot_status': 'DRIVER_IMPLEMENTED_DEVICE_TEST_PENDING'}


def record(path):
    data = json.loads(path.read_text()) if path.is_file() else {}
    require(isinstance(data, dict), 'Expected manifest object: ' + str(path))
    return data


def component(path, metadata, explicit, kind):
    require(path.is_file() and not path.is_symlink(), 'Expected regular component: ' + str(path))
    expected = metadata.get('files', {}).get(path.name, {}).get('sha256')
    entry = metadata.get(kind, {})
    expected = expected or (entry.get('sha256') if isinstance(entry, dict) else None) or metadata.get(kind + '_sha256')
    if explicit and expected:
        require(explicit == expected, 'Explicit hash disagrees with manifest: ' + path.name)
    expected = explicit or expected
    require(isinstance(expected, str) and re.fullmatch('[0-9a-f]{64}', expected), 'Missing component hash: ' + path.name)
    require(sha(path) == expected, 'Component hash mismatch: ' + path.name)
    return expected


def scan_root(root, release):
    """Inspect names/stat only for credentials; never open their contents."""
    require(root.is_dir() and not root.is_symlink(), 'Expected a clean rootfs directory')
    rows, links = {}, Counter()
    for path in [root, *sorted(root.rglob('*'))]:
        name = path.relative_to(root).as_posix()
        require(not any(c in name for c in '\n\r'), 'Unsupported rootfs filename')
        info = path.lstat()
        require(stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode), 'Special rootfs file: ' + name)
        if name.split('/')[0] in ('dev', 'proc', 'sys', 'run'):
            require(name in ('dev', 'proc', 'sys', 'run') and stat.S_ISDIR(info.st_mode), 'Runtime tree is not empty: ' + name)
        secret = '.ssh' in path.relative_to(root).parts or name.startswith('etc/ssh/ssh_host_')
        machine = name in ('etc/machine-id', 'var/lib/dbus/machine-id')
        identity = guest_resolve(root, '/' + name).lstat() if machine and stat.S_ISLNK(info.st_mode) else info
        require(not (secret or machine) or (stat.S_ISREG(identity.st_mode) and identity.st_size == 0) or stat.S_ISDIR(identity.st_mode),
                'Nonempty identity/SSH material: ' + name)
        if stat.S_ISLNK(info.st_mode):
            target = os.readlink(path)
            parts = [] if target.startswith('/') else list(path.relative_to(root).parent.parts)
            for part in PurePosixPath(target).parts:
                if part in ('/', '.'):
                    continue
                if part == '..':
                    require(parts, 'Symlink escapes rootfs: ' + name)
                    parts.pop()
                else:
                    parts.append(part)
            # Resolve chains in the guest namespace to catch escapes/loops.
            # Optional software can supply a link target after installation
            # (SteamOS libopenvr_api.so -> /opt/steamvr/...). tar and mke2fs
            # preserve the link itself; absence does not imply a host link.
            guest_resolve(root, '/' + name)
        if stat.S_ISREG(info.st_mode):
            links[(info.st_dev, info.st_ino)] += 1
        rows[name] = info
    for name, info in rows.items():
        if stat.S_ISREG(info.st_mode):
            require(links[(info.st_dev, info.st_ino)] == info.st_nlink, 'Hardlink outside rootfs: ' + name)
    modules = guest_resolve(root, '/lib/modules')
    if not modules.is_dir():
        modules = guest_resolve(root, '/usr/lib/modules')
    require(modules.is_dir() and (modules / release).is_dir(), 'Rootfs kernel modules/release mismatch')
    return rows


def verify_uki(path, sections):
    """Read the produced PE sections, not a build receipt."""
    import pefile
    # systemd-boot loads the UKI through UEFI, not through SimpleInit.
    image_info(path, kernel=False, simpleinit_limit=False)
    pe = pefile.PE(str(path), fast_load=True)
    rows = {}
    try:
        for section in pe.sections:
            name = section.Name.rstrip(b'\0').decode('ascii')
            require(name not in rows, 'Duplicate UKI section: ' + name)
            size = section.Misc_VirtualSize
            data = section.get_data()[:size]
            require(len(data) == size, 'Truncated UKI section: ' + name)
            rows[name] = data
        for name, expected in sections.items():
            require(rows.get(name) == expected, 'UKI section mismatch: ' + name)
        return {name: {'bytes': len(rows[name]), 'sha256': hashlib.sha256(rows[name]).hexdigest()}
                for name in sections}
    finally:
        pe.close()


def build_uki(tool, stub, output, image, initrd, dtb, command_line, release, os_release, work):
    (work / 'cmdline').write_text(command_line)
    (work / 'os-release').write_bytes(os_release)
    run([sys.executable, tool, '--config=/dev/null', 'build', '--efi-arch=aa64',
         '--stub', stub, '--linux', image, '--initrd', initrd, '--devicetree', dtb,
         '--cmdline=@' + str(work / 'cmdline'), '--os-release=@' + str(work / 'os-release'),
         '--uname', release, '--no-sign-kernel', '--output', output])
    sections = {'.linux': image.read_bytes(), '.initrd': initrd.read_bytes(),
                '.dtb': dtb.read_bytes(), '.cmdline': command_line.encode(),
                '.osrel': os_release, '.uname': release.encode()}
    return verify_uki(output, sections)


def archive_root(root, target, epoch):
    clock = root / CLOCK_EPOCH
    if clock.is_file() and not clock.is_symlink():
        # --mtime is global in GNU tar. Append this one semantic timestamp
        # without that option rather than normalizing systemd's clock floor.
        with tempfile.TemporaryDirectory(dir=target.parent) as temporary:
            archive = Path(temporary) / 'root.tar'
            common = ['tar', '--numeric-owner', '--xattrs', '--acls', '--format=pax',
                      '--pax-option=delete=atime,delete=ctime', '-C', str(root)]
            run([*common, '--sort=name', '--mtime=@' + str(epoch),
                 '--exclude=./' + CLOCK_EPOCH, '-cf', archive, '.'])
            run([*common, '-rf', archive, './' + CLOCK_EPOCH])
            run(['zstd', '-q', '-T0', '-6', '-o', target, archive])
        return
    with tempfile.TemporaryFile() as errors:
        tar = subprocess.Popen(['tar', '--numeric-owner', '--xattrs', '--acls', '--sort=name', '--format=pax',
                                '--pax-option=delete=atime,delete=ctime', '--mtime=@' + str(epoch), '-C', str(root), '-cf', '-', '.'],
                               stdout=subprocess.PIPE, stderr=errors)
        try:
            subprocess.run(['zstd', '-q', '-T0', '-6', '-o', str(target)], stdin=tar.stdout, check=True)
            tar.stdout.close()
            require(tar.wait() == 0, 'tar failed; rootfs may have changed during packing')
        finally:
            if tar.poll() is None:
                tar.terminate()
                tar.wait()


def quote(name):
    path = '/' if name == '.' else '/' + name
    return '"' + path.replace('\\', '\\\\').replace('"', '\\"') + '"'


def xattr_equal(name, left, right):
    if name in ('system.posix_acl_access', 'system.posix_acl_default'):
        # POSIX ACL object/mask entries have no numeric identity. libext2fs
        # emits zero there, while the kernel exposes ACL_UNDEFINED_ID.
        def acl(data):
            require(len(data) >= 4 and (len(data) - 4) % 8 == 0 and data[:4] == b'\2\0\0\0', 'Invalid POSIX ACL format')
            return [(tag, perm, ident if tag in (2, 8) else None) for tag, perm, ident in struct.iter_unpack('<HHI', data[4:])]
        return acl(left) == acl(right)
    return left == right


def inode_mtime(name, info, epoch):
    if name == CLOCK_EPOCH and stat.S_ISREG(info.st_mode):
        timestamp = int(info.st_mtime)
        require(0 <= timestamp <= 0x7fffffff, 'Invalid systemd clock epoch timestamp')
        return timestamp
    return epoch


def ext4(root, target, size, label, epoch, rows, work):
    """No mount: verify every inode's mode/owner/mtime and source xattrs."""
    with target.open('xb') as stream:
        stream.truncate(size * MIB)
    owner = rows['.']
    run(['mke2fs', '-q', '-t', 'ext4', '-F', '-L', label, '-E', f'root_owner={owner.st_uid}:{owner.st_gid}', '-d', root, target], env={**os.environ, 'E2FSPROGS_FAKE_TIME': str(epoch)})
    # debugfs does not reliably unescape embedded quotes in filenames. Use
    # inode references for these paths; directory listing names stay literal.
    inodes = {'.': 2}
    children = {}
    def inode_reference(name):
        parent = '.'
        for part in PurePosixPath(name).parts:
            child = part if parent == '.' else parent + '/' + part
            if child not in inodes:
                if parent not in children:
                    listing = run(['debugfs', '-R', f'ls -p <{inodes[parent]}>', target]).stdout
                    entries = {}
                    for line in listing.splitlines():
                        fields = line.split('/')
                        if len(fields) >= 8 and fields[1].isdigit():
                            entries[fields[5]] = int(fields[1])
                    children[parent] = entries
                require(part in children[parent], 'ext4 directory entry missing: ' + child)
                inodes[child] = children[parent][part]
            parent = child
        return f'<{inodes[parent]}>'
    references = {n: inode_reference(n) if any(c in n for c in '"\\') else quote(n) for n in rows}
    script = work / 'inode-checks'
    script.write_text(f'set_inode_field "/" mode 0{owner.st_mode:o}\n' + ''.join(f'set_inode_field {references[n]} mtime @{inode_mtime(n, info, epoch)}\nset_inode_field {references[n]} ctime @{epoch}\nstat {references[n]}\n' for n, info in rows.items()))
    output = run(['debugfs', '-w', '-f', script, target]).stdout
    sections = re.split(r'debugfs:\s+stat ', output)[1:]
    require(len(sections) == len(rows), 'ext4 inode checks incomplete')
    for (name, info), text in zip(rows.items(), sections):
        mode = re.search(r'Mode:\s+([0-7]+)', text)
        owner = re.search(r'User:\s*(\d+)\s+Group:\s*(\d+)', text)
        mtime = re.search(r'mtime:\s+0x([0-9a-f]+)', text)
        ctime = re.search(r'ctime:\s+0x([0-9a-f]+)', text)
        require(mode and owner and mtime and int(mode[1], 8) == stat.S_IMODE(info.st_mode)
                and ctime and tuple(map(int, owner.groups())) == (info.st_uid, info.st_gid)
                and int(mtime[1], 16) == inode_mtime(name, info, epoch)
                and int(ctime[1], 16) == epoch,
                'ext4 metadata mismatch: ' + name)
        for attr in os.listxattr(root / name, follow_symlinks=False):
            require(re.fullmatch('[A-Za-z0-9_.-]+', attr), 'Unsupported xattr name')
            saved = work / 'xattr-value'
            saved.unlink(missing_ok=True)
            run(['debugfs', '-R', f'ea_get -f "{saved}" {references[name]} {attr}', target])
            require(saved.is_file() and xattr_equal(attr, saved.read_bytes(), os.getxattr(root / name, attr, follow_symlinks=False)), 'ext4 xattr/ACL mismatch: ' + name)


def package(args):
    uefi, kernel, dtb, initrd, root = [Path(getattr(args, n)).absolute() for n in ('uefi', 'kernel', 'dtb', 'initramfs', 'rootfs')]
    require(not root.is_symlink(), 'Rootfs must not be a host symlink')
    require(not args.output.is_symlink(), 'Output must not be a host symlink')
    root, output = root.resolve(), args.output.resolve()
    require(not output.exists() and not output.is_relative_to(root), 'Output must be fresh and outside rootfs')
    require(64 <= args.esp_size_mib <= 2048 and (args.root_size_mib is None or 64 <= args.root_size_mib <= 65536), 'Invalid image capacity')
    require(0 <= args.epoch <= 0x7fffffff, 'Invalid SOURCE_DATE_EPOCH')
    # Qt treats an exact zero file timestamp as invalid. SDDM then skips all
    # configuration files on a fresh image. Keep deterministic, positive times.
    args.epoch = max(1, args.epoch)
    require(re.fullmatch('LABEL=[A-Za-z0-9_-]{1,16}', args.root_selector), 'Portable bundle requires a filesystem LABEL root selector')
    metas = [record(uefi.parent / 'manifest.json'), record(kernel / 'manifest.json'), record(dtb.parent / 'manifest.json'), record(initrd.parent / 'manifest.json')]
    image = kernel / 'Image'
    hashes = [component(p, m, getattr(args, key + '_sha256'), kind) for p, m, key, kind in zip((uefi, image, dtb, initrd), metas,
              ('uefi', 'kernel', 'dtb', 'initramfs'), ('uefi', 'image', 'output', 'initramfs'))]
    require(metas[1].get('source_dirty') is not True and metas[1].get('source_clean') is not False
            and not any(word in metas[1].get('status', '').upper() for word in ('FAILED', 'INCOMPLETE')), 'Kernel manifest is not a completed clean build')
    release = args.kernel_release or metas[1].get('kernel_release')
    require(isinstance(release, str) and re.fullmatch('[A-Za-z0-9._+-]{1,128}', release), 'Missing/invalid kernel release')
    for meta in metas[1:]:
        require(not meta.get('kernel_release') or meta['kernel_release'] == release, 'Component kernel release mismatch')
    require(args.rootfs_manifest is None or args.rootfs_manifest.is_file(), 'Rootfs manifest does not exist')
    root_meta = record(args.rootfs_manifest or root.parent / 'manifest.json')
    require(not root_meta.get('kernel_release') or root_meta['kernel_release'] == release, 'Rootfs manifest release mismatch')
    for meta in [*metas[1:], root_meta]:
        policy = meta.get('root_policy') or meta.get('root_selector')
        require(not policy or policy == args.root_selector, 'Component root selector mismatch')
    for meta in (metas[3], root_meta):
        if meta.get('kernel_manifest_sha256'):
            require(sha(kernel / 'manifest.json') == meta['kernel_manifest_sha256'], 'Component refers to another kernel manifest')
        if meta.get('kernel_commit'):
            require(meta['kernel_commit'] == metas[1].get('source_commit'), 'Rootfs kernel commit mismatch')
    command_line = metas[1].get('command_line', '')
    tokens = command_line.split()
    roots = [v.split('=', 1)[1] for v in tokens if v.startswith(('root=', 'piano.root='))]
    require(roots == [args.root_selector], 'Kernel command line selects another root')
    require(command_line == ' '.join(tokens) and command_line.isascii() and
            len(command_line.encode()) < 2048 and 'rdinit=/pianoinit' in tokens,
            'Boot arguments must include the product initramfs and fit the kernel command line')
    if metas[1].get('config_sha256'):
        require(sha(kernel / 'config') == metas[1]['config_sha256'], 'Kernel config hash mismatch')
        from build_piano_full_kernel import config_values
        values = config_values((kernel / 'config').read_text())
        require(values.get('CONFIG_CMDLINE', '""') == '""' and
                values.get('CONFIG_CMDLINE_FORCE', 'n') == 'n',
                'Product kernel must accept boot arguments without embedded defaults')
    require(uefi.read_bytes()[:8] == b'ANDROID!', 'UEFI must be an Android boot container')
    image_info(image, simpleinit_limit=False)
    fdt_info(dtb)
    initramfs_info(initrd)
    with gzip.open(initrd, 'rb') as stream:
        ram = stream.read(128 * MIB + 1)
    require(len(ram) <= 128 * MIB, 'Initramfs exceeds the bounded bootstrap budget')
    entries = inspect_newc(ram)
    embedded = {r['name']: r['data'] for r in entries}
    require('init' in embedded or 'pianoinit' in embedded, 'Initramfs has no init')
    if 'etc/piano/kernel-release' in embedded:
        require(embedded['etc/piano/kernel-release'].decode().strip() == release, 'Initramfs embedded release mismatch')
    require(all(n.split('/')[2] == release for n in embedded if n.startswith('lib/modules/') and len(n.split('/')) > 2), 'Initramfs module release mismatch')
    rows = scan_root(root, release)
    stub = (Path(args.stub).absolute() if getattr(args, 'stub', None) else
            guest_resolve(root, '/usr/lib/systemd/boot/efi/linuxaa64.efi.stub'))
    systemd_boot = (Path(args.systemd_boot).absolute() if getattr(args, 'systemd_boot', None) else
                    guest_resolve(root, '/usr/lib/systemd/boot/efi/systemd-bootaa64.efi'))
    layout = getattr(args, 'boot_layout', 'bls')
    ukify = Path(args.ukify).absolute()
    if layout == 'uki':
        require(ukify.is_file(), 'Install systemd-ukify or pass --ukify')
    efi_sources = {}
    efi_inputs = [('systemd_boot', systemd_boot)]
    if layout == 'uki':
        efi_inputs.insert(0, ('stub', stub))
    for name, source in efi_inputs:
        require(source.is_file() and not source.is_symlink(), 'Expected regular EFI application: ' + str(source))
        info = image_info(source, kernel=False, simpleinit_limit=False)
        efi_sources[name] = {'source': str(source), 'bytes': info['bytes'], 'sha256': info['sha256']}
    esp_only = getattr(args, 'esp_only', False)
    build_root = bool(args.root_size_mib) and not esp_only
    build_archive = not esp_only and (not args.root_size_mib or args.root_archive)
    tools = ['mkfs.vfat', 'mcopy']
    if build_archive:
        tools += ['tar', 'zstd']
    if build_root:
        tools += ['mke2fs', 'debugfs']
    require(all(shutil.which(t) for t in tools), 'Missing host tools: ' + ', '.join(t for t in tools if not shutil.which(t)))
    output.mkdir(parents=True)
    incomplete = output / '.incomplete'
    incomplete.write_text('Packaging has not completed.\n')
    work = output / '.work'
    work.mkdir()
    sources = (uefi, image, dtb, initrd)
    names = ('PianoUEFI-product.img', 'Image', 'board.dtb', 'initramfs')
    for source, name, expected in zip(sources, names, hashes):
        shutil.copyfile(source, work / name)
        require(sha(work / name) == expected, 'Source changed while copying: ' + name)
    for name, source in efi_inputs:
        filename = 'linuxaa64.efi.stub' if name == 'stub' else 'systemd-bootaa64.efi'
        shutil.copyfile(source, work / filename)
        require(sha(work / filename) == efi_sources[name]['sha256'], 'Source changed while copying: ' + filename)
    dtb_derivation = None
    if args.cpu_model_overlay:
        require(shutil.which('dtc') and shutil.which('fdtoverlay'), 'CPU model overlay needs dtc and fdtoverlay')
        dtb_derivation = apply_cpu_model_overlay(work / 'board.dtb', args.cpu_model_overlay, work)
    include_dirs, dtb_includes = (), None
    if args.kernel_source:
        include_dirs, dtb_includes = prepare_dtb_includes(args.kernel_source, metas[1].get('source_commit'), work)
    extra_dtb_overlays = []
    for overlay in args.dtb_overlay:
        extra_dtb_overlays.append(apply_cpu_model_overlay(work / 'board.dtb', overlay, work,
                                                        cpu_only=False, include_dirs=include_dirs))
    mainline_bindings = normalize_mainline_bindings(work / 'board.dtb')
    panel_selection = None
    if args.panel_vendor:
        panel_selection = select_panel_vendor(work / 'board.dtb', args.panel_vendor)
    # Omit the sort key from the shared entry so distro-managed entries take priority.
    os_release = b'PRETTY_NAME="Linux"\n'
    loader_config = work / 'loader.conf'
    loader_config.write_text('timeout 3\nconsole-mode keep\n')
    uki_sections = None
    if layout == 'uki':
        uki_name = 'linux-' + release + '.efi'
        uki = work / uki_name
        uki_sections = build_uki(ukify, work / 'linuxaa64.efi.stub', uki, work / 'Image',
                                work / 'initramfs', work / 'board.dtb', command_line,
                                release, os_release, work)
        esp_files = {'/EFI/Linux/' + uki_name: uki}
    else:
        entry = work / 'linux.conf'
        base = '/linux/' + release
        entry.write_text('title Linux\nversion ' + release + '\n'
                         'linux ' + base + '/linux\ninitrd ' + base + '/initrd\n'
                         'devicetree ' + base + '/board.dtb\noptions ' + command_line + '\n')
        esp_files = {base + '/linux': work / 'Image', base + '/initrd': work / 'initramfs',
                     base + '/board.dtb': work / 'board.dtb',
                     '/loader/entries/linux-' + release + '.conf': entry}
    esp_files.update({'/EFI/systemd/systemd-bootaa64.efi': work / 'systemd-bootaa64.efi',
                 '/EFI/BOOT/BOOTAA64.EFI': work / 'systemd-bootaa64.efi',
                 '/loader/loader.conf': loader_config})
    for path in esp_files.values():
        os.utime(path, (max(args.epoch, 315532800),) * 2)  # FAT dates start in 1980.
    esp = output / 'esp.img'
    require(sum(path.stat().st_size for path in esp_files.values()) + 2 * MIB < args.esp_size_mib * MIB, 'Payload exceeds ESP capacity')
    with esp.open('xb') as stream:
        stream.truncate(args.esp_size_mib * MIB)
    # Piano UFS exposes 4 KiB logical sectors; Linux rejects a smaller BPB
    # sector size even when firmware can read the filesystem.
    run(['mkfs.vfat', '--invariant', '-S', '4096', '-F', '32', '-n', 'SUNUEFI_ESP', esp])
    esp_tree = work / 'esp-tree'
    for destination, path in esp_files.items():
        target = esp_tree / destination.lstrip('/')
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    for path in [*esp_tree.rglob('*'), esp_tree]:
        os.utime(path, (max(args.epoch, 315532800),) * 2)
    # Copy the directory tree with preserved times too. mmd stamps directories
    # with wall-clock time, making otherwise identical product ESPs differ.
    for directory in sorted(esp_tree.iterdir()):
        run(['mcopy', '-s', '-m', '-i', esp, directory, '::/'])
    for destination, path in esp_files.items():
        verify = work / ('readback-' + destination.lstrip('/').replace('/', '-'))
        run(['mcopy', '-i', esp, '::' + destination, verify])
        require(sha(verify) == sha(path), 'ESP file readback differs: ' + path.name)
    if build_archive:
        archive_root(root, output / 'root.tar.zst', args.epoch)
    if build_root:
        ext4(root, output / 'root.ext4.img', args.root_size_mib, args.root_selector.split('=', 1)[1], args.epoch, rows, work)
    require({n: (s.st_mode, s.st_uid, s.st_gid, s.st_size, s.st_mtime_ns, s.st_ctime_ns) for n, s in rows.items()} ==
            {n: (s.st_mode, s.st_uid, s.st_gid, s.st_size, s.st_mtime_ns, s.st_ctime_ns) for n, s in scan_root(root, release).items()}, 'Rootfs changed while packaging')
    shutil.move(work / names[0], output / names[0])
    result = {'schema_version': 1, 'status': 'HOST_BUILT_NOT_DEVICE_READY', 'kernel_release': release, 'root_policy': args.root_selector,
              'command_line': command_line,
              'epoch': args.epoch, 'boot_layout': layout,
              'uki': {'sections': uki_sections, 'ukify_sha256': sha(ukify),
                      'stub_sha256': sha(stub)} if layout == 'uki' else None,
              'device_operation_performed': False, 'device_ready': False,
              'components': {**{name: {'sha256': value} for name, value in zip(('uefi', 'kernel', 'dtb', 'initramfs'), hashes)}, **efi_sources},
              'kernel_manifest_sha256': sha(kernel / 'manifest.json') if (kernel / 'manifest.json').is_file() else None,
              'partitions': {'esp': {'partlabel': 'sunuefi_esp', 'label': 'SUNUEFI_ESP', 'sector_bytes': 4096, 'capacity_bytes': esp.stat().st_size},
                             'root': {'partlabel': 'sunuefi_root', 'label': args.root_selector.split('=', 1)[1], 'capacity_bytes': args.root_size_mib * MIB if build_root else None}},
              'esp_files': list(esp_files),
              'metadata': {'archive': 'numeric uid/gid, modes, symlinks, hardlinks, xattrs and ACLs; mtime normalized except /usr/lib/clock-epoch' if build_archive else None,
                           'ext4': 'all inode uid/gid/mode/mtime and source xattrs/ACLs checked; ctime normalized; sparse source allocation not preserved' if build_root else None},
              'files': {}}
    if CLOCK_EPOCH in rows and stat.S_ISREG(rows[CLOCK_EPOCH].st_mode):
        result['clock_epoch'] = {'path': '/' + CLOCK_EPOCH,
                                 'mtime': inode_mtime(CLOCK_EPOCH, rows[CLOCK_EPOCH], args.epoch)}
    if dtb_derivation: result['dtb_derivation'] = dtb_derivation
    result['mainline_bindings'] = mainline_bindings
    if dtb_includes: result['dtb_includes'] = dtb_includes
    if extra_dtb_overlays: result['additional_dtb_overlays'] = extra_dtb_overlays
    if panel_selection: result['panel_selection'] = panel_selection
    shutil.rmtree(work)
    for path in sorted(output.iterdir()):
        if path.name == '.incomplete':
            continue
        result['files'][path.name] = {'bytes': path.stat().st_size, 'sha256': sha(path), 'format': 'raw-fat32' if path == esp else 'raw-ext4' if path.name == 'root.ext4.img' else 'tar-zstd' if path.name == 'root.tar.zst' else 'android-boot', 'expanded_bytes': path.stat().st_size}
    manifest = output / 'manifest.json'
    manifest.write_text(json.dumps(result, indent=2) + '\n')
    (output / 'SHA256SUMS').write_text(''.join(f'{sha(p)}  {p.name}\n' for p in sorted(output.iterdir()) if p.name not in ('.incomplete', 'SHA256SUMS')))
    incomplete.unlink()
    return result


def parser():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--cpu-model-overlay', type=Path)
    ap.add_argument('--dtb-overlay', type=Path, action='append', default=[])
    ap.add_argument('--kernel-source', type=Path, help='Matching kernel source for DT overlay includes')
    ap.add_argument('--panel-vendor', choices=('auto', 'boe', 'csot'))
    for name in ('uefi', 'kernel', 'dtb', 'initramfs', 'rootfs', 'output'):
        ap.add_argument('--' + name, type=Path, required=True)
    for name in ('uefi', 'kernel', 'dtb', 'initramfs'):
        ap.add_argument('--' + name + '-sha256')
    ap.add_argument('--kernel-release')
    ap.add_argument('--boot-layout', choices=('bls', 'uki'), default='bls',
                    help='Standard split kernel/initramfs entries (default), or unified kernel images')
    ap.add_argument('--rootfs-manifest', type=Path)
    ap.add_argument('--stub', type=Path,
                    help='ARM64 systemd EFI stub (default: from rootfs)')
    ap.add_argument('--systemd-boot', type=Path,
                    help='ARM64 systemd-boot EFI application (default: from rootfs)')
    ap.add_argument('--ukify', type=Path, default=Path('/usr/lib/systemd/ukify'),
                    help='systemd ukify build tool')
    ap.add_argument('--root-selector', default='LABEL=PIANOROOT')
    ap.add_argument('--esp-size-mib', type=int, default=512)
    ap.add_argument('--esp-only', action='store_true', help='Export the startup images without rebuilding a root image or archive')
    ap.add_argument('--root-size-mib', type=int)
    ap.add_argument('--root-archive', action='store_true',
                    help='Also export root.tar.zst when building a root.ext4.img')
    epoch = os.environ.get('SOURCE_DATE_EPOCH')
    if epoch is None:
        epoch = subprocess.check_output(
            ['git', '-C', ROOT, 'show', '-s', '--format=%ct', 'HEAD'], text=True).strip()
    ap.add_argument('--epoch', type=int, default=int(epoch))
    return ap


if __name__ == '__main__':
    try:
        manifest = package(parser().parse_args())
        print(json.dumps({'status': manifest['status'], 'files': manifest['files']}, indent=2))
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        raise SystemExit(str(error))
