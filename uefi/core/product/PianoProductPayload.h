// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <Uefi.h>
typedef struct {
  CONST VOID *Image;
  UINTN Bytes;
  UINT8 Sha256[32];
  VOID *Lease;
} PIANO_PRODUCT_PAYLOAD_VIEW;
// Bind the BootShim FDT, source range and startup target without loading the
// menu. Only Acquire and Validate can authorize the pinned EFI application.
EFI_STATUS PianoProductReadBootHandoff(CONST VOID **Fdt,UINT32 *Target);
EFI_STATUS PianoProductAcquireSimpleInit(PIANO_PRODUCT_PAYLOAD_VIEW *View);
EFI_STATUS PianoProductValidateSimpleInit(CONST PIANO_PRODUCT_PAYLOAD_VIEW *View);
EFI_STATUS PianoProductReleaseSimpleInit(CONST PIANO_PRODUCT_PAYLOAD_VIEW *View);
