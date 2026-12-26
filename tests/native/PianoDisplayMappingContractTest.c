// SPDX-License-Identifier: BSD-2-Clause-Patent
// Real Mu MemoryPeim/AddHob and actual ArmMmu attribute conversion; no target.
#include "PianoCmaHobTest.c"
#include <AArch64/AArch64.h>
#include <AArch64/AArch64Mmu.h>
#include <PiDxe.h>
#define GetMemoryMap ProductGetMemoryMap
#define gMemoryDescriptor ProductDescriptors
#include "../../uefi/components/product-support/Library/MemoryMapLib/MemoryMapLib.c"
#undef GetMemoryMap
#undef gMemoryDescriptor
UINTN ArmReadCurrentEL(VOID){return AARCH64_EL1;}
UINTN ArmReadHcr(VOID){return 0;}
#include "PianoDisplayActualArmMmu.h"
typedef struct {
  UINT64 Attribute, Capability;
  BOOLEAN Memory;
} GCD_ATTRIBUTE_CONVERSION_ENTRY;
#include "PianoDisplayActualGcd.h"

static EFI_GCD_MEMORY_TYPE ActualHobMmioType(EFI_RESOURCE_TYPE Type) {
  EFI_GCD_MEMORY_TYPE GcdMemoryType = EfiGcdMemoryTypeNonExistent;
  switch (Type) {
#include "PianoDisplayMmioCase.inc"
    default:
      break;
  }
  return GcdMemoryType;
}
static CONST UINT64 bases[]={0x100000,0xae00000,0xaf00000,0xaf27000};
static CONST UINT64 lengths[]={0x1f5000,0x94000,0x20000,0x3000};
static VOID CheckHobs(VOID){
  UINTN resources[4]={0},allocations[4]={0};EFI_PEI_HOB_POINTERS H;H.Raw=hob_list;
  while(!END_OF_HOB_LIST(H)){
    for(UINTN I=0;I<4;++I){
      if(GET_HOB_TYPE(H)==EFI_HOB_TYPE_RESOURCE_DESCRIPTOR&&H.ResourceDescriptor->PhysicalStart==bases[I]){
        assert(H.ResourceDescriptor->ResourceLength==lengths[I]&&H.ResourceDescriptor->ResourceType==EFI_RESOURCE_MEMORY_MAPPED_IO&&
          H.ResourceDescriptor->ResourceAttribute==EFI_RESOURCE_ATTRIBUTE_UNCACHEABLE);
        assert(ActualHobMmioType(H.ResourceDescriptor->ResourceType)==EfiGcdMemoryTypeMemoryMappedIo);
        assert(CoreConvertResourceDescriptorHobAttributesToCapabilities(EfiGcdMemoryTypeMemoryMappedIo,H.ResourceDescriptor->ResourceAttribute)==EFI_MEMORY_UC);++resources[I];
      }
      if(GET_HOB_TYPE(H)==EFI_HOB_TYPE_MEMORY_ALLOCATION&&H.MemoryAllocation->AllocDescriptor.MemoryBaseAddress==bases[I])++allocations[I];
    }
    H.Raw=GET_NEXT_HOB(H);
  }
  for(UINTN I=0;I<4;++I)assert(resources[I]==1&&!allocations[I]);
}
int main(VOID){
  assert(AddDev==2&&MMAP_IO==1&&EfiMemoryMappedIO==11&&EFI_RESOURCE_ATTRIBUTE_UNCACHEABLE==0x400&&ARM_MEMORY_REGION_ATTRIBUTE_DEVICE==6);
  EFI_MEMORY_REGION_DESCRIPTOR *Product;UINT8 C;
  const UINT8 N=49;
  ProductGetMemoryMap(&Product,&C);
  assert(C==N+ARRAY_SIZE(bases));
  for(UINTN I=0;I<4;++I){EFI_MEMORY_REGION_DESCRIPTOR *R=&Product[N+I];
    assert(R->Address==bases[I]&&R->Length==lengths[I]&&R->HobOption==AddDev&&R->ResourceType==MMAP_IO&&
      R->ResourceAttribute==EFI_RESOURCE_ATTRIBUTE_UNCACHEABLE&&R->MemoryType==EfiMemoryMappedIO&&R->ArmAttributes==ARM_MEMORY_REGION_ATTRIBUTE_DEVICE);
  }
  setup();memcpy(rows,Product,C*sizeof(*rows));count=C;
  assert(MemoryPeim(0,0)==EFI_SUCCESS&&mmu_calls==1);CheckHobs();
  for(UINTN I=0;I<4;++I){CONST ARM_MEMORY_REGION_DESCRIPTOR *M=mapped_at(bases[I]);
    assert(M&&M->PhysicalBase==M->VirtualBase&&M->Length==lengths[I]&&M->Attributes==ARM_MEMORY_REGION_ATTRIBUTE_DEVICE);
    UINT64 Attr=ArmMemoryAttributeToPageAttribute(M->Attributes);
    assert(Attr==(TT_ATTR_INDX_DEVICE_MEMORY|TT_UXN_MASK|TT_PXN_MASK));
    assert(PageAttributeToGcdAttribute(Attr|TT_AF)==(EFI_MEMORY_UC|EFI_MEMORY_XP));
    assert((Attr&TT_ATTR_INDX_MASK)==TT_ATTR_INDX_DEVICE_MEMORY&&!(Attr&TT_AP_NO_RO));
  }
  for(UINTN I=0;I<N;++I){if(Product[I].HobOption==HobOnlyNoCacheSetting)continue;
    CONST ARM_MEMORY_REGION_DESCRIPTOR *M=mapped_at(Product[I].Address);
    assert(M&&M->Length==Product[I].Length&&M->Attributes==Product[I].ArmAttributes);
  }
  assert(mapped_at(0xfc800000)->Attributes==ARM_MEMORY_REGION_ATTRIBUTE_WRITE_THROUGH);
  // No new System RAM, Conventional allocation or high-DRAM descriptor exists.
  for(UINTN I=N;I<C;++I)assert(Product[I].ResourceType!=EFI_RESOURCE_SYSTEM_MEMORY&&Product[I].MemoryType!=EfiConventionalMemory&&Product[I].Address<0x80000000);
  puts("Actual Mu MemoryPeim+HobLib and actual ArmMmu DEVICE helper: 53 product regions; four MMIO UC resource HOBs, no allocation HOB, identity DEVICE/XN inputs, EL1 PXN/UXN passed; live GCD/AT/registers unverified");return 0;
}
