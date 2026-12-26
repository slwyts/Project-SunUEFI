#!/usr/bin/env python3
"""Install product-only cooperative exits in the pinned UEFI user interfaces.

All checkpoints use PianoProductPumpLib; legacy DSCs retain its Null binding.
No reset, owner stop, ExitImage, synthetic key or console-cache operation is
introduced. Full upstream modules continue through their existing cleanup.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
from prepare_product_pump import ROOT, BASE, SI, transform

SOURCE_PINS = json.loads((ROOT/'sources.lock.json').read_text())
PIN = SOURCE_PINS['Mu-Silicium/Mu_Basecore']['commit']
SIMPLEINIT_PIN = SOURCE_PINS['simple-init']['commit']
DISPLAY = BASE + 'MdeModulePkg/Universal/DisplayEngineDxe/'
BROWSER = BASE + 'MdeModulePkg/Universal/SetupBrowserDxe/'
UI = BASE + 'MdeModulePkg/Application/UiApp/'
PICKER = BASE + 'MdeModulePkg/Application/BootManagerMenuApp/'
BOOT_UI = BASE + 'MdeModulePkg/Library/BootManagerUiLib/'
BOOT_MAINT = BASE + 'MdeModulePkg/Library/BootMaintenanceManagerUiLib/'
CDL = BASE + 'MdeModulePkg/Library/CustomizedDisplayLib/'
SHELL = BASE + 'ShellPkg/Application/Shell/'
UEFI_LIB = BASE + 'MdePkg/Library/UefiLib/'
HOOKS = []
CONSOLE = BASE + 'MdeModulePkg/Universal/Console/GraphicsConsoleDxe/'
def hook(path, old, new):
    HOOKS.append((path, old, new))
def include(path, anchor):
    hook(path, anchor, anchor + '#include <Library/PianoProductPumpLib.h>\n')
hook(CONSOLE+'GraphicsConsole.h',
     '  EFI_GRAPHICS_OUTPUT_BLT_PIXEL      *LineBuffer;\n',
     '  EFI_GRAPHICS_OUTPUT_BLT_PIXEL      *LineBuffer;\n  VOID *PianoConsoleSurface;\n')
hook(CONSOLE+'GraphicsConsole.c', '#include "GraphicsConsole.h"\n',
     '#include "GraphicsConsole.h"\n#include "PianoConsoleScale.h"\n#include "PianoChineseGlyphs.h"\n')
hook(CONSOLE+'GraphicsConsole.c', '  (EFI_GRAPHICS_OUTPUT_BLT_PIXEL *)NULL\n};',
     '  (EFI_GRAPHICS_OUTPUT_BLT_PIXEL *)NULL,\n  NULL\n};')
hook(CONSOLE+'GraphicsConsole.c',
     '  DEBUG ((DEBUG_INFO, "GraphicsConsole video resolution %d x %d\\n", HorizontalResolution, VerticalResolution));',
     '  Status = PianoConsoleAttach (Private, &HorizontalResolution, &VerticalResolution);\n'
     '  if (EFI_ERROR (Status)) { goto Error; }\n'
     '  DEBUG ((DEBUG_INFO, "GraphicsConsole video resolution %d x %d\\n", HorizontalResolution, VerticalResolution));')
hook(CONSOLE+'GraphicsConsole.c', '    // Free private data\n    //\n    FreePool (Private);\n',
     '    // Free private data\n    //\n    PianoConsoleDetach (Private);\n    FreePool (Private);\n')
hook(CONSOLE+'GraphicsConsole.c', '    // Free our instance data\n    //\n    FreePool (Private);\n',
     '    // Free our instance data\n    //\n    PianoConsoleDetach (Private);\n    FreePool (Private);\n')
hook(CONSOLE+'GraphicsConsole.c',
     '  PackageLength = sizeof (EFI_HII_SIMPLE_FONT_PACKAGE_HDR) + mNarrowFontSize + 4;',
     '  PackageLength = sizeof (EFI_HII_SIMPLE_FONT_PACKAGE_HDR) + mNarrowFontSize + sizeof(mPianoWideGlyphs) + 4;')
hook(CONSOLE+'GraphicsConsole.c',
     '  CopyMem (Location, gUsStdNarrowGlyphData, mNarrowFontSize);\n',
     '  CopyMem (Location, gUsStdNarrowGlyphData, mNarrowFontSize);\n'
     '  SimplifiedFont->NumberOfWideGlyphs = ARRAY_SIZE(mPianoWideGlyphs);\n'
     '  CopyMem (Location + mNarrowFontSize, mPianoWideGlyphs, sizeof(mPianoWideGlyphs));\n')
for path, anchor in ((DISPLAY+'FormDisplay.c', '#include "FormDisplay.h"\n'),
                     (DISPLAY+'InputHandler.c', '#include "FormDisplay.h"\n'),
                     (DISPLAY+'Popup.c', '#include "FormDisplay.h"\n'),
                     (BROWSER+'Presentation.c', '#include "Setup.h"\n'),
                     (BROWSER+'Setup.c', '#include "Setup.h"\n'),
                     (UI+'FrontPage.c', '#include "FrontPage.h"\n'),
                     (UI+'FrontPageCustomizedUiSupport.c', '#include "FrontPageCustomizedUiSupport.h"\n'),
                     (CDL+'CustomizedDisplayLib.c', '#include "CustomizedDisplayLibInternal.h"\n'),
                     (CDL+'CustomizedDisplayLibInternal.c', '#include "CustomizedDisplayLibInternal.h"\n'),
                     (SHELL+'Shell.c', '#include "Shell.h"\n'),
                     (SHELL+'FileHandleWrappers.c', '#include "Shell.h"\n'),
                     (SHELL+'ConsoleLogger.c', '#include "Shell.h"\n'),
                     (UEFI_LIB+'Console.c', '#include "UefiLibInternal.h"\n')):
    include(path, anchor)
for path in (DISPLAY+'DisplayEngineDxe.inf', BROWSER+'SetupBrowserDxe.inf',
             UI+'UiApp.inf', CDL+'CustomizedDisplayLib.inf', SHELL+'Shell.inf', UEFI_LIB+'UefiLib.inf'):
    hook(path, '[LibraryClasses]\n', '[LibraryClasses]\n  PianoProductPumpLib\n')

# Wait abort is a protocol state, never an invented keyboard event.
hook(DISPLAY+'FormDisplay.h', '  UIEventDriver\n', '  UIEventDriver,\n  UIEventReturnCore\n')
hook(DISPLAY+'FormDisplay.c',
     '  Status = gBS->WaitForEvent (EventNum, WaitList, &Index);\n  ASSERT_EFI_ERROR (Status);\n',
     '  Status = gBS->WaitForEvent (EventNum, WaitList, &Index);\n'
     '  if (PianoProductReturnCoreRequested ()) {\n'
     '    if (TimerEvent != NULL) {\n      gBS->CloseEvent (TimerEvent);\n    }\n'
     '    return UIEventReturnCore;\n  }\n  ASSERT_EFI_ERROR (Status);\n')
hook(DISPLAY+'FormDisplay.c', '      case CfReadKey:\n        ControlFlag = CfScreenOperation;\n',
     '      case CfReadKey:\n'
     '        PianoProductPumpApplication (PIANO_PRODUCT_PUMP_APP, 1000);\n'
     '        if (PianoProductReturnCoreRequested ()) {\n'
     '          gUserInput->Action = BROWSER_ACTION_NONE;\n'
     '          ControlFlag = CfExit;\n          break;\n        }\n'
     '        ControlFlag = CfScreenOperation;\n')
hook(DISPLAY+'FormDisplay.c', '        if (EventType == UIEventDriver) {\n',
     '        if (EventType == UIEventReturnCore) {\n'
     '          gUserInput->Action = BROWSER_ACTION_NONE;\n'
     '          ControlFlag = CfExit;\n          break;\n        }\n\n'
     '        if (EventType == UIEventDriver) {\n')
# Browser-level exit bypasses UI action processing/ExitHandler, discards only
# uncommitted browser data, then follows FORM_CLOSE/unregister normal cleanup.
hook(BROWSER+'Presentation.c',
     '  CheckConfigAccess (gCurrentSelection->FormSet);\n\n  Status = ProcessUserInput (&UserInput);',
     '  if (PianoProductReturnCoreRequested ()) {\n'
     '    if (UserInput.InputValue.Buffer != NULL &&\n'
     '        (UserInput.SelectedStatement == NULL ||\n'
     '         UserInput.InputValue.Buffer != UserInput.SelectedStatement->CurrentValue.Buffer)) {\n'
     '      ZeroMem (UserInput.InputValue.Buffer, UserInput.InputValue.BufferLen);\n'
     '      FreePool (UserInput.InputValue.Buffer);\n    }\n'
     '    FreeDisplayFormData ();\n    return EFI_SUCCESS;\n  }\n\n'
     '  CheckConfigAccess (gCurrentSelection->FormSet);\n\n  Status = ProcessUserInput (&UserInput);')
hook(BROWSER+'Presentation.c',
     '    Status = DisplayForm ();\n    if (EFI_ERROR (Status)) {\n      goto Done;\n    }\n',
     '    Status = DisplayForm ();\n'
     '    if (PianoProductReturnCoreRequested ()) {\n'
     '      DiscardForm (Selection->FormSet, Selection->Form, SystemLevel);\n'
     '      Selection->Statement = NULL;\n      Selection->Action = UI_ACTION_EXIT;\n'
     '      gExitRequired = FALSE;\n      Status = EFI_SUCCESS;\n'
     '    } else if (EFI_ERROR (Status)) {\n      goto Done;\n    }\n')
hook(BROWSER+'Setup.c', '    FreePool (Selection);\n  }\n\n  if (ActionRequest != NULL)',
     '    FreePool (Selection);\n'
     '    if (PianoProductReturnCoreRequested ()) {\n      break;\n    }\n'
     '  }\n\n  if (ActionRequest != NULL)')
hook(UI+'FrontPage.c', '  FreeFrontPage ();\n\n  //\n  // Will leave browser,',
     '  FreeFrontPage ();\n'
     '  if (PianoProductReturnCoreRequested ()) {\n    return;\n  }\n\n'
     '  //\n  // Will leave browser,')
include(BOOT_MAINT+'BootOption.c', '#include "BootMaintenanceManager.h"\n')
hook(BOOT_MAINT+'BootMaintenanceManagerUiLib.inf', '[LibraryClasses]\n', '[LibraryClasses]\n  PianoProductPumpLib\n')
for reminder in (UI+'FrontPage.c', BOOT_MAINT+'BootOption.c'):
    hook(reminder, '    } while (Key.UnicodeChar != CHAR_CARRIAGE_RETURN);\n\n    FreePool (StringBuffer1);',
         '    } while (!PianoProductReturnCoreRequested () && Key.UnicodeChar != CHAR_CARRIAGE_RETURN);\n\n'
         '    FreePool (StringBuffer1);')
# An acknowledged reset must also stop BootFromFile from launching its image.
hook(BOOT_MAINT+'BootOption.c', 'VOID\nBmmSetupResetReminder (',
     'BOOLEAN\nBmmSetupResetReminder (')
hook(BOOT_MAINT+'BootOption.c',
     '    gRT->ResetSystem (EfiResetCold, EFI_SUCCESS, 0, NULL);\n  }\n}',
     '    if (PianoProductRebootManaged ()) {\n'
     '      if (!PianoProductUiReturnRequested ()) {\n'
     '        Status = PianoProductRequestReboot ();\n'
     '        if (Status != EFI_SUCCESS) {\n'
     '          DEBUG ((DEBUG_ERROR, "Piano product reboot request failed: %r\\n", Status));\n'
     '        }\n      }\n      return TRUE;\n    }\n'
     '    gRT->ResetSystem (EfiResetCold, EFI_SUCCESS, 0, NULL);\n  }\n  return FALSE;\n}')
hook(BOOT_MAINT+'BootOption.c', '    BmmSetupResetReminder ();\n',
     '    if (PianoProductUiReturnRequested () || BmmSetupResetReminder ()) {\n'
     '      FreePool (FileName);\n'
     '      EfiBootManagerFreeLoadOption (&BootOption);\n'
     '      return PianoProductUiReturnRequested ();\n    }\n')
hook(UI+'FrontPage.c', '    FreePool (StringBuffer2);\n\n    gRT->ResetSystem (EfiResetCold, EFI_SUCCESS, 0, NULL);',
     '    FreePool (StringBuffer2);\n'
     '    if (PianoProductReturnCoreRequested ()) {\n      return;\n    }\n\n'
     '    if (PianoProductRebootManaged ()) {\n'
     '      EFI_STATUS RequestStatus = PianoProductRequestReboot ();\n'
     '      if (RequestStatus != EFI_SUCCESS) {\n'
     '        DEBUG ((DEBUG_ERROR, "Piano product reboot request failed: %r\\n", RequestStatus));\n'
     '      }\n      return;\n    }\n'
     '    gRT->ResetSystem (EfiResetCold, EFI_SUCCESS, 0, NULL);')
hook(UI+'FrontPageCustomizedUiSupport.c',
     '        gRT->ResetSystem (EfiResetCold, EFI_SUCCESS, 0, NULL);\n'
     '        *Status = EFI_UNSUPPORTED;',
     '        if (PianoProductRebootManaged ()) {\n'
     '          if (!PianoProductUiReturnRequested ()) {\n'
     '            *Status = PianoProductRequestReboot ();\n'
     '          }\n'
     '          if (*Status == EFI_SUCCESS) {\n'
     '            *ActionRequest = EFI_BROWSER_ACTION_REQUEST_EXIT;\n'
     '          } else {\n'
     '            DEBUG ((DEBUG_ERROR, "Piano product reboot request failed: %r\\n", *Status));\n'
     '          }\n'
     '        } else {\n'
     '          gRT->ResetSystem (EfiResetCold, EFI_SUCCESS, 0, NULL);\n'
     '          *Status = EFI_UNSUPPORTED;\n'
     '        }\n'
     '        break;')
hook(UEFI_LIB+'Console.c',
     '    while (TRUE) {\n      Status = gST->ConIn->ReadKeyStroke (gST->ConIn, Key);',
     '    while (TRUE) {\n'
     '      PianoProductPumpApplication (PIANO_PRODUCT_PUMP_APP, 1000);\n'
     '      if (PianoProductReturnCoreRequested ()) {\n        break;\n      }\n'
     '      Status = gST->ConIn->ReadKeyStroke (gST->ConIn, Key);')

# Shared input helper can unwind editing/popups without synthesizing ESC.
hook(CDL+'CustomizedDisplayLibInternal.c',
     '  while (TRUE) {\n    Status = gST->ConIn->ReadKeyStroke (gST->ConIn, Key);',
     '  while (TRUE) {\n'
     '    PianoProductPumpApplication (PIANO_PRODUCT_PUMP_APP, 1000);\n'
     '    if (PianoProductReturnCoreRequested ()) {\n      return EFI_ABORTED;\n    }\n'
     '    Status = gST->ConIn->ReadKeyStroke (gST->ConIn, Key);')
hook(CDL+'CustomizedDisplayLib.c',
     '    Status = WaitForKeyStroke (&KeyValue);\n    ASSERT_EFI_ERROR (Status);\n    CopyMem (Key, &KeyValue, sizeof (EFI_INPUT_KEY));',
     '    Status = WaitForKeyStroke (&KeyValue);\n'
     '    if (PianoProductReturnCoreRequested ()) {\n'
     '      gST->ConOut->SetAttribute (gST->ConOut, CurrentAttribute);\n'
     '      gST->ConOut->EnableCursor (gST->ConOut, CursorVisible);\n      return;\n    }\n'
     '    ASSERT_EFI_ERROR (Status);\n    CopyMem (Key, &KeyValue, sizeof (EFI_INPUT_KEY));')
hook(CDL+'CustomizedDisplayLib.c', '   (Key.ScanCode != SCAN_ESC) &&\n',
     '   !PianoProductReturnCoreRequested () &&\n   (Key.ScanCode != SCAN_ESC) &&\n')
hook(CDL+'CustomizedDisplayLib.c', '  if (Key.ScanCode == SCAN_ESC) {\n    return BROWSER_ACTION_NONE;',
     '  if (PianoProductReturnCoreRequested ()) {\n    return BROWSER_ACTION_DISCARD;\n  }\n'
     '  if (Key.ScanCode == SCAN_ESC) {\n    return BROWSER_ACTION_NONE;')
hook(DISPLAY+'InputHandler.c', '    Status = WaitForKeyStroke (&Key);\n    ASSERT_EFI_ERROR (Status);',
     '    Status = WaitForKeyStroke (&Key);\n'
     '    if (PianoProductReturnCoreRequested ()) {\n'
     '      FreePool (TempString);\n      FreePool (BufferedString);\n'
     '      gST->ConOut->SetAttribute (gST->ConOut, EFI_TEXT_ATTR (EFI_LIGHTGRAY, EFI_BLACK));\n'
     '      gST->ConOut->EnableCursor (gST->ConOut, CursorVisible);\n      return EFI_ABORTED;\n    }\n'
     '    ASSERT_EFI_ERROR (Status);')
hook(DISPLAY+'InputHandler.c', '          } while (Key.UnicodeChar != CHAR_CARRIAGE_RETURN);',
     '          } while (!PianoProductReturnCoreRequested () && Key.UnicodeChar != CHAR_CARRIAGE_RETURN);')
hook(DISPLAY+'InputHandler.c', '    WaitForKeyStroke (&Key);\n\nTheKey2:',
     '    WaitForKeyStroke (&Key);\n'
     '    if (PianoProductReturnCoreRequested ()) {\n      return EFI_ABORTED;\n    }\n\nTheKey2:')
hook(DISPLAY+'InputHandler.c', '    WaitForKeyStroke (&Key);\n\nTheKey:',
     '    WaitForKeyStroke (&Key);\n'
     '    if (PianoProductReturnCoreRequested ()) {\n      goto PianoProductCancelOrderedList;\n    }\n\nTheKey:')
hook(DISPLAY+'InputHandler.c', '          case SCAN_ESC:\n            gST->ConOut->SetAttribute (gST->ConOut, SavedAttribute);',
     '          case SCAN_ESC:\nPianoProductCancelOrderedList:\n'
     '            gST->ConOut->SetAttribute (gST->ConOut, SavedAttribute);')
hook(DISPLAY+'Popup.c', '    Status = WaitForKeyStroke (&KeyValue);\n    ASSERT_EFI_ERROR (Status);',
     '    Status = WaitForKeyStroke (&KeyValue);\n'
     '    if (PianoProductReturnCoreRequested ()) {\n      return;\n    }\n'
     '    ASSERT_EFI_ERROR (Status);')
hook(DISPLAY+'FormDisplay.c',
     '  } while (((Key.UnicodeChar | UPPER_LOWER_CASE_OFFSET) != (gConfirmOptYes[0] | UPPER_LOWER_CASE_OFFSET)) &&',
     '  } while (!PianoProductReturnCoreRequested () &&\n'
     '           ((Key.UnicodeChar | UPPER_LOWER_CASE_OFFSET) != (gConfirmOptYes[0] | UPPER_LOWER_CASE_OFFSET)) &&')
hook(DISPLAY+'FormDisplay.c',
     '  if ((Key.UnicodeChar | UPPER_LOWER_CASE_OFFSET) == (gConfirmOptYes[0] | UPPER_LOWER_CASE_OFFSET)) {',
     '  if (!PianoProductReturnCoreRequested () &&\n'
     '      (Key.UnicodeChar | UPPER_LOWER_CASE_OFFSET) == (gConfirmOptYes[0] | UPPER_LOWER_CASE_OFFSET)) {')
hook(DISPLAY+'FormDisplay.c',
     '      } while (((Key.UnicodeChar | UPPER_LOWER_CASE_OFFSET) != (DiscardChange | UPPER_LOWER_CASE_OFFSET)) &&',
     '      } while (!PianoProductReturnCoreRequested () &&\n'
     '               ((Key.UnicodeChar | UPPER_LOWER_CASE_OFFSET) != (DiscardChange | UPPER_LOWER_CASE_OFFSET)) &&')
hook(DISPLAY+'FormDisplay.c',
     '      if ((Key.UnicodeChar | UPPER_LOWER_CASE_OFFSET) == (DiscardChange | UPPER_LOWER_CASE_OFFSET)) {',
     '      if (PianoProductReturnCoreRequested ()) {\n        gUserInput->Action = BROWSER_ACTION_NONE;\n'
     '      } else if ((Key.UnicodeChar | UPPER_LOWER_CASE_OFFSET) == (DiscardChange | UPPER_LOWER_CASE_OFFSET)) {')
hook(DISPLAY+'FormDisplay.c', '        } while (Key.UnicodeChar != CHAR_CARRIAGE_RETURN);',
     '        } while (!PianoProductReturnCoreRequested () && Key.UnicodeChar != CHAR_CARRIAGE_RETURN);')
hook(DISPLAY+'FormDisplay.c',
     '          Status = gBS->WaitForEvent (2, WaitList, &Index);\n          ASSERT_EFI_ERROR (Status);',
     '          Status = gBS->WaitForEvent (2, WaitList, &Index);\n'
     '          if (PianoProductReturnCoreRequested ()) {\n            break;\n          }\n'
     '          ASSERT_EFI_ERROR (Status);')

# Shell read abort falls through the existing tab-completion cleanup; prompt
# restores its temporary buffer list and frees the line before main teardown.
hook(SHELL+'FileHandleWrappers.c',
     '    gBS->WaitForEvent (1, &gST->ConIn->WaitForKey, &EventIndex);\n    Status = gST->ConIn->ReadKeyStroke (gST->ConIn, &Key);',
     '    PianoProductPumpApplication (PIANO_PRODUCT_PUMP_APP, 1000);\n'
     '    if (!PianoProductReturnCoreRequested ()) {\n'
     '      gBS->WaitForEvent (1, &gST->ConIn->WaitForKey, &EventIndex);\n    }\n'
     '    if (PianoProductReturnCoreRequested ()) {\n      Status = EFI_ABORTED;\n'
     '    } else {\n      Status = gST->ConIn->ReadKeyStroke (gST->ConIn, &Key);\n    }')
hook(SHELL+'Shell.c', '        } while (!ShellCommandGetExit ());',
     '        } while (!ShellCommandGetExit () && !PianoProductReturnCoreRequested ());')
hook(SHELL+'Shell.c', '  if (ShellCommandGetExit ()) {\n    return ((EFI_STATUS)ShellCommandGetExitCode ());',
     '  if (PianoProductReturnCoreRequested ()) {\n    return EFI_SUCCESS;\n  }\n'
     '  if (ShellCommandGetExit ()) {\n    return ((EFI_STATUS)ShellCommandGetExitCode ());')
hook(SHELL+'Shell.c', '  if (!EFI_ERROR (Status)) {\n    //\n    // Reset the CTRL-C event just before running the command',
     '  if (!EFI_ERROR (Status) && !PianoProductReturnCoreRequested ()) {\n    //\n'
     '    // Reset the CTRL-C event just before running the command')
hook(SHELL+'ConsoleLogger.c',
     '      Status = gBS->WaitForEvent (1, &TxtInEx->WaitForKeyEx, &EventIndex);\n      ASSERT_EFI_ERROR (Status);',
     '      Status = gBS->WaitForEvent (1, &TxtInEx->WaitForKeyEx, &EventIndex);\n'
     '      if (PianoProductReturnCoreRequested ()) {\n        return EFI_ABORTED;\n      }\n'
     '      ASSERT_EFI_ERROR (Status);')

# Only the resident core can retire the hardware before resetting the tablet.
include(SI+'src/lib/reboot.c', '#include<Library/BaseLib.h>\n')
hook(SI+'src/lib/SimpleInitLib.inf', '[LibraryClasses]\n', '[LibraryClasses]\n  PianoProductPumpLib\n')
hook(SI+'src/lib/reboot.c', 'int adv_reboot(enum reboot_cmd cmd,char*data){\n\tUINTN s=0;',
      'int adv_reboot(enum reboot_cmd cmd,char*data){\n'
      '\tif(PianoProductRebootManaged()){\n'
      '\t\tif(cmd==REBOOT_DATA&&data){\n'
      '\t\t\tif(AsciiStriCmp(data,"recovery")==0)cmd=REBOOT_RECOVERY;\n'
      '\t\t\telse if(AsciiStriCmp(data,"bootloader")==0||AsciiStriCmp(data,"fastboot")==0)cmd=REBOOT_FASTBOOT;\n'
      '\t\t\telse if(AsciiStriCmp(data,"edl")==0)cmd=REBOOT_EDL;\n'
      '\t\t}\n'
      '\t\tUINT32 target=PIANO_PRODUCT_RESET_NORMAL;\n'
      '\t\tswitch(cmd){\n'
      '\t\t\tcase REBOOT_RESTART:case REBOOT_COLD:case REBOOT_WARM:break;\n'
      '\t\t\tcase REBOOT_HALT:case REBOOT_POWEROFF:target=PIANO_PRODUCT_RESET_SHUTDOWN;break;\n'
      '\t\t\tcase REBOOT_RECOVERY:target=PIANO_PRODUCT_RESET_RECOVERY;break;\n'
      '\t\t\tcase REBOOT_FASTBOOT:target=PIANO_PRODUCT_RESET_BOOTLOADER;break;\n'
      '\t\t\tcase REBOOT_EDL:target=PIANO_PRODUCT_RESET_EDL;break;\n'
      '\t\t\tdefault:ERET(EOPNOTSUPP);\n'
      '\t\t}\n'
      '\t\tEFI_STATUS status=PianoProductRequestReset(target);\n'
     '\t\tif(status!=EFI_SUCCESS)ERET(EIO);\n'
     '\t\treturn 0;\n\t}\n\tUINTN s=0;')
hook(SI+'src/boot/reboot_uefi.c', '#include<string.h>\n', '#include<string.h>\n#include<stdlib.h>\n')
include(SI+'src/boot/reboot_uefi.c', '#include"boot.h"\n')
hook(SI+'src/boot/reboot_uefi.c', '\tconfd_save_file(NULL);\n\tadv_reboot(cmd,data);',
     '\tif(!PianoProductRebootManaged())confd_save_file(NULL);\n'
     '\tint result=adv_reboot(cmd,data);\n'
     '\tif(data)free(data);\n'
     '\tif(result==0)return 0;')

# Menu content comes from config/simpleinit.static.uefi.cfg. These hooks only
# dispatch product actions and expose upstream's generic file/tool activities.
hook(SI+'src/gui/drivers/uefi_gop.c', '\tuefigop_apply_mode();\n',
     '\tuefigop_apply_mode();\n'
     '\tif(gop->Mode&&gop->Mode->Info)tlog_notice("PIANO_GUI_GOP_SELECTED interface=%p blt=%p mode=%u base=%llx bytes=%llu width=%u height=%u stride=%u format=%u",\n'
     '\t\t(void*)gop,(void*)gop->Blt,gop->Mode->Mode,\n'
     '\t\t(unsigned long long)gop->Mode->FrameBufferBase,(unsigned long long)gop->Mode->FrameBufferSize,\n'
     '\t\tgop->Mode->Info->HorizontalResolution,gop->Mode->Info->VerticalResolution,\n'
     '\t\tgop->Mode->Info->PixelsPerScanLine,(unsigned)gop->Mode->Info->PixelFormat);\n')
BOOTMENU_INCLUDE = '#include"gui/tools.h"\n'
BOOTMENU_INCLUDES = (BOOTMENU_INCLUDE + '#include"gui/msgbox.h"\n#include"piano_bootmenu.h"\n'
                     '#ifdef ENABLE_UEFI\n#include<Library/PianoProductPumpLib.h>\n'
                     '#include"piano_product_runtime.h"\n#endif\n')
hook(SI+'src/gui/interface/core/bootmenu.c', BOOTMENU_INCLUDE, BOOTMENU_INCLUDES)
hook(SI+'src/gui/interface/core/bootmenu.c', '\tint timeout;\n',
     '\tint timeout;\n\tuint32_t auto_boot_at;\n\tbool auto_boot_started;\n')
hook(SI+'src/gui/interface/core/bootmenu.c', '''static void bootmenu_auto_boot(struct bootmenu*bm){
	if(bm->timeout<=0){
		bootmenu_remove_auto_boot(bm);
		bootmenu_click(&(lv_event_t){.user_data=bm});
	}else if(!bm->auto_boot){
		bm->auto_boot=lv_timer_create(
			bootmenu_auto_boot_cb,1000,bm
		);
	}else{
		if(bm->anim&&!bm->anim_done)return;
		lv_obj_set_hidden(bm->time,false);
		char*tout=confd_get_string("boot.timeout_text",NULL);
		lv_label_set_text_fmt(
			bm->time,
			tout?tout:_("Auto boot in %d seconds"),
			bm->timeout
		);
		if(tout)free(tout);
		bm->timeout--;
		lv_disp_trig_activity(NULL);
	}
}''', '''static void bootmenu_auto_boot(struct bootmenu*bm){
	if(!bm->auto_boot){
		bm->auto_boot=lv_timer_create(bootmenu_auto_boot_cb,100,bm);
		return;
	}
	if(bm->anim&&!bm->anim_done)return;
	uint32_t now;
	#if defined(ENABLE_UEFI) && defined(PIANO_PRODUCT_GUI_PUMP) && PIANO_PRODUCT_GUI_PUMP
	if(!piano_product_gui_autoboot_tick(&now)){
		lv_obj_set_hidden(bm->time,true);
		lv_disp_trig_activity(NULL);
		return;
	}
	#else
	now=lv_tick_get();
	#endif
	if(!bm->auto_boot_started){
		bm->auto_boot_at=now;
		bm->auto_boot_started=true;
	}
	uint32_t elapsed=now-bm->auto_boot_at;
	if(elapsed>=(uint32_t)bm->timeout*1000){
		bootmenu_remove_auto_boot(bm);
		bootmenu_click(&(lv_event_t){.user_data=bm});
		return;
	}
	lv_obj_set_hidden(bm->time,false);
	lv_label_set_text_fmt(bm->time,_("Auto boot in %d seconds"),
		bm->timeout-(int)(elapsed/1000));
	lv_disp_trig_activity(NULL);
}''')
hook(SI+'src/gui/interface/core/bootmenu.c', '\tlv_obj_add_event_cb(bi->btn,bootmenu_item_click,LV_EVENT_CLICKED,bi);',
     '\tlv_obj_add_event_cb(bi->btn,bootmenu_remove_auto_boot_cb,LV_EVENT_PRESSED,bm);\n'
     '\tlv_obj_add_event_cb(bi->btn,bootmenu_remove_auto_boot_cb,LV_EVENT_KEY,bm);\n'
     '\tlv_obj_add_event_cb(bi->btn,bootmenu_item_click,LV_EVENT_CLICKED,bi);')
hook(SI+'src/gui/interface/core/bootmenu.c', '\tbm->btn=lv_draw_button(bm->scr,_("Boot"),false,bootmenu_click,bm);\n',
     '\tbm->btn=lv_draw_button(bm->scr,_("Boot"),false,bootmenu_click,bm);\n'
     '\tlv_obj_add_event_cb(bm->btn,bootmenu_remove_auto_boot_cb,LV_EVENT_PRESSED,bm);\n'
     '\tlv_obj_add_event_cb(bm->btn,bootmenu_remove_auto_boot_cb,LV_EVENT_KEY,bm);\n'
     '\tlv_obj_add_event_cb(bm->page,bootmenu_remove_auto_boot_cb,LV_EVENT_SCROLL_BEGIN,bm);\n'
     '\tlv_obj_add_event_cb(bm->scr,bootmenu_remove_auto_boot_cb,LV_EVENT_PRESSED,bm);\n')
hook(SI+'src/gui/SimpleInitGUI.inf', '  interface/core/bootmenu.c\n',
     '  interface/core/bootmenu.c\n  interface/core/piano_bootmenu.c\n')
hook(SI+'src/gui/interface/core/bootmenu.c',
     '\t\tfor(size_t i=0;cs[i];i++)bootmenu_add(bm,cs[i]);',
     '\t\tpiano_bootmenu_sort(cs);\n\t\tfor(size_t i=0;cs[i];i++)bootmenu_add(bm,cs[i]);')
hook(SI+'src/gui/interface/core/bootmenu.c', '\t\tlv_async_call(enter_simple_init,NULL);',
     '\t\tlv_async_call(piano_bootmenu_enter,confd_get_string_base(bi->cfg.key,"activity",NULL));')
# A managed power request returns immediately. Leave via gui_main's normal
# save and cleanup instead of boot()'s diagnostic console and ten-second wait.
hook(SI+'src/gui/interface/core/bootmenu.c', '\t#ifdef ENABLE_UEFI\n\tif(bi->cfg.mode==BOOT_SIMPLE_INIT){',
     '\t#ifdef ENABLE_UEFI\n'
     '\tif(PianoProductRebootManaged()){\n'
     '\t\tif(bi->cfg.mode==BOOT_REBOOT||bi->cfg.mode==BOOT_POWEROFF||bi->cfg.mode==BOOT_HALT){\n'
     '\t\t\textern int run_boot_reboot(boot_config*boot);\n'
     '\t\t\tif(run_boot_reboot(&bi->cfg)==0)gui_run_and_exit(NULL);\n'
     '\t\t\telse if(bi->cfg.mode==BOOT_REBOOT)msgbox_alert("Restart failed, please try again.");\n'
     '\t\t\telse msgbox_alert("Power off failed, please try again.");\n'
     '\t\t\treturn;\n\t\t}\n'
     '\t\tif(strcmp(bi->cfg.ident,"continue")==0){\n'
     '\t\t\tEFI_STATUS status=PianoProductRequestContinue();\n'
     '\t\t\tif(status==EFI_SUCCESS)gui_run_and_exit(NULL);\n'
     '\t\t\telse msgbox_alert("Restart failed, please try again.");\n'
     '\t\t\treturn;\n\t\t}\n'
     '\t\tUINT32 action=strcmp(bi->cfg.ident,"setup")==0?PIANO_PRODUCT_ACTION_SETUP:\n'
     '\t\t\tstrcmp(bi->cfg.ident,"linux")==0?PIANO_PRODUCT_ACTION_REQUEST_BOOT_STABLE:\n'
     '\t\t\tstrcmp(bi->cfg.ident,"shell")==0?PIANO_PRODUCT_ACTION_SHELL:\n'
     '\t\t\tstrcmp(bi->cfg.ident,"android")==0?PIANO_PRODUCT_ACTION_ANDROID_BOOT:PIANO_PRODUCT_ACTION_NONE;\n'
     '\t\tif(action!=PIANO_PRODUCT_ACTION_NONE){\n'
     '\t\t\tEFI_STATUS status=PianoProductRequestNavigation(action);\n'
     '\t\t\tif(status==EFI_SUCCESS)gui_run_and_exit(NULL);\n'
     '\t\t\telse tlog_warn("product navigation request failed");\n'
     '\t\t\treturn;\n\t\t}\n\t}\n'
     '\tif(bi->cfg.mode==BOOT_SIMPLE_INIT){')
# Repair the pinned scanner: the inner loop shadowed the directory index and
# closed a cached handle twice. Keep scanning read-only and display plain names.
hook(SI+'src/boot/prober.c',
     '\t\tfor(size_t d=0;ep->dir[d];d++)for(size_t d=0;ep->name[d];d++){',
     '\t\tfor(size_t d=0;ep->dir[d];d++)for(size_t n=0;ep->name[n];n++){')
hook(SI+'src/boot/prober.c', '\t\t\t\tep->dir[d],ep->name[d]', '\t\t\t\tep->dir[d],ep->name[n]')
hook(SI+'src/boot/prober.c', '\t\t\tfs_close(&nf);\n\t\t\t(*id)++,found=true;',
     '\t\t\t(*id)++,found=true;')
hook(SI+'src/boot/prober.c',
     '\tsnprintf(use->desc,sizeof(use->desc)-1,"%s on #%d",ep->title,part);',
     '\tsnprintf(use->desc,sizeof(use->desc),"%s",ep->title);')
hook(SI+'src/boot/prober.c', '\tboot_create_config(use,NULL);\n\tconfd_set_string_base(use->key,"efi_file",url);',
     '\tboot_create_config(use,NULL);\n'
     '\tconfd_set_integer_base(use->base,"order",strcmp(ep->title,"Boot Windows")==0?20:30);\n'
     '\tconfd_set_string_base(use->key,"efi_file",url);')
hook(SI+'src/boot/prober.c', '\tif(!(use=malloc(sizeof(struct boot_config))))return false;',
     '\tif(!(use=malloc(sizeof(struct boot_config)))){free(url);return false;}')
hook(SI+'src/boot/efi_path.c', '"Windows Boot Manager",  ms_dir,  ms_boot', '"Boot Windows",         ms_dir,  ms_boot')
# The boot manager dialogs insert the label itself, which is a message ID.
for question in ('set boot item \'%s\' (%s) as default?','delete the boot item \'%s\' (%s)?'):
    hook(SI+'src/gui/interface/bootmgr/bootmgr.c',
         '\t\t\t"Are you sure you want to '+question+'",\n\t\t\tsel->cfg.desc[0]?sel->cfg.desc:',
         '\t\t\t"Are you sure you want to '+question+'",\n\t\t\tsel->cfg.desc[0]?_(sel->cfg.desc):')
# This page changes only the running SimpleInit. PlatformLang belongs to the firmware settings.
hook(SI+'src/gui/interface/settings/language.c', '\t.title="Language",\n\t.show_app=true,\n',
     '\t.title="Language",\n\t.show_app=false,\n')
hook(SI+'src/gui/interface/apps/uefi_shell.c', '#include<Library/UefiLib.h>\n',
     '#include<Library/UefiLib.h>\n#include<Library/PianoProductPumpLib.h>\n')
hook(SI+'src/gui/interface/apps/uefi_shell.c', '\tif(id==0){\n\t\tMEDIA_FW_VOL_FILEPATH_DEVICE_PATH fn;',
     '\tif(id==0){\n'
     '\t\tif(PianoProductRebootManaged()){\n'
     '\t\t\tEFI_STATUS status=PianoProductRequestNavigation(PIANO_PRODUCT_ACTION_SHELL);\n'
     '\t\t\tif(status==EFI_SUCCESS)gui_run_and_exit(NULL);\n'
     '\t\t\telse msgbox_alert("product navigation request failed");\n'
     '\t\t\treturn false;\n\t\t}\n'
     '\t\tMEDIA_FW_VOL_FILEPATH_DEVICE_PATH fn;')

# The normal device picker gets the core's existing BootOrder. A selected
# entry returns to the same core instead of launching a nested OS from UI.
include(PICKER+'BootManagerMenu.c','#include "BootManagerMenu.h"\n')
hook(PICKER+'BootManagerMenuApp.inf','[LibraryClasses]\n','[LibraryClasses]\n  PianoProductPumpLib\n')
hook(PICKER+'BootManagerMenu.c',
     '    if (ItemNum++ == SelectItem) {\n      EfiBootManagerBoot (&BootOptions[Index]);\n      break;\n    }\n  }\n',
     '    if (ItemNum++ == SelectItem) {\n'
     '      if (PianoProductRebootManaged ()) {\n'
     '        if (BootOptions[Index].OptionNumber <= MAX_UINT16) {\n'
     '          PianoProductSelectBootOption ((UINT16)BootOptions[Index].OptionNumber);\n'
     '        }\n'
     '      } else {\n'
     '        EfiBootManagerBoot (&BootOptions[Index]);\n'
     '      }\n'
     '      break;\n'
     '    }\n'
     '  }\n')
hook(PICKER+'BootManagerMenu.c',
     '  ASSERT_EFI_ERROR (Status);\n'
     '  if (CompareMem (BootOption->FilePath, ImageDevicePath, GetDevicePathSize (ImageDevicePath)) == 0) {\n',
     '  ASSERT_EFI_ERROR (Status);\n'
     '  if (PianoProductRebootManaged ()) {\n'
     '    if (EFI_ERROR (Status) || !ImageDevicePath || !BootOption->FilePath) {\n'
     '      return TRUE;\n'
     '    }\n'
     '    UINTN Size = GetDevicePathSize (ImageDevicePath);\n'
     '    return (BOOLEAN)(\n'
     '      !Size || !(BootOption->Attributes & LOAD_OPTION_ACTIVE) ||\n'
     '      (BootOption->Attributes & LOAD_OPTION_HIDDEN) ||\n'
     '      (BootOption->Attributes & LOAD_OPTION_CATEGORY) != LOAD_OPTION_CATEGORY_BOOT ||\n'
     '      (GetDevicePathSize (BootOption->FilePath) == Size &&\n'
     '       CompareMem (BootOption->FilePath, ImageDevicePath, Size) == 0)\n'
     '      );\n'
     '  }\n'
     '  if (CompareMem (BootOption->FilePath, ImageDevicePath, GetDevicePathSize (ImageDevicePath)) == 0) {\n')
hook(PICKER+'BootManagerMenu.c',
     '                                            BootOption[Index].Description,\n'
     '                                            NULL\n'
     '                                            );\n'
     '  }\n',
     '                                            BootOption[Index].Description,\n'
     '                                            NULL\n'
     '                                            );\n'
     '  }\n'
     '  if (PianoProductRebootManaged () && StrIndex == 0) {\n'
     '    FreePool (BootMenuData->PtrTokens);\n'
     '    return EFI_NOT_FOUND;\n'
     '  }\n')
hook(PICKER+'BootManagerMenu.c','  EfiBootManagerConnectAll ();\n  EfiBootManagerRefreshAllBootOption ();\n',
     '  if (!PianoProductRebootManaged ()) {\n'
     '    EfiBootManagerConnectAll ();\n'
     '    EfiBootManagerRefreshAllBootOption ();\n'
     '  } else {\n'
     '    // Do not treat the key that opened the list as a second Escape.\n'
     '    gST->ConIn->Reset (gST->ConIn, FALSE);\n'
     '  }\n')
hook(PICKER+'BootManagerMenu.c',
     '    DEBUG ((DEBUG_ERROR, "%a Failed InitializeBootMenuData %r\\n", __func__, Status));\n'
     '    return EFI_NOT_FOUND;',
     '    DEBUG ((DEBUG_ERROR, "%a Failed InitializeBootMenuData %r\\n", __func__, Status));\n'
     '    BdsSetConsoleMode (FALSE);\n'
     '    EfiBootManagerFreeLoadOptions (BootOption, BootOptionCount);\n'
     '    HiiRemovePackages (gStringPackHandle);\n'
     '    return EFI_NOT_FOUND;')
hook(PICKER+'BootManagerMenu.c','    gBS->WaitForEvent (1, &gST->ConIn->WaitForKey, &Index);\n',
     '    Status = gBS->WaitForEvent (1, &gST->ConIn->WaitForKey, &Index);\n'
     '    if (EFI_ERROR (Status)) {\n'
     '      if (PianoProductUiReturnRequested ()) {\n'
     '        Status = EFI_SUCCESS;\n'
     '      }\n'
     '      BdsSetConsoleMode (FALSE);\n'
     '      break;\n'
     '    }\n')
hook(PICKER+'BootManagerMenu.c',
     '          BootFromSelectOption (BootOption, BootOptionCount, BootMenuData.SelectItem);\n',
     '          BootFromSelectOption (BootOption, BootOptionCount, BootMenuData.SelectItem);\n'
     '          if (PianoProductUiReturnRequested ()) {\n'
     '            ExitApplication = TRUE;\n'
     '            break;\n'
     '          }\n')

# Do not list the running menu as one of its own child boot options.
for path in (SI+'src/boot/bootdef.c', SI+'src/boot/uefi_option.c',
             SI+'src/gui/interface/apps/uefi_bootmenu.c'):
    include(path,'#include<Library/UefiBootManagerLib.h>\n')
hook(SI+'src/boot/SimpleInitBoot.inf','[LibraryClasses]\n','[LibraryClasses]\n  PianoProductPumpLib\n')
hook(SI+'src/boot/bootdef.c','static void load_uefi_boot(){\n\tUINTN cnt=0,i=0;\n',
     'static void load_uefi_boot(){\n\tUINTN cnt=0,i=0;\n\tbool found=false;\n')
hook(SI+'src/boot/bootdef.c','\telse for(i=0;i<cnt;i++){\n\t\tCopyMem(opt,def,sizeof(struct boot_config));',
     '\telse for(i=0;i<cnt;i++){\n'
     '\t\tif(PianoProductIsSimpleInitOption(bo[i].FilePath))continue;\n'
     '\t\tfound=true;\n'
     '\t\tCopyMem(opt,def,sizeof(struct boot_config));')
hook(SI+'src/boot/bootdef.c','\tconfd_set_boolean("boot.configs.uefi-bootmenu.show",true);\n',
     '\tconfd_set_boolean("boot.configs.uefi-bootmenu.show",found);\n'
     '\tconfd_set_save("boot.configs.uefi-bootmenu.show",false);\n')
hook(SI+'src/boot/uefi_option.c','\t\tEfiBootManagerBoot(&bo[i]);\n\t\treturn 0;',
     '\t\tif(PianoProductRebootManaged()){\n'
     '\t\t\tEFI_STATUS status=PianoProductIsSimpleInitOption(bo[i].FilePath)?EFI_ACCESS_DENIED:\n'
     '\t\t\t\tPianoProductSelectBootOption((UINT16)opt);\n'
     '\t\t\tEfiBootManagerFreeLoadOptions(bo,cnt);\n'
     '\t\t\tif(EFI_ERROR(status))ERET(EIO);\n'
     '\t\t}else EfiBootManagerBoot(&bo[i]);\n'
     '\t\treturn 0;')
hook(SI+'src/gui/interface/apps/uefi_bootmenu.c','\tUINTN cnt=0,i=0;\n',
     '\tUINTN cnt=0,i=0,shown=0;\n')
hook(SI+'src/gui/interface/apps/uefi_bootmenu.c',
     '\t\tstruct option_info*k=&options[i];\n\t\tEFI_BOOT_MANAGER_LOAD_OPTION*b=&bo[i];\n',
     '\t\tEFI_BOOT_MANAGER_LOAD_OPTION*b=&bo[i];\n'
     '\t\tif(PianoProductIsSimpleInitOption(b->FilePath))continue;\n'
     '\t\tstruct option_info*k=&options[shown++];\n')
hook(SI+'src/gui/interface/apps/uefi_bootmenu.c',
     '\t\tif(i>=256){\n\t\t\ttlog_warn("options too many, only show 256 options");\n\t\t\tbreak;\n\t\t}\n',
     '\t\tif(shown==ARRAY_SIZE(options))break;\n')
hook(SI+'src/gui/interface/apps/uefi_bootmenu.c',
     '\ttlog_info("found %llu options",(unsigned long long)i);\n',
     '\tif(bo&&cnt&&!shown)bootmenu_set_options_info(_("No options found"));\n'
     '\ttlog_info("found %llu options",(unsigned long long)shown);\n')
hook(SI+'src/gui/interface/apps/uefi_bootmenu.c','\tEfiBootManagerBoot(cur);\n',
     '\tif(PianoProductRebootManaged()){\n'
     '\t\tif(cur->OptionNumber>MAX_UINT16||PianoProductIsSimpleInitOption(cur->FilePath))return -1;\n'
     '\t\treturn EFI_ERROR(PianoProductSelectBootOption((UINT16)cur->OptionNumber))?-1:0;\n'
     '\t}\n'
     '\tEfiBootManagerBoot(cur);\n')

include(BOOT_UI+'BootManager.c','#include "BootManager.h"\n')
hook(BOOT_UI+'BootManagerUiLib.inf','[LibraryClasses]\n','[LibraryClasses]\n  PianoProductPumpLib\n')
hook(BOOT_UI+'BootManager.c',
     '  if (BootOption == NULL) {\n    return EFI_UNSUPPORTED;\n  }\n',
     '  if (BootOption == NULL) {\n    return EFI_UNSUPPORTED;\n  }\n'
     '  if (PianoProductRebootManaged ()) {\n'
     '    EFI_STATUS ProductStatus = EFI_NOT_FOUND;\n'
     '    if (QuestionId && QuestionId <= BootOptionCount &&\n'
     '        BootOption[QuestionId - 1].OptionNumber <= MAX_UINT16) {\n'
     '      ProductStatus = PianoProductSelectBootOption ((UINT16)BootOption[QuestionId - 1].OptionNumber);\n'
     '    }\n'
     '    EfiBootManagerFreeLoadOptions (BootOption, BootOptionCount);\n'
     '    if (ProductStatus == EFI_SUCCESS) {\n'
     '      *ActionRequest = EFI_BROWSER_ACTION_REQUEST_EXIT;\n'
     '    }\n'
     '    return ProductStatus;\n'
     '  }\n')

RESET_LIB=BASE+'ShellPkg/Library/UefiShellLevel2CommandsLib/'
include(RESET_LIB+'Reset.c', '#include "UefiShellLevel2CommandsLib.h"\n')
hook(RESET_LIB+'UefiShellLevel2CommandsLib.inf','[LibraryClasses]\n','[LibraryClasses]\n  PianoProductPumpLib\n')
hook(RESET_LIB+'Reset.c', '  if (ShellCommandLineGetFlag (Package, L"-fwui")) {',
     '  if (PianoProductRebootManaged ()) {\n'
     '    if (ShellCommandLineGetFlag (Package, L"-w") ||\n'
     '        ShellCommandLineGetFlag (Package, L"-s") ||\n'
     '        ShellCommandLineGetFlag (Package, L"-fwui") ||\n'
     '        ShellCommandLineGetValue (Package, L"-c") != NULL) {\n'
     '      return SHELL_UNSUPPORTED;\n    }\n'
     '    Status = PianoProductRequestReboot ();\n'
     '    return Status == EFI_SUCCESS ? SHELL_SUCCESS : SHELL_DEVICE_ERROR;\n  }\n\n'
     '  if (ShellCommandLineGetFlag (Package, L"-fwui")) {')

# Same-current requests are filtered by the real provider. Every outstanding
# transition is therefore an exit request for any active UI, including dialogs
# embedded in Shell, where a compile-time "current=Setup" guess would be wrong.
MENU_MIGRATIONS=[]
for menu_path,menu_old,menu_new in HOOKS:
    prior=menu_new.replace('.desc="重启"', '.desc="返回 Android（重启）"').replace(
        'Restart failed, please try again.', '未能返回 Android，请稍后重试。')
    if prior!=menu_new:MENU_MIGRATIONS.append((menu_path,prior,menu_new))
for menu_path,menu_old,menu_new in HOOKS:
    prior=menu_new.replace('\t\t\t{.mode=BOOT_EXIT,.ident="piano-stable",.desc="启动 Piano Linux（Stable）",.save=false,.replace=true,.show=true,.enabled=true},\n','').replace('\t\t\tstrcmp(bi->cfg.ident,"piano-stable")==0?PIANO_PRODUCT_ACTION_REQUEST_BOOT_STABLE:\n','')
    if prior!=menu_new:MENU_MIGRATIONS.append((menu_path,prior,menu_new))
for menu_path,menu_old,menu_new in HOOKS:
    prior=menu_new
    if menu_path==SI+'src/boot/bootdef.c' and '.ident="continue"'in prior:
        prior=prior.replace(',\n\t\t\t{.mode=BOOT_EXIT,.ident="continue",.desc="重启",.save=false,.replace=true,.show=true,.enabled=true}', '')
    if menu_path==SI+'src/gui/interface/core/bootmenu.c':
        prior=prior.replace('#include"gui/msgbox.h"\n','')
        begin=prior.find('\t\tif(strcmp(bi->cfg.ident,"continue")==0){\n')
        if begin>=0:
            end=prior.index('\t\tUINT32 action=',begin)
            prior=prior[:begin]+prior[end:]
    if prior!=menu_new:MENU_MIGRATIONS.append((menu_path,prior,menu_new))
for menu_path,menu_old,menu_new in HOOKS:
    prior=menu_new.replace(
        '\t\t\tstrcmp(bi->cfg.ident,"shell")==0?PIANO_PRODUCT_ACTION_SHELL:\n'
        '\t\t\tstrcmp(bi->cfg.ident,"android")==0?PIANO_PRODUCT_ACTION_ANDROID_BOOT:PIANO_PRODUCT_ACTION_NONE;\n',
        '\t\t\tstrcmp(bi->cfg.ident,"shell")==0?PIANO_PRODUCT_ACTION_SHELL:PIANO_PRODUCT_ACTION_NONE;\n',
    )
    if prior!=menu_new:MENU_MIGRATIONS.append((menu_path,prior,menu_new))
PREVIOUS_HOOKS=tuple(HOOKS)
HOOKS=[(p,o,n.replace('PianoProductReturnCoreRequested ()','PianoProductUiReturnRequested ()'))
       for p,o,n in HOOKS]

def prepare(root=ROOT, apply=False, check_pins=True):
    if check_pins:
        actual = subprocess.check_output(['git', '-C', str(root/BASE), 'rev-parse', 'HEAD'], text=True).strip()
        if actual != PIN:
            raise ValueError('unexpected Mu_Basecore pin')
        actual = subprocess.check_output(['git', '-C', str(root/SI), 'rev-parse', 'HEAD'], text=True).strip()
        if actual != SIMPLEINIT_PIN:
            raise ValueError('unexpected SimpleInit pin')
    from prepare_product_console import prepare as prepare_console
    console = prepare_console(root, apply=apply)
    desired, newline = {}, {}
    previous_menu_include='#include"gui/tools.h"\n#include"gui/msgbox.h"\n#ifdef ENABLE_UEFI\n#include<Library/PianoProductPumpLib.h>\n#endif\n'
    legacy_entries='''	if(PianoProductRebootManaged()){
		boot_config entries[]={
			{.mode=BOOT_EXIT,.ident="piano-stable",.desc="启动 Piano Linux（Stable）",.save=false,.replace=true,.show=true,.enabled=true},
			{.mode=BOOT_EXIT,.ident="piano-setup",.desc="固件设置（BIOS）",.save=false,.replace=true,.show=true,.enabled=true},
			{.mode=BOOT_EXIT,.ident="piano-shell",.desc="进入 UEFI Shell",.save=false,.replace=true,.show=true,.enabled=true},
			{.mode=BOOT_EXIT,.ident="continue",.desc="返回 Android（重启）",.save=false,.replace=true,.show=true,.enabled=true}
		};
		for(size_t n=0;n<sizeof(entries)/sizeof(entries[0]);n++)boot_create_config(&entries[n],NULL);
	}
'''
    for relative, old, new in HOOKS:
        path = root/relative
        if path not in desired:
            raw=path.read_bytes()
            newline[path]=b'\r\n' if b'\r\n' in raw else b'\n'
            desired[path]=raw.decode().replace('\r\n','\n')
            if relative==SI+'src/gui/interface/core/bootmenu.c' and previous_menu_include in desired[path]:
                desired[path]=desired[path].replace(previous_menu_include,BOOTMENU_INCLUDES,1)
            if relative==SI+'src/gui/interface/core/bootmenu.c':
                desired[path]=desired[path].replace('"piano-setup"','"setup"').replace('"piano-stable"','"linux"').replace('"piano-shell"','"shell"').replace('未能返回 Android，请稍后重试。','Restart failed, please try again.')
            if relative==SI+'src/lib/reboot.c':
                prior='''	if(PianoProductRebootManaged()){
		if(cmd!=REBOOT_RESTART&&cmd!=REBOOT_COLD)ERET(EOPNOTSUPP);
		EFI_STATUS status=PianoProductRequestReboot();
		if(status!=EFI_SUCCESS)ERET(EIO);
		return 0;
	}
'''
                desired[path]=desired[path].replace(prior,'')
            for previous_path,previous_menu,current_menu in MENU_MIGRATIONS:
                if previous_path==relative and desired[path].count(previous_menu)==1:
                    desired[path]=desired[path].replace(previous_menu,current_menu,1)
            # Exact migration only from the earlier acknowledged local hooks.
            for prior_path,prior_old,previous in PREVIOUS_HOOKS:
                current=next(candidate for p,o,candidate in HOOKS if p==prior_path and o==prior_old)
                if prior_path==relative and previous!=current and desired[path].count(previous)==1:
                    desired[path]=desired[path].replace(previous,current,1)
        desired[path]=transform(desired[path],old,new,relative)
    outputs={path:value.replace('\n',newline[path].decode()).encode() for path,value in desired.items()}
    bootdef=root/(SI+'src/boot/bootdef.c')
    boot_text=desired[bootdef]
    for previous in (legacy_entries,legacy_entries.replace('返回 Android（重启）','重启')):
        boot_text=boot_text.replace(previous,'')
    outputs[bootdef]=boot_text.encode()
    for name in ('piano_bootmenu.c','piano_bootmenu.h'):
        outputs[root/(SI+'src/gui/interface/core/'+name)]=(root/'uefi/components/simple-init'/name).read_bytes()
    if not apply:
        for path,value in outputs.items():
            if path.read_bytes()!=value:
                raise ValueError('product UI hook not prepared: '+str(path.relative_to(root)))
    else:
        for path,value in outputs.items():
            if not path.is_file() or path.read_bytes()!=value:
                path.write_bytes(value)
    hashes={str(path.relative_to(root)):hashlib.sha256(value).hexdigest() for path,value in sorted(outputs.items())}
    return {'pin':PIN,'simpleinit_pin':SIMPLEINIT_PIN,'files':hashes,'sha256':hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest(),'console':console,
            'default_binding':'PianoProductPumpLibNull','product_requires_real_library_override':True}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('operation',choices=('apply','verify'))
    p.add_argument('--manifest',type=Path)
    args=p.parse_args()
    result=json.dumps(prepare(apply=args.operation=='apply'),indent=2)+'\n'
    if args.manifest:
        args.manifest.parent.mkdir(parents=True,exist_ok=True)
        args.manifest.write_text(result)
    print(result,end='')
if __name__=='__main__':main()
