// SPDX-License-Identifier: BSD-2-Clause-Patent
#include <stdint.h>
#include "EarlyTrace.h"
void *PianoBootSelectTraceHostRam;
static uint64_t offsets[8], sizes[8];
static unsigned calls;
void PianoBootSelectCleanPoC(void *p, uint64_t n) {
  if (calls < 8) {
    offsets[calls] = (uintptr_t)p - (uintptr_t)PianoBootSelectTraceHostRam;
    sizes[calls] = n;
  }
  ++calls;
}
void ResetCache(void) { calls = 0; }
unsigned CacheCalls(void) { return calls; }
uint64_t CacheOffset(unsigned i) { return offsets[i]; }
uint64_t CacheSize(unsigned i) { return sizes[i]; }
