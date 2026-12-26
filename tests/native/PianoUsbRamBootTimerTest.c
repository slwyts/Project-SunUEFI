// SPDX-License-Identifier: BSD-2-Clause-Patent
#include <assert.h>
#include <setjmp.h>
#include <stdio.h>
#undef NULL
#include <Uefi.h>
#include "PianoUsbStorageExperiment.h"
#define DEBUG(Arguments) ((void)0)
static EFI_BOOT_SERVICES Bs;
static EFI_RUNTIME_SERVICES Rt;
static EFI_BOOT_SERVICES *gBS = &Bs;
static EFI_RUNTIME_SERVICES *gRT = &Rt;
static jmp_buf Terminal;
static unsigned Case, HaltCalls, ResetCalls, DeadLoops, PollResumed;
static EFI_STATUS Halt(void) {
  HaltCalls++;
  return Case == 1 ? EFI_TIMEOUT : Case == 2 ? EFI_WARN_STALE_DATA : EFI_SUCCESS;
}
static PIANO_USB_SHUTDOWN Usb = {1, Halt};
static EFI_STATUS EFIAPI Locate(EFI_GUID *Guid, void *Registration, void **Out) {
  EFI_GUID Expected = PIANO_USB_SHUTDOWN_GUID;
  assert(Registration == NULL && Guid->Data1 == Expected.Data1);
  *Out = &Usb;
  if (Case == 3) {
    *Out = NULL;
    return EFI_NOT_FOUND;
  }
  if (Case == 4) {
    *Out = NULL;
    return EFI_WARN_STALE_DATA;
  }
  if (Case == 5)
    *Out = NULL;
  return EFI_SUCCESS;
}
static void EFIAPI Reset(EFI_RESET_TYPE Type, EFI_STATUS Status, UINTN Bytes, void *Data) {
  assert(Type == EfiResetCold && Status == EFI_SUCCESS && !Bytes && Data == NULL);
  assert(Case == 0 || Case == 3);
  assert(HaltCalls == (Case == 0 ? 1U : 0U));
  ResetCalls++; // Deliberately return; the actual timer must fail-stop.
}
void EFIAPI CpuDeadLoop(void) {
  DeadLoops++;
  longjmp(Terminal, 1);
}

#include "ReturnToAndroid.inc"

int main(void) {
  Bs.LocateProtocol = Locate;
  Rt.ResetSystem = Reset;
  for (Case = 0; Case < 8; Case++) {
    HaltCalls = ResetCalls = DeadLoops = PollResumed = 0;
    Usb.Revision = Case == 6 ? 2 : 1;
    Usb.Halt = Case == 7 ? NULL : Halt;
    if (!setjmp(Terminal)) {
      ReturnToAndroid(NULL, NULL);
      PollResumed++; // This is the suspended DWC/application continuation.
    }
    assert(DeadLoops == 1 && PollResumed == 0);
    assert(ResetCalls == ((Case == 0 || Case == 3) ? 1U : 0U));
    assert(HaltCalls == (Case <= 2 ? 1U : 0U));
  }
  puts("Actual generated RAM-boot timer: Halt success then returned Reset fail-stops; Halt "
       "error/warning and malformed/unknown protocol never reset; polling never resumes.");
  return 0;
}
