"""Check the product MemoryMapLib display regions against the board and XBL DTBs."""
import hashlib
import json
from pathlib import Path
import re
import struct

from fdt import read_fdt
import piano_vendor_inputs as vendor_inputs

ROOT = Path(__file__).resolve().parents[1]
MEMORY_MAP = 'uefi/components/product-support/Library/MemoryMapLib/MemoryMapLib.c'
PRODUCT = 'config/piano-product.json'
DTB = vendor_inputs.BOARD_DTB
NATIVE_DTB = vendor_inputs.XBL_DTB
CLOCK_PE = 'upstream/Mu-Silicium/Binaries/piano/ProductFoundation/ClockDxe/ClockDxe.efi'
PINS = {
    DTB: vendor_inputs.BOARD_DTB_SHA256,
    NATIVE_DTB: vendor_inputs.XBL_DTB_SHA256,
    # Product staging retains CESTA startup clock refs; the immutable original
    # and exact derivation are checked by piano_inherited_clock.
    CLOCK_PE: 'abb63e6cc5d96dc2c3256f5a09ba0a30216150fa7aea595743d84ef067686f60',
    'upstream/Mu-Silicium/Silicon/Silicium/SiliciumPkg/Include/Library/MemoryMapLib.h': 'c60c4b80e81388d40148cc014a25f22a20a89a1722c6dd0f1e784efa3268816b',
    'upstream/Mu-Silicium/Silicon/Silicium/SiliciumPkg/Library/MemoryInitPeiLib/MemoryInitPei.c': 'dced274a5e31484b647e643fa255439a9a6f6eb5fc210671233614ed80ef2edb',
    'upstream/Mu-Silicium/Mu_Basecore/UefiCpuPkg/Library/ArmMmuLib/AArch64/ArmMmuLibCore.c': 'bf3be06245f00c6d1b24b94eb0068f607387780966297070836799fea2aa3521',
    'upstream/Mu-Silicium/Mu_Basecore/MdeModulePkg/Core/Dxe/Gcd/Gcd.c': '8e26b8c35c764b7d72039f9a1a4835b5da694c8dde662b05bd08b5d956bc5fb2',
    'upstream/Mu-Silicium/Mu_Basecore/ArmPkg/Drivers/CpuDxe/AArch64/Mmu.c': '173073a5a9e827be71aa0222e7af26c6122d159eb314f79bfcc07c6c95d3b533',
    'upstream/Mu-Silicium/Mu_Basecore/MdePkg/Include/Library/ArmLib.h': '45b870a9f883a953281bde367b8bc40aa1c79783d786d437a1a45bfdcbb8d97c',
    'upstream/Mu-Silicium/Mu_Basecore/MdeModulePkg/Core/Dxe/DxeMain.h': 'b0088aa8b24c9636a47a44b4349e51e9c55fb6151807fb7f2d89cea147242ea3',
}
WINDOWS = (
    ('Piano_Display_GCC', '/soc/clock-controller@100000', 0x100000, 0x1f4200, 0x1f5000),
    ('Piano_Display_DPU', '/soc/qcom,mdss_mdp@ae00000', 0xae00000, 0x93800, 0x94000),
    ('Piano_Display_DISPCC', '/soc/clock-controller@af00000', 0xaf00000, 0x20000, 0x20000),
    ('Piano_Display_CESTA', '/soc/cesta@af27000', 0xaf27000, 0x3000, 0x3000),
)
CESTA_NAMES = ('SDE_CRMB', 'SDE_CRMB_PT', 'SDE_CRMC', 'SDE_CRMV', 'SDE_CRM_COMMON')
CESTA_REGS = ((0xaf27000, 0x400), (0xaf27400, 0x400), (0xaf27800, 0x2000), (0xaf29800, 0x700), (0xaf29f00, 0x100))
SYMBOLS = {'NoHob': 0, 'AddMem': 1, 'AddDev': 2, 'HobOnlyNoCacheSetting': 3, 'AllocOnly': 4,
           'SYS_MEM': 0, 'MMAP_IO': 1, 'MEM_RES': 5, 'SYS_MEM_CAP': 0x703c07, 'EFI_RESOURCE_ATTRIBUTE_UNCACHEABLE': 0x400,
           'BsData': 4, 'EfiLoaderData': 2, 'EfiConventionalMemory': 7, 'EfiMemoryMappedIO': 11,
           'UNCACHED_UNBUFFERED_XN': 0, 'WRITE_BACK': 1, 'WRITE_BACK_XN': 1,
           'WRITE_THROUGH_XN': 5, 'NS_DEVICE': 6, 'DEVICE': 6, 'ARM_MEMORY_REGION_ATTRIBUTE_DEVICE': 6}
