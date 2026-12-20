/** @file
  Start stock Android from UEFI without a reboot.

  ABL loaded the Android kernel, its ramdisk, and its device tree before the
  combined-boot selector started UEFI. UEFI keeps out of the "Kernel" region,
  so all three remain intact in RAM.

  Before leaving UEFI this application:
  1. Invokes SunUEFI's PIANO_ANDROID_QUIESCE_PROTOCOL (when present) to cleanly
     stop UEFI touch (QUP1 SE2 GPI1 DMA & owned SMMU domain), Pogo keyboard,
     USB services, and UFS while Boot Services are active.
  2. Releases TrustZone SCM listeners via QCOM_SCM_PROTOCOL so qseecomd can
     reclaim the RPMB listener and bring up keystore and ADSP.
  3. Stops Qualcomm's USB device protocol if active.
  4. Calls ExitBootServices.
  5. Quiesces any remaining QUP1 touch SMMU streams (SID 0xB6 / 0xA3) that
     ABL never mapped, and restores any saved ABL SMMU baseline snapshot.
  6. Cleans/invalidates data caches, turns off MMU/caches, and branches to
     Android's primary_entry with ABL's FDT in x0.

  Ported from android_device_xiaomi_piano-uefi (commit bc10ac4) and hardened
  for Project-SunUEFI's UEFI touch SMMU lifecycle (commit 79995a2).

  SPDX-License-Identifier: BSD-2-Clause-Patent
**/

#include <Uefi.h>
#include <Library/BaseLib.h>
#include <Library/BaseMemoryLib.h>
#include <Library/DebugLib.h>
#include <Library/IoLib.h>
#include <Library/MemoryAllocationLib.h>
#include <Library/UefiBootServicesTableLib.h>
#include <Library/UefiLib.h>
#include <Protocol/EFIScm.h>

#include "PianoAndroidHandoff.h"

STATIC CONST EFI_GUID  mPianoAndroidQuiesceGuid = PIANO_ANDROID_QUIESCE_PROTOCOL_GUID;

// AndroidBootJump.S: clean/invalidate caches, disable MMU, branch to Entry.
VOID
AndroidBootJump (
  IN UINT64  Entry,
  IN UINT64  Fdt
  );

STATIC
EFI_STATUS
QuiesceProductHardware (
  VOID
  )
{
  PIANO_ANDROID_QUIESCE_PROTOCOL  *Quiesce;
  EFI_STATUS                      Status;

  Quiesce = NULL;
  Status  = gBS->LocateProtocol ((EFI_GUID *)&mPianoAndroidQuiesceGuid, NULL, (VOID **)&Quiesce);
  if (EFI_ERROR (Status) || (Quiesce == NULL)) {
    // Standalone launch outside PianoProductCore; continue with direct teardown.
    return EFI_SUCCESS;
  }

  if ((Quiesce->Revision != PIANO_ANDROID_QUIESCE_PROTOCOL_REVISION) ||
      (Quiesce->PrepareForAndroid == NULL))
  {
    return EFI_UNSUPPORTED;
  }

  return Quiesce->PrepareForAndroid (Quiesce);
}

//
// UEFI's UFS driver serves TrustZone's RPMB requests through a listener.
// Drop it, and every other UEFI listener, the way ABL does before Linux:
// otherwise qseecomd cannot register its own and keystore/ADSP never start.
//
STATIC
EFI_STATUS
ReleaseTrustZone (
  VOID
  )
{
  QCOM_SCM_PROTOCOL  *Scm;
  EFI_STATUS         Status;

  Scm    = NULL;
  Status = gBS->LocateProtocol (&gQcomScmProtocolGuid, NULL, (VOID **)&Scm);
  if (Status == EFI_NOT_FOUND) {
    // Minimal UEFI profiles without ScmDxeCompat did not register TZ listeners.
    return EFI_SUCCESS;
  }

  if (EFI_ERROR (Status) || (Scm == NULL) || (Scm->ScmExitBootServicesHandler == NULL)) {
    return EFI_ERROR (Status) ? Status : EFI_UNSUPPORTED;
  }

  return Scm->ScmExitBootServicesHandler (Scm);
}

// Write an SMMU register only if it changed: untouched registers may belong
// to the hypervisor.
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

