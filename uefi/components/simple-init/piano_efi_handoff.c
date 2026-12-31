// SPDX-License-Identifier: BSD-2-Clause-Patent
// Best-effort input reset and GOP cache flush before chainloading external OS
// EFI loaders. Real Touch/USB/UFS/Pogo quiescence is performed authoritatively
// by PianoProductOwnersRetire() at ExitBootServices.
#include <Uefi.h>
#include <Library/CacheMaintenanceLib.h>
#include <Library/MemoryAllocationLib.h>
#include <Library/UefiBootServicesTableLib.h>
#include <Protocol/AbsolutePointer.h>
#include <Protocol/GraphicsOutput.h>
#include <Protocol/SimplePointer.h>
#include <Protocol/SimpleTextInEx.h>

#include "piano_efi_handoff.h"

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
  FlushGopFramebuffer ();
}
