// SPDX-License-Identifier: BSD-2-Clause-Patent
// Unified handoff cleanup before chainloading external OS EFI loaders
// (Windows bootmgfw.efi / macOS DarwinBoot.efi).
// Reuses the touchscreen SMMU quiescence contract from AndroidBoot.c.
#include <Uefi.h>
#include <Library/BaseLib.h>
#include <Library/CacheMaintenanceLib.h>
#include <Library/IoLib.h>
#include <Library/MemoryAllocationLib.h>
#include <Library/UefiBootServicesTableLib.h>
#include <Protocol/AbsolutePointer.h>
#include <Protocol/GraphicsOutput.h>
#include <Protocol/SimplePointer.h>
#include <Protocol/SimpleTextInEx.h>

#include "PianoAndroidHandoff.h"
#include "piano_efi_handoff.h"

STATIC
VOID
PutSmmu (
  IN UINTN   Address,
  IN UINT32  Value
  )
{
  if (MmioRead32 (Address) != Value) {
    MmioWrite32 (Address, Value);
    MemoryFence ();
  }
}

STATIC
VOID
SyncSmmuTlb (
  VOID
  )
{
  UINT32  Spin;

  MmioWrite32 (PIANO_SMMU_MMIO + PIANO_SMMU_GR0_TLBIALLNSNH, 0);
  MemoryFence ();
  MmioWrite32 (PIANO_SMMU_MMIO + PIANO_SMMU_GR0_TLBGSYNC, 0);
  MemoryFence ();

  for (Spin = 0; Spin < 100000U; Spin++) {
    if ((MmioRead32 (PIANO_SMMU_MMIO + PIANO_SMMU_GR0_TLBGSTATUS) & PIANO_SMMU_TLBGSTATUS_GSACTIVE) == 0) {
      break;
    }
  }
}

STATIC
BOOLEAN
IsTouchStreamId (
  IN UINT32  Smr
  )
{
  UINT16  Sid;

  if ((Smr & PIANO_SMMU_SMR_VALID) == 0) {
    return FALSE;
  }

  Sid = (UINT16)(Smr & PIANO_SMMU_SMR_ID_MASK);
  return (Sid == PIANO_TOUCH_SMMU_SID_GPI1) || (Sid == PIANO_TOUCH_SMMU_SID_QUP1_ALT);
}

STATIC
VOID
ReleaseInputDevices (
  VOID
  )
{
  EFI_HANDLE  *Handles;
  UINTN       Count;
  UINTN       Index;

  if ((gST != NULL) && (gST->ConIn != NULL) && (gST->ConIn->Reset != NULL)) {
    gST->ConIn->Reset (gST->ConIn, FALSE);
  }

  if ((gBS == NULL) || (gBS->LocateHandleBuffer == NULL)) {
    return;
  }

  Handles = NULL;
  Count   = 0;
  if (!EFI_ERROR (gBS->LocateHandleBuffer (ByProtocol, &gEfiSimpleTextInputExProtocolGuid, NULL, &Count, &Handles))) {
    for (Index = 0; Index < Count; Index++) {
      EFI_SIMPLE_TEXT_INPUT_EX_PROTOCOL  *InputEx = NULL;
      if (!EFI_ERROR (gBS->HandleProtocol (Handles[Index], &gEfiSimpleTextInputExProtocolGuid, (VOID **)&InputEx)) &&
          (InputEx != NULL) && (InputEx->Reset != NULL))
      {
        InputEx->Reset (InputEx, FALSE);
      }
    }
    if (Handles != NULL) {
      FreePool (Handles);
    }
  }

  Handles = NULL;
  Count   = 0;
  if (!EFI_ERROR (gBS->LocateHandleBuffer (ByProtocol, &gEfiAbsolutePointerProtocolGuid, NULL, &Count, &Handles))) {
    for (Index = 0; Index < Count; Index++) {
      EFI_ABSOLUTE_POINTER_PROTOCOL  *Abs = NULL;
      if (!EFI_ERROR (gBS->HandleProtocol (Handles[Index], &gEfiAbsolutePointerProtocolGuid, (VOID **)&Abs)) &&
          (Abs != NULL) && (Abs->Reset != NULL))
      {
        Abs->Reset (Abs, FALSE);
      }
    }
    if (Handles != NULL) {
      FreePool (Handles);
    }
  }

  Handles = NULL;
  Count   = 0;
  if (!EFI_ERROR (gBS->LocateHandleBuffer (ByProtocol, &gEfiSimplePointerProtocolGuid, NULL, &Count, &Handles))) {
    for (Index = 0; Index < Count; Index++) {
      EFI_SIMPLE_POINTER_PROTOCOL  *Ptr = NULL;
      if (!EFI_ERROR (gBS->HandleProtocol (Handles[Index], &gEfiSimplePointerProtocolGuid, (VOID **)&Ptr)) &&
          (Ptr != NULL) && (Ptr->Reset != NULL))
      {
        Ptr->Reset (Ptr, FALSE);
      }
    }
    if (Handles != NULL) {
      FreePool (Handles);
    }
  }
}

