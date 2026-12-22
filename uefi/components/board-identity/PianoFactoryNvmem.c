// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "PianoFactoryNvmem.h"
#include <Guid/FileInfo.h>
#include <Protocol/PartitionInfo.h>
#include <Protocol/SimpleFileSystem.h>
#include <Library/BaseLib.h>
#include <Library/BaseMemoryLib.h>
#include <Library/CacheMaintenanceLib.h>
#include <Library/DebugLib.h>
#include <Library/FdtLib.h>
#include <Library/MemoryAllocationLib.h>
#include <Library/PrintLib.h>
#include <Library/UefiBootServicesTableLib.h>

EFI_STATUS PianoReadFactoryFile(CHAR16 *Path,VOID *Data,UINTN Size) {
  EFI_HANDLE *Handles=NULL;
  EFI_SIMPLE_FILE_SYSTEM_PROTOCOL *Filesystem=NULL;
  UINTN Count=0,Matches=0;
  EFI_STATUS Status=gBS->LocateHandleBuffer(ByProtocol,&gEfiSimpleFileSystemProtocolGuid,NULL,&Count,&Handles);
  if(Status!=EFI_SUCCESS)return Status;
  for(UINTN I=0;I<Count;++I){
    EFI_PARTITION_INFO_PROTOCOL *Partition=NULL;
    if(gBS->HandleProtocol(Handles[I],&gEfiPartitionInfoProtocolGuid,(VOID **)&Partition)!=EFI_SUCCESS||
       !Partition||Partition->Type!=PARTITION_TYPE_GPT||
       StrnCmp(Partition->Info.Gpt.PartitionName,L"persist",36))continue;
    EFI_SIMPLE_FILE_SYSTEM_PROTOCOL *Candidate=NULL;
    if(gBS->HandleProtocol(Handles[I],&gEfiSimpleFileSystemProtocolGuid,(VOID **)&Candidate)==EFI_SUCCESS&&Candidate){
      Filesystem=Candidate;++Matches;
    }
  }
  FreePool(Handles);
  if(Matches!=1)return Matches?EFI_COMPROMISED_DATA:EFI_NOT_FOUND;

  EFI_FILE_PROTOCOL *Root=NULL,*File=NULL;
  Status=Filesystem->OpenVolume(Filesystem,&Root);
  if(Status!=EFI_SUCCESS)return Status;
  Status=Root->Open(Root,&File,Path,EFI_FILE_MODE_READ,0);
  EFI_STATUS Closed=Root->Close(Root);
  if(Status==EFI_SUCCESS)Status=Closed;
  if(Status!=EFI_SUCCESS){if(File)File->Close(File);return Status;}

  UINT64 InfoStorage[(SIZE_OF_EFI_FILE_INFO+128+7)/8];
  UINTN Bytes=sizeof(InfoStorage);
  Status=File->GetInfo(File,&gEfiFileInfoGuid,&Bytes,InfoStorage);
  if(Status==EFI_SUCCESS){
    EFI_FILE_INFO *Info=(VOID *)InfoStorage;
    if((Info->Attribute&EFI_FILE_DIRECTORY)||Info->FileSize!=Size)Status=EFI_VOLUME_CORRUPTED;
  }
  if(Status==EFI_SUCCESS){
    Bytes=Size;
    Status=File->Read(File,&Bytes,Data);
    if(Status==EFI_SUCCESS&&Bytes!=Size)Status=EFI_COMPROMISED_DATA;
  }
  Closed=File->Close(File);
  return Status==EFI_SUCCESS?Closed:Status;
}

EFI_STATUS PianoReserveFactoryCell(PIANO_FACTORY_CELL *Cell,CONST VOID *Data) {
  if(!Cell->Size||Cell->Size>EFI_PAGE_SIZE)return EFI_BAD_BUFFER_SIZE;
  EFI_STATUS Status=gBS->AllocatePages(AllocateAnyPages,EfiReservedMemoryType,1,&Cell->Page);
  if(Status!=EFI_SUCCESS)return Status;
  VOID *Page=(VOID *)(UINTN)Cell->Page;
  ZeroMem(Page,EFI_PAGE_SIZE);
  CopyMem(Page,Data,Cell->Size);
  WriteBackDataCacheRange(Page,EFI_PAGE_SIZE);
  return EFI_SUCCESS;
}

