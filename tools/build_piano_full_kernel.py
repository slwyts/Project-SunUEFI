#!/usr/bin/env python3
"""Build the exact public complete Piano candidate, isolated O and RAM-root policy.

Prepared snapshots stay immutable. Only the locked build-owned compiler checkout
is switched; no rescue-pin, guest, device or partition operation.
"""
import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import uuid

from build_kernel import image_info
from fdt import fdt_info
from prepare_linux_modules import modinfo
from prepare_release_kernel import release_series
from desktop import prepare_kernel_llvm

ROOT=Path(__file__).resolve().parents[1]
COMMIT=json.loads((ROOT/'config/release.json').read_text())['kernel']['public_baseline']
BASE_COMMIT='500df175a7f9e6bc1a9c328590ca5150f84f9ff0'
WORK=ROOT/'build/kernel-worktrees/piano-full-integration'
OUT=ROOT/'build/kernels/full-integration'
ARTIFACTS=ROOT/'artifacts/kernels/full-integration'
BOARD_DTB='qcom/sm8750-xiaomi-piano.dtb'
SOURCE_PINS={'arch/arm64/configs/piano_defconfig':'22ecfaa9f75e9615741063b4a0e7e530616784c9eeb692acd2fee99f601a0147',
             'arch/arm64/configs/piano_rootfs.config':'db201a064a89e53c45b5d018f56497d9633a699b205bef89a6db26f5c96ac009'}
REQUIRED={
 'MODULES':'y','BLK_DEV_INITRD':'y','EFI':'y','EFI_STUB':'y','CMDLINE_FORCE':'n',
 'DRM_MSM':'m','ARM_SMMU':'m','QCOM_Q6V5_PAS':'m','DRM_SIMPLEDRM':'y','DRM_PANEL_NOVATEK_NT36532':'m',
 'VIDEO_QCOM_CAMSS':'m','PHY_QCOM_MIPI_CSI2':'m','VIDEO_OV32D40':'m','VIDEO_S5KJN1':'m','VIDEO_DW9768':'m','VIDEO_QCOM_IRIS':'m',
 'SND_SOC_SC8280XP':'m','SND_SOC_QDSP6':'m','SND_SOC_FS19XX':'m','QCOM_FASTRPC':'m',
 'BATTERY_PIANO_MCA':'m','CHARGER_SC8541':'m','QCOM_PMIC_GLINK':'m','POWER_RESET_PIANO':'y',
 'QCOM_SPMI_ADC5_GEN3':'y','QCOM_SPMI_BCL':'m','BATTERY_BQ27XXX_IIO':'y',
 'NVMEM_FM19511':'m','NFC_NDEF':'m','NVMEM_SYSFS':'y','COUNTER':'m',
 'TOUCHSCREEN_NT36532E_SPI':'m','INPUT_EVDEV':'y','INPUT_UINPUT':'m','HID_NANOSIC_WN8030':'m',
 'ATH12K':'m','BT':'m','BT_HCIUART':'m','BT_HCIUART_QCA':'y',
 'EXT4_FS':'y','SCSI_UFSHCD':'m','SCSI_UFS_QCOM':'m','PHY_QCOM_QMP_UFS':'m','SCSI_UFS_CRYPTO':'y',
 'QCOM_INLINE_CRYPTO_ENGINE':'m',
 'EXFAT_FS':'y','NTFS3_FS':'y','NTFS3_LZX_XPRESS':'y','NLS_UTF8':'y',
 'USB_CONFIGFS_NCM':'y','DEVTMPFS':'y','DEVTMPFS_MOUNT':'y','UNIX':'y','TMPFS':'y',
 'CGROUPS':'y','INOTIFY_USER':'y','FHANDLE':'y','SECCOMP':'y','SECCOMP_FILTER':'y','ZRAM':'y','BINFMT_MISC':'y',
 'TMPFS_POSIX_ACL':'y','TMPFS_XATTR':'y','SECURITY':'y',
}
FLASH_OVERRIDES={
 'CONFIG_LEDS_CLASS_FLASH':'m','CONFIG_LEDS_QCOM_FLASH':'m',
 'CONFIG_V4L2_FLASH_LED_CLASS':'m','CONFIG_VIDEO_V4L2_SUBDEV_API':'y',
}
EARLY_CPUCP_OVERRIDES={'CONFIG_QCOM_CPUCP_MBOX':'y'}
BLUETOOTH_OVERRIDES={'CONFIG_UHID':'m','CONFIG_HID_XIAOMI':'m',
                    'CONFIG_BT_RFCOMM':'m','CONFIG_BT_RFCOMM_TTY':'y','CONFIG_BT_BNEP':'m'}
