"""Execute exact patched upstream wait/prompt/menu/cleanup code on the host."""
import platform
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[2]
HOST_PROCESSOR_BIND='AArch64' if platform.machine() in ('aarch64','arm64') else 'X64'
sys.path.insert(0,str(ROOT/'tools'))
import prepare_product_ui as prepare
BASE=ROOT/prepare.BASE

def function(text,name):
    m=re.search(r'(?m)^(?:(?:static|STATIC)\s+)?(?:EFI_STATUS|SHELL_STATUS|BOOLEAN|VOID|UI_EVENT_TYPE|void|int)\s+(?:EFIAPI\s+)?'+name+r'\s*\(',text)
    if not m:raise ValueError('missing actual function '+name)
    begin=text.index('{',m.start());depth=1;end=begin+1
    while depth:
        depth+=(text[end]=='{')-(text[end]=='}');end+=1
    return text[m.start():end]

def extract_ui_sources(root, out):
    """Extract patched firmware functions and the branches used by the host test."""
    display=(root/(prepare.DISPLAY+'FormDisplay.c')).read_text()
    cdl=(root/(prepare.CDL+'CustomizedDisplayLibInternal.c')).read_text()
    shell=(root/(prepare.SHELL+'Shell.c')).read_text()
    reader=(root/(prepare.SHELL+'FileHandleWrappers.c')).read_text()
    ui=(root/(prepare.UI+'FrontPage.c')).read_text()
    support=(root/(prepare.UI+'FrontPageCustomizedUiSupport.c')).read_text()
    maintenance=(root/(prepare.BOOT_MAINT+'BootOption.c')).read_text()
    front_keys='\n'.join(re.findall(r'^#define FRONT_PAGE_KEY_.*$',support,re.M))
    picker=(root/(prepare.PICKER+'BootManagerMenu.c')).read_text()
    browser=(root/(prepare.BROWSER+'Presentation.c')).read_text()
    console=(root/(prepare.UEFI_LIB+'Console.c')).read_text()
    simple=(root/(prepare.SI+'src/lib/reboot.c')).read_text()
    boot=(root/(prepare.SI+'src/boot/reboot_uefi.c')).read_text()
    bootdef=(root/(prepare.SI+'src/boot/bootdef.c')).read_text()
    bootmenu=(root/(prepare.SI+'src/gui/interface/core/bootmenu.c')).read_text()
    reset=(root/(prepare.RESET_LIB+'Reset.c')).read_text()
    reset_params=reset[reset.index('STATIC CONST SHELL_PARAM_ITEM'):reset.index('/** Main function')]
    reboot_types=simple[simple.index('typedef enum REBOOT_REASON_TYPE'):simple.index('int adv_reboot(')]
    reboot_begin=simple.index('int adv_reboot(');reboot_end=simple.index('\n}\n',reboot_begin)+2
    popup_begin=console.index('  if (Key != NULL) {\n',console.index('CreatePopUp ('))
    popup_end=console.index('\n}\n',popup_begin)
    (out / 'PopupWait.inc').write_text(console[popup_begin:popup_end])
    read_begin=reader.index('    PianoProductPumpApplication (PIANO_PRODUCT_PUMP_APP, 1000);',reader.index('FileInterfaceStdInRead ('))
    read_end=reader.index('    //\n    // Press PageUp',read_begin)
    read_tail=reader[reader.index('  *BufferSize = StringLen * sizeof (CHAR16);',read_end):reader.index('\n}\n',read_end)]
    (out / 'ShellReadKey.inc').write_text(reader[read_begin:read_end])
    (out / 'ShellReadCleanup.inc').write_text(read_tail)
    main_cleanup=shell[shell.index('FreeResources:\n'):shell.index('\n}\n',shell.index('FreeResources:\n'))]
    (out / 'ShellCleanup.inc').write_text(main_cleanup)
    cfread=display[display.index('      case CfReadKey:\n'):display.index('        switch (Key.UnicodeChar)',display.index('      case CfReadKey:\n'))]
    cfexit=display[display.index('      case CfExit:\n'):display.index('      default:\n',display.index('      case CfExit:\n'))]
    (out / 'CfReadKey.inc').write_text(cfread)
    (out / 'CfExit.inc').write_text(cfexit)
    browser_hook=browser[browser.index('    Status = DisplayForm ();\n',browser.index('SetupBrowser (')):browser.index('    //\n    // Check Selected Statement',browser.index('    Status = DisplayForm ();\n',browser.index('SetupBrowser (')))]
    close_begin=browser.index('    if ((ConfigAccess != NULL) &&\n',browser.index('// Before exit the form,'))
    close_end=browser.index('  } while (Selection->Action == UI_ACTION_REFRESH_FORM);',close_begin)
    done_begin=browser.index('Done:\n',close_end)
    done_end=browser.index('\n}\n',done_begin)
    (out / 'BrowserClose.inc').write_text('\n'.join((
        browser_hook, browser[close_begin:close_end], browser[done_begin:done_end],
    )))
    input_begin=browser.index('  if (PianoProductUiReturnRequested ()) {\n',browser.index('DisplayForm ('))
    input_end=browser.index('\n}\n',input_begin)
    (out / 'BrowserInput.inc').write_text(browser[input_begin:input_end])
    reboot_boot=boot[boot.index('int run_boot_reboot('):boot.index('\n}\n',boot.index('int run_boot_reboot('))+2]
    countdown=bootmenu[bootmenu.index('static void bootmenu_auto_boot_cb('):bootmenu.index('static void bootmenu_add(')]
    (out / 'PianoActualProductUi.h').write_text('\n\n'.join((
        function(display, 'UiWaitForEvent'), function(cdl, 'WaitForKeyStroke'),
        function(shell, 'DoShellPrompt'), front_keys, function(support, 'UiSupportLibCallbackHandler'),
        function(ui, 'UiEntry'), function(ui, 'SetupResetReminder'),
        function(maintenance, 'BmmSetupResetReminder'), function(maintenance, 'BootFromFile'),
        function(picker, 'BootFromSelectOption'), reboot_types, simple[reboot_begin:reboot_end],
        reboot_boot, function(bootdef, 'boot_init_configs'), function(bootmenu, 'bootmenu_boot'),
        function(bootmenu, 'bootmenu_remove_auto_boot'), function(bootmenu, 'bootmenu_remove_auto_boot_cb'),
        function(bootmenu, 'bootmenu_click'), countdown, reset_params, function(reset, 'MainCmdReset'),
        function(reset, 'ShellCommandRunReset'),
    )))

