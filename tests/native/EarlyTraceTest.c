// SPDX-License-Identifier: BSD-2-Clause-Patent
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include "EarlyTrace.h"
void *PianoBootSelectTraceHostRam;
static unsigned calls;
void PianoBootSelectCleanPoC(void *p, uint64_t n) {
  uintptr_t at = (uintptr_t)p - (uintptr_t)PianoBootSelectTraceHostRam;
  if (!n || at > PIANO_EARLY_TRACE_RAM_BYTES || n > PIANO_EARLY_TRACE_RAM_BYTES - at ||
      (at == 0 && n != 12) || (at != 0 && at < 12) || n > 96)
    abort();
  ++calls;
}
int main(void) {
  uint32_t *p = malloc(PIANO_EARLY_TRACE_RAM_BYTES);
  if (!p)
    return 2;
  PianoBootSelectTraceHostRam = p;
  memset(p, 0x5a, PIANO_EARLY_TRACE_RAM_BYTES);
  for (unsigned stage = 1; stage <= 6; ++stage) {
    for (unsigned tail = 1; tail < 100; ++tail) {
      p[0] = 0x43474244;
      p[1] = PIANO_EARLY_TRACE_CAPACITY - tail;
      p[2] = PIANO_EARLY_TRACE_CAPACITY;
      PianoBootSelectTrace(stage, UINT64_MAX, UINT64_MAX);
      if (p[0] != 0x43474244 || p[1] >= PIANO_EARLY_TRACE_CAPACITY ||
          p[2] != PIANO_EARLY_TRACE_CAPACITY)
        return 3;
    }
  }
  p[1] = PIANO_EARLY_TRACE_CAPACITY;
  calls = 0;
  PianoBootSelectTrace(1, 0, 0);
  if (calls)
    return 4;
  free(p);
  return 0;
}