STATIC
VOID
QuiesceTouchSmmuFromBaseline (
  VOID
  )
{
  CONST PIANO_VISOR_SMMU_SNAPSHOT  *Baseline;
  UINT32                           Id0;
  UINT32                           NumSmrg;
  UINT32                           I;
  UINT32                           Smr;
  BOOLEAN                          Changed;

  Baseline = (CONST PIANO_VISOR_SMMU_SNAPSHOT *)(UINTN)PIANO_VISOR_SMMU_BASE;
  if (Baseline->Magic != PIANO_VISOR_SMMU_MAGIC) {
    return;
  }

  Id0     = MmioRead32 (PIANO_SMMU_MMIO + PIANO_SMMU_GR0_ID0);
  NumSmrg = MIN (Id0 & 0xFFU, Baseline->NumSmrg);
  if (NumSmrg > PIANO_VISOR_SMMU_MAX) {
    NumSmrg = PIANO_VISOR_SMMU_MAX;
  }

  Changed = FALSE;
  for (I = 0; I < NumSmrg; I++) {
    Smr = MmioRead32 (PIANO_SMMU_MMIO + PIANO_SMMU_GR0_SMR (I));
    if (!IsTouchStreamId (Smr)) {
      continue;
    }

    if ((Baseline->Smr[I] & PIANO_SMMU_SMR_VALID) != 0) {
      continue;
    }

    PutSmmu (PIANO_SMMU_MMIO + PIANO_SMMU_GR0_SMR (I), Smr & ~PIANO_SMMU_SMR_VALID);
    PutSmmu (PIANO_SMMU_MMIO + PIANO_SMMU_GR0_S2CR (I), PIANO_SMMU_S2CR_TYPE_FAULT);
    Changed = TRUE;
  }

  if (Changed) {
    SyncSmmuTlb ();
  }
}

STATIC
VOID
FlushGopFramebuffer (
  VOID
  )
{
  EFI_GRAPHICS_OUTPUT_PROTOCOL  *Gop;

  if ((gBS == NULL) || (gBS->LocateProtocol == NULL)) {
    return;
  }

  Gop = NULL;
  if (EFI_ERROR (gBS->LocateProtocol (&gEfiGraphicsOutputProtocolGuid, NULL, (VOID **)&Gop)) ||
      (Gop == NULL) || (Gop->Mode == NULL))
  {
    return;
  }

  if ((Gop->Mode->FrameBufferBase != 0) && (Gop->Mode->FrameBufferSize != 0)) {
    WriteBackDataCacheRange (
      (VOID *)(UINTN)Gop->Mode->FrameBufferBase,
      (UINTN)Gop->Mode->FrameBufferSize
      );
  }
}

void
piano_efi_handoff_prepare (
  void
  )
{
  ReleaseInputDevices ();
  QuiesceTouchSmmuFromBaseline ();
  FlushGopFramebuffer ();
}