FILESYSTEM_OVERRIDES={'CONFIG_EXFAT_FS':'y','CONFIG_NTFS3_FS':'y',
                      'CONFIG_NTFS3_LZX_XPRESS':'y','CONFIG_NLS_UTF8':'y',
                      'CONFIG_EROFS_FS':'m','CONFIG_EROFS_FS_ZIP':'y'}
GAMEPAD_OVERRIDES={
    'CONFIG_INPUT_JOYSTICK':'y','CONFIG_INPUT_JOYDEV':'m',
    'CONFIG_JOYSTICK_XPAD':'m','CONFIG_JOYSTICK_XPAD_FF':'y','CONFIG_JOYSTICK_XPAD_LEDS':'y',
    'CONFIG_HID_MICROSOFT':'m','CONFIG_HID_NINTENDO':'m','CONFIG_NINTENDO_FF':'y',
    'CONFIG_HID_PLAYSTATION':'m','CONFIG_PLAYSTATION_FF':'y','CONFIG_HID_SONY':'m','CONFIG_SONY_FF':'y',
}
PEN_CHARGER_OVERRIDES={
    'CONFIG_TOUCHSCREEN_NT36532E_PEN':'y','CONFIG_CHARGER_SC96231':'m',
}
IR_OVERRIDES={'CONFIG_LIRC':'y','CONFIG_IR_SPI':'m'}
USERSPACE_SECURITY_OVERRIDES={'CONFIG_SECURITY_LANDLOCK':'y'}
SLEEP_OVERRIDES={'CONFIG_QCOM_SMP2P_SLEEPSTATE':'y',
                 'CONFIG_RTC_HCTOSYS':'y','CONFIG_RTC_HCTOSYS_DEVICE':'"rtc0"',
                 'CONFIG_RTC_SYSTOHC':'n','CONFIG_CPU_IDLE_GOV_MENU':'y',
                 'CONFIG_CPU_IDLE_GOV_TEO':'y','CONFIG_ATH12K_WOWLAN':'n'}
PM_DEBUG_OVERRIDES={'CONFIG_PM_DEBUG':'y','CONFIG_PM_SLEEP_DEBUG':'y'}
PLATFORM_OVERRIDES={key:'n' for key in (
    'CONFIG_BATTERY_QCOM_BATTMGR',
    'CONFIG_IMX_SCMI_LMM_DRV','CONFIG_IMX_SCMI_CPU_DRV','CONFIG_IMX_SCMI_MISC_DRV',
    'CONFIG_IMX_SCMI_LMM_EXT','CONFIG_IMX_SCMI_CPU_EXT','CONFIG_IMX_SCMI_MISC_EXT',
    'CONFIG_IMX_SCMI_BBM_EXT')}
PLATFORM_OVERRIDES.update({key:'y' for key in (
    'CONFIG_GUNYAH', 'CONFIG_GUNYAH_QCOM_PLATFORM',
    'CONFIG_GUNYAH_IRQFD', 'CONFIG_GUNYAH_IOEVENTFD')})
PLATFORM_OVERRIDES.update({
    'CONFIG_SCSI_UFS_CRYPTO': 'y',
    'CONFIG_LOCALVERSION': '"-piano-sunuefi-cachy-optimize"',
    'CONFIG_LOCALVERSION_AUTO': 'n',
    'CONFIG_SCHED_BORE': 'y',
    'CONFIG_LRU_GEN': 'y',
    'CONFIG_LRU_GEN_ENABLED': 'y',
    'CONFIG_HZ_250': 'n',
    'CONFIG_HZ_300': 'y',
    'CONFIG_HZ': '300',
    'CONFIG_PREEMPT_DYNAMIC': 'y',
    'CONFIG_CC_OPTIMIZE_FOR_PERFORMANCE': 'n',
    'CONFIG_CC_OPTIMIZE_FOR_PERFORMANCE_O3': 'y',
    'CONFIG_ARM64_PIANO_OPTIMIZE': 'y',
    'CONFIG_LTO_NONE': 'n',
    'CONFIG_LTO_CLANG_THIN': 'y',
    'CONFIG_UCLAMP_TASK': 'y',
    'CONFIG_UCLAMP_TASK_GROUP': 'y',
    'CONFIG_DMABUF_HEAPS': 'y',
    'CONFIG_DMABUF_HEAPS_SYSTEM': 'y',
    'CONFIG_PM_DEVFREQ': 'y',
    'CONFIG_ARM_QCOM_RPMH_MEMORY_DEVFREQ': 'y',
    'CONFIG_QCOM_SM8750_MEMLAT': 'y',
})
PLATFORM_OVERRIDES.update({key: 'y' for key in (
    'CONFIG_NF_TABLES_INET', 'CONFIG_NF_CONNTRACK_MARK', 'CONFIG_NF_CONNTRACK_ZONES',
    'CONFIG_IP_ADVANCED_ROUTER', 'CONFIG_IP_MULTIPLE_TABLES', 'CONFIG_IPV6_MULTIPLE_TABLES')})
