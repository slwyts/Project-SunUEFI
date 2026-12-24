// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <Uefi.h>

// Copies the language saved by the Android boot helper to PlatformLang.
// Call after the UEFI variables are restored and before PlatformLang is read.
VOID PianoAndroidLanguageImport(VOID);
