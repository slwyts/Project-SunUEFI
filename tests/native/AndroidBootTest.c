// SPDX-License-Identifier: BSD-2-Clause-Patent
// Run the firmware application with host memory in place of bootselect's page.
#include "PianoAndroidHandoff.h"
#include <assert.h>
#include <setjmp.h>
#include <string.h>

static PIANO_SUNUEFI_BOOT_HANDOFF BootRecord;
static PIANO_SUNUEFI_EMBED_HANDOFF EmbedRecord;
static PIANO_SUNUEFI_ANDROID_HANDOFF Android;
static PIANO_VISOR_HANDOFF VisorRecord;
static PIANO_VISOR_SMMU_SNAPSHOT SnapshotRecord;

#undef PIANO_SUNUEFI_HANDOFF_BASE
#undef PIANO_SUNUEFI_EMBED_BASE
#undef PIANO_SUNUEFI_ANDROID_BASE
#undef PIANO_VISOR_HANDOFF_BASE
#undef PIANO_VISOR_SMMU_BASE
#define PIANO_SUNUEFI_HANDOFF_BASE (&BootRecord)
#define PIANO_SUNUEFI_EMBED_BASE (&EmbedRecord)
#define PIANO_SUNUEFI_ANDROID_BASE (&Android)
#define PIANO_VISOR_HANDOFF_BASE (&VisorRecord)
#define PIANO_VISOR_SMMU_BASE (&SnapshotRecord)
#include "../../uefi/components/android-boot/Applications/AndroidBoot/AndroidBoot.c"

static UINT32 Kernel[64], Tree;
static UINTN MapKey, Exits, Releases;
static EFI_MEMORY_DESCRIPTOR MemoryMap[9];
static EFI_STATUS ExitStatus;
static jmp_buf Jump;
EFI_GUID gQcomScmProtocolGuid;
EFI_BOOT_SERVICES *gBS;

INTN EFIAPI CompareMem(CONST VOID *A, CONST VOID *B, UINTN N) { return memcmp(A, B, N); }
VOID *EFIAPI AllocatePool(UINTN N) { assert(N <= sizeof(MemoryMap)); return MemoryMap; }
VOID EFIAPI FreePool(VOID *P) { assert(P == MemoryMap); }
UINTN EFIAPI Print(CONST CHAR16 *Format, ...) { assert(Format); return 0; }
static EFI_STATUS EFIAPI Stall(UINTN Us) { assert(Us); return EFI_SUCCESS; }

// Visor's addresses can contain unrelated heap data on SunUEFI boots.
VOID EFIAPI MemoryFence(VOID) { assert(FALSE); }
UINT32 EFIAPI MmioRead32(UINTN Address) { (void)Address; assert(FALSE); }
UINT32 EFIAPI MmioWrite32(UINTN Address, UINT32 V) { (void)Address; (void)V; assert(FALSE); }

static EFI_STATUS EFIAPI Release(QCOM_SCM_PROTOCOL *Scm) {
  assert(Scm && Scm->ScmExitBootServicesHandler == Release);
  ++Releases;
  return EFI_SUCCESS;
}

static EFI_STATUS EFIAPI Locate(EFI_GUID *Guid, VOID *Registration, VOID **Protocol) {
  static QCOM_SCM_PROTOCOL Scm = {.ScmExitBootServicesHandler = Release};
  assert(!Registration);
  if (Guid != &gQcomScmProtocolGuid) return EFI_NOT_FOUND;
  *Protocol = &Scm;
  return EFI_SUCCESS;
}

static EFI_STATUS EFIAPI GetMap(UINTN *Bytes, EFI_MEMORY_DESCRIPTOR *Map,
                                UINTN *Key, UINTN *Size, UINT32 *Version) {
  assert(Releases);
  *Size = sizeof(*Map);
  *Version = EFI_MEMORY_DESCRIPTOR_VERSION;
  if (!Map) {
    *Bytes = *Size;
    return EFI_BUFFER_TOO_SMALL;
  }
  assert(Map == MemoryMap && *Bytes >= *Size);
  *Key = ++MapKey;
  return EFI_SUCCESS;
}

