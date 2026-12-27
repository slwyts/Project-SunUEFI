##
#  Copyright (c) 2011 - 2022, ARM Limited. All rights reserved.
#  Copyright (c) 2014, Linaro Limited. All rights reserved.
#  Copyright (c) 2015 - 2020, Intel Corporation. All rights reserved.
#  Copyright (c) 2018, Bingxing Wang. All rights reserved.
#  Copyright (c) Microsoft Corporation.
#
#  SPDX-License-Identifier: BSD-2-Clause-Patent
##

[Defines]
  DEFINE SUNUEFI_DISPLAY_DIAGNOSTIC = 0
  PLATFORM_NAME                  = pianoProduct
  PLATFORM_GUID                  = 5E182CB1-63D4-44B5-AF6E-C23959625BA1
  PLATFORM_VERSION               = 0.1
  DSC_SPECIFICATION              = 0x00010005
  OUTPUT_DIRECTORY               = Build/pianoProductPkg
  SUPPORTED_ARCHITECTURES        = AARCH64
  BUILD_TARGETS                  = RELEASE|DEBUG
  SKUID_IDENTIFIER               = DEFAULT
  FLASH_DEFINITION               = pianoProductPkg/pianoProduct.fdf
  USE_CUSTOM_DISPLAY_DRIVER      = 0

  #
  # 0 = SM8750-AB
  # 1 = SM8750-3-AB
  # 2 = SM8750-AC
  #
  SOC_TYPE                       = 0

!include PakalaPkg/PakalaPkg.dsc.inc

[PcdsFixedAtBuild]
  #
  # DDR Memory
  #
  gArmTokenSpaceGuid.PcdSystemMemoryBase|0x80000000

  #
  # UEFI Stack
  #
  gArmPlatformTokenSpaceGuid.PcdCPUCoresStackBase|0xA760D000
  gArmPlatformTokenSpaceGuid.PcdCPUCorePrimaryStackSize|0x40000

  #
  # SMBIOS
  #
  gSiliciumPkgTokenSpaceGuid.PcdSmbiosSystemManufacturer|"Xiaomi"
  gSiliciumPkgTokenSpaceGuid.PcdSmbiosSystemModel|"Pad 8 Pro"
  gSiliciumPkgTokenSpaceGuid.PcdSmbiosSystemRetailModel|"piano"
  gSiliciumPkgTokenSpaceGuid.PcdSmbiosSystemRetailSku|"25091RP04C"
  gSiliciumPkgTokenSpaceGuid.PcdSmbiosSystemBoardModel|"piano"
  gSiliciumPkgTokenSpaceGuid.PcdSmbiosProcessorPartNumber|"SM8750P"
  gSiliciumPkgTokenSpaceGuid.PcdSmbiosProcessorModel|"Snapdragon 8 Elite"

  #
  # Simple Frame Buffer
  #
  gSiliciumPkgTokenSpaceGuid.PcdFrameBufferWidth|3200
  gSiliciumPkgTokenSpaceGuid.PcdFrameBufferHeight|2136
  gSiliciumPkgTokenSpaceGuid.PcdFrameBufferColorDepth|32

  #
  # Platform PEI
  #
  gQcomPkgTokenSpaceGuid.PcdPlatformType|"LA"

  gEfiMdeModulePkgTokenSpaceGuid.PcdFirmwareVendor|L"Project SunUEFI"
  gEfiMdeModulePkgTokenSpaceGuid.PcdFirmwareVersionString|L"SunUEFI"

[LibraryClasses]
  MemoryMapLib|pianoProductPkg/Library/MemoryMapLib/MemoryMapLib.inf
  ConfigurationMapLib|pianoProductPkg/Library/ConfigurationMapLib/ConfigurationMapLib.inf
  DeviceBootManagerLib|pianoProductPkg/Library/ProductBootManagerLib/ProductBootManagerLib.inf
  SerialPortLib|pianoProductPkg/Library/RamOnlySerialPortLib/RamOnlySerialPortLib.inf
  SmBiosTableLib|pianoProductPkg/Library/PianoSmBiosTableLib/PianoSmBiosTableLib.inf
  RealTimeClockLib|pianoProductPkg/Library/UnsupportedRealTimeClockLib/UnsupportedRealTimeClockLib.inf
  BootLogoLib|MdeModulePkg/Library/BootLogoLib/BootLogoLib.inf
  ShellLib|ShellPkg/Library/UefiShellLib/UefiShellLib.inf
  ShellCommandLib|ShellPkg/Library/UefiShellCommandLib/UefiShellCommandLib.inf
  HandleParsingLib|ShellPkg/Library/UefiHandleParsingLib/UefiHandleParsingLib.inf
  BcfgCommandLib|ShellPkg/Library/UefiShellBcfgCommandLib/UefiShellBcfgCommandLib.inf

[LibraryClasses.common.DXE_CORE, LibraryClasses.common.DXE_DRIVER, LibraryClasses.common.UEFI_DRIVER, LibraryClasses.common.UEFI_APPLICATION]
  PianoProductPumpLib|MdePkg/Library/PianoProductPumpLib/PianoProductPumpLib.inf

[LibraryClasses.common.DXE_CORE]
  PianoProductExitLib|MdePkg/Library/PianoProductExitLib/PianoProductExitLib.inf

[Components]
  pianoProductPkg/Drivers/CapsuleArchNullDxe/CapsuleArchNullDxe.inf
  pianoProductPkg/Sec/Sec.inf {
    <LibraryClasses>
      NULL|MdeModulePkg/Library/LzmaCustomDecompressLib/LzmaCustomDecompressLib.inf
  }
  pianoProductPkg/AcpiTables/AcpiTables.inf

  # Use English for FAT collation while keeping the interface in Chinese.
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
      NULL|pianoProductPkg/Library/PianoExt4Lib/PianoExt4Lib.inf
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
  pianoProductPkg/Applications/SimpleInitBoot/SimpleInitBoot.inf
  pianoProductPkg/Applications/AndroidBoot/AndroidBoot.inf

!ifdef UNIXNU
[LibraryClasses]
  HobLib|MdePkg/Library/DxeHobLib/DxeHobLib.inf
  FdtLib|MdePkg/Library/BaseFdtLib/BaseFdtLib.inf
  UniXNULib|UniXNUPkg/Library/UniXNULib/UniXNULib.inf
[Components]
  pianoProductPkg/Drivers/PianoPayloadDxe/PianoPayloadDxe.inf
  UniXNUPkg/Application/UniXNU/UniXNU.inf
  UniXNUPkg/Driver/UniXNUDxe/UniXNUDxe.inf
  UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.inf
  DarwinBootPkg/Driver/DarwinBoot.inf
!endif

!include pianoProductPkg/Setup.dsc.inc

[BuildOptions]
  GCC:*_CLANGPDB_AARCH64_CC_FLAGS = -DPIANO_USB_SERVICE=1 -DPIANO_USB_EP0=1 -DPIANO_USB_FASTBOOT=1 -DPIANO_USB_SCREENSHOT=1 -DPIANO_USB_UFS_FETCH=1 -DPIANO_USB_RAM_BOOT=1 -DPIANO_USB_POWER_PROBE=1 -DPIANO_UFS_BLOCKIO=1 -DPIANO_UFS_PRODUCT_STORAGE=1 -DPIANO_PRODUCT_NATIVE_LATE=1 -DPIANO_USB_HOST=1 -DPIANO_PRODUCT_DISPLAY_TEST=$(SUNUEFI_DISPLAY_DIAGNOSTIC)