PLATFORM_OVERRIDES.update({key: 'm' for key in (
    'CONFIG_QCOM_PMIC_PDCHARGER_ULOG',
    'CONFIG_BATTERY_PIANO', 'CONFIG_VIDEO_DW9768', 'CONFIG_PHY_QCOM_MIPI_CSI2',
    'CONFIG_UIO', 'CONFIG_UIO_PIANO_FINGERPRINT',
    'CONFIG_NF_TABLES', 'CONFIG_NFT_CT', 'CONFIG_NFT_LOG', 'CONFIG_NFT_LIMIT',
    'CONFIG_NFT_MASQ', 'CONFIG_NFT_REDIR', 'CONFIG_NFT_NAT',
    'CONFIG_NFT_REJECT', 'CONFIG_NFT_REJECT_INET',
    'CONFIG_NFT_FIB_IPV4', 'CONFIG_NFT_FIB_IPV6', 'CONFIG_NFT_FIB_INET', 'CONFIG_NFT_COMPAT',
    'CONFIG_CRYPTO_USER_API_HASH', 'CONFIG_CRYPTO_USER_API_SKCIPHER')})
PLATFORM_OVERRIDES.update({'CONFIG_FTRACE': 'y', 'CONFIG_ENABLE_DEFAULT_TRACERS': 'y'})
PLATFORM_OVERRIDES.update({'CONFIG_ANDROID_BINDER_IPC': 'y', 'CONFIG_ANDROID_BINDERFS': 'y',
                           'CONFIG_ANDROID_BINDER_DEVICES': '"binder,hwbinder,vndbinder"'})
PLATFORM_OVERRIDES.update({key: 'y' for key in (
    'CONFIG_FS_ENCRYPTION', 'CONFIG_FS_ENCRYPTION_INLINE_CRYPT',
    'CONFIG_NETFILTER_XTABLES_LEGACY', 'CONFIG_DEBUG_INFO_BTF', 'CONFIG_DEBUG_INFO_BTF_MODULES')})
PLATFORM_OVERRIDES['CONFIG_DEBUG_INFO_REDUCED']='n'
ALLOWED_OVERRIDES={**BLUETOOTH_OVERRIDES,**FILESYSTEM_OVERRIDES,**GAMEPAD_OVERRIDES,**PEN_CHARGER_OVERRIDES,**IR_OVERRIDES,**FLASH_OVERRIDES,**EARLY_CPUCP_OVERRIDES,
                   **USERSPACE_SECURITY_OVERRIDES,**SLEEP_OVERRIDES,**PM_DEBUG_OVERRIDES,**PLATFORM_OVERRIDES}


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def text(argv,cwd=None,env=None):return subprocess.check_output([str(x)for x in argv],cwd=cwd,env=env,text=True).strip()
def run(argv,cwd=None,env=None):subprocess.run([str(x)for x in argv],cwd=cwd,env=env,check=True)


def release_kernel_policy(root=None):
    root=ROOT if root is None else Path(root)
    policy=json.loads((root/'config/release.json').read_text())['kernel']
    if not isinstance(policy,dict):
        raise ValueError('Release kernel policy must be an object')
    abi=policy.get('abi_epoch')
    package=policy.get('package_epoch')
    if type(abi) is not int or type(package) is not int or not 0<abi<=package:
        raise ValueError('Set kernel abi_epoch and package_epoch in config/release.json; '
                         'package_epoch must not precede abi_epoch')
    if os.environ.get('SUNUEFI_BUILD_ENVIRONMENT_ID'):
        record=root/'build/ci-builder/manifest.json'
        created=json.loads(record.read_text()).get('image_created') if record.is_file() else None
        if type(created) is not int or created<=0:
            raise ValueError('The shared builder image record must include image_created; '
                             'download the builder input before reading the kernel policy')
        if created>abi:
            policy['abi_epoch']=created
        if policy['package_epoch']<policy['abi_epoch']:
            policy['package_epoch']=policy['abi_epoch']
    return policy


def kernel_policy_identity(root=None, *, with_packages=False):
    policy=release_kernel_policy(root)
    if not with_packages:
        del policy['package_epoch']
    encoded=json.dumps(policy,sort_keys=True,separators=(',',':')).encode()
    return {'policy':policy,'sha256':hashlib.sha256(encoded).hexdigest()}


def kernel_policy_matches(record,identity):
    return (record.get('kernel_policy')==identity['policy'] and
            record.get('kernel_policy_sha256')==identity['sha256'])


def kernel_abi_suffix(epoch,tree,config_hash,inputs,tool_hashes):
    record={'source_tree':tree,'config_sha256':config_hash,
            'build_inputs':inputs,'build_tools':tool_hashes}
    encoded=json.dumps(record,sort_keys=True,separators=(',',':')).encode()
    return f'-b{epoch}-g{hashlib.sha256(encoded).hexdigest()[:12]}'


