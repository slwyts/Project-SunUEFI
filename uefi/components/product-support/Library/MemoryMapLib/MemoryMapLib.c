// SPDX-License-Identifier: BSD-2-Clause-Patent
#include <Library/MemoryMapLib.h>

// Piano XBL regions with the firmware heap split around ADSP and HW fence RAM.
// SEC keeps this map if it cannot validate the additional RAM reported by ABL.
STATIC EFI_MEMORY_REGION_DESCRIPTOR gMemoryDescriptor[] = {
  {"RSRV0", 0x81960000, 0xA0000, AddMem, 0, 0x703C07, 0, WRITE_BACK_XN},
  {"XBL_DT", 0x81A00000, 0x40000, AddMem, 5, 0x703C07, 0, WRITE_BACK_XN},
  {"AOP", 0x81C00000, 0xA0000, AddMem, 5, 0x400, 0, UNCACHED_UNBUFFERED_XN},
  {"UEFI_Log", 0x81CE4000, 0x10000, AddMem, 5, 0x400, 0, UNCACHED_UNBUFFERED_XN},
  {"SMEM", 0x81D00000, 0x200000, AddMem, 5, 0x400, 0, UNCACHED_UNBUFFERED_XN},
  {"PDP_NS", 0x81F00000, 0x100000, AddMem, 5, 0x400, 0, NS_DEVICE},
  {"PvmFw", 0x824A0000, 0x100000, AddMem, 0, 0x703C07, 0, WRITE_BACK_XN},
  {"PIL_Reserved", 0x89E00000, 0x19700000, AddMem, 5, 0x400, 0, UNCACHED_UNBUFFERED_XN},
  {"Global_SYNC", 0x82600000, 0x100000, AddMem, 5, 0x400, 0, UNCACHED_UNBUFFERED_XN},
  {"Piano_Ramoops", 0xA3500000, 0x400000, AddMem, 5, 0x703C07, 0, UNCACHED_UNBUFFERED_XN},
  {"Display_Demura_Tail", 0xA3900000, 0x2880000, AddMem, 5, 0x703C07, 0, WRITE_THROUGH_XN},
  {"FD_Reserved", 0xA7000000, 0x100000, AddMem, SYS_MEM, SYS_MEM_CAP, BsData, WRITE_BACK},
  {"UEFI_FD", 0xA7100000, 0x300000, AddMem, 0, 0x703C07, 4, WRITE_BACK},
  {"UEFI_FD_Reserved", 0xA7400000, 0x200000, AddMem, 0, 0x703C07, 4, WRITE_BACK},
  {"CPU_Vectors", 0xA7600000, 0x1000, AddMem, 0, 0x703C07, 4, WRITE_BACK},
  {"Info_Blk", 0xA7601000, 0x1000, AddMem, 0, 0x703C07, 6, WRITE_BACK_XN},
  {"MMU_PageTables", 0xA7602000, 0x3000, AddMem, 0, 0x703C07, 4, WRITE_BACK_XN},
  {"Log_Buffer", 0xA7605000, 0x8000, AddMem, 0, 0x703C07, 6, WRITE_BACK_XN},
  {"UEFI_Stack", 0xA760D000, 0x40000, AddMem, 0, 0x703C07, 4, WRITE_BACK_XN},
  {"SEC_Heap", 0xA764D000, 0x8C000, AddMem, 0, 0x703C07, 4, WRITE_BACK_XN},
  {"Sched_Heap", 0xA76D9000, 0x400000, AddMem, 0, 0x703C07, 4, WRITE_BACK_XN},
  {"FV_Region", 0xA7AD9000, 0x400000, AddMem, 0, 0x703C07, 4, WRITE_BACK_XN},
  {"UEFI_RESV", 0xA7ED9000, 0x126000, AddMem, 0, 0x703C07, 4, WRITE_BACK_XN},
  {"BootHandoff", 0xA7FFF000, 0x1000, AddMem, 0, 0x703C07, 4, WRITE_BACK_XN},
  {"Kernel", 0xA8000000, 0x10000000, AddMem, 0, 0x703C07, 0, WRITE_BACK_XN},
  {"XBL_Ramdump", 0xB8000000, 0x1C0000, AddMem, 5, 0x400, 0, UNCACHED_UNBUFFERED_XN},
  {"DBI_Dump", 0xB81C0000, 0x5770000, NoHob, 1, 0x2, 0, UNCACHED_UNBUFFERED_XN},
  {"Piano_ADSP_Heap_Conflict", 0xBD930000, 0x50000, HobOnlyNoCacheSetting, 5, 0x703C07, 0, WRITE_BACK_XN},
  {"DXE_Heap", 0xBD980000, 0x174A3000, AddMem, 0, 0x703C07, 7, WRITE_BACK_XN},
  {"Piano_HWFence_Reserved", 0xD4E23000, 0x2DD000, HobOnlyNoCacheSetting, 5, 0x703C07, 0, WRITE_BACK_XN},
  {"DXE_Heap_Upper", 0xD5100000, 0x2F00000, AddMem, 0, 0x703C07, 7, WRITE_BACK_XN},
  {"Display_Reserved", 0xFC800000, 0x2B00000, AddMem, 5, 0x703C07, 0, WRITE_THROUGH_XN},
  {"IMEM_Base", 0x14680000, 0x2A000, NoHob, 1, 0x2, 7, NS_DEVICE},
  {"IMEM_Cookie_Base", 0x146AA000, 0x16000, AddDev, 1, 0x2, 7, NS_DEVICE},
  {"IPC_ROUTER_TOP", 0x400000, 0x100000, AddDev, 1, 0x400, 11, NS_DEVICE},
  {"SECURITY_CONTROL", 0x780000, 0x7000, AddDev, 1, 0x400, 11, NS_DEVICE},
  {"QUP", 0x800000, 0x300000, AddDev, 1, 0x400, 11, NS_DEVICE},
  {"PRNG_CFG_PRNG", 0x10C0000, 0xC000, AddDev, 1, 0x400, 11, NS_DEVICE},
  {"UFS_HCI", 0x1D84000, 0x3000, AddDev, 1, 0x400, 11, NS_DEVICE},
  {"Piano_USB2_PHY", 0x88E3000, 0x1000, AddDev, 1, 0x400, 11, NS_DEVICE},
  {"Piano_USB3_PHY", 0x88E8000, 0x3000, AddDev, 1, 0x400, 11, NS_DEVICE},
  {"CRYPTO0_CRYPTO", 0x1DC0000, 0x40000, AddDev, 1, 0x400, 11, NS_DEVICE},
  {"CLK_TCSR_TCSR_REGS", 0x1F00000, 0x100000, AddDev, 1, 0x400, 11, NS_DEVICE},
  {"PERIPH_SS", 0x8800000, 0x100000, AddDev, 1, 0x400, 11, NS_DEVICE},
  {"USB", 0xA600000, 0x200000, AddDev, 1, 0x400, 11, NS_DEVICE},
  {"AOSS", 0xB000000, 0x4000000, AddDev, 1, 0x400, 11, NS_DEVICE},
  {"TLMM", 0xF000000, 0x1000000, AddDev, 1, 0x400, 11, NS_DEVICE},
  {"SMMU", 0x15000000, 0x200000, AddDev, 1, 0x400, 11, NS_DEVICE},
  {"APSS_HM", 0x16000000, 0x6000000, AddDev, 1, 0x400, 11, NS_DEVICE},
  // Display MMIO must remain device memory regardless of the RAM layout.
  {"Piano_Display_GCC", 0x100000, 0x1F5000, AddDev, MMAP_IO, EFI_RESOURCE_ATTRIBUTE_UNCACHEABLE, EfiMemoryMappedIO, ARM_MEMORY_REGION_ATTRIBUTE_DEVICE},
  {"Piano_Display_DPU", 0xAE00000, 0x94000, AddDev, MMAP_IO, EFI_RESOURCE_ATTRIBUTE_UNCACHEABLE, EfiMemoryMappedIO, ARM_MEMORY_REGION_ATTRIBUTE_DEVICE},
  {"Piano_Display_DISPCC", 0xAF00000, 0x20000, AddDev, MMAP_IO, EFI_RESOURCE_ATTRIBUTE_UNCACHEABLE, EfiMemoryMappedIO, ARM_MEMORY_REGION_ATTRIBUTE_DEVICE},
  {"Piano_Display_CESTA", 0xAF27000, 0x3000, AddDev, MMAP_IO, EFI_RESOURCE_ATTRIBUTE_UNCACHEABLE, EfiMemoryMappedIO, ARM_MEMORY_REGION_ATTRIBUTE_DEVICE},
};

STATIC EFI_MEMORY_REGION_DESCRIPTOR *mPianoSelectedMap;
STATIC UINT8                         mPianoSelectedCount;

EFI_STATUS
PianoProductSelectMemoryMap (
  IN EFI_MEMORY_REGION_DESCRIPTOR *Map,
  IN UINT8                         Count
  )
{
  if (mPianoSelectedMap != NULL || Map == NULL || Count == 0 ||
      Count >= MAX_ARM_MEMORY_REGION_DESCRIPTOR_COUNT) {
    return EFI_NOT_READY;
  }

  mPianoSelectedMap = Map;
  mPianoSelectedCount = Count;
  return EFI_SUCCESS;
}

VOID
GetMemoryMap (
  OUT EFI_MEMORY_REGION_DESCRIPTOR **Map,
  OUT UINT8                         *Count
  )
{
  *Map = mPianoSelectedMap != NULL ? mPianoSelectedMap : gMemoryDescriptor;
  *Count = mPianoSelectedMap != NULL ? mPianoSelectedCount : ARRAY_SIZE (gMemoryDescriptor);
}
