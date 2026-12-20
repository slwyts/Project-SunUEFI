// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <Uefi.h>
#define PIANO_MEMORY_LAYOUT_MAX_RAM 32U
#define PIANO_MEMORY_LAYOUT_MAX_RESERVED 96U
#define PIANO_MEMORY_LAYOUT_MAX_DDR_REGIONS 8U
#define PIANO_MEMORY_LAYOUT_CMA 1U
// Frozen, page-aligned physical intervals. Dynamic reserved-memory requests
// have no physical placement until Linux allocates them after ExitBootServices.
typedef struct {UINT64 Base,Bytes;UINT32 Flags,Reserved;} PIANO_MEMORY_SPAN;
typedef struct {
 UINT32 RamCount,ReservedCount,FutureLinuxDynamicConstraints,Reserved;
 UINT64 DramBytes;
 PIANO_MEMORY_SPAN Ram[PIANO_MEMORY_LAYOUT_MAX_RAM];
 PIANO_MEMORY_SPAN Fixed[PIANO_MEMORY_LAYOUT_MAX_RESERVED];
 UINT32 DdrSize,DdrManufacturerId,DdrDeviceType;
 UINT32 DdrProperties,DdrRegions;
 UINT8 DdrRegion[PIANO_MEMORY_LAYOUT_MAX_DDR_REGIONS][40];
} PIANO_MEMORY_LAYOUT;

typedef struct {
 UINT32 Valid,VmId;
 UINT8 Resources[16],Interrupts[24]; // exact big-endian firmware DT properties
} PIANO_GUNYAH_BOOT_INFO;

// Read only the already-authorized tree; this callback never admits a physical
// pointer by itself. The SEC adapter retains its original guarded read window.
typedef EFI_STATUS (*PIANO_MEMORY_LAYOUT_READ)(VOID *,UINT32,UINTN,VOID *);
EFI_STATUS PianoMemoryLayoutRead(PIANO_MEMORY_LAYOUT_READ Read,VOID *Context,
 UINT32 Bytes,PIANO_MEMORY_LAYOUT *Layout);

// The SEC reader fills this private block under its normal fault guard.
// Its contents are usable only until the next call to Read.
#define PIANO_MEMORY_LAYOUT_BLOCK_BYTES 256U
typedef struct {
 UINT32 Start,Bytes;
 UINT32 Words[PIANO_MEMORY_LAYOUT_BLOCK_BYTES/4];
 BOOLEAN Valid;
} PIANO_MEMORY_LAYOUT_BLOCK;

// Capture optional Gunyah properties during the same walk of the factory tree.
// Missing or unusable resources leave Gunyah->Valid clear.
EFI_STATUS PianoMemoryLayoutReadFactory(PIANO_MEMORY_LAYOUT_READ Read,VOID *Context,
 UINT32 Bytes,PIANO_MEMORY_LAYOUT *Layout,PIANO_GUNYAH_BOOT_INFO *Gunyah OPTIONAL,
 CONST PIANO_MEMORY_LAYOUT_BLOCK *Structure OPTIONAL);