def kernel_build_environment(epoch):
    timestamp=datetime.fromtimestamp(epoch,timezone.utc).isoformat()
    return {'KBUILD_BUILD_USER':'sunuefi','KBUILD_BUILD_HOST':'builder',
            'KBUILD_BUILD_VERSION':'1','KBUILD_BUILD_TIMESTAMP':timestamp,
            'SOURCE_DATE_EPOCH':str(epoch)}


def kernel_release_matches(record,out):
    try:
        release=record['kernel_release']
        suffix=kernel_abi_suffix(record['kernel_policy']['abi_epoch'],record['source_tree'],
                                 record['config_sha256'],record['inputs'],record['toolchain']['sha256'])
    except KeyError:
        return False
    path=out/'include/config/kernel.release'
    return release.endswith(suffix) and path.is_file() and path.read_text().strip()==release


def matching_build(previous,commit,hashes,policy,modules,root_policy,root_command,tools,out,artifacts):
    board=artifacts/'board.dtb'
    return (previous.get('status')=='HOST_BUILT_FULL_CANDIDATE_NOT_HARDWARE_VERIFIED' and
            previous.get('source_commit')==commit and previous.get('inputs')==hashes and
            kernel_policy_matches(previous,policy) and
            previous.get('local_module_overrides')==modules and previous.get('root_policy')==root_policy and
            previous.get('command_line')==root_command and previous.get('toolchain',{}).get('sha256')==tools['sha256'] and
            (out/'.config').is_file() and sha(out/'.config')==previous.get('config_sha256') and
            (out/'Module.symvers').is_file() and (out/'include/config/kernel.release').is_file() and
            previous.get('module_symvers_sha256')==sha(out/'Module.symvers') and
            board.is_file() and (previous.get('dtb') or {}).get('sha256')==sha(board) and
            kernel_release_matches(previous,out))


def config_values(raw):
    values={}
    for line in raw.splitlines():
        match=re.fullmatch(r'(CONFIG_[A-Z0-9_]+)=(.*)',line)
        disabled=re.fullmatch(r'# (CONFIG_[A-Z0-9_]+) is not set',line)
        if match:values[match[1]]=match[2]
        elif disabled:values[disabled[1]]='n'
    return values


def command_line(root_policy):
    policy=json.loads((ROOT/'config/release.json').read_text())['kernel']
    provided=policy['command_line']
    tokens=provided.split()
    roots=[token for token in tokens if token.startswith(('root=','piano.root='))]
    if roots!=['piano.root='+policy['root_policy']]or 'rdinit=/pianoinit'not in tokens:
        raise ValueError('Release boot arguments must select the product root and initramfs')
    if provided!=' '.join(tokens)or not provided.isascii()or len(provided.encode())>=2048:
        raise ValueError('Release boot arguments must fit the kernel command line')
    if root_policy!='ram'and not re.fullmatch(r'(UUID=[0-9a-fA-F-]{8,64}|PARTUUID=[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}|LABEL=PIANO[A-Za-z0-9_-]{0,48})',root_policy):
        raise ValueError('External root must be an explicit UUID or PIANO-owned label; Android partition selectors are refused')
    return provided.replace('piano.root='+policy['root_policy'],'piano.root='+root_policy)


def module_overrides(fragment,kind='bluetooth'):
    lines=[line.strip()for line in fragment.splitlines()if line.strip()and not line.lstrip().startswith('#')]
    expected=BLUETOOTH_OVERRIDES if kind=='bluetooth'else FILESYSTEM_OVERRIDES if kind=='filesystem'else PEN_CHARGER_OVERRIDES if kind=='pen-charger'else IR_OVERRIDES if kind=='ir'else FLASH_OVERRIDES if kind=='flash'else EARLY_CPUCP_OVERRIDES if kind=='early-cpucp'else USERSPACE_SECURITY_OVERRIDES if kind=='userspace-security'else SLEEP_OVERRIDES if kind=='sleep'else PLATFORM_OVERRIDES if kind=='platform'else None
    if kind=='gamepad':expected=GAMEPAD_OVERRIDES
    if expected is None or len(lines)!=len(expected) or set(lines)!={key+'='+value for key,value in expected.items()}:raise ValueError('Unexpected '+kind+' configuration fragment')
    return dict(expected)


def validate_module_overrides(values):
    if any(key not in ALLOWED_OVERRIDES or value!=ALLOWED_OVERRIDES[key]for key,value in values.items()):raise ValueError('Unknown product kernel configuration override')
    flash=set(values)&set(FLASH_OVERRIDES)
    if flash and flash!=set(FLASH_OVERRIDES):raise ValueError('Flash requires all four reviewed options')
    return values


