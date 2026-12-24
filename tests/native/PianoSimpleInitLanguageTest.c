// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "../../uefi/components/simple-init/piano_language.c"
#include <assert.h>
#include <stdio.h>
#include <string.h>

EFI_GUID gEfiGlobalVariableGuid = EFI_GLOBAL_VARIABLE;
EFI_RUNTIME_SERVICES *gRT;
STATIC EFI_RUNTIME_SERVICES Services;
STATIC EFI_STATUS Result;
STATIC CONST CHAR8 *Stored;
STATIC UINTN StoredBytes;

STATIC EFI_STATUS EFIAPI GetVariable(CHAR16 *Name, EFI_GUID *Guid, UINT32 *Attributes, UINTN *Size, VOID *Data)
{
  STATIC CONST CHAR16 Expected[] = L"PlatformLang";
  (VOID)Attributes;
  assert(Name != NULL && Guid != NULL && Size != NULL && Data != NULL);
  assert(!memcmp(Name, Expected, sizeof(Expected)));
  assert(!memcmp(Guid, &gEfiGlobalVariableGuid, sizeof(*Guid)));
  if (Result != EFI_SUCCESS) return Result;
  if (*Size < StoredBytes) {
    *Size = StoredBytes;
    return EFI_BUFFER_TOO_SMALL;
  }
  memcpy(Data, Stored, StoredBytes);
  *Size = StoredBytes;
  return EFI_SUCCESS;
}

typedef struct {
  EFI_STATUS Result;
  CONST CHAR8 *Value;
  UINTN Bytes;
  CONST char *Expected;
} LANGUAGE_CASE;

#define VALUE(Text) EFI_SUCCESS, Text, sizeof(Text)
int main(void)
{
  STATIC CONST LANGUAGE_CASE Cases[] = {
    {VALUE("zh-CN"), "zh_CN.UTF-8"},
    {EFI_SUCCESS, "zh-CN", 5, "zh_CN.UTF-8"},
    {VALUE("en-US"), "en_US.UTF-8"},
    {VALUE("en"), "en_US.UTF-8"},
    {VALUE("fr-FR"), "en_US.UTF-8"},
    {VALUE("zh-TW"), "en_US.UTF-8"},
    {VALUE("zh"), "en_US.UTF-8"},
    {VALUE("zh-CNX"), "en_US.UTF-8"},
    {VALUE("zh-Hans-CN"), "en_US.UTF-8"},
    {EFI_SUCCESS, "zh-CN\0X", 7, "en_US.UTF-8"},
    {EFI_SUCCESS, "", 0, "en_US.UTF-8"},
    {EFI_NOT_FOUND, NULL, 0, "zh_CN.UTF-8"},
    {EFI_DEVICE_ERROR, NULL, 0, "zh_CN.UTF-8"},
  };
  gRT = &Services;
  Services.GetVariable = GetVariable;
  for (UINTN Index = 0; Index < sizeof(Cases) / sizeof(Cases[0]); ++Index) {
    Result = Cases[Index].Result;
    Stored = Cases[Index].Value;
    StoredBytes = Cases[Index].Bytes;
    CONST char *Actual = piano_platform_language();
    if (strcmp(Actual, Cases[Index].Expected)) {
      fprintf(stderr, "case %u: %s, expected %s\n", (unsigned)Index, Actual, Cases[Index].Expected);
      return 1;
    }
  }
  return 0;
}
