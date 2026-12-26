// SPDX-License-Identifier: BSD-2-Clause-Patent
#include <assert.h>
#undef NULL
#include "../../uefi/components/product-support/Library/UnsupportedRealTimeClockLib/UnsupportedRealTimeClockLib.c"
EFI_GUID gEfiRtPropertiesTableGuid = EFI_RT_PROPERTIES_TABLE_GUID;
static EFI_RT_PROPERTIES_TABLE *inherited, *published;
EFI_STATUS EFIAPI EfiGetSystemConfigurationTable(EFI_GUID *Guid, VOID **Table) {
  assert(Guid == &gEfiRtPropertiesTableGuid);
  *Table = inherited;
  return inherited ? EFI_SUCCESS : EFI_NOT_FOUND;
}
static EFI_STATUS EFIAPI Publish(EFI_GUID *Guid, VOID *Table) {
  assert(Guid == &gEfiRtPropertiesTableGuid);
  published = Table;
  return EFI_SUCCESS;
}
static EFI_BOOT_SERVICES Services = {.InstallConfigurationTable = Publish};
EFI_BOOT_SERVICES *gBS = &Services;
int main(void) {
  const UINT32 readers = EFI_RT_SUPPORTED_GET_VARIABLE | EFI_RT_SUPPORTED_GET_NEXT_VARIABLE_NAME |
                         EFI_RT_SUPPORTED_QUERY_VARIABLE_INFO;
  assert(LibRtcInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(published->Length == sizeof(*published));
  assert((published->RuntimeServicesSupported & readers) == readers);
  assert(!(published->RuntimeServicesSupported & EFI_RT_SUPPORTED_SET_VARIABLE));
  EFI_RT_PROPERTIES_TABLE input = {EFI_RT_PROPERTIES_TABLE_VERSION, sizeof(input),
                                   EFI_RT_SUPPORTED_GET_VARIABLE | EFI_RT_SUPPORTED_SET_VARIABLE |
                                       EFI_RT_SUPPORTED_SET_TIME | EFI_RT_SUPPORTED_RESET_SYSTEM};
  inherited = &input;
  assert(LibRtcInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(published->RuntimeServicesSupported ==
         (EFI_RT_SUPPORTED_GET_VARIABLE | EFI_RT_SUPPORTED_RESET_SYSTEM));
  --input.Length;
  assert(LibRtcInitialize(NULL, NULL) == EFI_COMPROMISED_DATA);
  return 0;
}