ROW = re.compile(r'\{\s*"([^"\n]+)"\s*,\s*(0x[\da-fA-F]+)\s*,\s*(0x[\da-fA-F]+)\s*,\s*([^,{}]+),\s*([^,{}]+),\s*([^,{}]+),\s*([^,{}]+),\s*([^,{}]+)\}')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def number(token):
    token = token.strip()
    if token in SYMBOLS:
        return SYMBOLS[token]
    if re.fullmatch(r'0x[\da-fA-F]+|\d+', token):
        return int(token, 0)
    raise ValueError('Unsupported typed descriptor token: ' + token)


def span(base, size):
    if type(base) is not int or type(size) is not int or base < 0 or size <= 0 or base > (1 << 64) - 1 - size:
        raise ValueError('Invalid/overflowing span')
    return base, base + size


def overlaps(a, b):
    return a[0] < b[1] and b[0] < a[1]


def parse_native(data):
    text = data.decode()
    array = re.search(r'STATIC\s+EFI_MEMORY_REGION_DESCRIPTOR\s+gMemoryDescriptor\[\]\s*=\s*\{(.*?)\n\};', text, re.S)
    if not array:
        raise ValueError('Native typed array boundary changed')
    rows = []
    for match in ROW.finditer(array[1]):
        name, base, size, *tokens = match.groups()
        values = [number(token) for token in tokens]
        bounds = span(int(base, 16), int(size, 16))
        if len(name) >= 32 or (bounds[0] | bounds[1]) & 4095:
            raise ValueError('Native name/page bounds invalid')
        rows.append({'name': name, 'base': bounds[0], 'end': bounds[1], 'size': bounds[1] - bounds[0],
                     'hob': values[0], 'resource': values[1], 'resource_attrs': values[2],
                     'memory_type': values[3], 'arm_attrs': values[4]})
    if len(rows) != array[1].count('{') or len({r['name'] for r in rows}) != len(rows):
        raise ValueError('Skipped/duplicate native descriptors')
    for i, a in enumerate(rows):
        for b in rows[i + 1:]:
            if not overlaps((a['base'], a['end']), (b['base'], b['end'])):
                continue
            role = all(r['hob'] == 2 and r['resource'] == 1 and r['memory_type'] == 11 and r['arm_attrs'] == 6 for r in (a, b))
            contains = (a['base'] <= b['base'] and b['end'] <= a['end']) or (b['base'] <= a['base'] and a['end'] <= b['end'])
            if not role or not contains or a['resource_attrs'] != b['resource_attrs']:
                raise ValueError('Conflicting existing native descriptors')
    return rows


