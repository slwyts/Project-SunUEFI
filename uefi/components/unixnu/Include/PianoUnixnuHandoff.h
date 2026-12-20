/** @file
  Handoff ABI for UniXNU payloads carried after the UEFI firmware volume.

  BootShim passes the payload base and size in x2/x3 (captured into
  gSiliciumEntryArgHobGuid when SEC is patched) AND records the same range in
  SunUEFI's BootHandoff page at 0xA7FFF200 so PianoPayloadDxe works without
  altering the pinned Product SEC binary.

  SPDX-License-Identifier: BSD-2-Clause-Patent
**/
#ifndef PIANO_UNIXNU_HANDOFF_H_
#define PIANO_UNIXNU_HANDOFF_H_

#include <Uefi.h>

#define PIANO_UNIXNU_HANDOFF_BASE     0xA7FFF200ULL
#define PIANO_UNIXNU_HANDOFF_VERSION  1U
#define PIANO_UNIXNU_HANDOFF_MAGIC    "SUNUEFI-UNIXNU1"

#define PIANO_SILICIUM_ENTRY_ARG_HOB_GUID   { 0xDAEE82E6, 0x8090, 0x4E72, { 0xBF, 0xB9, 0x78, 0xC1, 0x3C, 0xD4, 0xE3, 0x59 } }

#pragma pack(1)
typedef struct {
  CHAR8   Magic[16];
  UINT32  Version;
  UINT32  HeaderBytes;
  UINT64  Fdt;
  UINT64  PayloadBase;
  UINT64  PayloadSize;
} PIANO_UNIXNU_HANDOFF;
#pragma pack()

#endif
