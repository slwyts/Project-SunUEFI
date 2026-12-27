"""Actual product staging/INF and freshness for the shared OS loader, no device."""
import os
from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
TOOLCHAIN=Path(os.environ.get('SUNUEFI_TOOLCHAIN_ROOT',ROOT/'build/host-tools/usr'))
sys.path.insert(0,str(ROOT/'tools'))
import prepare_product as product
import build_integrity as integrity
from prepare_product_early_memory import prepare as prepare_early
from prepare_product_handoff import CORE, prepare as prepare_handoff, stage_provider
from prepare_product_pump import BINDINGS
from firmware_patch_fixture import stage_patched_sources
from core_source import PRODUCT_CORE_INF, product_sources


class ProductOsBootWiringTests(unittest.TestCase):
    def fixture(self,root):
        import piano_vendor_inputs as vendor
        for folder in ('vendor/piano', 'vendor/firmware/piano-keyboard', 'vendor/firmware/piano-touch'):
            shutil.copytree(ROOT / folder, root / folder)
        for relative in ('tools/piano_vendor_inputs.py','tools/apply_firmware_patches.py'):
            destination=root/relative;destination.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(ROOT/relative,destination)
        stage_patched_sources(root, (*CORE, *BINDINGS))
        for folder in ('uefi/core', 'uefi/components', 'uefi/handoff', product.PLATFORM, product.SHARED_PLATFORM):
            shutil.copytree(ROOT / folder, root / folder)
        sources = product_sources(root)
        target = product.stage_platform(root)
        shutil.copytree(root / 'uefi/components/product-support', target, dirs_exist_ok=True)
        app = target / 'Applications/ProductCore'
        product.stage_core_sources(root, app, sources)
        for path in product.shared_boot_headers(root).values():
            shutil.copyfile(path,app/path.name)
        record=product.prepare_os_boot(root,app)
        native=prepare_handoff(root,apply=True)
        provider=stage_provider(root,app)
        observation=product.observation_record(sources)
        sec=Path('upstream/Mu-Silicium/Silicon/Silicium/SiliciumPkg/Sec')
        shutil.copytree(ROOT/sec,root/sec)
        native_fdf, _ = product.native_modules(root, app)
        (target / 'NativeDrivers.fdf.inc').write_text(native_fdf)
        import piano_display_mapping as display
        for path in display.source_files(ROOT):
            relative = path.relative_to(ROOT)
            copy = root / relative
            if copy.exists():
                continue
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, copy)
        for name in ('tools/fdt.py','tools/analyze_capture.py','tools/source_input_tail.py'):
            copy=root/name;copy.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/name,copy)
        early=prepare_early(root,target)
        display_binding={'mapping':display.inspect(root),'compiled_into_product':True,'hardware_verified':False,'register_access_authorized':False}
        staged=root/'upstream/Mu-Silicium/Platforms/Xiaomi/pianoProductPkg'
        shutil.copytree(target, staged)
        manifest = target.parent / 'prepared-manifest.json'
        manifest.write_text(json.dumps({
            'sources': list(sources), 'vendor_inputs': vendor.record(root), 'os_boot': record,
            'dxe_observation': observation, 'early_memory': early, 'native_late_handoff': native,
            'late_provider': provider, 'display_mapping': display_binding,
        }))
        for relative in ('tools/prepare_product.py','tools/core_source.py','tools/build_product.sh','tools/firmware_workspace.py','tools/package_product.py',
                          'tools/prepare_product_pump.py','tools/prepare_product_ui.py','tools/prepare_product_console.py','tools/prepare_nv_runtime_guard.py','tools/prepare_product_early_memory.py','tools/prepare_product_handoff.py','tools/simpleinit_build_identity.py',
                          'tools/build_simpleinit.sh','tools/prepare_simpleinit.py','tools/firmware/prepare_ext4.py','tools/product_payload_digest.py',
                          'config/uefi-ext4.json','config/simpleinit.static.uefi.cfg',
                         'artifacts/simpleinit/product/SimpleInit.efi','artifacts/simpleinit/product/app-payload.bin','artifacts/simpleinit/product/build-ok.json'):
            path=root/relative;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('fixture')
        return app,record,staged/'Applications/ProductCore'

    def refresh_early(self, root, app):
        target = app.parent.parent
        shutil.rmtree(target / 'Sec')
        record = prepare_early(root, target)
        staged = root / 'upstream/Mu-Silicium/Platforms/Xiaomi/pianoProductPkg'
        shutil.rmtree(staged)
        shutil.copytree(target, staged)
        path = target.parent / 'prepared-manifest.json'
        manifest = json.loads(path.read_text())
        manifest['early_memory'] = record
        path.write_text(json.dumps(manifest))

    def fingerprint(self,root):
        with patch('prepare_product_pump.prepare',return_value={'files':{}}),patch('prepare_product_ui.prepare',return_value={'files':{}}),patch('prepare_nv_runtime_guard.prepare',return_value={'files':{}}):
            return integrity.inputs(root,'product')

    def test_embedded_firmware_and_manifests_change_product_fingerprint(self):
        with tempfile.TemporaryDirectory(prefix='product-firmware-') as tmp:
            root = Path(tmp)
            self.fixture(root)
            before = self.fingerprint(root)
            for path in sorted((root / 'vendor/firmware').glob('*/*')):
                with self.subTest(path=path):
                    content = path.read_bytes()
                    path.write_bytes(content + b'\n')
                    self.assertNotEqual(self.fingerprint(root), before)
                    path.write_bytes(content)
            self.assertEqual(self.fingerprint(root), before)

    def test_platform_changes_require_restaging(self):
        with tempfile.TemporaryDirectory(prefix='product-platform-') as tmp:
            root = Path(tmp)
            app, _, staged = self.fixture(root)
            self.fingerprint(root)
            include = root / product.PLATFORM / 'Setup.dsc.inc'
            content = include.read_bytes()
            include.unlink()
            with self.assertRaisesRegex(ValueError, 'Missing product platform file'):
                self.fingerprint(root)
            include.write_bytes(content)
            for path in (root / product.PLATFORM / 'pianoProduct.dsc',
                         app.parent.parent / 'pianoProduct.fdf',
                         staged.parent.parent / 'Setup.fdf.inc',
                         root / product.SHARED_PLATFORM / 'Library/MemoryMapLib/MemoryMapLib.inf'):
                with self.subTest(path=path):
                    original = path.read_bytes()
                    path.write_bytes(original + b'\n# changed platform input\n')
                    with self.assertRaisesRegex(ValueError, 'Stale product platform file'):
                        self.fingerprint(root)
                    path.write_bytes(original)

    def test_actual_staged_sources_compile_from_inf_without_rewriting(self):
        with tempfile.TemporaryDirectory(prefix='product-os-wiring-')as tmp:
            root=Path(tmp);app,record,staged=self.fixture(root)
            self.assertTrue(product.verify_os_boot(root,app,record));self.assertTrue(product.verify_os_boot(root,staged,record))
            self.assertFalse(record['platform_bound']);self.assertFalse(record['full_ddr_verified']);self.assertFalse(record['start_enabled'])
            inf=(staged/'ProductCore.inf').read_text();section=inf.split('[Sources]\n',1)[1].split('[Packages]',1)[0]
            bound=[line.strip()for line in section.splitlines()if line.strip().startswith('Components/os-boot/')]
            self.assertEqual((root / PRODUCT_CORE_INF).read_bytes(), (staged / 'ProductCore.inf').read_bytes())
            self.assertCountEqual(bound, record['sources'])
            for name,path in product.os_boot_files(root).items():self.assertEqual((staged/'Components/os-boot'/name).read_bytes(),path.read_bytes())
            for guid in ('gFdtTableGuid','gEfiEventBeforeExitBootServicesGuid','gLinuxEfiInitrdMediaGuid','gEfiLoadFile2ProtocolGuid'):
                self.assertIn(guid,inf)
            include=ROOT/'upstream/Mu-Silicium/Mu_Basecore/MdePkg/Include';crypto=ROOT/'upstream/Mu-Silicium/Mu_Basecore/CryptoPkg/Include'
            for name in bound:
                if name.endswith('.c'):
                    output=root/(Path(name).stem+'.obj')
                    subprocess.run([str(TOOLCHAIN/'bin/clang'),'--target=aarch64-windows-msvc','-ffreestanding','-fshort-wchar','-c','-Wall','-Wextra','-Werror',
                                    '-I',str(include),'-I',str(include/'AArch64'),'-I',str(crypto),'-I',str(ROOT/'upstream/Mu-Silicium/Silicon/Silicium/SiliciumPkg/Include'),'-I',str(staged),str(staged/name),'-o',str(output)],check=True)
                    self.assertGreater(output.stat().st_size,0)

    def test_freshness_rejects_canonical_staged_header_and_inf_mutations(self):
        mutations=('canonical_inf','manifest','canonical_c','canonical_h','canonical_missing','staged_c','staged_h','relative_header','module_header','inf_source','inf_library')
        for mutation in mutations:
            with self.subTest(mutation=mutation),tempfile.TemporaryDirectory(prefix='product-os-fresh-')as tmp:
                root=Path(tmp);app,record,staged=self.fixture(root);before=self.fingerprint(root)
                if mutation == 'canonical_inf':
                    path = root / PRODUCT_CORE_INF
                    path.write_text(path.read_text().replace('  PianoProductCore.c\n', ''))
                elif mutation == 'manifest':
                    path = root / 'build/product/prepared-manifest.json'
                    manifest = json.loads(path.read_text())
                    manifest['sources'].pop()
                    path.write_text(json.dumps(manifest))
                elif mutation.startswith('canonical_'):
                    name='PianoBootFileSource.h'if mutation=='canonical_h'else 'PianoBootFileSource.c';path=root/'uefi/components/os-boot'/name
                    if mutation=='canonical_missing':path.unlink()
                    else:path.write_text(path.read_text()+'\n// changed\n')
                elif mutation in ('staged_c','staged_h'):
                    path=staged/'Components/os-boot'/('PianoLinuxEfiSession.c'if mutation=='staged_c'else 'PianoLinuxEfiSession.h');path.write_text(path.read_text()+'\n// changed\n')
                elif mutation in ('relative_header','module_header'):
                    path=staged/('core/usb/PianoFastbootLaunch.h'if mutation=='relative_header'else 'PianoFastbootLaunch.h');path.write_text(path.read_text()+'\n// changed\n')
                else:
                    path=staged/'ProductCore.inf';path.write_text(path.read_text().replace('  Components/os-boot/PianoCpuImageLoan.c\n'if mutation=='inf_source'else '  SynchronizationLib\n',''))
                with self.assertRaises(ValueError):self.fingerprint(root)
                self.assertGreater(before['file_count'],6)

    def test_coherent_source_reprepare_changes_build_input_fingerprint(self):
        with tempfile.TemporaryDirectory(prefix='product-os-reprepare-')as tmp:
            root=Path(tmp);app,record,staged=self.fixture(root);before=self.fingerprint(root)
            path=root/'uefi/components/os-boot/PianoCpuImageLoan.c';path.write_text(path.read_text()+'\n// new canonical source\n')
            shutil.rmtree(app/'Components/os-boot');shutil.rmtree(app/'core');record=product.prepare_os_boot(root,app)
            shutil.rmtree(staged);shutil.copytree(app,staged)
            manifest=root/'build/product/prepared-manifest.json';prepared=json.loads(manifest.read_text());prepared['os_boot']=record;manifest.write_text(json.dumps(prepared))
            after=self.fingerprint(root);self.assertNotEqual(before['sha256'],after['sha256'])
            self.assertEqual(before['file_count'],after['file_count'])

    def test_unbound_backend_stays_explicit(self):
        status=product.backend_status()['efi_android_linux_boot']
        self.assertEqual(status['shared_os_loader'],'COMPILED_PLATFORM_NOT_READY')
        self.assertFalse(status['platform_bound']);self.assertFalse(status['full_ddr_verified'])
        self.assertEqual(status['source_budget_bytes'],128*1024*1024)

    def test_display_mapping_freshness_and_no_readiness_promotion(self):
        for mutation in ('staged_row','target_row','validator','driver_pin','parser','binding','hardware_ready','missing_row'):
            with self.subTest(mutation=mutation),tempfile.TemporaryDirectory(prefix='product-display-binding-')as tmp:
                root=Path(tmp);app,_,staged=self.fixture(root);before=self.fingerprint(root)
                if mutation in ('staged_row','target_row','missing_row'):
                    table=(staged if mutation!='target_row'else app).parent.parent/'Library/MemoryMapLib/MemoryMapLib.c'
                    source=table.read_text()
                    if mutation=='missing_row':source=source.replace('"Piano_Display_GCC"','"Missing_GCC"')
                    else:source=source.replace('0x1F5000','0x1F4000')
                    table.write_text(source)
                elif mutation in ('validator','driver_pin','parser'):
                    name='tools/piano_display_mapping.py'if mutation=='validator'else 'tools/fdt.py'if mutation=='parser'else 'upstream/Mu-Silicium/Mu_Basecore/MdePkg/Include/Library/ArmLib.h'
                    path=root/name;path.write_bytes(path.read_bytes()+b'\n// changed input\n')
                else:
                    path=root/'build/product/prepared-manifest.json';manifest=json.loads(path.read_text())
                    manifest['display_mapping']['hardware_verified'if mutation=='hardware_ready'else 'compiled_into_product']=mutation=='hardware_ready'
                    path.write_text(json.dumps(manifest))
                if mutation=='parser':
                    # Parser dependencies are fingerprinted even though exact
                    # the memory regions are checked separately.
                    self.assertNotEqual(self.fingerprint(root)['sha256'],before['sha256'])
                else:
                    with self.assertRaises(ValueError):self.fingerprint(root)



if __name__=='__main__':unittest.main()