static EFI_STATUS EFIAPI ExitServices(EFI_HANDLE Handle, UINTN Key) {
  assert(Handle == &Android && Key == MapKey && Key == Exits + 1);
  ++Exits;
  return ExitStatus == EFI_INVALID_PARAMETER && Exits == 2 ? EFI_SUCCESS : ExitStatus;
}

VOID AndroidBootJump(UINT64 Entry, UINT64 Fdt) {
  assert(Entry == (UINTN)&Kernel[16] && Fdt == (UINTN)&Tree);
  assert(Exits == 2 && Releases == 1);
  longjmp(Jump, 1);
}

static VOID Prepare(VOID) {
  Kernel[PIANO_ARM64_KERNEL_MAGIC_OFFSET / 4] = PIANO_ARM64_KERNEL_MAGIC;
  Tree = PIANO_FDT_MAGIC_BE;
  BootRecord = (PIANO_SUNUEFI_BOOT_HANDOFF){PIANO_SUNUEFI_HANDOFF_MAGIC, (UINTN)&Tree};
  EmbedRecord = (PIANO_SUNUEFI_EMBED_HANDOFF){
    .Magic = PIANO_SUNUEFI_EMBED_MAGIC, .Version = 2, .HeaderBytes = sizeof(EmbedRecord),
    .ImageBase = (UINTN)Kernel, .ImageBytes = sizeof(Kernel) * 2
  };
  Android = (PIANO_SUNUEFI_ANDROID_HANDOFF){
    PIANO_SUNUEFI_ANDROID_MAGIC, PIANO_SUNUEFI_ANDROID_VERSION, sizeof(Android),
    (UINTN)Kernel, (UINTN)&Kernel[16], (UINTN)&Tree, sizeof(Kernel)
  };
  VisorRecord = (PIANO_VISOR_HANDOFF){
    PIANO_VISOR_HANDOFF_MAGIC, Android.Base, Android.Entry, Android.Fdt, Android.ImageSize
  };
  SnapshotRecord.Magic = PIANO_VISOR_SMMU_MAGIC;
  MapKey = Exits = Releases = 0;
}

int main(void) {
  EFI_BOOT_SERVICES Services = {
    .LocateProtocol = Locate, .Stall = Stall, .GetMemoryMap = GetMap, .ExitBootServices = ExitServices
  };
  gBS = &Services;
#define REJECT(Change) do { \
    Prepare(); Change; \
    assert(AndroidBootMain(&Android, NULL) == EFI_NOT_FOUND); \
    assert(!Releases && !Exits); \
  } while (0)
  REJECT(EmbedRecord.Magic[0] = 0);
  REJECT(EmbedRecord.Version = 3);
  REJECT(BootRecord.Magic = 0);
  REJECT(Android.Magic[0] = 0);
  REJECT(Android.Entry = Android.Base);
  REJECT(Android.Entry = Android.Base + 4);
  REJECT(Android.Entry = Android.Base + 60);
  REJECT(Android.Entry++);
  REJECT(Android.Entry = Android.Base + Android.ImageSize);
  REJECT(Android.ImageSize = EmbedRecord.ImageBytes + 1);
  REJECT(EmbedRecord.ImageBase++);
  REJECT(BootRecord.Fdt++);
  REJECT(Tree = 0);
  REJECT(Kernel[PIANO_ARM64_KERNEL_MAGIC_OFFSET / 4] = 0);
#undef REJECT

  Prepare();
  ExitStatus = EFI_ACCESS_DENIED;
  assert(AndroidBootMain(&Android, NULL) == EFI_ACCESS_DENIED);
  assert(Exits == 1 && Releases == 1);

  Prepare();
  ExitStatus = EFI_INVALID_PARAMETER;
  if (!setjmp(Jump)) {
    AndroidBootMain(&Android, NULL);
    assert(!"valid map key retry must reach the stock kernel");
  }
  return 0;
}
