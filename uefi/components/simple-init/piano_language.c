// SPDX-License-Identifier: LGPL-3.0-or-later
// PlatformLang is the only firmware language setting. Simplified Chinese uses
// the zh_CN catalog; every other code shows the English message IDs.
#include <Uefi.h>
#include <Guid/GlobalVariable.h>
#include <Library/UefiRuntimeServicesTableLib.h>

const char *piano_platform_language(void) {
    STATIC CONST CHAR8 Chinese[] = "zh-CN";
    CHAR8 Value[sizeof(Chinese)];
    UINTN Size = sizeof(Value);
    EFI_STATUS Status = gRT->GetVariable(EFI_PLATFORM_LANG_VARIABLE_NAME, &gEfiGlobalVariableGuid,
                                         NULL, &Size, Value);
    // Missing or unreadable keeps the product default.
    if (Status != EFI_SUCCESS && Status != EFI_BUFFER_TOO_SMALL) return "zh_CN.UTF-8";
    // The terminating NUL is optional; nothing may follow the tag.
    if (Status != EFI_SUCCESS || (Size != sizeof(Chinese) && Size != sizeof(Chinese) - 1))
        return "en_US.UTF-8";
    for (UINTN Index = 0; Index < Size; ++Index)
        if (Value[Index] != Chinese[Index]) return "en_US.UTF-8";
    return "zh_CN.UTF-8";
}