class ProductUiTests(unittest.TestCase):
    def fixture(self,directory):
        root=Path(directory)
        from prepare_product_console import SOURCE,PKG,STRINGS
        for folder in (SOURCE,Path('uefi/core/product'),Path('uefi/components/simple-init')):
            shutil.copytree(ROOT/folder,root/folder)
        for relative in (*[PKG/name for name in STRINGS],Path(prepare.SI)/'src/boot/bootdef.c'):
            path=root/relative;path.parent.mkdir(parents=True,exist_ok=True)
            repo=BASE if str(relative).startswith(prepare.BASE)else ROOT/prepare.SI
            prefix=prepare.BASE if str(relative).startswith(prepare.BASE)else prepare.SI
            path.write_bytes(subprocess.check_output(['git','-C',str(repo),'show','HEAD:'+str(relative)[len(prefix):]]))
        for relative,_,_ in prepare.HOOKS:
            path=root/relative
            if path.exists():continue
            repo=BASE if relative.startswith(prepare.BASE)else ROOT/prepare.SI
            prefix=prepare.BASE if relative.startswith(prepare.BASE)else prepare.SI
            name=relative[len(prefix):]
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(subprocess.check_output(['git','-C',str(repo),'show','HEAD:'+name]))
        return root
    def test_pinned_apply_is_idempotent_null_default(self):
        with tempfile.TemporaryDirectory()as out:
            root=self.fixture(out);first=prepare.prepare(root,apply=True,check_pins=False)
            self.assertEqual(first,prepare.prepare(root,apply=True,check_pins=False))
            self.assertEqual(first,prepare.prepare(root,apply=False,check_pins=False))
            self.assertEqual(set(first['files']),{relative for relative,_,_ in prepare.HOOKS}|{
                prepare.SI+'src/boot/bootdef.c',prepare.SI+'src/gui/interface/core/piano_bootmenu.c',prepare.SI+'src/gui/interface/core/piano_bootmenu.h'})
            self.assertEqual(first['default_binding'],'PianoProductPumpLibNull')
    def test_modified_or_duplicate_patch_refused_before_mutations(self):
        for mutation in('modified','duplicate'):
            with self.subTest(mutation=mutation),tempfile.TemporaryDirectory()as out:
                root=self.fixture(out);prepare.prepare(root,apply=True,check_pins=False)
                path=root/(prepare.DISPLAY+'FormDisplay.c');text=path.read_text()
                if mutation=='modified':text=text.replace('return UIEventReturnCore;', 'return UIEventNone;')
                else:text+='\n'+next(new for relative,old,new in prepare.HOOKS if relative==prepare.DISPLAY+'FormDisplay.c' and 'return UIEventReturnCore;'in new)
                path.write_text(text)
                snapshot={p:p.read_bytes()for p in root.rglob('*')if p.is_file()}
                with self.assertRaises(ValueError):prepare.prepare(root,apply=True,check_pins=False)
                self.assertEqual(snapshot,{p:p.read_bytes()for p in root.rglob('*')if p.is_file()})
    def test_actual_source_normal_cleanup(self):
        with tempfile.TemporaryDirectory(prefix='piano-product-ui-')as out:
            # Pinned upstream files, the recorded firmware patches, then the hooks, as the build does
            root=self.fixture(Path(out)/'fixture')
            for row in json.loads((ROOT/'patches/firmware/series.json').read_text())['patches']:
                repo=root/row['repository']
                names=sorted(str(path.relative_to(repo))for path in repo.rglob('*')if path.is_file())if repo.is_dir()else[]
                if names:subprocess.run(['git','apply',*('--include='+name for name in names),str(ROOT/'patches/firmware'/row['patch'])],cwd=repo,check=True)
            prepare.prepare(root,apply=True,check_pins=False)
            out = Path(out)
            extract_ui_sources(root, out)
            exe=out/'ui';include=BASE/'MdePkg/Include'
            build=subprocess.run(['cc','-std=gnu11','-DENABLE_UEFI','-DPIANO_PRODUCT_GUI_PUMP=1','-fshort-wchar','-Wall','-Wextra','-Werror','-Wno-unused-parameter','-Wno-unused-label','-fsanitize=address,undefined','-g','-fno-pie','-no-pie','-I'+str(include),'-I'+str(include/HOST_PROCESSOR_BIND),'-I'+str(out),str(ROOT/'tests/native/PianoProductUiTest.c'),'-o',str(exe)],capture_output=True,text=True)
            self.assertEqual(build.returncode,0,build.stdout+build.stderr)
            run=subprocess.run([str(exe)],capture_output=True,text=True)
            self.assertEqual(run.returncode,0,run.stdout+run.stderr);print(run.stdout.strip())
if __name__=='__main__':unittest.main()
