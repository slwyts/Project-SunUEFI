/** @file
  Points /chosen initrd at the UniXNU payload BootShim carries after the
  firmware volume, for UniXNURamDiskDxe.

  Supports both:
  1. Silicium SEC entry-argument HOB (gSiliciumEntryArgHobGuid: x0, x2, x3)
  2. SunUEFI BootHandoff UniXNU record at 0xA7FFF200 (written by UniXNU BootShim)

  Adapted from android_device_xiaomi_piano-uefi (commit 5b0ddb7) for
  Project-SunUEFI.

  SPDX-License-Identifier: BSD-2-Clause-Patent
**/

#include <Uefi.h>
#include <Library/BaseLib.h>
#include <Library/BaseMemoryLib.h>
#include <Library/DebugLib.h>
#include <Library/FdtLib.h>
#include <Library/HobLib.h>
#include <Library/UefiBootServicesTableLib.h>

#include "PianoUnixnuHandoff.h"

STATIC CONST EFI_GUID  mSiliciumEntryArgHobGuid = PIANO_SILICIUM_ENTRY_ARG_HOB_GUID;

//
// Writes a cell-sized property in place: ABL already sized it, so the tree
// needs no free space.
//
STATIC
INT32
SetCells (
  IN VOID         *Fdt,
  IN INT32        Node,
  IN CONST CHAR8  *Name,
  IN UINT64       Value
  )
{
  CONST VOID  *Old;
  INT32       Length;
  UINT32      Value32;
  UINT64      Value64;

  Old = FdtGetProp (Fdt, Node, Name, &Length);
  if ((Old != NULL) && (Length == (INT32)sizeof (UINT32))) {
    if (Value > MAX_UINT32) {
      return -1;
    }

    Value32 = CpuToFdt32 ((UINT32)Value);
    return FdtSetProp (Fdt, Node, Name, &Value32, sizeof (Value32));
  }

  Value64 = CpuToFdt64 (Value);
  return FdtSetProp (Fdt, Node, Name, &Value64, sizeof (Value64));
}

STATIC
BOOLEAN
ReadPayloadFromHandoff (
  OUT VOID    **FdtOut,
  OUT UINT64  *BaseOut,
  OUT UINT64  *SizeOut
  )
{
  EFI_HOB_GUID_TYPE            *Hob;
  CONST UINT64                 *Args;
  CONST PIANO_UNIXNU_HANDOFF   *Handoff;
  STATIC CONST CHAR8           ExpectedMagic[16] = PIANO_UNIXNU_HANDOFF_MAGIC;

  Hob = GetFirstGuidHob (&mSiliciumEntryArgHobGuid);
  if ((Hob != NULL) && (GET_GUID_HOB_DATA_SIZE (Hob) >= 3 * sizeof (UINT64))) {
    Args     = GET_GUID_HOB_DATA (Hob);
    *FdtOut  = (VOID *)(UINTN)ReadUnaligned64 (&Args[0]);
    *BaseOut = ReadUnaligned64 (&Args[1]);
    *SizeOut = ReadUnaligned64 (&Args[2]);
    if ((*BaseOut != 0) && (*SizeOut != 0)) {
      return TRUE;
    }
  }

  Handoff = (CONST PIANO_UNIXNU_HANDOFF *)(UINTN)PIANO_UNIXNU_HANDOFF_BASE;
  if ((CompareMem (Handoff->Magic, ExpectedMagic, sizeof (ExpectedMagic)) == 0) &&
      (Handoff->Version == PIANO_UNIXNU_HANDOFF_VERSION) &&
      (Handoff->HeaderBytes == sizeof (PIANO_UNIXNU_HANDOFF)) &&
      (Handoff->PayloadBase != 0) &&
      (Handoff->PayloadSize != 0))
  {
    *FdtOut  = (VOID *)(UINTN)Handoff->Fdt;
    *BaseOut = Handoff->PayloadBase;
    *SizeOut = Handoff->PayloadSize;
    return TRUE;
  }

  return FALSE;
}

EFI_STATUS
EFIAPI
PianoPayloadInitialize (
  IN EFI_HANDLE        ImageHandle,
  IN EFI_SYSTEM_TABLE  *SystemTable
  )
{
  VOID                  *Fdt;
  UINT64                Base;
  UINT64                Size;
  EFI_PHYSICAL_ADDRESS  Pages;
  EFI_STATUS            Status;
  INT32                 Chosen;

  Fdt  = NULL;
  Base = 0;
  Size = 0;
  if (!ReadPayloadFromHandoff (&Fdt, &Base, &Size)) {
    // Plain UEFI boot without an embedded UniXNU payload.
    return EFI_NOT_FOUND;
  }

  if (Base > MAX_UINT64 - Size) {
    DEBUG ((DEBUG_ERROR, "PianoPayload: invalid payload range 0x%lx + 0x%lx\n", Base, Size));
    return EFI_INVALID_PARAMETER;
  }

  DEBUG ((DEBUG_INFO, "PianoPayload: fdt=0x%p base=0x%lx size=0x%lx\n", Fdt, Base, Size));

  // The payload sits in memory the UEFI memory map does not know is used.
  // It follows BootShim and the firmware volume, so it need not start on a
  // page boundary.
  Pages  = Base & ~(UINT64)EFI_PAGE_MASK;
  Status = gBS->AllocatePages (
                  AllocateAddress,
                  EfiReservedMemoryType,
                  EFI_SIZE_TO_PAGES ((Base - Pages) + Size),
                  &Pages
                  );
  if (EFI_ERROR (Status)) {
    // EFI_NOT_FOUND is expected if the memory map does not hand out this range.
    DEBUG ((DEBUG_WARN, "PianoPayload: not reserving 0x%lx-0x%lx: %r\n", Base, Base + Size, Status));
  }

  if ((Fdt == NULL) || (FdtCheckHeader (Fdt) != 0)) {
    DEBUG ((DEBUG_ERROR, "PianoPayload: no valid device tree at 0x%p\n", Fdt));
    return EFI_NOT_FOUND;
  }

  Chosen = FdtPathOffset (Fdt, "/chosen");
  if ((Chosen < 0) ||
      (SetCells (Fdt, Chosen, "linux,initrd-start", Base) != 0) ||
      (SetCells (Fdt, Chosen, "linux,initrd-end", Base + Size) != 0))
  {
    DEBUG ((DEBUG_ERROR, "PianoPayload: cannot set /chosen initrd\n"));
    return EFI_DEVICE_ERROR;
  }

  DEBUG ((DEBUG_INFO, "PianoPayload: initrd 0x%lx-0x%lx\n", Base, Base + Size));
  return EFI_SUCCESS;
}
