#!/usr/bin/env python3
"""Prepare one PianoUEFI product integration candidate; host-only, no device."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import struct
import uuid

from product_contract import ROOT, validate
from prepare_product_pump import prepare as prepare_pump
from product_payload_digest import digest_header
from simpleinit_build_identity import inspect as inspect_simpleinit
from prepare_gui_profile import SETUP_DSC_ADDITIONS, SETUP_FV_MODULES
from prepare_product_early_memory import (OBJECT_DXE_FILES, OBJECT_DXE_SOURCES, prepare as prepare_early_memory,
                                          verify as verify_early_memory)
from prepare_product_handoff import prepare as prepare_handoff, stage_provider, verify_provider
import piano_display_mapping as display_mapping
import piano_vendor_inputs as vendor_inputs
from core_source import PRODUCT_CORE_INF, inf_section, product_sources

SIMPLEINIT_BOOT_MODULE='Applications/SimpleInitBoot/SimpleInitBoot.inf'
ANDROID_BOOT_MODULE='Applications/AndroidBoot/AndroidBoot.inf'
UNIXNU_PAYLOAD_MODULE='Drivers/PianoPayloadDxe/PianoPayloadDxe.inf'
UNIXNU_EXTERNAL_MODULES=(
    'UniXNUPkg/Application/UniXNU/UniXNU.inf',
    'UniXNUPkg/Driver/UniXNUDxe/UniXNUDxe.inf',
    'UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.inf',
    'DarwinBootPkg/Driver/DarwinBoot.inf',
)
BOOT_PICKER_MODULE='MdeModulePkg/Application/BootManagerMenuApp/BootManagerMenuApp.inf'
OS_BOOT_SOURCE_BUDGET=128*1024*1024
PIANO_FIRMWARE='vendor/firmware'
POGO_FIRMWARE_NAME='nanosic/MCU_Upgrade.bin'
# Indexed by the touch lcd-id level, like firmware-name in the Linux DT
TOUCH_FIRMWARE_NAMES=(('Csot','novatek/novatek_nt36532_piano_fw_csot.bin'),('Boe','novatek/novatek_nt36532_piano_fw_boe.bin'))
PRODUCT_FLAGS=('PIANO_USB_SERVICE=1','PIANO_USB_EP0=1','PIANO_USB_FASTBOOT=1','PIANO_USB_SCREENSHOT=1',
    'PIANO_USB_UFS_FETCH=1','PIANO_USB_RAM_BOOT=1','PIANO_USB_POWER_PROBE=1','PIANO_UFS_BLOCKIO=1',
    'PIANO_UFS_PRODUCT_STORAGE=1','PIANO_PRODUCT_NATIVE_LATE=1','PIANO_USB_HOST=1')
NATIVE_NAMES=vendor_inputs.NATIVE_NAMES
EARLY_DXE_SOURCE='vendor/piano/early-dxe/EnvDxeEnhanced'
EARLY_DXE_NAMES=('EnvDxeEnhanced.inf','EnvDxeEnhanced.efi','EnvDxeEnhanced.depex')
EARLY_DXE_PROVENANCE_SHA256='7395e9f88c3810aff7014d661569a32faba248c373d68a12c210c02f3c50a694'
DISK_MODULES=('MdeModulePkg/Universal/Disk/DiskIoDxe/DiskIoDxe.inf',
    'MdeModulePkg/Universal/Disk/PartitionDxe/PartitionDxe.inf',
    'MdeModulePkg/Universal/Disk/UnicodeCollation/EnglishDxe/EnglishDxe.inf','FatPkg/EnhancedFatDxe/Fat.inf')
HOST_MODULES=('MdeModulePkg/Bus/Pci/XhciDxe/XhciDxe.inf','MdeModulePkg/Bus/Usb/UsbBusDxe/UsbBusDxe.inf',
    'MdeModulePkg/Bus/Usb/UsbKbDxe/UsbKbDxe.inf','MdeModulePkg/Bus/Usb/UsbMouseDxe/UsbMouseDxe.inf',
    'MdeModulePkg/Bus/Usb/UsbMassStorageDxe/UsbMassStorageDxe.inf')
ACPI_MODULES=('MdeModulePkg/Universal/Acpi/AcpiTableDxe/AcpiTableDxe.inf',
              'MdeModulePkg/Universal/Acpi/AcpiPlatformDxe/AcpiPlatformDxe.inf')
SMBIOS_MODULES=('MdeModulePkg/Universal/SmbiosDxe/SmbiosDxe.inf',
                'SiliciumPkg/Drivers/SmBiosTableDxe/SmBiosTableDxe.inf')
ACPI_TABLES='pianoProductPkg/AcpiTables/AcpiTables.inf'


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def simpleinit_boot_guid_header(root=ROOT):
    inf=root/'uefi/components/product-support'/SIMPLEINIT_BOOT_MODULE
    guid,=(uuid.UUID(line.split('=',1)[1].strip()) for line in inf.read_text().splitlines()
           if line.strip().startswith('FILE_GUID ='))
    first,second,third=guid.fields[:3]
    tail=','.join(f'0x{byte:02x}' for byte in guid.bytes[8:])
    return ('STATIC CONST EFI_GUID mPianoSimpleInitBootFileGuid='
            f'{{0x{first:08x},0x{second:04x},0x{third:04x},{{{tail}}}}};\n')


def verify_display_mapping(root,target,record):
    if set(record)!={'mapping','compiled_into_product','hardware_verified','register_access_authorized'} or \
       record['compiled_into_product'] is not True or record['hardware_verified'] is not False or \
       record['register_access_authorized'] is not False:
        raise ValueError('Product display mapping binding or readiness metadata changed')
    memory=Path(target)/'Library/MemoryMapLib/MemoryMapLib.c'
    return display_mapping.verify(root, memory, record['mapping'])


def component_headers(root, sources):
    # The separately linked ext4 library also exports headers to ProductCore.
    components = root / 'uefi/components'
    folders = {path.parent for name, path in sources.items()
               if '/' not in name and path.parent.parent == components}
    folders.add(components / 'ext4')
    headers = [path for folder in sorted(folders) for path in sorted(folder.glob('*.h'))]
    headers.extend((components / 'ext4').glob('*.inc'))
    if len({path.name for path in headers}) != len(headers) or any(p.is_symlink() for p in headers):
        raise ValueError('Ambiguous or symlinked ProductCore component header')
    return headers


def stage_core_sources(root, app, sources):
    # Cold boot files, OS loader and late handoff have separate staging checks.
    for name, path in sources.items():
        if '/' not in name and name not in OBJECT_DXE_FILES:
            shutil.copyfile(path, app / name)
    for path in component_headers(root, sources):
        if path.name not in sources:
            shutil.copyfile(path, app / path.name)


def verify_core_sources(root, app, sources):
    inf = app / 'ProductCore.inf'
    if inf.is_symlink() or not inf.is_file() or inf.read_bytes() != (root / PRODUCT_CORE_INF).read_bytes():
        raise ValueError('Staged ProductCore.inf differs from the product source')
    files = {path.name: path for path in component_headers(root, sources)}
    for name, path in (files | sources).items():
        copy = app / name
        if copy.is_symlink() or not copy.is_file() or sha(copy) != sha(path):
            raise ValueError('Stale or missing ProductCore source: ' + name)


def observation_files(sources):
    families = {name: {} for name in ('early-memory', 'guarded-read', 'display-rail')}
    for name, path in sources.items():
        family = path.parent.name
        if family in families and name not in OBJECT_DXE_SOURCES:
            families[family][name] = path
    if not all(any(name.endswith('.c') for name in rows) for rows in families.values()):
        raise ValueError('ProductCore INF omits a DXE observation family')
    return families


def observation_record(sources):
    families = observation_files(sources)
    return {'status':'READ_ONLY_DXE_OBSERVATION_BOUND_UNTESTED','phase':'DXE_AFTER_FOUNDATION_BEFORE_RAM_INVENTORY_UFS_USB',
            'platform_bound':True,'device_validated':False,'sec_early_ready':False,
            'high_ddr_mapped':False,'memory_ownership_granted':False,
            'sources':[name for rows in families.values() for name in rows],
            'families':{family:{name:sha(path)for name,path in sorted(rows.items())}for family,rows in families.items()}}


def verify_observation_families(sources, app, record):
    if record != observation_record(sources):
        raise ValueError('Prepared DXE observation families differ from canonical sources')
    inf = app / 'ProductCore.inf'
    if 'PianoProductSmem.c' not in sources:
        raise ValueError('ProductCore INF omits the SMEM observer')
    if ('gEfiEventExitBootServicesGuid' not in inf_section(inf, 'Guids') or
            'gEfiCpuArchProtocolGuid' not in inf_section(inf, 'Protocols')):
        raise ValueError('ProductCore INF omits actual DXE observation event or CPU protocol declaration')


def os_boot_files(root):
    folder = root / 'uefi/components/os-boot'
    files = {path.relative_to(folder).as_posix():path for path in sorted(folder.rglob('*'))
             if path.is_file() and '__pycache__' not in path.parts}
    if not files or any(path.is_symlink() for path in files.values()):
        raise ValueError('Canonical OS boot inputs must be ordinary owned files')
    return files


def shared_boot_headers(root):
    """Core headers keyed by subsystem path, matching the canonical includes."""
    folder=root/'uefi/core'
    return {path.relative_to(folder).as_posix():path for path in folder.rglob('*')
            if path.is_file() and path.suffix in ('.h','.inc') and path.name!='NativeProbeTable.h'}


def prepare_os_boot(root,app):
    """Byte-identical shared code; preserve its canonical relative includes."""
    files=os_boot_files(root)
    shutil.copytree(root/'uefi/components/os-boot',app/'Components/os-boot',
                    ignore=shutil.ignore_patterns('__pycache__'))
    # Preserve components/os-boot -> ../../core in the generated module.
    # ordinary quoted PianoFastbootLaunch.h include used by CpuImageLoan.
    headers=shared_boot_headers(root)
    for name,path in headers.items():
        destination=app/'core'/name;destination.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(path,destination)
    return {'status':'SHARED_IMPLEMENTATION_COMPILED_PLATFORM_NOT_READY',
            'platform_bound':False,'full_ddr_verified':False,'start_enabled':False,
            'configured_source_budget_bytes':OS_BOOT_SOURCE_BUDGET,
            'sources':['Components/os-boot/' + name for name in files],
            'canonical_files':{name:sha(path)for name,path in sorted(files.items())},
            'shared_headers':{name:sha(path)for name,path in sorted(headers.items())}}


def verify_os_boot(root,app,record):
    """Freshness includes actual compiled copies, not just a canonical hash."""
    expected={name:sha(path)for name,path in sorted(os_boot_files(root).items())}
    headers={name:sha(path)for name,path in sorted(shared_boot_headers(root).items())}
    if record.get('canonical_files')!=expected or record.get('shared_headers')!=headers or record.get('sources')!=['Components/os-boot/' + name for name in expected]:
        raise ValueError('Prepared shared OS boot identity differs from canonical sources')
    actual={path.relative_to(app/'Components/os-boot').as_posix():sha(path)
            for path in (app/'Components/os-boot').rglob('*')if path.is_file() and '__pycache__' not in path.parts}
    if actual!=expected:raise ValueError('ProductCore OS boot compiled copies are stale or missing')
    for name,digest in headers.items():
        flat=app/Path(name).name
        for path in (app/'core'/name,flat):
            if not path.is_file() or sha(path)!=digest:
                raise ValueError('ProductCore shared OS boot include identity mismatch: '+name)
    inf = app / 'ProductCore.inf'
    if (not set(record['sources']) <= set(inf_section(inf, 'Sources')) or
            'SynchronizationLib' not in inf_section(inf, 'LibraryClasses')):
        raise ValueError('ProductCore INF omits actual shared OS boot sources or synchronization')
    return True


def verify_product_low_heap(dtb):
    """Check that the board DTB still reserves the regions excluded from the DXE heap."""
    from plan_piano_dram import extract_dt
    dt=extract_dt(dtb)
    expected={'/reserved-memory/adspslpi_region@9ee00000':(0xB8200000,0xBD980000),
              '/reserved-memory/hwfence-shmem':(0xD4E23000,0xD5100000)}
    for path,bounds in expected.items():
        rows=[row for row in dt['fixed']if row['path']==path]
        if len(rows)!=1 or (rows[0]['base'],rows[0]['end'])!=bounds or not rows[0]['no_map']:
            raise ValueError('Product low heap fixed owner changed: '+path)
    return {'phase':'COLD_BOOT_ONLY','named_hob_arena':{'base':0xBD980000,'end':0xD4E23000},
                 'upper_resource':{'base':0xD5100000,'end':0xD8000000},
                 'excluded_from_phit_allocator_and_cpu_map':[[0xBD930000,0xBD980000],[0xD4E23000,0xD5100000]],
                 'other_native_cache_attributes_changed':False,'high_ddr_added':False}


def pinned_firmware(root,name):
    """One blob from the tracked firmware components, named by its rootfs path"""
    base=Path(root)/PIANO_FIRMWARE
    for manifest in sorted(base.glob('*/manifest.json')):
        data=json.loads(manifest.read_text())
        directory=PurePosixPath(data.get('directory','.'))
        for filename,item in data['files'].items():
            if (directory/PurePosixPath(filename)).as_posix()!=name:continue
            content=(manifest.parent/filename).read_bytes()
            digest=hashlib.sha256(content).hexdigest()
            if len(content)!=item['bytes'] or digest!=item['sha256']:
                raise ValueError(name+' differs from its firmware manifest')
            return content,digest
    raise ValueError('Firmware not found in tracked components: '+name)


def c_array(name,raw):
    rows=[','.join('0x%02x'%value for value in raw[index:index+24]) for index in range(0,len(raw),24)]
    return 'STATIC CONST UINT8 '+name+'[]={\n'+',\n'.join(rows)+'\n};\n'


def prepare_pogo_firmware(root,app):
    """Embed the cover keyboard MCU RAM firmware that Linux loads"""
    data,digest=pinned_firmware(root,POGO_FIRMWARE_NAME)
    header=data[0x7FC0:0x8000]
    if len(header)!=64 or header[:7]!=b'NANO IC':
        raise ValueError('Unexpected keyboard MCU firmware layout')
    size=struct.unpack_from('<I',header,48)[0]
    if not size or size%4 or size>0x10000 or 0x8000+size>len(data):
        raise ValueError('Unexpected keyboard MCU firmware layout')
    code=data[0x8000:0x8000+size]
    (app/'PianoPogoMcuFirmware.h').write_text(
        '// Generated from '+PIANO_FIRMWARE+'/'+POGO_FIRMWARE_NAME+', not tracked\n'
        '#define PIANO_POGO_MCU_FIRMWARE_SHA256 "'+digest+'"\n'+
        c_array('mPianoPogoMcuImageHeader',header)+c_array('mPianoPogoMcuCode',code))
    return {'source':PIANO_FIRMWARE+'/'+POGO_FIRMWARE_NAME,'sha256':digest,'ram_code_bytes':size,
            'version':header[31:48].split(b'\0')[0].decode('ascii','replace')}


def prepare_touch_firmware(root,app):
    """Embed both per-panel NT36532 touch firmware images that Linux downloads"""
    text='// Generated from '+PIANO_FIRMWARE+'/novatek, not tracked\n';record={}
    for panel,name in TOUCH_FIRMWARE_NAMES:
        data,digest=pinned_firmware(root,name)
        if not 0x2000<=len(data)<=0x100000 or len(data)%0x1000:raise ValueError('Unexpected touch firmware size: '+name)
        text+='#define PIANO_TOUCH_FIRMWARE_'+panel.upper()+'_SHA256 "'+digest+'"\n'+c_array('mPianoTouchFirmware'+panel,data)
        record[panel.lower()]={'source':PIANO_FIRMWARE+'/'+name,'sha256':digest,'bytes':len(data)}
    (app/'PianoTouchFirmware.h').write_text(text)
    return record


def backend_status():
    # Integration/validation state is separate from the required enabled set.
    return {
      'gop':{'status':'IMPLEMENTED_INHERITED_FRAMEBUFFER','physical_evidence':'test84 real GOP screenshot; product untested'},
      'physical_keys':{'status':'IMPLEMENTED_PMIC_READONLY','physical_evidence':'tests23/24; product input retirement untested'},
      'pogo_keyboard_touchpad':{'status':'IMPLEMENTED_UNTESTED','transport':'QUP1 SE6 GENI I2C FIFO/PIO, 1 MHz, no DMA',
        'physical_evidence':'MCU RAM firmware verified; cover attachment and runtime commands accepted; clean release before Linux',
        'missing':'physical keystrokes, touchpad clicks/motion and unplug/replug'},
      'touchscreen':{'status':'IMPLEMENTED_UNTESTED','transport':'QUP1 SE2 hardware SPI with polled GPI1 DMA and an owned SMMU domain',
        'sequence':'Linux nt36xxx probe without a DRM panel follower: eng reset, chip-ID trim, per-panel host download, THP frames',
        'physical_evidence':'the replaced GPIO transport loaded firmware but failed frame checksums during touch; the GPI transport has not run on the tablet',
        'missing':'GPI register access, chip identity, complete frame checksums, menu clicks and clean DMA/domain retirement on the tablet'},
      'dma_smmu':{'status':'IMPLEMENTED_STRICT_OWNERS','physical_evidence':'test91 readonly fetch and exact combined USB/UFS retirement passed; resident product retirement still untested','ram_partition_inventory':'AUDITED_NATIVE_ABI_LINKED_UNTESTED','smem_observation':'READ_ONLY_COLD_SEC_AND_DXE_BOUND_UNTESTED','sec_early_ready':False,'high_ddr_mapped':False,'high_ram_ownership_verified':False},
      'ufs_blockio_read_write':{'status':'RESERVED_VOLUME_BACKEND_UNPROVISIONED','original_media':'READ_ONLY','missing':'explicit permanent reservation, provisioning approval and product physical RW acceptance'},
      'gpt':{'status':'IMPLEMENTED_READ','physical_evidence':'real UFS GPT reads; product untested'},
      'fat_simplefilesystem':{'status':'IMPLEMENTED_READ_ONLY_VOLUMES','physical_evidence':'7 read-only SFS, bounded FAT RW test86; product untested'},
      'persistent_variables':{'status':'PERSIST_FILE_BOOT_SERVICES','path':'persist/sunuefi/nvram-{a,b}.bin','ordinary_nv_restored_via':'SetVariable','physical_evidence':'two CRC-checked copies saved and restored across product reboots; clean ext4 unmount before Linux handoff','runtime_nv_set_supported':False,'authenticated_variables_persisted':False,'standard_fvb_activated':False},
      'uefi_shell':{'status':'RESIDENT_STANDARD_SHELL','physical_evidence':'product Shell and menu navigation with Fastboot responding','startup_options':'-nostartup -nointerrupt -nomap'},
      'setup_hii':{'status':'RESIDENT_STANDARD_UIAPP','physical_evidence':'Chinese scaled setup and cooperative return to menu'},
      'simpleinit':{'status':'RESIDENT_PRODUCT_GUI','defaults':'config/simpleinit.static.uefi.cfg','user_settings':'UEFI variable SimpleInitConfig','physical_evidence':'landscape Chinese menu; existing Linux booted'},
      'usb_device_fastboot':{'status':'RESIDENT_SERVICE','physical_evidence':'Fastboot responds in product menu, Setup and Shell; clean DMA/SMMU/clock retirement before Linux','navigation_commands':['oem setup','oem shell','oem simpleinit'],'navigation_physical_validation':True,'current_download_limit_bytes':67108864,'target_download_limit_bytes':1073741824,'known_issue':'first Shell bulk-IN response has stalled on-device; reconnection behavior not resolved'},
      'usb_host':{'status':'IMPLEMENTED_UNTESTED','role':'device (Fastboot) by default; xHCI host while the PMIH010X Type-C status reports an attached sink and a UI waits for input',
        'dma':'owned USB0 SMMU domain; WC common buffers, 1 MiB bounce arena for streaming','mass_storage':'READ_ONLY','vbus_control':False,
        'missing':'VBUS and port-role control (factory UEFI leaves Type-C sink-only); keyboard/mouse/hub/storage enumeration, unplug and host-session release before Linux'},
      'debug_logs_screenshot':{'status':'IMPLEMENTED_FASTBOOT','physical_evidence':'test82 ramlog and84 screenshot; product UI snapshots untested'},
      'efi_android_linux_boot':{'status':'PARTIAL','shared_os_loader':'COMPILED_PLATFORM_NOT_READY','source_budget_bytes':OS_BOOT_SOURCE_BUDGET,'platform_bound':False,'full_ddr_verified':False,'missing':'approved SFS/path source, independent BS fence, actual full-DDR and all-owner EFI handoff binding; generic Android/Recovery/Windows handoff'},
      'os_exit':{'status':'NATIVE_LATE_APP_HOOK_AND_ROOT_PROVIDER_BOUND_UNTESTED','os_image_armed':False,'full_ddr_verified':False,'missing':'live full-DDR authority, actual selected OS Arm and device acceptance'},
    }


def early_dxe_files(root):
    folder=Path(root)/EARLY_DXE_SOURCE
    return tuple(folder/name for name in (*EARLY_DXE_NAMES,'provenance.json'))


def stage_early_dxe(root):
    folder=Path(root)/EARLY_DXE_SOURCE
    provenance=(folder/'provenance.json').read_bytes()
    if hashlib.sha256(provenance).hexdigest()!=EARLY_DXE_PROVENANCE_SHA256:
        raise ValueError('EnvDxeEnhanced provenance SHA256 mismatch')
    record=json.loads(provenance);data={}
    for name in EARLY_DXE_NAMES:
        raw=(folder/name).read_bytes();expected=record['files'][name]
        if len(raw)!=expected['bytes'] or hashlib.sha256(raw).hexdigest()!=expected['sha256']:
            raise ValueError('EnvDxeEnhanced source length/SHA256 mismatch: '+name)
        data[name]=raw
    vendor_inputs.validate_pe(data['EnvDxeEnhanced.efi'])
    vendor_inputs.validate_depex(data['EnvDxeEnhanced.depex'])
    # This APRIORI driver still runs through DXE dispatch with its original
    # DEPEX. It is separate from the thirteen runtime-loaded Foundation PEs.
    target=Path(root)/'upstream/Mu-Silicium/Binaries/piano/Stage0/EnvDxeEnhanced'
    target.mkdir(parents=True,exist_ok=True)
    for name,raw in data.items():(target/name).write_bytes(raw)


def native_modules(root,app,inputs=None):
    stage_early_dxe(root)
    if NATIVE_NAMES!=vendor_inputs.NATIVE_NAMES:raise ValueError('Product native names differ from fixed vendor bundle')
    catalog=(inputs if inputs is not None else vendor_inputs.load(root))['native_drivers']
    table=['typedef struct { CONST CHAR8 *Name; EFI_GUID Guid; CONST UINT8 *Depex; UINTN DepexBytes; } NATIVE_IMAGE;']
    ffs=[];identities={}
    for index,name in enumerate(NATIVE_NAMES):
        row=catalog[name];source=Path(row['pe_path'])
        if sha(source)!=row['pe_sha256']:raise ValueError('Native PE hash mismatch: '+name)
        destination=root/'upstream/Mu-Silicium/Binaries/piano/ProductFoundation'/name
        destination.mkdir(parents=True,exist_ok=True)
        target=destination/(name+'.efi')
        retention=None
        if name=='ClockDxe':
            # Keep ABL's active display path while the same real provider serves
            # UFS/USB. Original capture stays immutable; expose the derivation.
            from piano_inherited_clock import derive
            derived,retention=derive(source.read_bytes());target.write_bytes(derived)
        else:shutil.copyfile(source,target)
        dep=Path(row['depex_path']).read_bytes() if row['depex_path'] else b'\x06\x08'
        table.append(f'STATIC CONST UINT8 mDepex{index}[]={{'+','.join(hex(value) for value in dep)+'};')
        ffs.append(f'  FILE FREEFORM = {row["file_guid"]} {{\n    SECTION PE32 = Binaries/piano/ProductFoundation/{name}/{name}.efi\n  }}')
        identities[name]={'pe_sha256':sha(target),'depex_sha256':hashlib.sha256(dep).hexdigest(),'file_guid':row['file_guid']}
        if retention is not None:
            identities[name]['original_pe_sha256']=row['pe_sha256']
            identities[name]['inherited_clock_retention']=retention
    table.append('STATIC CONST NATIVE_IMAGE mNativeImages[]={')
    for index,name in enumerate(NATIVE_NAMES):
        guid=uuid.UUID(catalog[name]['file_guid']);literal='{0x%08X,0x%04X,0x%04X,{'%guid.fields[:3]+','.join(f'0x{value:02X}' for value in guid.bytes[8:])+'}}'
        table.append('{"'+name+'",'+literal+f',mDepex{index},sizeof(mDepex{index})'+'},')
    table.append('};');(app/'NativeProbeTable.h').write_text('\n'.join(table)+'\n')
    return '\n'.join(ffs)+'\n',identities


def prepare(root=ROOT):
    contract=validate(json.loads((root/'config/piano-product.json').read_text()))
    inputs=vendor_inputs.load(root)
    vendor_record=vendor_inputs.record(root,inputs)
    source=root/'uefi/core'
    sources = product_sources(root)
    handoff_hooks=prepare_handoff(root,apply=True)
    prepare_pump(root,apply=True)
    from prepare_product_ui import prepare as prepare_ui
    ui=prepare_ui(root,apply=True)
    product_app=root/'artifacts/simpleinit/product'
    simpleinit=inspect_simpleinit(root/'build/simpleinit-product-edk2',product_app,True)
    if json.loads((product_app/'build-ok.json').read_text())!=simpleinit:raise ValueError('Product SimpleInit build identity stale')
    header,app_identity=digest_header(product_app/'SimpleInit.efi')
    raw=(product_app/'SimpleInit.efi').read_bytes()
    (product_app/'app-payload.bin').write_bytes(struct.pack('<16sIIQ32s',b'SUNUEFI-APPv1\0',1,64,len(raw),hashlib.sha256(raw).digest())+raw)
    target=root/'uefi/platforms/pianoProductPkg'
    if target.exists():shutil.rmtree(target)
    shutil.copytree(root/'uefi/platforms/pianoProbePkg',target)
    for path in target.rglob('*'):
        if path.is_file() and path.suffix in ('.inf','.dsc','.dec','.fdf','.py'):
            path.write_text(path.read_text().replace('pianoProbe','pianoProduct'))
    for suffix in ('dsc','dec','fdf'):(target/f'pianoProbe.{suffix}').rename(target/f'pianoProduct.{suffix}')
    shutil.rmtree(target/'Library/Stage0BootManagerLib')
    shutil.rmtree(target/'Library/RamLogSerialPortLib')
    shutil.copytree(root/'uefi/components/product-support',target,dirs_exist_ok=True)
    shutil.copytree(root/'uefi/components/android-boot/Applications/AndroidBoot',target/'Applications/AndroidBoot',dirs_exist_ok=True)
    shutil.copyfile(root/'uefi/components/android-boot/Include/PianoAndroidHandoff.h',target/'Applications/AndroidBoot/PianoAndroidHandoff.h')
    shutil.copytree(root/'uefi/components/unixnu/Drivers/PianoPayloadDxe',target/'Drivers/PianoPayloadDxe',dirs_exist_ok=True)
    shutil.copyfile(root/'uefi/components/unixnu/Include/PianoUnixnuHandoff.h',target/'Drivers/PianoPayloadDxe/PianoUnixnuHandoff.h')
    shutil.copytree(root/'uefi/components/acpi',target/'AcpiTables')
    shutil.copytree(root/'uefi/components/smbios',target/'Library/PianoSmBiosTableLib')
    app = target / 'Applications/ProductCore'
    stage_core_sources(root, app, sources)
    from fdt import read_fdt
    nodes=read_fdt((root/vendor_inputs.XBL_DTB).read_bytes())['tree']
    tables=[props['table'] for path,props in nodes.items()
            if path.endswith('/usb0/ss_phy_cfg') and 'table' in props]
    if len(tables)!=1 or len(tables[0])%8:raise ValueError('Expected one Piano XBL USB3 PHY table')
    ss_pairs=[]
    for address,value in struct.iter_unpack('>II',tables[0]):
        if address==0 and value==0:break
        if address<0x88e8000 or address>=0x88eb000 or address%4 or value>255:
            raise ValueError('XBL USB3 PHY table is outside Piano QMP registers')
        ss_pairs.append((address-0x88e8000,value))
    if not ss_pairs:raise ValueError('Empty Piano XBL USB3 PHY table')
    (app/'PianoUsbPhyConfig.h').write_text(
        '// Generated from the fixed Piano XBL DTB; no per-device identity.\n'
        'STATIC CONST struct {UINT32 Offset,Value;} mPianoUsbSsPhy[]={\n'+
        ''.join(f'  {{0x{offset:x},0x{value:x}}},\n' for offset,value in ss_pairs)+'};\n')
    shared=shared_boot_headers(root).values()
    if len({path.name for path in shared})!=len(shared):
        raise ValueError('Duplicate core header name across subsystems')
    for path in shared:
        shutil.copyfile(path,app/path.name)
    shutil.copytree(source/'Protocol',app/'Protocol')
    shutil.copyfile(source/'Protocol/PianoRawPartitionWrite.h',
                    root/'upstream/Mu-Silicium/Mu_Basecore/MdePkg/Include/Protocol/PianoRawPartitionWrite.h')
    pogo_firmware=prepare_pogo_firmware(root,app)
    touch_firmware=prepare_touch_firmware(root,app)
    shutil.copyfile(root/'uefi/components/nv/Include/Protocol/PianoNvFile.h',app/'Protocol/PianoNvFile.h')
    os_boot=prepare_os_boot(root,app)
    late_provider=stage_provider(root,app)
    late_provider['root_initialization_bound']=True
    late_provider['os_image_armed']=False
    observation=observation_record(sources)
    (app/'PianoProductSimpleInitDigest.h').write_text(header)
    (app/'PianoSimpleInitBootGuid.h').write_text(simpleinit_boot_guid_header(root))
    shutil.copyfile(root/'upstream/Mu-Silicium/Mu_Basecore/MdeModulePkg/Universal/Console/GraphicsConsoleDxe/PianoChineseGlyphs.h',app/'PianoChineseGlyphs.h')
    from firmware.prepare_ext4 import prepare as prepare_ext4
    ext4_library=prepare_ext4(root,target)
    verify_os_boot(root,app,os_boot)
    verify_observation_families(sources,app,observation)
    verify_provider(root,app,late_provider)
    native_fdf,native_id=native_modules(root,app,inputs)
    low_memory_contract=verify_product_low_heap(inputs['board_dtb'])
    display_contract={'mapping':display_mapping.inspect(root),'compiled_into_product':True,
                      'hardware_verified':False,'register_access_authorized':False}
    verify_display_mapping(root,target,display_contract)
    dsc=target/'pianoProduct.dsc';text=dsc.read_text().replace('183A8587-C1F1-5FDD-8E2A-127FB6BD81A4','5E182CB1-63D4-44B5-AF6E-C23959625BA1')
    text=text.replace('pianoProductPkg/Library/Stage0BootManagerLib/Stage0BootManagerLib.inf','pianoProductPkg/Library/ProductBootManagerLib/ProductBootManagerLib.inf')
    text=text.replace('pianoProductPkg/Library/RamLogSerialPortLib/FrameBufferSerialPortLib.inf','pianoProductPkg/Library/RamOnlySerialPortLib/RamOnlySerialPortLib.inf')
    text=text.replace('# Stage 0: no persistent variables, storage, capsules or OS boot.','# Single product integration candidate; unfinished backends reported explicitly.')
    text+='''
[LibraryClasses.common.DXE_CORE, LibraryClasses.common.DXE_DRIVER, LibraryClasses.common.UEFI_DRIVER, LibraryClasses.common.UEFI_APPLICATION]
  PianoProductPumpLib|MdePkg/Library/PianoProductPumpLib/PianoProductPumpLib.inf
[LibraryClasses.common.DXE_CORE]
  PianoProductExitLib|MdePkg/Library/PianoProductExitLib/PianoProductExitLib.inf
[PcdsFixedAtBuild]
  gEfiMdeModulePkgTokenSpaceGuid.PcdFirmwareVendor|L"Project SunUEFI"
  gEfiMdeModulePkgTokenSpaceGuid.PcdFirmwareVersionString|L"SunUEFI"
[LibraryClasses]
  SmBiosTableLib|pianoProductPkg/Library/PianoSmBiosTableLib/PianoSmBiosTableLib.inf
  RealTimeClockLib|pianoProductPkg/Library/UnsupportedRealTimeClockLib/UnsupportedRealTimeClockLib.inf
  BootLogoLib|MdeModulePkg/Library/BootLogoLib/BootLogoLib.inf
  ShellLib|ShellPkg/Library/UefiShellLib/UefiShellLib.inf
  ShellCommandLib|ShellPkg/Library/UefiShellCommandLib/UefiShellCommandLib.inf
  HandleParsingLib|ShellPkg/Library/UefiHandleParsingLib/UefiHandleParsingLib.inf
  BcfgCommandLib|ShellPkg/Library/UefiShellBcfgCommandLib/UefiShellBcfgCommandLib.inf
[Components]
  # FAT filename collation falls back to the provided EnglishDxe service.
  # Keep zh-CN as the platform/UI default; it must not prevent FAT mounting.
  FatPkg/EnhancedFatDxe/Fat.inf {
    <PcdsFixedAtBuild>
      gEfiMdePkgTokenSpaceGuid.PcdUefiVariableDefaultPlatformLang|"en-US"
  }
  MdeModulePkg/Logo/LogoDxe.inf
  MdeModulePkg/Bus/Pci/XhciDxe/XhciDxe.inf
  MdeModulePkg/Bus/Usb/UsbMouseDxe/UsbMouseDxe.inf
  pianoProductPkg/Drivers/PianoGopDxe/PianoGopDxe.inf
  pianoProductPkg/Applications/ProductCore/ProductCore.inf {
    <LibraryClasses>
      NULL|'''+ext4_library+'''
      BaseCryptLib|OpensslPkg/Library/BaseCryptLib/BaseCryptLib.inf
      OpensslLib|OpensslPkg/Library/OpensslLib/OpensslLib.inf
      IntrinsicLib|CryptoPkg/Library/IntrinsicLib/IntrinsicLib.inf
      RngLib|MdePkg/Library/BaseRngLibNull/BaseRngLibNull.inf
  }
  ShellPkg/Application/Shell/Shell.inf {
    <PcdsFixedAtBuild>
      gEfiShellPkgTokenSpaceGuid.PcdShellLibAutoInitialize|FALSE
      gEfiShellPkgTokenSpaceGuid.PcdShellSupportLevel|3
      gEfiShellPkgTokenSpaceGuid.PcdShellProfileMask|0x01
    <LibraryClasses>
      NULL|ShellPkg/Library/UefiShellLevel1CommandsLib/UefiShellLevel1CommandsLib.inf
      NULL|ShellPkg/Library/UefiShellLevel2CommandsLib/UefiShellLevel2CommandsLib.inf
      NULL|ShellPkg/Library/UefiShellLevel3CommandsLib/UefiShellLevel3CommandsLib.inf
      NULL|ShellPkg/Library/UefiShellDriver1CommandsLib/UefiShellDriver1CommandsLib.inf
      NULL|ShellPkg/Library/UefiShellInstall1CommandsLib/UefiShellInstall1CommandsLib.inf
  }
'''
    text+='  pianoProductPkg/'+SIMPLEINIT_BOOT_MODULE+'\n'
    text+='  pianoProductPkg/'+ANDROID_BOOT_MODULE+'\n'
    text+='''
!ifdef UNIXNU
[LibraryClasses]
  UniXNULib|UniXNUPkg/Library/UniXNULib/UniXNULib.inf
[Components]
  pianoProductPkg/'''+UNIXNU_PAYLOAD_MODULE+'''
'''+''.join('  '+m+'\n' for m in UNIXNU_EXTERNAL_MODULES)+'''!endif
'''
    text+='  '+ACPI_TABLES+'\n'
    text+=SETUP_DSC_ADDITIONS
    # All service flags bind actual product implementations; diagnostics are
    # not dispatched. FETCH enables the shared live SMMU storage guard.
    display_test=os.environ.get('SUNUEFI_DISPLAY_DIAGNOSTIC','0')
    if display_test not in ('0','1','2'):raise ValueError('SUNUEFI_DISPLAY_DIAGNOSTIC must be 0, 1 or 2')
    flags=PRODUCT_FLAGS+('PIANO_PRODUCT_DISPLAY_TEST='+display_test,)
    text+='\n[BuildOptions]\n  GCC:*_CLANGPDB_AARCH64_CC_FLAGS = '+ ' '.join('-D'+flag for flag in flags)+'\n'
    dsc.write_text(text)
    fdf=target/'pianoProduct.fdf';text=fdf.read_text().replace('# Host-only stage-0 diagnostic; NOT hardware validated.','# Single PianoUEFI product integration candidate; INCOMPLETE_NOT_RELEASE.')
    text=text.replace('SiliciumPkg/Drivers/SimpleFbDxe/SimpleFbDxe.inf','pianoProductPkg/Drivers/PianoGopDxe/PianoGopDxe.inf')
    modules=DISK_MODULES+HOST_MODULES+ACPI_MODULES+SMBIOS_MODULES+SETUP_FV_MODULES+(
        BOOT_PICKER_MODULE,'pianoProductPkg/'+SIMPLEINIT_BOOT_MODULE,'pianoProductPkg/'+ANDROID_BOOT_MODULE,'MdeModulePkg/Logo/LogoDxe.inf',
        'ShellPkg/Application/Shell/Shell.inf','pianoProductPkg/Applications/ProductCore/ProductCore.inf')
    text=text.replace('!include SiliciumPkg/Common.fdf.inc',''.join('  INF '+module+'\n' for module in modules)+
        '  INF RuleOverride = ACPITABLE '+ACPI_TABLES+'\n'+native_fdf+'\n!ifdef UNIXNU\n  INF pianoProductPkg/'+UNIXNU_PAYLOAD_MODULE+'\n'+''.join('  INF '+m+'\n' for m in UNIXNU_EXTERNAL_MODULES)+'!endif\n!include SiliciumPkg/Common.fdf.inc')
    fdf.write_text(text)
    early_memory=prepare_early_memory(root,target)
    verify_early_memory(root,target,early_memory)
    verify_core_sources(root, app, sources)
    staged=root/'upstream/Mu-Silicium/Platforms/Xiaomi/pianoProductPkg'
    if staged.exists():shutil.rmtree(staged)
    shutil.copytree(target,staged)
    verify_early_memory(root,staged,early_memory)
    verify_core_sources(root, staged/'Applications/ProductCore', sources)
    verify_display_mapping(root,staged,display_contract)
    verify_os_boot(root,staged/'Applications/ProductCore',os_boot)
    verify_observation_families(sources,staged/'Applications/ProductCore',observation)
    verify_provider(root,staged/'Applications/ProductCore',late_provider)
    manifest={'target':'product','artifact':contract['artifact'],'status':'INCOMPLETE_NOT_RELEASE',
      'features':contract['features'],'shared_core':True,'entry_points':contract['entry_points'],'entry_policy_only':True,
      'fastboot_mode':'resident_background','fastboot_surfaces':contract['fastboot']['available_in'],
      'default_application':'SimpleInit','setup_key':'F12','diagnostic_reboot_timer':False,
      'backend_initialization_required':True,'backends':backend_status(),'runtime_readiness':'NOT_PRODUCT_DEVICE_VALIDATED',
      'service_compile_flags':list(flags),'display_diagnostic':display_test!='0','clock_init_trace':display_test=='2',
      'sources':list(sources),'native_foundation':native_id,'os_boot':os_boot,'dxe_observation':observation,'early_memory':early_memory,
      'simpleinit':simpleinit,'simpleinit_payload':app_identity,'ui_hooks':ui,'pump_hooks':prepare_pump(root,apply=False),
      'low_memory_contract':low_memory_contract,'pogo_mcu_firmware':pogo_firmware,'touch_firmware':touch_firmware,
      'display_mapping':display_contract,
      'native_late_handoff':handoff_hooks,'late_provider':late_provider,
      'vendor_inputs':vendor_record,
      'platform_files':{str(path.relative_to(target)):sha(path)for path in sorted(target.rglob('*'))if path.is_file()},
      'device_boot_performed':False,'permanent_storage_writes':False}
    out=root/'build/product';out.mkdir(parents=True,exist_ok=True)
    if vendor_inputs.record(root)!=vendor_record:raise ValueError('Vendor inputs changed during product preparation')
    (out/'prepared-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    return manifest


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.parse_args()
    result=prepare();print(json.dumps({'status':result['status'],'artifact':result['artifact'],'sources':len(result['sources']),'diagnostic_reboot_timer':False},indent=2))


if __name__=='__main__':main()
