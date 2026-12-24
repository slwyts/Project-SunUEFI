// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "PianoWifiAddress.h"
#include "PianoFactoryNvmem.h"
#include <Library/BaseMemoryLib.h>
#include <Library/DebugLib.h>
#include <Library/FdtLib.h>

STATIC UINT8 mAddress[6];
STATIC EFI_STATUS mStatus=EFI_NOT_STARTED;

STATIC INT32 HexDigit(CHAR8 C) {
  if(C>='0'&&C<='9')return C-'0';
  if(C>='A'&&C<='F')return C-'A'+10;
  if(C>='a'&&C<='f')return C-'a'+10;
  return -1;
}

// The factory writes "wlan0=" followed by twelve hexadecimal digits and a newline.
STATIC EFI_STATUS Parse(CONST CHAR8 Text[19],UINT8 Address[6]) {
  if(CompareMem(Text,"wlan0=",6)||Text[18]!='\n')return EFI_COMPROMISED_DATA;
  UINT8 Any=0;
  for(UINTN I=0;I<6;++I){
    INT32 High=HexDigit(Text[6+I*2]),Low=HexDigit(Text[7+I*2]);
    if(High<0||Low<0)return EFI_COMPROMISED_DATA;
    Address[I]=(UINT8)(High<<4|Low);
    Any|=Address[I];
  }
  // Refuse multicast, broadcast, zero and locally administered addresses.
  return Any&&!(Address[0]&3)?EFI_SUCCESS:EFI_COMPROMISED_DATA;
}

EFI_STATUS PianoWifiAddressInitialize(VOID) {
  if(mStatus!=EFI_NOT_STARTED)return mStatus;
  CHAR8 Text[19];
  mStatus=PianoReadFactoryFile(L"\\wlan\\wlan_mac.bin",Text,sizeof(Text));
  if(mStatus==EFI_SUCCESS)mStatus=Parse(Text,mAddress);
  DEBUG((DEBUG_INFO,"PIANO_WIFI_ADDRESS source=persist/wlan/wlan_mac.bin status=%r\n",mStatus));
  return mStatus;
}

VOID PianoWifiAddressApplyDtb(VOID *Tree,UINTN Capacity) {
  if(mStatus!=EFI_SUCCESS||!Tree||Capacity<40||Capacity>0x210000||FdtCheckHeader(Tree)||
     FdtTotalSize(Tree)>Capacity||FdtNodeOffsetByCompatible(Tree,-1,"xiaomi,piano")!=0)return;
  STATIC CONST CHAR8 Compatible[]="pci17cb,110e";
  INT32 Node=FdtNodeOffsetByCompatible(Tree,-1,Compatible);
  if(Node<0||FdtNodeOffsetByCompatible(Tree,Node,Compatible)!=-FDT_ERR_NOTFOUND||
     FdtGetProp(Tree,Node,"mac-address",NULL)||FdtGetProp(Tree,Node,"local-mac-address",NULL))return;
  // The memory check refuses a packed tree above 2 MiB, even when the buffer is larger.
  // Without enough space in the buffer, libfdt drops the new property and keeps the tree valid.
  STATIC CONST CHAR8 Name[]="local-mac-address";
  UINT64 Bytes=(UINT64)FdtOffsetDtStrings(Tree)+FdtSizeDtStrings(Tree)+
    sizeof(FDT_PROPERTY)+ALIGN_VALUE(sizeof(mAddress),4)+sizeof(Name);
  INT32 Result=Bytes>0x200000?-FDT_ERR_NOSPACE:FdtSetProp(Tree,Node,Name,mAddress,sizeof(mAddress));
  DEBUG((DEBUG_INFO,"PIANO_WIFI_DTB fdt_status=%d\n",Result));
}