def effective_config(modules):
    validate_module_overrides(modules)
    return 'CONFIG_CMDLINE=""\nCONFIG_CMDLINE_FORCE=n\n'+''.join(key+'='+value+'\n'for key,value in sorted(modules.items()))


def verify_source(work=WORK,commit=None):
    commit=COMMIT if commit is None else commit
    if not re.fullmatch(r'[0-9a-f]{40}',commit):raise ValueError('Exact canonical full kernel commit required')
    if text(['git','rev-parse','HEAD'],work)!=commit:raise ValueError('Full candidate source HEAD drifted')
    series=release_series(ROOT,json.loads((ROOT/'config/release.json').read_text())['kernel'])
    tree=text(['git','rev-parse','HEAD^{tree}'],work)
    if tree==series['target_tree']:
        base=series['base_commit']
    else:
        base=COMMIT
        target=series['original_target_commit']
        target_tree=subprocess.run(['git','rev-parse',target+'^{tree}'],cwd=work,capture_output=True,text=True)
        if target_tree.returncode==0 and target_tree.stdout.strip()==series['target_tree'] and \
           subprocess.run(['git','merge-base','--is-ancestor',target,commit],cwd=work,capture_output=True).returncode==0:
            base=series['base_commit']
    if commit!=base and subprocess.run(['git','merge-base','--is-ancestor',base,commit],cwd=work,capture_output=True).returncode:
        raise ValueError('Kernel source does not descend from its recorded baseline')
    if text(['git','status','--porcelain=v1','--untracked-files=all'],work):raise ValueError('Full candidate source is dirty')
    for name,pin in SOURCE_PINS.items():
        if sha(work/name)!=pin:raise ValueError('Pinned public full config changed: '+name)
    return base


def compiler_checkout(snapshot,work,commit,tree):
    common=text(['git','rev-parse','--path-format=absolute','--git-common-dir'],snapshot)
    owner=work.with_name(work.name+'.compiler.json')
    identity={'schema':1,'worktree':str(work),'git_common_dir':common}
    if work.exists():
        if not owner.is_file()or json.loads(owner.read_text())!=identity:
            raise ValueError('Existing compiler checkout is not build-owned: '+str(work))
        if text(['git','rev-parse','--path-format=absolute','--git-common-dir'],work)!=common:
            raise ValueError('Compiler checkout belongs to another repository')
        if text(['git','status','--porcelain=v1','--untracked-files=all'],work):
            raise ValueError('Compiler checkout is dirty; preserve it')
        if subprocess.run(['git','symbolic-ref','-q','HEAD'],cwd=work,capture_output=True).returncode==0:
            raise ValueError('Compiler checkout must remain detached')
    else:
        if owner.exists():raise ValueError('Compiler ownership record has no checkout; inspect it')
        run(['git','-c','core.hooksPath=/dev/null','worktree','add','--detach',work,commit],cwd=snapshot)
        owner.write_text(json.dumps(identity,indent=2)+'\n')
    run(['git','-c','core.hooksPath=/dev/null','checkout','--detach',commit],cwd=work)
    verify_source(work,commit)
    if text(['git','rev-parse','HEAD^{tree}'],work)!=tree:
        raise ValueError('Compiler checkout differs from the prepared source tree')


def validate_config(config,public,modules=None):
    modules=validate_module_overrides({}if modules is None else modules)
    values=config_values(config)
    if modules.get('CONFIG_QCOM_CPUCP_MBOX')=='y':
        for key in ('CONFIG_ARM_SCMI_PROTOCOL','CONFIG_ARM_SCMI_TRANSPORT_MAILBOX','CONFIG_ARM_SCMI_CPUFREQ'):
            if values.get(key)!='y':raise ValueError('Early CPUCP requires built-in SCMI/cpufreq: '+key)
    if values.get('CONFIG_CMDLINE','""')!='""'or values.get('CONFIG_CMDLINE_FORCE','n')!='n':
        raise ValueError('The kernel must not embed or force boot arguments')
    for key,value in config_values(public).items():
        if key not in ('CONFIG_CMDLINE','CONFIG_CMDLINE_FORCE','CONFIG_CMDLINE_FROM_BOOTLOADER')and values.get(key)!=modules.get(key,value):raise ValueError('Public full profile option lost: '+key)
    for key,value in modules.items():
        if values.get(key,'n')!=value:raise ValueError('Local module requirement lost: '+key)
    for key,value in REQUIRED.items():
        if values.get('CONFIG_'+key,'n')!=value:raise ValueError('Full driver/userspace requirement lost: CONFIG_'+key)
    return {**{key:values.get('CONFIG_'+key,'n')for key in REQUIRED},**{key.removeprefix('CONFIG_'):value for key,value in modules.items()}}