//
// Quiesce any active QUP1 touch SMMU stream mappings (SID 0xB6 / 0xA3) that
// UEFI touch may have installed. Only touch streams that were NOT valid in
// ABL's baseline snapshot are cleared so hypervisor-owned slots stay intact.
//
STATIC
VOID
QuiesceTouchSmmuStreams (
  IN CONST PIANO_VISOR_SMMU_SNAPSHOT  *Baseline OPTIONAL
  )
{
  UINT32   Id0;
  UINT32   NumSmrg;
  UINT32   I;
  UINT32   Smr;
  BOOLEAN  Changed;

  Id0     = MmioRead32 (PIANO_SMMU_MMIO + PIANO_SMMU_GR0_ID0);
  NumSmrg = Id0 & 0xFFU;
  if (NumSmrg > PIANO_VISOR_SMMU_MAX) {
    NumSmrg = PIANO_VISOR_SMMU_MAX;
  }

  Changed = FALSE;
  for (I = 0; I < NumSmrg; I++) {
    Smr = MmioRead32 (PIANO_SMMU_MMIO + PIANO_SMMU_GR0_SMR (I));
    if (!IsTouchStreamId (Smr)) {
      continue;
    }

    if ((Baseline != NULL) && (I < Baseline->NumSmrg) && ((Baseline->Smr[I] & PIANO_SMMU_SMR_VALID) != 0)) {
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

//
// Restore the SMMU state saved before UEFI detached the display streams:
// Android's DSPs and USB rely on ABL's stream mappings. Context banks are
// restored first so no stream points at a half-restored bank.
//
STATIC
VOID
RestoreSmmu (
  IN CONST PIANO_VISOR_SMMU_SNAPSHOT  *S
  )
{
  UINT32  Id1;
  UINTN   PageShift;
  UINTN   NumPage;
  UINTN   Cb;
  UINT32  NumCb;
  UINT32  NumSmrg;
  UINT32  I;

  if ((S == NULL) || (S->Magic != PIANO_VISOR_SMMU_MAGIC)) {
    return;
  }

  Id1       = MmioRead32 (PIANO_SMMU_MMIO + PIANO_SMMU_GR0_ID1);
  PageShift = ((Id1 & BIT31) != 0) ? 16U : 12U;
  NumPage   = (UINTN)1U << (((Id1 >> 28) & 0x7U) + 1U);
  NumCb     = (S->NumCb <= PIANO_VISOR_SMMU_MAX) ? S->NumCb : PIANO_VISOR_SMMU_MAX;
  NumSmrg   = (S->NumSmrg <= PIANO_VISOR_SMMU_MAX) ? S->NumSmrg : PIANO_VISOR_SMMU_MAX;

  for (I = 0; I < NumCb; I++) {
    Cb = PIANO_SMMU_MMIO + ((NumPage + I) << PageShift);
    PutSmmu (PIANO_SMMU_MMIO + ((UINTN)1U << PageShift) + PIANO_SMMU_GR1_CBAR (I), S->Cbar[I]);
    PutSmmu (Cb + PIANO_SMMU_CB_TTBR0, (UINT32)S->Ttbr0[I]);
    PutSmmu (Cb + PIANO_SMMU_CB_TTBR0 + 4U, (UINT32)(S->Ttbr0[I] >> 32));
    PutSmmu (Cb + PIANO_SMMU_CB_TTBR1, (UINT32)S->Ttbr1[I]);
    PutSmmu (Cb + PIANO_SMMU_CB_TTBR1 + 4U, (UINT32)(S->Ttbr1[I] >> 32));
    PutSmmu (PIANO_SMMU_MMIO + ((UINTN)1U << PageShift) + PIANO_SMMU_GR1_CBA2R (I), S->Cba2r[I]);
    PutSmmu (Cb + PIANO_SMMU_CB_TCR2, S->Tcr2[I]);
    PutSmmu (Cb + PIANO_SMMU_CB_TCR, S->Tcr[I]);
    PutSmmu (Cb + PIANO_SMMU_CB_MAIR0, S->Mair0[I]);
    PutSmmu (Cb + PIANO_SMMU_CB_MAIR1, S->Mair1[I]);
    PutSmmu (Cb + PIANO_SMMU_CB_SCTLR, S->Sctlr[I]);
  }

  for (I = 0; I < NumSmrg; I++) {
    // Drop the stream match first so no transaction sees a half-restored route.
    if ((MmioRead32 (PIANO_SMMU_MMIO + PIANO_SMMU_GR0_SMR (I)) != S->Smr[I]) ||
        (MmioRead32 (PIANO_SMMU_MMIO + PIANO_SMMU_GR0_S2CR (I)) != S->S2cr[I]))
    {
      PutSmmu (PIANO_SMMU_MMIO + PIANO_SMMU_GR0_SMR (I), S->Smr[I] & ~PIANO_SMMU_SMR_VALID);
      PutSmmu (PIANO_SMMU_MMIO + PIANO_SMMU_GR0_S2CR (I), S->S2cr[I]);
      PutSmmu (PIANO_SMMU_MMIO + PIANO_SMMU_GR0_SMR (I), S->Smr[I]);
    }
  }

  PutSmmu (PIANO_SMMU_MMIO + PIANO_SMMU_GR0_SCR0, S->Scr0);
  SyncSmmuTlb ();
}

STATIC
BOOLEAN
KernelAndFdtValid (
  IN UINT64  Base,
  IN UINT64  Entry,
  IN UINT64  Fdt
  )
{
  if ((Base == 0) || (Entry == 0) || (Fdt == 0)) {
    return FALSE;
  }

  if (*(CONST UINT32 *)(UINTN)(Base + PIANO_ARM64_KERNEL_MAGIC_OFFSET) != PIANO_ARM64_KERNEL_MAGIC) {
    Print (L"Android kernel at 0x%lx is missing or overwritten.\n", Base);
    return FALSE;
  }

  if (*(CONST UINT32 *)(UINTN)Fdt != PIANO_FDT_MAGIC_BE) {
    Print (L"Android device tree at 0x%lx is missing or invalid.\n", Fdt);
    return FALSE;
  }

  return TRUE;
}

STATIC
BOOLEAN
ResolveAndroidHandoff (
  OUT UINT64  *BaseOut,
  OUT UINT64  *EntryOut,
  OUT UINT64  *FdtOut
  )
{
  CONST PIANO_SUNUEFI_ANDROID_HANDOFF  *SunAndr;
  CONST PIANO_VISOR_HANDOFF            *Visor;
  CONST PIANO_SUNUEFI_EMBED_HANDOFF    *Embed;
  CONST PIANO_SUNUEFI_BOOT_HANDOFF     *Boot;
  STATIC CONST CHAR8                   AndrMagic[16]  = PIANO_SUNUEFI_ANDROID_MAGIC;
  STATIC CONST CHAR8                   EmbedMagic[16] = PIANO_SUNUEFI_EMBED_MAGIC;

  // 1. SunUEFI explicit Android handoff record (0xA7FFF180)
  SunAndr = (CONST PIANO_SUNUEFI_ANDROID_HANDOFF *)(UINTN)PIANO_SUNUEFI_ANDROID_BASE;
  if ((CompareMem (SunAndr->Magic, AndrMagic, sizeof (AndrMagic)) == 0) &&
      (SunAndr->Version == PIANO_SUNUEFI_ANDROID_VERSION) &&
      (SunAndr->HeaderBytes == sizeof (PIANO_SUNUEFI_ANDROID_HANDOFF)))
  {
    // The combined BOOT patches the branch at ImageBase+4 to bootselect.
    // Jumping to the image base or that patched branch re-enters bootselect.
    if ((SunAndr->Entry == SunAndr->Base) || (SunAndr->Entry == SunAndr->Base + 4)) {
      Print (L"Android entry 0x%lx is the patched selector header, not the stock primary_entry.\n", SunAndr->Entry);
      return FALSE;
    }

    if (KernelAndFdtValid (SunAndr->Base, SunAndr->Entry, SunAndr->Fdt)) {
      *BaseOut  = SunAndr->Base;
      *EntryOut = SunAndr->Entry;
      *FdtOut   = SunAndr->Fdt;
      return TRUE;
    }

    return FALSE;
  }

  // 2. piano-uefi Visor handoff record (0xD7FFF000)
  Visor = (CONST PIANO_VISOR_HANDOFF *)(UINTN)PIANO_VISOR_HANDOFF_BASE;
  if (Visor->Magic == PIANO_VISOR_HANDOFF_MAGIC) {
    if (KernelAndFdtValid (Visor->Base, Visor->Entry, Visor->Fdt)) {
      *BaseOut  = Visor->Base;
      *EntryOut = Visor->Entry;
      *FdtOut   = Visor->Fdt;
      return TRUE;
    }

    return FALSE;
  }

  // 3. SunUEFI combined-boot selector record (0xA7FFF100) + BootHandoff (0xA7FFF000)
  Embed = (CONST PIANO_SUNUEFI_EMBED_HANDOFF *)(UINTN)PIANO_SUNUEFI_EMBED_BASE;
  Boot  = (CONST PIANO_SUNUEFI_BOOT_HANDOFF *)(UINTN)PIANO_SUNUEFI_HANDOFF_BASE;
  if ((CompareMem (Embed->Magic, EmbedMagic, sizeof (EmbedMagic)) == 0) &&
      ((Embed->Version == 1U) || (Embed->Version == 2U)) &&
      (Embed->HeaderBytes == sizeof (PIANO_SUNUEFI_EMBED_HANDOFF)) &&
      (Boot->Magic == PIANO_SUNUEFI_HANDOFF_MAGIC))
  {
    Print (L"Android stock entry record SUNUEFI-ANDRv1 is missing; refusing to jump to the patched image header.\n");
    return FALSE;
  }

  Print (L"No Android handoff record found: this boot did not come through the combined-boot selector.\n");
  return FALSE;
}

//
// Stop Qualcomm's USB device controller protocol if running, so Android's
// USB driver starts from a halted controller just as after ABL.
// Stop is the sixth function of Qualcomm's EFI_USB_DEVICE_PROTOCOL.
//
STATIC
VOID
StopUsbDevice (
  VOID
  )
{
  EFI_GUID  Guid = { 0xD9D9CE48, 0x44B8, 0x4F49, { 0x8E, 0x3E, 0x2A, 0x3B, 0x92, 0x7D, 0xC6, 0xC1 } };
  struct {
    UINTN       Revision;
    VOID        *Fn[5];
    EFI_STATUS  (EFIAPI *Stop)(VOID);
  }         *Usb;

  Usb = NULL;
  if (!EFI_ERROR (gBS->LocateProtocol (&Guid, NULL, (VOID **)&Usb)) && (Usb != NULL) && (Usb->Stop != NULL)) {
    Usb->Stop ();
  }
}

EFI_STATUS
EFIAPI
AndroidBootMain (
  IN EFI_HANDLE        ImageHandle,
  IN EFI_SYSTEM_TABLE  *SystemTable
  )
{
  UINT64                            Base;
  UINT64                            Entry;
  UINT64                            Fdt;
  CONST PIANO_VISOR_SMMU_SNAPSHOT   *SmmuSnapshot;
  EFI_MEMORY_DESCRIPTOR             *Map;
  UINTN                             MapSize;
  UINTN                             MapKey;
  UINTN                             DescSize;
  UINT32                            DescVersion;
  EFI_STATUS                        Status;
  UINTN                             Try;

  Base  = 0;
  Entry = 0;
  Fdt   = 0;
  if (!ResolveAndroidHandoff (&Base, &Entry, &Fdt)) {
    gBS->Stall (5000000);
    return EFI_NOT_FOUND;
  }

  Status = QuiesceProductHardware ();
  if (EFI_ERROR (Status)) {
    Print (L"Could not quiesce UEFI hardware (touch/SMMU/USB/UFS): %r\n", Status);
    gBS->Stall (5000000);
    return Status;
  }

  Status = ReleaseTrustZone ();
  if (EFI_ERROR (Status)) {
    Print (L"Could not release TrustZone listeners: %r\n", Status);
    gBS->Stall (5000000);
    return Status;
  }

  StopUsbDevice ();

  SmmuSnapshot = (CONST PIANO_VISOR_SMMU_SNAPSHOT *)(UINTN)PIANO_VISOR_SMMU_BASE;
  if (SmmuSnapshot->Magic != PIANO_VISOR_SMMU_MAGIC) {
    SmmuSnapshot = NULL;
  }

  // ExitBootServices needs the current map key; retry if the map changes.
  Map = NULL;
  for (Try = 0; Try < 4; Try++) {
    MapSize = 0;
    Status  = gBS->GetMemoryMap (&MapSize, NULL, &MapKey, &DescSize, &DescVersion);
    if (Status != EFI_BUFFER_TOO_SMALL) {
      break;
    }

    MapSize += 8 * DescSize;
    if (Map != NULL) {
      FreePool (Map);
    }

    Map = AllocatePool (MapSize);
    if (Map == NULL) {
      Status = EFI_OUT_OF_RESOURCES;
      break;
    }

    Status = gBS->GetMemoryMap (&MapSize, Map, &MapKey, &DescSize, &DescVersion);
    if (!EFI_ERROR (Status)) {
      Status = gBS->ExitBootServices (ImageHandle, MapKey);
      if (!EFI_ERROR (Status)) {
        QuiesceTouchSmmuStreams (SmmuSnapshot);
        RestoreSmmu (SmmuSnapshot);
        AndroidBootJump (Entry, Fdt);
      }
    }
  }

  if (Map != NULL) {
    FreePool (Map);
  }

  Print (L"Could not leave UEFI: %r\n", Status);
  gBS->Stall (5000000);
  return Status;
}