STATIC INT32 Put32(VOID *Tree,INT32 Node,CONST CHAR8 *Name,UINT32 Value) {
  Value=SwapBytes32(Value);
  return FdtSetProp(Tree,Node,Name,&Value,sizeof(Value));
}

STATIC BOOLEAN TwoCells(CONST VOID *Tree,INT32 Node,CONST CHAR8 *Name) {
  INT32 Bytes=0;
  CONST UINT32 *Value=FdtGetProp(Tree,Node,Name,&Bytes);
  return Value&&Bytes==sizeof(*Value)&&Fdt32ToCpu(*Value)==2;
}

EFI_STATUS PianoAddFactoryCell(VOID *Tree,CONST PIANO_FACTORY_CELL *Data) {
  INT32 Target=FdtNodeOffsetByCompatible(Tree,-1,Data->Consumer);
  if(Target<0)return Target==-FDT_ERR_NOTFOUND?EFI_NOT_FOUND:EFI_COMPROMISED_DATA;
  if(FdtNodeOffsetByCompatible(Tree,Target,Data->Consumer)!=-FDT_ERR_NOTFOUND)return EFI_COMPROMISED_DATA;
  if(FdtGetProp(Tree,Target,"nvmem-cells",NULL)||FdtGetProp(Tree,Target,"nvmem-cell-names",NULL))
    return EFI_ALREADY_STARTED;

  INT32 Reserved=FdtPathOffset(Tree,"/reserved-memory");
  if(Reserved<0||!TwoCells(Tree,Reserved,"#address-cells")||!TwoCells(Tree,Reserved,"#size-cells"))return EFI_COMPROMISED_DATA;
  UINT32 Phandle=0;
  if(FdtFindMaxPhandle(Tree,&Phandle)||Phandle>=MAX_UINT32-1)return EFI_COMPROMISED_DATA;
  ++Phandle;

  CHAR8 Name[48];
  AsciiSPrint(Name,sizeof(Name),"nvram@%lx",Data->Page);
  for(UINTN I=0;Name[I];++I)if(Name[I]>='A'&&Name[I]<='F')Name[I]+='a'-'A';
  if(FdtSubnodeOffset(Tree,Reserved,Name)!=-FDT_ERR_NOTFOUND)return EFI_COMPROMISED_DATA;
  INT32 Node=FdtAddSubnode(Tree,Reserved,Name);
  if(Node<0)return Node==-FDT_ERR_NOSPACE?EFI_BUFFER_TOO_SMALL:EFI_COMPROMISED_DATA;
  UINT64 Reg[2]={SwapBytes64(Data->Page),SwapBytes64(EFI_PAGE_SIZE)};
  if(FdtSetProp(Tree,Node,"compatible",Data->Provider,Data->ProviderBytes)||
     FdtSetProp(Tree,Node,"reg",Reg,sizeof(Reg))||FdtSetProp(Tree,Node,"no-map",NULL,0)||
     FdtSetProp(Tree,Node,"read-only",NULL,0))return EFI_BUFFER_TOO_SMALL;
  INT32 Layout=FdtAddSubnode(Tree,Node,"nvmem-layout");
  if(Layout<0||FdtSetProp(Tree,Layout,"compatible","fixed-layout",13)||
     Put32(Tree,Layout,"#address-cells",1)||Put32(Tree,Layout,"#size-cells",1))return EFI_BUFFER_TOO_SMALL;
  INT32 Cell=FdtAddSubnode(Tree,Layout,Data->Node);
  if(Cell<0)return EFI_BUFFER_TOO_SMALL;
  UINT32 CellReg[2]={0,SwapBytes32(Data->Size)};
  if(FdtSetProp(Tree,Cell,"reg",CellReg,sizeof(CellReg))||Put32(Tree,Cell,"phandle",Phandle))return EFI_BUFFER_TOO_SMALL;

  // Adding the provider can move the consumer node.
  Target=FdtNodeOffsetByCompatible(Tree,-1,Data->Consumer);
  if(Target<0)return EFI_COMPROMISED_DATA;
  if(Put32(Tree,Target,"nvmem-cells",Phandle)||FdtSetPropString(Tree,Target,"nvmem-cell-names",Data->Name))
    return EFI_BUFFER_TOO_SMALL;
  return EFI_SUCCESS;
}
