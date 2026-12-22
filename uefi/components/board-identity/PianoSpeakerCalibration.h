// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <Uefi.h>

EFI_STATUS PianoSpeakerCalibrationInitialize(VOID);
VOID PianoSpeakerCalibrationApplyDtb(VOID *Tree,UINTN Capacity);
