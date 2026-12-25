// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <Uefi.h>

// The arm64 EFI stub still needs room for a 2 KiB command line, the EFI
// system table and memory map properties, and the KASLR seed in /chosen.
#define PIANO_WIFI_EFI_DTB_LIMIT (SIZE_2MB - SIZE_4KB)

EFI_STATUS PianoWifiAddressInitialize(VOID);
VOID PianoWifiAddressApplyDtb(VOID *Tree,UINTN Capacity,UINTN MaxPackedBytes);
