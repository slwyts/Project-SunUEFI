/** @file
  Handoff records, SMMU snapshot layout, and UEFI touch SMMU quiesce protocol
  for rebootless AndroidBoot.efi on Xiaomi Pad 8 Pro (piano / SM8750).

  Supports:
  1. SunUEFI combined-boot handoff (BootHandoff at 0xA7FFF000,
     SUNUEFI-EMBEDv1 at 0xA7FFF100, and SUNUEFI-ANDRv1 at 0xA7FFF180 written by bootselect)
  2. piano-uefi Visor handoff (0xD7FFF000) and ABL SMMU snapshot (0xD7FFD000)

  SPDX-License-Identifier: BSD-2-Clause-Patent
**/
#ifndef PIANO_ANDROID_HANDOFF_H_
#define PIANO_ANDROID_HANDOFF_H_

#include <Uefi.h>

// SunUEFI BootHandoff page (mapped in MemoryMapLib as "BootHandoff")
#define PIANO_SUNUEFI_HANDOFF_BASE       0xA7FFF000ULL
#define PIANO_SUNUEFI_HANDOFF_MAGIC      0x534E554546494448ULL
#define PIANO_SUNUEFI_EMBED_BASE         0xA7FFF100ULL
#define PIANO_SUNUEFI_EMBED_MAGIC        "SUNUEFI-EMBEDv1"
#define PIANO_SUNUEFI_ANDROID_BASE       0xA7FFF180ULL
#define PIANO_SUNUEFI_ANDROID_MAGIC      "SUNUEFI-ANDRv1"
#define PIANO_SUNUEFI_ANDROID_VERSION    1U

// piano-uefi Visor handoff & ABL SMMU snapshot (compatible layout)
#define PIANO_VISOR_LOG_BASE             0xD7F00000ULL
#define PIANO_VISOR_LOG_SIZE             0x00100000ULL
#define PIANO_VISOR_HANDOFF_BASE         (PIANO_VISOR_LOG_BASE + PIANO_VISOR_LOG_SIZE - 0x1000ULL)
#define PIANO_VISOR_HANDOFF_MAGIC        0x444E41504F4E4950ULL  // "PIANOPAND"
#define PIANO_VISOR_SMMU_BASE            (PIANO_VISOR_HANDOFF_BASE - 0x2000ULL)
#define PIANO_VISOR_SMMU_MAGIC           0x554D4D53U            // "SMMU"
#define PIANO_VISOR_SMMU_MAX             128U

// ARM64 Linux/Android kernel Image magic at offset 0x38 ("ARMd") and FDT magic
#define PIANO_ARM64_KERNEL_MAGIC_OFFSET  0x38U
#define PIANO_ARM64_KERNEL_MAGIC         0x644D5241U
#define PIANO_FDT_MAGIC_BE               0xEDFE0DD0U

// ARM SMMUv2 register space ("SMMU" in MemoryMapLib)
#define PIANO_SMMU_MMIO                  0x15000000ULL
#define PIANO_SMMU_GR0_SCR0              0x000U
#define PIANO_SMMU_GR0_ID0               0x020U
#define PIANO_SMMU_GR0_ID1               0x024U
#define PIANO_SMMU_GR0_TLBIALLNSNH       0x068U
#define PIANO_SMMU_GR0_TLBGSYNC          0x070U
#define PIANO_SMMU_GR0_TLBGSTATUS        0x074U
#define PIANO_SMMU_GR0_SMR(n)            (0x800U + ((n) * 4U))
#define PIANO_SMMU_GR0_S2CR(n)           (0xC00U + ((n) * 4U))
#define PIANO_SMMU_GR1_CBAR(n)           ((n) * 4U)
#define PIANO_SMMU_GR1_CBA2R(n)          (0x800U + ((n) * 4U))
#define PIANO_SMMU_CB_SCTLR              0x000U
#define PIANO_SMMU_CB_TCR2               0x010U
#define PIANO_SMMU_CB_TTBR0              0x020U
#define PIANO_SMMU_CB_TTBR1              0x028U
#define PIANO_SMMU_CB_TCR                0x030U
#define PIANO_SMMU_CB_MAIR0              0x038U
#define PIANO_SMMU_CB_MAIR1              0x03CU

