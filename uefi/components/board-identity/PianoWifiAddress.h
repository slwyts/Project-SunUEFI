// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <Uefi.h>

EFI_STATUS PianoWifiAddressInitialize(VOID);
VOID PianoWifiAddressApplyDtb(VOID *Tree,UINTN Capacity);
