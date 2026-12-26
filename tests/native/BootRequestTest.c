// SPDX-License-Identifier: BSD-2-Clause-Patent
#define _GNU_SOURCE
#include <sys/mman.h>
#include <unistd.h>
#include <string.h>
#include "BootRequest.h"
int main(void) {
  unsigned char *map, *p, gen[16];
  unsigned crc;
  if (sysconf(_SC_PAGESIZE) != 4096)
    return 77;
  map = mmap(0, 16384, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
  if (map == MAP_FAILED || mprotect(map + 4096, 8192, PROT_READ | PROT_WRITE))
    return 2;
  p = map + 4096;
  memset(gen, 0x34, sizeof(gen));
  memcpy(p + 4096, "SUNUEFI-NEXTv1", 14);
  p[4096 + 16] = 1;
  p[4096 + 20] = 64;
  p[4096 + 24] = 1;
  p[4096 + 32] = 2;
  memcpy(p + 4096 + 40, gen, 16);
  crc = PianoBootRequestCrc32(p + 4096);
  for (unsigned i = 0; i < 4; ++i)
    p[4096 + 36 + i] = (unsigned char)(crc >> (8 * i));
  if (mprotect(p, 8192, PROT_READ))
    return 3;
  return PianoBootRequestSelect(p, gen) == 2 ? 0 : 4;
}