def toolchain():
    import platform
    env=os.environ.copy();bundled=Path(os.environ.get('SUNUEFI_TOOLCHAIN_ROOT',ROOT/'build/host-tools/usr'))
    env['PATH']=str(bundled/'bin')+os.pathsep+env.get('PATH','')
    env['LD_LIBRARY_PATH']=str(bundled/'lib')+(os.pathsep+env['LD_LIBRARY_PATH']if env.get('LD_LIBRARY_PATH')else '')
    env=prepare_kernel_llvm.environment(env)
    if shutil.which('ccache',path=env['PATH']):
        env.setdefault('CCACHE_DIR',str(ROOT/'build/ccache'))
        env.setdefault('CCACHE_MAXSIZE','8G')
        env.setdefault('CCACHE_COMPILERCHECK','content')
    names=('clang','ld.lld','llvm-ar','llvm-nm','llvm-link','llvm-objcopy',
           'llvm-objdump','llvm-readelf','llvm-strip','make','bison','flex','bc','depmod')
    cached=bool(env.get('CCACHE_DIR'))
    if cached:names+=('ccache',)
    cross=platform.machine() not in ('arm64','aarch64')
    if cross:names+=('aarch64-linux-gnu-gcc',)
    binaries={name:shutil.which(name,path=env['PATH'])for name in names}
    if any(path is None for path in binaries.values()):raise ValueError('Missing full build dependencies: '+str([name for name,path in binaries.items()if path is None]))
    cc=[binaries['ccache'],binaries['clang']]if cached else[binaries['clang']]
    if cross:
        gcc=Path(binaries['aarch64-linux-gnu-gcc']).resolve()
        sysroot=text([gcc,'-print-sysroot'],env=env)
        if not sysroot or not Path(sysroot).is_dir():
            raise ValueError('Install the ARM64 GNU cross compiler and its libc sysroot')
        # pacman-pkg uses CC itself to build the target's external-module
        # helpers. Keep these flags identical for the original kernel build.
        cc+=['--target=aarch64-linux-gnu','--gcc-toolchain='+str(gcc.parent.parent),
             '--sysroot='+sysroot]
    return env,{'paths':binaries,'sha256':{name:sha(Path(path))for name,path in binaries.items()},'compiler':text([binaries['clang'],'--version'],env=env).splitlines()[0],
               'linker':text([binaries['ld.lld'],'--version'],env=env).splitlines()[0],
               'llvm_tools':text([binaries['llvm-ar'],'--version'],env=env).splitlines(),
               'ccache_enabled':cached,'ccache_dir':env.get('CCACHE_DIR')if cached else None,'kernel_cc':cc}


def seal_modules(folder,release,required_builtin=()):
    modules=[];names=set();total=0
    for path in sorted(folder.rglob('*.ko')):
        info=modinfo(path);vermagic=info.get('vermagic','')
        if not vermagic or vermagic.split()[0]!=release:raise ValueError('Installed module release mismatch: '+str(path))
        name=info.get('name')
        if not name or name in names:raise ValueError('Missing or duplicate installed module identity')
        names.add(name);size=path.stat().st_size;total+=size
        modules.append({'path':path.relative_to(folder).as_posix(),'bytes':size,'sha256':sha(path),'name':name,'vermagic':vermagic,'depends':info.get('depends','')})
    if not modules or any(folder.rglob('*.ko.xz'))or any(folder.rglob('*.ko.zst'))or any(folder.rglob('*.ko.gz')):raise ValueError('Expected nonempty uncompressed stripped module set')
    library=folder/'lib/modules'/release
    metadata={path.relative_to(folder).as_posix():sha(path)for path in sorted(library.glob('modules.*'))if path.is_file()}
    if not(library/'modules.dep').is_file():raise ValueError('Installed module dependency index missing')
    # Built-in providers have no installed .ko or modules.dep entry. Require
    # their normal Kbuild metadata instead of treating them as missing modules.
    if required_builtin:
        index=library/'modules.builtin'
        if not index.is_file():raise ValueError('Installed built-in module index missing')
        builtin={Path(path).name.removesuffix('.ko').replace('-','_')for path in index.read_text().splitlines()}
        for name in required_builtin:
            if name not in builtin or name in names:raise ValueError('Required built-in provider differs from installed metadata: '+name)
    return modules,{'count':len(modules),'bytes':total,'install_mod_strip':1,'all_vermagic_checked':True,'index_sha256':metadata,'required_builtin':list(required_builtin)}


