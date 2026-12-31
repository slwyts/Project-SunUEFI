"""Kernel configuration, source, cache and module checks."""
from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools'))
import build_piano_full_kernel as full

DEFCONFIG = ROOT / full.DEFCONFIG


class KernelPolicyCacheTests(unittest.TestCase):
    @staticmethod
    def bind_release(record, output):
        suffix=full.kernel_abi_suffix(record['kernel_policy']['abi_epoch'],record['source_tree'],
                                      record['config_sha256'],record['inputs'],record['toolchain']['sha256'])
        record['kernel_release']='7.3.3-piano'+suffix
        (output/'include/config/kernel.release').write_text(record['kernel_release']+'\n')
        board=output/'artifacts/board.dtb'
        board.parent.mkdir(parents=True,exist_ok=True)
        board.write_bytes(b'board')
        record['dtb']={'sha256':full.sha(board)}

    def test_non_abi_config_changes_keep_the_reuse_decision_and_outputs(self):
        with tempfile.TemporaryDirectory(prefix='kernel-policy-') as directory:
            root=Path(directory);(root/'config').mkdir()
            config=root/'config/release.json'
            release=json.loads((ROOT/'config/release.json').read_text())
            config.write_text(json.dumps(release,indent=2)+'\n')
            policy=full.kernel_policy_identity(root)
            output=root/'kernel-build';(output/'include/config').mkdir(parents=True)
            (output/'.config').write_text('CONFIG_MODULES=y\n')
            (output/'Module.symvers').write_text('0x12345678\tmodule_symbol\tvmlinux\tEXPORT_SYMBOL\n')
            inputs={'tools/kernel.py':'producer-sha256'}
            tools={'sha256':{'clang':'compiler-sha256'}}
            record={'status':'HOST_BUILT_FULL_CANDIDATE_NOT_HARDWARE_VERIFIED',
                    'source_commit':'a'*40,'source_tree':'b'*40,'inputs':inputs,'kernel_policy':policy['policy'],
                    'kernel_policy_sha256':policy['sha256'],'pm_debug':False,
                    'root_policy':'LABEL=PIANOROOT','command_line':'rdinit=/pianoinit piano.root=LABEL=PIANOROOT',
                    'toolchain':tools,'config_sha256':full.sha(output/'.config'),
                    'module_symvers_sha256':full.sha(output/'Module.symvers')}
            self.bind_release(record, output)
            marker=output/'manifest.json';marker.write_text(json.dumps(record,indent=2)+'\n')
            before={path: (path.read_bytes(),path.stat().st_mtime_ns)
                    for path in output.rglob('*') if path.is_file()}

            def reusable():
                return full.matching_build(record,'a'*40,inputs,full.kernel_policy_identity(root),
                                           False,'LABEL=PIANOROOT',record['command_line'],tools,output,output/'artifacts')

            self.assertTrue(reusable())
            release['login']['autologin']=not release['login']['autologin']
            release['sensors']['required']=not release['sensors']['required']
            release['mesa']={'version':'27.0.0'}
            release['kernel']['package_epoch']+=1
            config.write_text(json.dumps(release,sort_keys=True,separators=(',',':')))
            self.assertEqual(full.kernel_policy_identity(root),policy)
            self.assertTrue(reusable())
            self.assertEqual({path: (path.read_bytes(),path.stat().st_mtime_ns) for path in before},before)

            release['kernel']['abi_epoch']+=1
            config.write_text(json.dumps(release))
            self.assertFalse(reusable())
            release['kernel']['abi_epoch']-=1
            release['kernel']['command_line']+=' panic_on_warn=1'
            config.write_text(json.dumps(release))
            self.assertFalse(reusable())
            self.assertEqual({path: (path.read_bytes(),path.stat().st_mtime_ns) for path in before},before)

    def test_reuse_still_rejects_source_config_tools_and_symbol_changes(self):
        with tempfile.TemporaryDirectory(prefix='kernel-reuse-') as directory:
            output=Path(directory);(output/'include/config').mkdir(parents=True)
            (output/'.config').write_text('CONFIG_MODULES=y\n')
            (output/'Module.symvers').write_text('kernel symbols\n')
            policy=full.kernel_policy_identity(ROOT)
            hashes={full.DEFCONFIG: full.sha(DEFCONFIG)}
            tools={'sha256':{'clang':'compiler-digest'}}
            record={'status':'HOST_BUILT_FULL_CANDIDATE_NOT_HARDWARE_VERIFIED',
                    'source_commit':'a'*40,'source_tree':'b'*40,'inputs':hashes,'kernel_policy':policy['policy'],
                    'kernel_policy_sha256':policy['sha256'],'pm_debug':False,
                    'root_policy':'LABEL=PIANOROOT','command_line':'piano.root=LABEL=PIANOROOT',
                    'toolchain':tools,'config_sha256':full.sha(output/'.config'),
                    'module_symvers_sha256':full.sha(output/'Module.symvers')}
            self.bind_release(record, output)

            def reusable(candidate):
                return full.matching_build(candidate,'a'*40,hashes,policy,False,
                                           'LABEL=PIANOROOT',record['command_line'],tools,output,output/'artifacts')

            self.assertTrue(reusable(record))
            for key,value in (('source_commit','c'*40),('source_tree','c'*40),
                              ('inputs',{}),('pm_debug',True),('pm_debug',None),('kernel_release','7.3.3-piano'),
                              ('root_policy','ram'),('command_line','changed'),
                              ('toolchain',{'sha256':{'clang':'other-compiler'}}),
                              ('config_sha256','0'*64),('module_symvers_sha256','0'*64),
                              ('dtb',{'sha256':'0'*64}),('dtb',None)):
                with self.subTest(field=key):
                    self.assertFalse(reusable({**record,key:value}))
            (output/'include/config/kernel.release').write_text('7.3.3-piano\n')
            self.assertFalse(reusable(record))
            (output/'include/config/kernel.release').write_text(record['kernel_release']+'\n')
            (output/'artifacts/board.dtb').unlink()
            self.assertFalse(reusable(record))

    def test_abi_identity_changes_with_real_build_inputs(self):
        policy=full.release_kernel_policy()
        epoch=policy['abi_epoch']
        values=(epoch,'a'*40,'b'*64,{'config':'c'*64},{'clang':'d'*64,'ld.lld':'e'*64})
        suffix=full.kernel_abi_suffix(*values)
        self.assertEqual(suffix,full.kernel_abi_suffix(
            *values[:-1],dict(reversed(list(values[-1].items())))))
        for index, changed in enumerate((epoch+1,'f'*40,'f'*64,
                                          {'config':'f'*64},{**values[-1],'clang':'f'*64})):
            with self.subTest(input=index):
                self.assertNotEqual(suffix,full.kernel_abi_suffix(
                    *values[:index],changed,*values[index+1:]))
        environment=full.kernel_build_environment(epoch)
        self.assertEqual(environment['SOURCE_DATE_EPOCH'],str(epoch))
        self.assertTrue(environment['KBUILD_BUILD_TIMESTAMP'].endswith('+00:00'))

    def test_builder_image_creation_time_sets_the_release_epoch_floor(self):
        with tempfile.TemporaryDirectory(prefix='kernel-environment-') as directory:
            root=Path(directory);(root/'config').mkdir()
            (root/'build/ci-builder').mkdir(parents=True)
            release=json.loads((ROOT/'config/release.json').read_text())
            config=root/'config/release.json'
            config.write_text(json.dumps(release))
            record=root/'build/ci-builder/manifest.json'
            configured=release['kernel']['abi_epoch']
            environment={'SUNUEFI_BUILD_ENVIRONMENT_ID':'sha256:'+'1'*64}
            with patch.dict(full.os.environ, environment):
                record.write_text(json.dumps({'image_created':configured+100}))
                effective=full.kernel_policy_identity(root,with_packages=True)['policy']
                self.assertEqual(effective['abi_epoch'],configured+100)
                self.assertEqual(effective['package_epoch'],configured+100)
                record.write_text(json.dumps({'image_created':configured-100}))
                self.assertEqual(full.release_kernel_policy(root)['abi_epoch'],configured)
                record.unlink()
                with self.assertRaisesRegex(ValueError,'image_created'):
                    full.release_kernel_policy(root)
            record.write_text(json.dumps({'image_created':configured+100}))
            self.assertEqual(full.release_kernel_policy(root)['abi_epoch'],configured)

    def test_legacy_whole_file_hash_does_not_prove_the_kernel_section(self):
        policy=full.kernel_policy_identity(ROOT)
        legacy={'inputs':{'config/release.json':full.sha(ROOT/'config/release.json')}}
        self.assertFalse(full.kernel_policy_matches(legacy,policy))
        self.assertEqual(set(legacy),{'inputs'})
        self.assertFalse(full.kernel_policy_matches(
            {'kernel_policy':policy['policy'],'kernel_policy_sha256':'0'*64},policy))


