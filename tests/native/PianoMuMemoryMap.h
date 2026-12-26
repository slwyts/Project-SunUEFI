// SPDX-License-Identifier: BSD-2-Clause-Patent
// The included fragments come from Mu's Gcd.c and Mem/Page.c.
#pragma once

#ifndef ASSERT
#define ASSERT(x) assert(x)
#endif

typedef struct {
  UINT64 Attribute, Capability;
  BOOLEAN Memory;
} GCD_ATTRIBUTE_CONVERSION_ENTRY;

STATIC struct {
  BOOLEAN Runtime;
} mMemoryTypeStatistics[EfiMaxMemoryType];

#include "ActualMuMemoryMap.inc"

STATIC VOID ActualMuEfiDescriptor(EFI_MEMORY_DESCRIPTOR *MemoryMapEnd, UINT64 Base, UINT64 Pages,
                                  EFI_MEMORY_TYPE Type, UINT64 Attribute) {
  struct {
    UINT64 Start, End, Attribute;
    EFI_MEMORY_TYPE Type;
  } Storage = {Base, Base + Pages * 4096 - 1, Attribute, Type}, *Entry = &Storage;
  ZeroMem(MemoryMapEnd, sizeof(*MemoryMapEnd));
#include "ActualMuDescriptor.inc"
  EFI_MEMORY_DESCRIPTOR *MemoryMap = MemoryMapEnd;
#include "ActualMuClearPermissions.inc"
}
