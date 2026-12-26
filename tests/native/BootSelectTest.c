// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "BootSelect.h"
void PianoBootSelectTrace(unsigned S, uint64_t B, uint64_t D) {
  (void)S;
  (void)B;
  (void)D;
}
unsigned Picker[3];
unsigned char *VideoArg;
unsigned PianoEarlyChoose(unsigned Target, int KeysAllowed, const PIANO_ANDROID_BOOT *Android) {
  VideoArg = Android ? Android->VideoArg : NULL;
  ++Picker[0];
  Picker[1] = Target;
  Picker[2] = KeysAllowed;
  return Target;
}