class PianoFullKernelTests(unittest.TestCase):
    def test_validator_reads_every_defconfig_setting_once(self):
        raw = DEFCONFIG.read_text()
        settings = [line for line in raw.splitlines() if line.startswith(('CONFIG_', '# CONFIG_'))]
        self.assertTrue(settings)
        self.assertEqual(len(full.config_values(raw)), len(settings))

    def test_config_rejects_lost_settings_and_wrong_debug_mode(self):
        boot = 'CONFIG_CMDLINE=""\nCONFIG_EFI_STUB=y\nCONFIG_BLK_DEV_INITRD=y\nCONFIG_MODULES=y\n'
        requested = 'CONFIG_FONT_TER16x32=y\n# CONFIG_LOCALVERSION_AUTO is not set\n'
        config = boot + requested
        full.validate_config(config, requested)
        for name, changed in (
                ('CONFIG_FONT_TER16x32', boot),
                ('CONFIG_LOCALVERSION_AUTO', config + 'CONFIG_LOCALVERSION_AUTO=y\n'),
                ('CONFIG_PM_SLEEP_DEBUG', config + 'CONFIG_PM_SLEEP_DEBUG=y\n')):
            with self.subTest(symbol=name), self.assertRaisesRegex(ValueError, name):
                full.validate_config(changed, requested)
        with self.assertRaisesRegex(ValueError, 'PM_SLEEP_DEBUG'):
            full.validate_config(config, requested, pm_debug=True)

    def test_real_generated_release_config(self):
        folder = ROOT / 'artifacts/kernels/release'
        manifest = folder / 'manifest.json'
        if not manifest.is_file():
            self.skipTest('needs ./build.sh linux')
        record = json.loads(manifest.read_text())
        if record['inputs'].get(full.DEFCONFIG) != full.sha(DEFCONFIG):
            self.skipTest('release build predates the current defconfig')
        config = folder / 'config'
        self.assertEqual(full.sha(config), record['config_sha256'])
        full.validate_config(config.read_text(), DEFCONFIG.read_text(), record['pm_debug'])

    def test_boot_arguments_are_external_and_protect_android(self):
        command=full.command_line('LABEL=PIANO_EXTERNAL')
        self.assertIn('piano.root=LABEL=PIANO_EXTERNAL',command);self.assertNotIn('root=PARTLABEL=userdata',command)
        disk=full.command_line('PARTUUID=ffc480ed-c219-400b-a8f9-5f6805aa1f34')
        self.assertIn('piano.root=PARTUUID=ffc480ed-c219-400b-a8f9-5f6805aa1f34',disk)
        for flag in ('rdinit=/pianoinit','iommu.passthrough=1','kfence.deferrable=1'):self.assertIn(flag,command)
        for flag in ('pd_ignore_unused','clk_ignore_unused'):self.assertNotIn(flag,command)
        fb_patch=(ROOT/'patches/linux/7.3/0779-LOCAL-arm64-dts-qcom-sm8750-piano-framebuffer-disp-axi-clk.patch').read_text()
        self.assertIn('framebuffer@fc800000',fb_patch)
        self.assertIn('clocks = <&gcc GCC_DISP_HF_AXI_CLK>;',fb_patch)
        for bad in ('PARTLABEL=userdata','/dev/sda','ram root=PARTLABEL=userdata','LABEL=userdata'):
            with self.subTest(root=bad),self.assertRaises(ValueError):full.command_line(bad)
        for bad in ('CONFIG_CMDLINE="console=tty0"\n','CONFIG_CMDLINE_FORCE=y\n'):
            with self.assertRaisesRegex(ValueError,'must not embed or force'):
                full.validate_boot_config(full.config_values(bad))

    def test_real_git_clean_head_and_baseline(self):
        with tempfile.TemporaryDirectory(prefix='full-source-')as directory:
            work=Path(directory)
            (work/'Makefile').write_text('VERSION = 7\n')
            def git(*args):return subprocess.check_output(['git','-C',str(work),*args],stderr=subprocess.STDOUT,text=True).strip()
            git('init','-q');git('add','Makefile');git('-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-qm','fixture')
            commit=git('rev-parse','HEAD')
            with patch.object(full,'COMMIT',commit):
                full.verify_source(work);path=work/'untracked';path.write_text('drift')
                with self.assertRaisesRegex(ValueError,'dirty'):full.verify_source(work)
                path.unlink()
                (work/'new').write_text('new');git('add','new');git('-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-qm','new head')
                with self.assertRaisesRegex(ValueError,'HEAD drifted'):full.verify_source(work)
                descendant=git('rev-parse','HEAD');full.verify_source(work,descendant)
                with tempfile.TemporaryDirectory(prefix='full-release-policy-')as policy_dir:
                    policy_root=Path(policy_dir);(policy_root/'config').mkdir()
                    (policy_root/'config/release.json').write_text(json.dumps({'kernel':{
                        'patch_series':'config/series.json'}}))
                    series=policy_root/'config/series.json'
                    pins={'base_commit':commit,'target_tree':git('rev-parse','HEAD^{tree}')}
                    with patch.object(full,'ROOT',policy_root),patch.object(full,'COMMIT','f'*40):
                        # A thin CI checkout has the fixed base and replayed
                        # commits, not the downstream author's original object.
                        series.write_text(json.dumps({**pins,'original_target_commit':'e'*40}))
                        self.assertEqual(full.verify_source(work,descendant),commit)
                        series.write_text(json.dumps({**pins,'original_target_commit':descendant}))
                        (work/'new').write_text('release derivative');git('add','new')
                        git('-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-qm','release derivative')
                        self.assertEqual(full.verify_source(work,git('rev-parse','HEAD')),commit)
                disconnected=git('-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit-tree','HEAD^{tree}','-m','disconnected')
                git('checkout','--detach',disconnected)
                with self.assertRaisesRegex(ValueError,'does not descend'):full.verify_source(work,disconnected)

    def test_real_module_vermagic_hash_and_duplicate_rejection(self):
        source=ROOT/'artifacts/kernels/release/modules'
        modules=list(source.rglob('*.ko'))
        if not modules:self.skipTest('Existing actual ARM64 modules unavailable')
        module=modules[0];release=full.modinfo(module)['vermagic'].split()[0]
        with tempfile.TemporaryDirectory(prefix='full-modules-')as directory:
            folder=Path(directory);library=folder/'lib/modules'/release;kernel=library/'kernel';kernel.mkdir(parents=True)
            shutil.copyfile(module,kernel/module.name);(library/'modules.dep').write_text('kernel/'+module.name+':\n')
            rows,summary=full.seal_modules(folder,release);self.assertEqual(summary['count'],1);self.assertEqual(rows[0]['sha256'],full.sha(module));self.assertEqual(rows[0]['vermagic'],full.modinfo(module)['vermagic'])
            with self.assertRaisesRegex(ValueError,'release mismatch'):full.seal_modules(folder,'wrong-release')
            shutil.copyfile(module,kernel/('duplicate-'+module.name))
            with self.assertRaisesRegex(ValueError,'duplicate'):full.seal_modules(folder,release)


if __name__=='__main__':unittest.main()
