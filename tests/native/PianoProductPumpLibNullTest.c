// SPDX-License-Identifier: BSD-2-Clause-Patent
#include <Library/PianoProductPumpLib.h>
#include <assert.h>
EFI_TPL gEfiCurrentTpl = TPL_APPLICATION;
EFI_EVENT gIdleLoopEvent = (VOID *)9;
UINT32 Checks, Signals;
EFI_STATUS CoreCheckEvent(EFI_EVENT E) {
  assert(E == (VOID *)1);
  Checks++;
  return EFI_SUCCESS;
}
EFI_STATUS CoreSignalEvent(EFI_EVENT E) {
  (VOID) E;
  Signals++;
  return EFI_SUCCESS;
}

#include "CoreWaitForEvent.inc"

int main(void) {
  UINT32 A = 99;
  UINT64 S = 99;
  assert(PianoProductPumpApplication(1, 1000) == EFI_UNSUPPORTED);
  assert(PianoProductGetPendingAction(&A, &S) == EFI_UNSUPPORTED && A == 0 && S == 0);
  assert(PianoProductPumpBootServicesAlive() == TRUE);
  assert(!PianoProductReturnCoreRequested());
  assert(PianoProductRequestReboot() == EFI_UNSUPPORTED && !PianoProductRebootManaged());
  EFI_EVENT E = (VOID *)1;
  UINTN I = 99;
  assert(CoreWaitForEvent(1, &E, &I) == EFI_SUCCESS && I == 0 && Checks == 1 && !Signals);
  gEfiCurrentTpl = TPL_CALLBACK;
  assert(CoreWaitForEvent(1, &E, &I) == EFI_SUCCESS && Checks == 2 && !Signals);
  return 0;
}
