// SPDX-License-Identifier: BSD-2-Clause-Patent
typedef struct {
  CONST CHAR8 *Name;
  EFI_GUID Guid;
  CONST UINT8 *Depex;
  UINTN DepexBytes;
} NATIVE_IMAGE;
static const UINT8 yes[] = {6, 8};
static const NATIVE_IMAGE mNativeImages[] = {{"NpaDxe", {.Data1 = 1}, yes, 2},
                                             {"VcsDxe", {.Data1 = 2}, yes, 2},
                                             {"Failed", {.Data1 = 3}, yes, 2}};