def main():
    from desktop.package_build import default_jobs
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--jobs',type=int,default=default_jobs());parser.add_argument('--root',default='ram');parser.add_argument('--configure-only',action='store_true')
    parser.add_argument('--worktree',type=Path,default=WORK)
    parser.add_argument('--commit',default=COMMIT)
    parser.add_argument('--build-dir',type=Path,default=OUT)
    parser.add_argument('--artifacts',type=Path,default=ARTIFACTS)
    parser.add_argument('--rebuild',action='store_true',help='Replace generated candidate artifacts with an incremental build')
    parser.add_argument('--pm-debug',action='store_true',
                        help='Enable kernel PM stage tests for suspend diagnostics; disabled in normal builds')
    args=parser.parse_args()
    if args.jobs<1:raise SystemExit('Use at least one kernel build job')
    work,out,artifacts=(path.resolve()for path in (args.worktree,args.build_dir,args.artifacts));commit=args.commit
    if not work.is_relative_to(ROOT/'build/kernel-worktrees')or not out.is_relative_to(ROOT/'build/kernels')or not artifacts.is_relative_to(ROOT/'artifacts/kernels'):
        raise ValueError('Explicit full kernel paths must stay in the workspace build/artifact directories')
    compiler=ROOT/'build/kernel-worktrees'/(out.name+'-compiler-'+hashlib.sha256(str(out).encode()).hexdigest()[:12])
    if compiler==work or compiler.resolve()!=compiler:
        raise ValueError('Compiler checkout must be a separate physical build-owned directory')
    verify_source(work,commit);public=work/'arch/arm64/configs/piano_rootfs.config'
    root_command=command_line(args.root)
    bluetooth=ROOT/'linux/configs/piano-bluetooth.config';flash=ROOT/'linux/configs/piano-flash.config'
    pen_charger=ROOT/'linux/configs/piano-pen-charger.config';ir=ROOT/'linux/configs/piano-ir.config'
    early_cpucp=ROOT/'linux/configs/piano-cpucp-early.config'
    userspace_security=ROOT/'linux/configs/piano-userspace-security.config'
    sleep=ROOT/'linux/configs/piano-sleep.config'
    filesystem=ROOT/'linux/configs/piano-filesystem.config'
    gamepad=ROOT/'linux/configs/piano-gamepad.config'
    modules={**module_overrides(bluetooth.read_text()),**module_overrides(filesystem.read_text(),'filesystem'),
             **module_overrides(gamepad.read_text(),'gamepad'),
             **module_overrides(pen_charger.read_text(),'pen-charger'),
             **module_overrides(ir.read_text(),'ir'),
             **module_overrides(flash.read_text(),'flash'),
             **module_overrides(early_cpucp.read_text(),'early-cpucp'),
             **module_overrides(userspace_security.read_text(),'userspace-security'),
             **module_overrides(sleep.read_text(),'sleep'),
             **module_overrides((ROOT/'linux/configs/piano-platform.config').read_text(),'platform')}
    if args.pm_debug:
        modules.update(PM_DEBUG_OVERRIDES)
    policy=kernel_policy_identity()
    abi_epoch=policy['policy']['abi_epoch']
    env,tools=toolchain()
    env.update(kernel_build_environment(abi_epoch))
    out.mkdir(parents=True,exist_ok=True);artifacts.mkdir(parents=True,exist_ok=True)
    build_locks=[]
    lock_root=ROOT/'build/locks';lock_root.mkdir(parents=True,exist_ok=True)
    for directory in sorted({work,compiler,out,artifacts}):
        name=hashlib.sha256(str(directory).encode()).hexdigest()+'.lock'
        handle=(lock_root/name).open('a');build_locks.append(handle)
        try:fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('Kernel build/output is in use: '+str(directory))
    marker=artifacts/'manifest.json'
    source_base=verify_source(work,commit)
    tree=text(['git','rev-parse','HEAD^{tree}'],work)
    compiler_checkout(work,compiler,commit,tree)
    hashes={str(path.relative_to(ROOT)):sha(path)for path in (bluetooth,filesystem,gamepad,pen_charger,ir,flash,early_cpucp,userspace_security,sleep,ROOT/'linux/configs/piano-platform.config',Path(__file__),ROOT/'tools/build_kernel.py',ROOT/'tools/prepare_linux_modules.py',ROOT/'tools/desktop/prepare_kernel_llvm.py',ROOT/'tools/desktop/package_build.py',ROOT/'config/kernel-llvm.json')}
    if marker.exists():
        previous=json.loads(marker.read_text())
        if (not args.configure_only and matching_build(
                previous,commit,hashes,policy,modules,args.root,root_command,tools,out,artifacts)):
            from stage_piano_kernel_modules import inspect
            inspect(artifacts)
            print('Reusing the complete matching kernel and modules: '+previous['kernel_release'],flush=True)
            return
        if not args.rebuild:raise ValueError('Candidate exists; use --rebuild to replace generated artifacts')
        # No reader may pair stale Image/modules with a new in-progress build.
        marker.unlink()
    effective_text=effective_config(modules)
    effective=out/'piano-full.effective.config';effective.write_text(effective_text)
    command=['make','-C',compiler,'O='+str(out),'ARCH=arm64','LLVM=1','LLVM_IAS=1','LOCALVERSION=']
    command.append('CC='+shlex.join(tools['kernel_cc']))
    if 'aarch64-linux-gnu-gcc' in tools['paths']:
        command.append('CROSS_COMPILE=aarch64-linux-gnu-')
    run(command+['piano_defconfig'],env=env)
    run(['bash',compiler/'scripts/kconfig/merge_config.sh','-m','-O',out,out/'.config',public,effective],cwd=compiler,env=env)
    run(command+['olddefconfig'],env=env)
    requirements=validate_config((out/'.config').read_text(),public.read_text(),modules);config_hash=sha(out/'.config')
    suffix=kernel_abi_suffix(abi_epoch,tree,config_hash,hashes,tools['sha256'])
    command[command.index('LOCALVERSION=')]='LOCALVERSION='+suffix
    def fresh():
        verify_source(work,commit)
        verify_source(compiler,commit)
        if text(['git','rev-parse','HEAD^{tree}'],compiler)!=tree:raise ValueError('Compiler source tree drifted')
        if (kernel_policy_identity()!=policy or any(sha(ROOT/name)!=value for name,value in hashes.items())or
                sha(out/'.config')!=config_hash or effective.read_text()!=effective_text):raise ValueError('Full candidate source/config/tool inputs drifted')
        if any(sha(Path(tools['paths'][name]))!=value for name,value in tools['sha256'].items()):raise ValueError('Full candidate build tool changed during compilation')
    fresh();state={'profile':'full-integration','mode':'complete-public-hardware','build_id':str(uuid.uuid4()),'source_commit':commit,'source_tree':tree,'source_worktree':str(compiler),'source_clean':True,
      'prepared_source_worktree':str(work),'compiler_worktree':str(compiler),
      'source_branch':text(['git','branch','--show-current'],compiler),'base_commit':source_base,
      'public_full_baseline':COMMIT,'local_patch_commits':text(['git','rev-list','--reverse',source_base+'..'+commit],work).splitlines(),
      'hardware_config_origin':{'commit':COMMIT,'base_commit':BASE_COMMIT},
      'public_config_sha256':SOURCE_PINS,'inputs':hashes,'kernel_policy':policy['policy'],'kernel_policy_sha256':policy['sha256'],
      'config_sha256':config_hash,'toolchain':tools,'root_policy':args.root,'command_line':root_command,
      'full_profile_requirements':requirements,'local_module_overrides':modules,'hardware_verified':False,'device_operation_performed':False,'android_userdata_selected':False,
      'safe_pianoinit_external_bundle_required':True,'public_bt_le_enabled':config_values((out/'.config').read_text()).get('CONFIG_BT_LE')=='y',
      'dtb':None,'status':'CONFIGURED_NOT_BUILT'if args.configure_only else 'BUILDING_NOT_BOOTABLE'}
    shutil.copyfile(out/'.config',artifacts/'config');pending=out/'full-build-pending.json';pending.write_text(json.dumps(state,indent=2)+'\n')
    if args.configure_only:print(json.dumps({'status':state['status'],'config_sha256':config_hash,'requirements':len(requirements)}));return
    run(command+[f'-j{args.jobs}','Image','modules',BOARD_DTB],env=env);fresh()
    board=out/'arch/arm64/boot/dts'/BOARD_DTB
    state['dtb']=fdt_info(board)
    if state['dtb']['compatible']!=['xiaomi,piano','qcom,sm8750'] or state['dtb']['chosen_bootargs']:
        raise ValueError('Expected a Piano DTB without embedded boot arguments')
    image=out/'arch/arm64/boot/Image';state['image']=image_info(image)
    if not state['image']['efi_stub']:raise ValueError('Complete public candidate has no EFI stub')
    state['kernel_release']=(out/'include/config/kernel.release').read_text().strip()
    if not kernel_release_matches(state,out):raise ValueError('Compiled kernel release differs from build inputs')
    state['module_symvers_sha256']=sha(out/'Module.symvers')
    install=artifacts/'modules'
    if install.exists():shutil.rmtree(install)
    run(command+[f'INSTALL_MOD_PATH={install}','INSTALL_MOD_STRIP=1','modules_install'],env=env);fresh()
    state['modules'],state['module_summary']=seal_modules(install,state['kernel_release'],required_builtin=('qcom_cpucp_mbox',))
    for name,source in (('Image',image),('board.dtb',board),('System.map',out/'System.map')):
        shutil.copyfile(source,artifacts/name)
    fresh();state['status']='HOST_BUILT_FULL_CANDIDATE_NOT_HARDWARE_VERIFIED'
    temporary=marker.with_suffix('.json.tmp');temporary.write_text(json.dumps(state,indent=2)+'\n');os.replace(temporary,marker);pending.unlink()
    print(json.dumps({'status':state['status'],'build_id':state['build_id'],'image':state['image'],'dtb':state['dtb'],'kernel_release':state['kernel_release'],'module_summary':state['module_summary']},indent=2))


if __name__=='__main__':main()
