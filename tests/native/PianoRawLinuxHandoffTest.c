// SPDX-License-Identifier: BSD-2-Clause-Patent
#define PIANO_PRODUCT_OWNERS_ENTRY OriginalOwnersMain
#include "PianoProductOwnersTest.c"
#include "PianoRawLinuxBoot.h"
#include "PianoFastbootDownloadBlob.h"

// Only the CPU-side checks are portable. RawEnter runs at EL1 on AArch64.
#include "PianoRawLinuxPredicates.inc"

int main(void) {
  fresh();
  BootAction.Context = &mRaw;
  BootAction.Token = &mRaw.Adapter;
  mRaw.Token = BootAction.Token;
  initialize_action(PianoUsbServiceActionBoot);
  assert(PianoProductOwnersRetire(&Owners) == EFI_SUCCESS);
  assert(Clean(&Owners));
  EFI_SYSTEM_TABLE Table = {0};
  EFI_LOADED_IMAGE_PROTOCOL Core = {.Revision = EFI_LOADED_IMAGE_PROTOCOL_REVISION,
                                    .SystemTable = &Table,
                                    .ParentHandle = (VOID *)0x100,
                                    .DeviceHandle = (VOID *)0x101,
                                    .ImageBase = (VOID *)0x100000,
                                    .ImageSize = 4096,
                                    .ImageCodeType = EfiLoaderCode,
                                    .ImageDataType = EfiLoaderData},
                            Exit = Core;
  Exit.ParentHandle = (VOID *)0x333;
  Exit.ImageBase = (VOID *)0x200000;
  mRaw.Image = (VOID *)0x222;
  mRaw.Identity = &Core;
  mRaw.Loaded = Core;
  mRaw.ExitImage = (VOID *)0x111;
  mRaw.ExitIdentity = &Exit;
  mRaw.ExitLoaded = Exit;
  mRaw.Prepared = TRUE;
  mRaw.Report = (PIANO_RAW_LINUX_REPORT){
      .Image = mRaw.Image, .Identity = &Core, .ExitImage = mRaw.ExitImage, .ExitIdentity = &Exit};
  mRaw.Owners = &Owners;
  mRaw.Clean = Owners.Report;
  mRaw.Config = Owners.Config;
  mRaw.Loan = (VOID *)0x991;
  mRaw.View = (VOID *)0x992;
  mRaw.Adapter.Taken = TRUE;
  mRaw.Adapter.ActiveLoan = mRaw.Loan;
  mRaw.Adapter.Owned = (VOID *)mRaw.View;
  EFI_BOOT_SERVICES *SavedServices = gBS;
  gBS = (VOID *)1;
  UINTN SavedCalls = Calls;
  assert(PianoRawLinuxPrepared(&mRaw.Report, &Owners, mRaw.Image));
  EFI_LOADED_IMAGE_PROTOCOL SavedExit = Exit;
  for (UINTN I = 0; I < 8; ++I) {
    Exit = SavedExit;
    switch (I) {
    case 0:
      Exit.Revision++;
      break;
    case 1:
      Exit.ImageBase = (VOID *)0xdead;
      break;
    case 2:
      Exit.ImageSize++;
      break;
    case 3:
      Exit.SystemTable = NULL;
      break;
    case 4:
      Exit.ParentHandle = NULL;
      break;
    case 5:
      Exit.DeviceHandle = NULL;
      break;
    case 6:
      Exit.ImageCodeType = EfiBootServicesCode;
      break;
    case 7:
      Exit.ImageDataType = EfiBootServicesData;
      break;
    }
    assert(!PianoRawLinuxPrepared(&mRaw.Report, &Owners, mRaw.Image));
  }
  Exit = SavedExit;
  mRaw.Report.ExitImage = mRaw.Image;
  assert(!PianoRawLinuxPrepared(&mRaw.Report, &Owners, mRaw.Image));
  mRaw.Report.ExitImage = mRaw.ExitImage;
  mRaw.Report.ExitIdentity = &Core;
  assert(!PianoRawLinuxPrepared(&mRaw.Report, &Owners, mRaw.Image));
  mRaw.Report.ExitIdentity = &Exit;
  Core.ImageBase = NULL;
  assert(!PianoRawLinuxPrepared(&mRaw.Report, &Owners, mRaw.Image));
  Core = mRaw.Loaded;
  assert(PianoRawLinuxPrepared(&mRaw.Report, &Owners, mRaw.Image) && Calls == SavedCalls);
  gBS = SavedServices;
  puts("Actual RawLinux Clean/Prepared: Core ownership, current exit identity and acknowledged USB "
       "retirement");
  return 0;
}
