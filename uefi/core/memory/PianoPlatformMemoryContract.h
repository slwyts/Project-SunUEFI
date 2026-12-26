// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <Library/MemoryMapLib.h>
#include "PianoRamPartition.h"
#include "PianoMemoryLayout.h"
#include "PianoSmemRam.h"
#define PIANO_PLATFORM_MEMORY_MAX_OWNERS 64U
typedef struct {UINT64 Base,Bytes;INT32 DynamicNode;} PIANO_PLATFORM_MEMORY_OWNER;
typedef struct {
  CONST EFI_MEMORY_REGION_DESCRIPTOR *Native;UINTN NativeCount;
  CONST PIANO_RAM_PARTITION_REPORT *Inventory;
  CONST VOID *Fdt;UINTN FdtBytes;
  CONST PIANO_PLATFORM_MEMORY_OWNER *KnownOwners;UINTN OwnerCount;
  UINT64 CpuArenaBase,CpuArenaBytes; // optional, occupied CPU-only arena request
  // Actual SEC inputs avoid inventing a native protocol inventory or holding a
  // multi-megabyte factory tree in the firmware image. Exactly one DT/inventory
  // source is supplied. The SMEM input remains a current-slice constraint.
  CONST PIANO_MEMORY_LAYOUT *Layout;
  CONST PIANO_SMEM_RAM_REPORT *ColdInventory;
} PIANO_PLATFORM_MEMORY_INPUT;
typedef struct {
  EFI_MEMORY_REGION_DESCRIPTOR Rows[MAX_ARM_MEMORY_REGION_DESCRIPTOR_COUNT];
  UINT8 Count,KeptNativeCount;UINT32 FixedReservations,UnplacedDynamicConstraints;
  // DT size/alloc-ranges are future Linux memblock requests. No current UEFI
  // placement is invented or required by composition; actual earlier owners
  // must still be supplied/validated independently by the cold authority.
  UINT32 FutureLinuxDynamicConstraints;
  UINT64 AddedOccupiedBytes,CpuArenaBase,CpuArenaBytes,RetainedReservedBytes;
  UINT64 InputFingerprint;
  BOOLEAN Composed,ReadyForMemoryPeim,AuthorizationAttempted,Exposed;
  EFI_STATUS Status,Authorization;
} PIANO_PLATFORM_MEMORY_CONTRACT;
typedef EFI_STATUS(*PIANO_PLATFORM_MEMORY_AUTHORIZE)(VOID *,CONST PIANO_PLATFORM_MEMORY_INPUT *,CONST PIANO_PLATFORM_MEMORY_CONTRACT *);
// Bounded actual EFI descriptor construction. No BS, MMU, high memory access,
// allocations or fake Native provider. Composition alone grants no authority.
EFI_STATUS PianoPlatformMemoryCompose(CONST PIANO_PLATFORM_MEMORY_INPUT *Input,PIANO_PLATFORM_MEMORY_CONTRACT *Contract);
// Root's real early phase/ownership authority must authorize the same inputs.
// A DXE inventory cannot by itself authorize calling SEC MemoryPeim again.
EFI_STATUS PianoPlatformMemoryAuthorizeCold(CONST PIANO_PLATFORM_MEMORY_INPUT *Input,PIANO_PLATFORM_MEMORY_CONTRACT *Contract,
  PIANO_PLATFORM_MEMORY_AUTHORIZE Authorize,VOID *Context);
EFI_STATUS PianoPlatformMemoryAcquireForMemoryPeim(PIANO_PLATFORM_MEMORY_CONTRACT *Contract,
  EFI_MEMORY_REGION_DESCRIPTOR **Rows,UINT8 *Count);
