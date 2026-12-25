// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "../../uefi/components/board-identity/PianoWifiAddress.c"
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#undef FDT_TAGSIZE
#include <libfdt.h>

STATIC UINT8 Tree[0x210000] __attribute__((aligned(8))),Before[sizeof(Tree)];
STATIC CONST CHAR8 *FileText="wlan0=4C1122AABB55\n";
STATIC EFI_STATUS FileStatus=EFI_SUCCESS;
STATIC UINTN Reads;
STATIC CONST UINT8 Factory[6]={0x4c,0x11,0x22,0xaa,0xbb,0x55};
STATIC CONST UINT8 Existing[6]={0x4c,0x99,0x88,0x77,0x66,0x55};

INTN EFIAPI CompareMem(CONST VOID *A,CONST VOID *B,UINTN Bytes){return memcmp(A,B,Bytes);}
EFI_STATUS PianoReadFactoryFile(CHAR16 *Path,VOID *Data,UINTN Size){
  STATIC CONST CHAR16 Expected[]=L"\\wlan\\wlan_mac.bin";
  assert(!memcmp(Path,Expected,sizeof(Expected))&&Size==19);
  ++Reads;
  if(FileStatus==EFI_SUCCESS)memcpy(Data,FileText,Size);
  return FileStatus;
}

STATIC int Wifi(CONST CHAR8 *Name){
  int Node=fdt_add_subnode(Tree,0,Name);assert(Node>=0);
  assert(!fdt_setprop_string(Tree,Node,"compatible","pci17cb,110e"));
  return Node;
}

int main(int Argc,char **Argv){
  assert(Argc==2);int Case=atoi(Argv[1]);
  STATIC CONST CHAR8 *Bad[]={
    "wlan1=4C1122AABB55\n", // Another interface.
    "wlan0=4C1122AABB5G\n", // Not hexadecimal.
    "wlan0=4C1122AABB556", // No newline.
    "wlan0=000000000000\n", // Zero.
    "wlan0=FFFFFFFFFFFF\n", // Broadcast.
    "wlan0=4D1122AABB55\n", // Multicast.
    "wlan0=4E1122AABB55\n", // Locally administered.
  };
  BOOLEAN Invalid=Case>=1&&Case<=7;
  if(Invalid)FileText=Bad[Case-1];
  if(Case==8)FileStatus=EFI_NOT_FOUND;
  if(Case==9)FileText="wlan0=4c1122aabb55\n";
  assert(!fdt_create_empty_tree(Tree,sizeof(Tree)));
  assert(!fdt_setprop_string(Tree,0,"compatible",Case==10?"qcom,sm8750-mtp":"xiaomi,piano"));
  if(Case!=11){
    int Node=Wifi("wifi");
    if(Case==12)assert(!fdt_setprop(Tree,Node,"local-mac-address",Existing,sizeof(Existing)));
    if(Case==13)assert(!fdt_setprop(Tree,Node,"mac-address",Existing,sizeof(Existing)));
    if(Case==14)Wifi("wifi2");
  }
  EFI_STATUS Status=PianoWifiAddressInitialize();
  assert(PianoWifiAddressInitialize()==Status&&Reads==1);
  assert(Status==(Case==8?EFI_NOT_FOUND:Invalid?EFI_COMPROMISED_DATA:EFI_SUCCESS));
  UINTN Capacity=sizeof(Tree);
  if(Case==15||Case==16){
    // No room at all, then room for the property name but not its value.
    assert(!fdt_pack(Tree));
    if(Case==16)assert(!fdt_open_into(Tree,Tree,fdt_totalsize(Tree)+20));
    Capacity=fdt_totalsize(Tree);
  }
  BOOLEAN Raw=Case==17||Case==18;
  BOOLEAN ExactFit=Case==17||Case==19;
  UINTN Limit=Raw?SIZE_2MB:PIANO_WIFI_EFI_DTB_LIMIT;
  UINTN ExpectedLimit=Raw?SIZE_2MB:SIZE_2MB-4096;
  if(Case>=17){
    // Leave exactly 38 bytes for the property and its name, then one byte
    // less. Only EFI needs another 4 KiB after the firmware packs the DTB.
    UINTN End=ExpectedLimit-(ExactFit?38:37);
    CONST CHAR8 *Name=ExactFit?"filler":"padding";
    VOID *Data;
    assert(!fdt_pack(Tree));
    int Fill=(int)(End-fdt_totalsize(Tree)-sizeof(struct fdt_property)-strlen(Name)-1);
    assert(!fdt_open_into(Tree,Tree,sizeof(Tree)));
    assert(!fdt_setprop_placeholder(Tree,0,Name,Fill,&Data));
    assert(fdt_off_dt_strings(Tree)+fdt_size_dt_strings(Tree)==End);
  }
  memcpy(Before,Tree,sizeof(Tree));
  PianoWifiAddressApplyDtb(Tree,Capacity,Limit);
  if(Case==16){
    assert(!memcmp(Tree,Before,sizeof(struct fdt_header)));
    assert(!fdt_check_full(Tree,Capacity));
    assert(!fdt_getprop(Tree,fdt_path_offset(Tree,"/wifi"),"local-mac-address",NULL));
    return 0;
  }
  if(Case&&Case!=9&&!ExactFit){
    assert(!memcmp(Tree,Before,sizeof(Tree)));
    return 0;
  }
  int Bytes;
  CONST UINT8 *Address=fdt_getprop(Tree,fdt_path_offset(Tree,"/wifi"),"local-mac-address",&Bytes);
  assert(Address&&Bytes==6&&!memcmp(Address,Factory,6));
  memcpy(Before,Tree,sizeof(Tree));
  PianoWifiAddressApplyDtb(Tree,Capacity,Limit);
  assert(!memcmp(Tree,Before,sizeof(Tree)));
  if(ExactFit)assert(!fdt_pack(Tree)&&fdt_totalsize(Tree)==ExpectedLimit);
  return 0;
}
