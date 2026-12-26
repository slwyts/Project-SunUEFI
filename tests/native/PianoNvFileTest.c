// SPDX-License-Identifier: BSD-2-Clause-Patent
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#undef NULL
#define MDEPKG_NDEBUG
#include "../../uefi/components/nv/PianoNvFile.c"
EFI_GUID gEfiFileInfoGuid;
static EFI_STATUS OpenStatus;
static UINTN Opens;
VOID *EFIAPI AllocateZeroPool(UINTN Bytes) { return calloc(1, Bytes); }
VOID *EFIAPI AllocatePool(UINTN Bytes) { return malloc(Bytes); }
VOID EFIAPI FreePool(VOID *Buffer) { free(Buffer); }
VOID *EFIAPI CopyMem(VOID *Dst, CONST VOID *Src, UINTN Bytes) { return memcpy(Dst, Src, Bytes); }
VOID *EFIAPI ZeroMem(VOID *Dst, UINTN Bytes) { return memset(Dst, 0, Bytes); }
INTN EFIAPI CompareMem(CONST VOID *A, CONST VOID *B, UINTN Bytes) { return memcmp(A, B, Bytes); }
UINTN EFIAPI StrSize(CONST CHAR16 *Name) {
  assert(FALSE);
  return 0;
}
UINT32 PianoGptCrc32(CONST VOID *Data, UINTN Bytes) { return 0; }
static EFI_STATUS EFIAPI Next(UINTN *Bytes, CHAR16 *Name, EFI_GUID *Guid) { return EFI_NOT_FOUND; }
static EFI_STATUS EFIAPI Open(EFI_SIMPLE_FILE_SYSTEM_PROTOCOL *Fs, EFI_FILE_PROTOCOL **Root) {
  ++Opens;
  return OpenStatus;
}
EFI_RUNTIME_SERVICES Rt = {.GetNextVariableName = Next};
EFI_RUNTIME_SERVICES *gRT = &Rt;
EFI_SIMPLE_FILE_SYSTEM_PROTOCOL Fs = {.OpenVolume = Open};
static VOID Reset(EFI_STATUS Status) {
  mFs = &Fs;
  mStarted = TRUE;
  mSaveError = EFI_SUCCESS;
  mProtocol.Frozen = FALSE;
  mProtocol.Changes = 1;
  mSavedChanges = 0;
  mSequence = 1;
  mRestoredBootNext = 42;
  OpenStatus = Status;
  Opens = 0;
}
int main(void) {
  Reset(EFI_VOLUME_FULL);
  assert(PianoNvFileCanConsumeBootNext(42));
  assert(PianoNvFileSave(FALSE) == EFI_VOLUME_FULL && Opens == 1);
  assert(!PianoNvFileCanConsumeBootNext(42));
  assert(PianoNvFileSave(TRUE) == EFI_SUCCESS && mProtocol.Frozen && Opens == 1);

  Reset(EFI_WRITE_PROTECTED);
  assert(PianoNvFileSave(TRUE) == EFI_SUCCESS && mProtocol.Frozen && Opens == 1);

  Reset(EFI_SUCCESS);
  mSequence = MAX_UINT64;
  assert(PianoNvFileSave(FALSE) == EFI_OUT_OF_RESOURCES && Opens == 0);
  assert(PianoNvFileSave(TRUE) == EFI_SUCCESS && mProtocol.Frozen && Opens == 0);

  Reset(EFI_DEVICE_ERROR);
  assert(PianoNvFileSave(FALSE) == EFI_DEVICE_ERROR && Opens == 1);
  assert(PianoNvFileSave(TRUE) == EFI_DEVICE_ERROR && !mProtocol.Frozen && Opens == 1);
  return 0;
}