def validate(inputs, native_data, owners=()):
    tree = read_fdt(inputs[DTB])['tree']
    native_tree = read_fdt(inputs[NATIVE_DTB])['tree']
    rows = parse_native(native_data)
    if len(rows) != 49 + len(WINDOWS):
        raise ValueError('Unexpected product memory descriptor count')
    protected = [(r['name'], (r['base'], r['end'])) for r in rows[:-len(WINDOWS)]]
    if len(owners) > 64:
        raise ValueError('Too many explicit owners')
    for owner in owners:
        if set(owner) != {'name', 'base', 'size'} or not isinstance(owner['name'], str):
            raise ValueError('Malformed owner record')
        protected.append((owner['name'], span(owner['base'], owner['size'])))
    windows = []
    for row, (name, path, base, raw_size, page_size) in zip(rows[-len(WINDOWS):], WINDOWS):
        if (row['name'], row['base'], row['size']) != (name, base, page_size):
            raise ValueError('Display memory range differs: ' + name)
        if (row['hob'], row['resource'], row['resource_attrs'],
                row['memory_type'], row['arm_attrs']) != (2, 1, 0x400, 11, 6):
            raise ValueError('Display MMIO attributes differ: ' + name)
        cesta = name == 'Piano_Display_CESTA'
        props = (native_tree if cesta else tree).get(path)
        if cesta:
            expected_reg = b''.join(struct.pack('>II', *r) for r in CESTA_REGS)
            expected_names = '\0'.join(CESTA_NAMES).encode() + b'\0'
            if not props or props.get('reg') != expected_reg or props.get('reg-names') != expected_names:
                raise ValueError('Native CESTA exact reg/name changed')
            cursor = base
            for start, length in CESTA_REGS:
                if start != cursor:
                    raise ValueError('CESTA role has a gap or overlap')
                cursor = span(start, length)[1]
            if cursor != base + raw_size:
                raise ValueError('CESTA role union changed')
            # Independent Android ROM corroboration, not the source of a
            # guessed FAR envelope. Preserve the unrelated CRM base/RSC roles.
            crm = tree.get('/soc/crm@af21000', {})
            corroborated = b''.join(struct.pack('>II', *r) for r in ((0xaf21000, 0x6000), *CESTA_REGS))
            if crm.get('reg') != corroborated or tree.get('/soc/syscon@af27800', {}).get('reg') != struct.pack('>II', 0xaf27800, 0x2000):
                raise ValueError('Android CRM/CRMC corroboration changed')
        elif not props or props.get('reg', b'')[:8] != struct.pack('>II', base, raw_size):
            raise ValueError('ROM exact reg changed: ' + path)
        if path.endswith('mdss_mdp@ae00000') and props.get('reg-names', b'').split(b'\0')[0] != b'mdp_phys':
            raise ValueError('ROM DPU resource identity changed')
        if not cesta and path != WINDOWS[1][1] and len(props['reg']) != 8:
            raise ValueError('Clock-controller reg tuple changed')
        bounds = span(base, page_size)
        if base & 4095 or page_size != (raw_size + 4095) & ~4095 or bounds[1] > 0x80000000:
            raise ValueError('Display envelope/page boundary invalid')
        for owner, occupied in protected:
            if overlaps(bounds, occupied):
                raise ValueError('Display mapping conflicts with ' + owner)
        for previous in windows:
            if overlaps(bounds, (previous['base'], previous['end'])):
                raise ValueError('Display windows overlap')
        windows.append({'name': name, 'path': path, 'base': base, 'size': page_size, 'end': bounds[1],
                        'raw_size': raw_size, 'padding_bytes': page_size - raw_size,
                        'hob': 'AddDev', 'resource_type': 'MMAP_IO', 'resource_attrs': 'EFI_RESOURCE_ATTRIBUTE_UNCACHEABLE',
                        'memory_type': 'EfiMemoryMappedIO', 'arm_attrs': 'ARM_MEMORY_REGION_ATTRIBUTE_DEVICE'})
    return len(rows), windows


def source_files(root=ROOT):
    root = Path(root)
    return tuple(dict.fromkeys((root / 'tools/piano_display_mapping.py',
                               root / MEMORY_MAP, root / PRODUCT,
                               *(root / p for p in PINS),
                               *vendor_inputs.source_files(root))))


def inspect(root, owners=()):
    root = Path(root)
    vendor_record = vendor_inputs.record(root)
    inputs = {}
    for relative in ('tools/piano_display_mapping.py', MEMORY_MAP, PRODUCT, *PINS):
        path = root / relative
        if path.is_symlink():
            raise ValueError('Display mapping input is a symlink: ' + relative)
        data = path.read_bytes()
        if relative in PINS and digest(data) != PINS[relative]:
            raise ValueError('Display mapping source SHA drift: ' + relative)
        inputs[relative] = data
    source = inputs[MEMORY_MAP]
    if digest(source) != json.loads(inputs[PRODUCT])['memory_map_sha256']:
        raise ValueError('Product MemoryMapLib source hash mismatch')
    count, windows = validate(inputs, source, owners)
    if any((root / p).read_bytes() != b for p, b in inputs.items()) or vendor_inputs.record(root) != vendor_record:
        raise ValueError('Display mapping inputs changed during validation')
    return {
        'rows': count, 'windows': windows, 'owners': list(owners),
        'source_inputs': {p: {'sha256': digest(b), 'bytes': len(b)} for p, b in inputs.items()},
        'vendor_inputs': vendor_record, 'hardware_verified': False, 'register_access_authorized': False,
    }


def verify(root, memory, record):
    if record != inspect(root, record.get('owners', ())):
        raise ValueError('Display mapping record differs from the product inputs')
    if memory.is_symlink() or not memory.is_file() or memory.read_bytes() != (Path(root) / MEMORY_MAP).read_bytes():
        raise ValueError('Staged memory map differs from the product source')
    return True
