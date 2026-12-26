// SPDX-License-Identifier: BSD-2-Clause-Patent
#include <assert.h>
#undef NULL
#include <Uefi.h>
static BOOLEAN runtime;
static UINTN writes;
static BOOLEAN AtRuntime(void) { return runtime; }
static EFI_STATUS Check(UINT32 attributes, UINTN bytes) {
#include "SetVariableGuard.inc"
  ++writes;
  return EFI_SUCCESS;
}
int main(void) {
  runtime = TRUE;
  assert(Check(EFI_VARIABLE_NON_VOLATILE, 4) == EFI_UNSUPPORTED);
  assert(Check(EFI_VARIABLE_RUNTIME_ACCESS, 4) == EFI_UNSUPPORTED);
  assert(Check(0, 0) == EFI_UNSUPPORTED && !writes);
  runtime = FALSE;
  assert(Check(EFI_VARIABLE_NON_VOLATILE, 4) == EFI_SUCCESS);
  assert(Check(0, 0) == EFI_SUCCESS && writes == 2);
  return 0;
}