#define PIANO_SMMU_SMR_VALID             BIT31
#define PIANO_SMMU_SMR_ID_MASK           0x7FFFU
#define PIANO_SMMU_S2CR_TYPE_FAULT       (2U << 16)
#define PIANO_SMMU_TLBGSTATUS_GSACTIVE   BIT0

// QUP1 touch DMA Stream IDs (SM8750 piano):
// 0xB6 = GPI1 / QUP1 SE2 SPI touch DMA; 0xA3 = QUP1 alternate touch stream.
// Left active across Android handoff, these streams block keystore/ADSP init
// (documented in android_device_xiaomi_piano-uefi commit 79995a2).
#define PIANO_TOUCH_SMMU_SID_GPI1        0x00B6U
#define PIANO_TOUCH_SMMU_SID_QUP1_ALT    0x00A3U

// Optional protocol published by PianoProductCore so AndroidBoot.efi can
// cleanly retire UEFI touch (GPI1 + owned SMMU), Pogo keyboard, USB, and UFS
// while Boot Services are still active.
#define PIANO_ANDROID_QUIESCE_PROTOCOL_GUID   { 0x6B4C8D21, 0x9E5A, 0x4F30, { 0x8A, 0x17, 0xC3, 0x5E, 0x42, 0x91, 0xD0, 0x7B } }
#define PIANO_ANDROID_QUIESCE_PROTOCOL_REVISION  1U

typedef struct _PIANO_ANDROID_QUIESCE_PROTOCOL PIANO_ANDROID_QUIESCE_PROTOCOL;

typedef
EFI_STATUS
(EFIAPI *PIANO_ANDROID_PREPARE_FN)(
  IN PIANO_ANDROID_QUIESCE_PROTOCOL  *This
  );

struct _PIANO_ANDROID_QUIESCE_PROTOCOL {
  UINT32                    Revision;
  PIANO_ANDROID_PREPARE_FN  PrepareForAndroid;
};

#pragma pack(1)
typedef struct {
  UINT64  Magic;
  UINT64  Fdt;
} PIANO_SUNUEFI_BOOT_HANDOFF;

typedef struct {
  CHAR8   Magic[16];
  UINT32  Version;
  UINT32  HeaderBytes;
  UINT64  AppStart;
  UINT64  AppSpan;
  UINT64  ImageBase;
  UINT64  ImageBytes;
  UINT64  BootTarget;
} PIANO_SUNUEFI_EMBED_HANDOFF;

typedef struct {
  CHAR8   Magic[16];
  UINT32  Version;
  UINT32  HeaderBytes;
  UINT64  Base;
  UINT64  Entry;
  UINT64  Fdt;
  UINT64  ImageSize;
} PIANO_SUNUEFI_ANDROID_HANDOFF;
#pragma pack()

typedef struct {
  UINT64  Magic;
  UINT64  Base;
  UINT64  Entry;
  UINT64  Fdt;
  UINT64  ImageSize;
} PIANO_VISOR_HANDOFF;

typedef struct {
  UINT32  Magic;
  UINT32  NumSmrg;
  UINT32  NumCb;
  UINT32  Scr0;
  UINT32  Smr[PIANO_VISOR_SMMU_MAX];
  UINT32  S2cr[PIANO_VISOR_SMMU_MAX];
  UINT32  Cbar[PIANO_VISOR_SMMU_MAX];
  UINT32  Tcr[PIANO_VISOR_SMMU_MAX];
  UINT32  Tcr2[PIANO_VISOR_SMMU_MAX];
  UINT32  Sctlr[PIANO_VISOR_SMMU_MAX];
  UINT32  Mair0[PIANO_VISOR_SMMU_MAX];
  UINT32  Mair1[PIANO_VISOR_SMMU_MAX];
  UINT32  Cba2r[PIANO_VISOR_SMMU_MAX];
  UINT64  Ttbr0[PIANO_VISOR_SMMU_MAX];
  UINT64  Ttbr1[PIANO_VISOR_SMMU_MAX];
} PIANO_VISOR_SMMU_SNAPSHOT;

#endif
