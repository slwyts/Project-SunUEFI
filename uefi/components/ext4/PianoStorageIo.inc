// SPDX-License-Identifier: BSD-2-Clause-Patent
// Included by the sole UFS owner; no second SMMU domain or DMA allocation.
#include <Protocol/PianoRawPartitionWrite.h>
#include "PianoUsbTypec.h"
STATIC PIANO_STORAGE_PARTITION mFilePartitions[3];
STATIC EFI_GUID mRawPartitionWriteGuid=PIANO_RAW_PARTITION_WRITE_GUID;
EFI_STATUS PianoStorageOpenPersist(EFI_HANDLE Handle, PIANO_STORAGE_PARTITION *P) {
  EFI_PARTITION_INFO_PROTOCOL *Info=NULL;
  EFI_STATUS Status=gBS->HandleProtocol(Handle,&gEfiPartitionInfoProtocolGuid,(VOID **)&Info);
  if(Status!=EFI_SUCCESS || !Info || Info->Type!=PARTITION_TYPE_GPT)return EFI_ACCESS_DENIED;

  CONST EFI_PARTITION_ENTRY *Gpt=&Info->Info.Gpt;
  if(StrnCmp(Gpt->PartitionName,L"persist",ARRAY_SIZE(Gpt->PartitionName)))return EFI_WRITE_PROTECTED;
  Status=PianoStorageOpen(L"persist",P);
  if(Status!=EFI_SUCCESS)return Status;
  if(!CompareGuid(&P->PartitionGuid,&Gpt->UniquePartitionGUID) ||
     P->First!=Gpt->StartingLBA || Gpt->EndingLBA<Gpt->StartingLBA ||
     P->Blocks-1!=Gpt->EndingLBA-Gpt->StartingLBA)return EFI_MEDIA_CHANGED;
  return EFI_SUCCESS;
}
STATIC EFI_STATUS FindFilesystem(EFI_HANDLE Partition,EFI_SIMPLE_FILE_SYSTEM_PROTOCOL **Filesystem){
  *Filesystem=NULL;
  if(mExitRetained)return EFI_ABORTED;
  EFI_STATUS S=gBS->HandleProtocol(Partition,&gEfiSimpleFileSystemProtocolGuid,(VOID **)Filesystem);
  if(mExitRetained)return EFI_ABORTED;
  if(S==EFI_UNSUPPORTED)return EFI_SUCCESS;
  if(S==EFI_SUCCESS)return *Filesystem?EFI_SUCCESS:EFI_COMPROMISED_DATA;
  return EFI_ERROR(S)?S:EFI_DEVICE_ERROR;
}
STATIC EFI_STATUS FindDiskIoDriver(EFI_HANDLE Partition,EFI_HANDLE *Driver){
  *Driver=NULL;
  EFI_OPEN_PROTOCOL_INFORMATION_ENTRY *Info=NULL;
  UINTN Count=0;
  EFI_STATUS S=gBS->OpenProtocolInformation(Partition,&gEfiDiskIoProtocolGuid,&Info,&Count);
  if(mExitRetained)return EFI_ABORTED;
  if(S==EFI_NOT_FOUND && !Info && !Count)return EFI_SUCCESS;
  if(S!=EFI_SUCCESS && !EFI_ERROR(S))S=EFI_DEVICE_ERROR;
  if(S==EFI_SUCCESS && ((Count&&!Info) || Count>MAX_UINTN/sizeof(*Info)))S=EFI_COMPROMISED_DATA;
  for(UINTN I=0;S==EFI_SUCCESS && I<Count;++I){
    if(!(Info[I].Attributes&EFI_OPEN_PROTOCOL_BY_DRIVER))continue;
    // A DiskIo instance can only be opened by one managing driver.
    if(*Driver || !Info[I].AgentHandle || Info[I].ControllerHandle!=Partition){
      S=EFI_COMPROMISED_DATA;
      break;
    }
    *Driver=Info[I].AgentHandle;
  }
  if(Info)gBS->FreePool(Info);
  return mExitRetained?EFI_ABORTED:S;
}
EFI_STATUS PianoStorageCheckFilesystemClosed(EFI_HANDLE Partition){
  if(!Partition)return EFI_INVALID_PARAMETER;
  EFI_SIMPLE_FILE_SYSTEM_PROTOCOL *Filesystem;
  EFI_STATUS S=FindFilesystem(Partition,&Filesystem);
  if(S!=EFI_SUCCESS)return S;
  if(Filesystem)return EFI_ACCESS_DENIED;
  // A filesystem that failed partway through mount can still hold DiskIo.
  EFI_HANDLE Driver;
  S=FindDiskIoDriver(Partition,&Driver);
  return S==EFI_SUCCESS && Driver?EFI_ACCESS_DENIED:S;
}
STATIC EFI_STATUS CloseFilesystem(EFI_HANDLE Partition,BOOLEAN PreparingRawWrite){
  EFI_SIMPLE_FILE_SYSTEM_PROTOCOL *Filesystem;
  EFI_STATUS S=FindFilesystem(Partition,&Filesystem);
  if(S!=EFI_SUCCESS)return S;
  EFI_HANDLE Driver;
  S=FindDiskIoDriver(Partition,&Driver);
  if(S!=EFI_SUCCESS)return S;
  if(!Filesystem)return Driver?EFI_ACCESS_DENIED:EFI_SUCCESS;
  if(!Driver)return EFI_ACCESS_DENIED;
  if(PreparingRawWrite){
    EFI_HANDLE Handle=Partition;
    S=gBS->InstallProtocolInterface(&Handle,&mRawPartitionWriteGuid,EFI_NATIVE_INTERFACE,NULL);
    if(mExitRetained)return EFI_ABORTED;
    if(S!=EFI_SUCCESS)return EFI_ERROR(S)?S:EFI_DEVICE_ERROR;
    if(Handle!=Partition)return EFI_COMPROMISED_DATA;
  }
  // Disconnect the filesystem itself, not the partition or DiskIo.
  S=gBS->DisconnectController(Partition,Driver,NULL);
  if(mExitRetained)return EFI_ABORTED;
  if(PreparingRawWrite){
    EFI_STATUS Remove=gBS->UninstallProtocolInterface(Partition,&mRawPartitionWriteGuid,NULL);
    if(mExitRetained)return EFI_ABORTED;
    if(Remove!=EFI_SUCCESS && S==EFI_SUCCESS)S=Remove;
  }
  if(S==EFI_SUCCESS)S=PianoStorageCheckFilesystemClosed(Partition);
  if(mExitRetained)return EFI_ABORTED;
  DEBUG((DEBUG_WARN,"PIANO_FILESYSTEM_CLOSE handle=%p status=%r\n",Partition,S));
  return EFI_ERROR(S) || S==EFI_SUCCESS?S:EFI_DEVICE_ERROR;
}
EFI_STATUS PianoStorageCloseFilesystemForWrite(EFI_HANDLE Partition){
  if(!Partition)return EFI_INVALID_PARAMETER;
  if(mExitRetained)return EFI_ABORTED;
  EFI_TPL Tpl=gBS->RaiseTPL(TPL_HIGH_LEVEL);
  gBS->RestoreTPL(Tpl);
  return Tpl==TPL_APPLICATION?CloseFilesystem(Partition,TRUE):EFI_UNSUPPORTED;
}
EFI_STATUS PianoStorageCloseFilesystems(VOID){
  if(mExitRetained)return EFI_ABORTED;
  EFI_TPL Tpl=gBS->RaiseTPL(TPL_HIGH_LEVEL);gBS->RestoreTPL(Tpl);
  if(mExitRetained)return EFI_ABORTED;
  if(Tpl!=TPL_APPLICATION)return EFI_UNSUPPORTED;
  EFI_HANDLE *Handles=NULL;UINTN Count=0;
  EFI_STATUS S=gBS->LocateHandleBuffer(ByProtocol,&gEfiSimpleFileSystemProtocolGuid,NULL,&Count,&Handles);
  if(mExitRetained)return EFI_ABORTED;
  if(S==EFI_NOT_FOUND)return EFI_SUCCESS;if(S!=EFI_SUCCESS)return S;
  if((Count&&!Handles) || Count>MAX_UINTN/sizeof(*Handles)){
    if(Handles)gBS->FreePool(Handles);
    return EFI_COMPROMISED_DATA;
  }
  for(UINTN I=0;I<Count;++I){
    EFI_DEVICE_PATH_PROTOCOL *Path=NULL;EFI_GUID Vendor={0xA8675600,0x87D0,0x4A29,{0x9B,0x40,0x60,0,0,0,0,1}};
    EFI_STATUS PathStatus=gBS->HandleProtocol(Handles[I],&gEfiDevicePathProtocolGuid,(VOID **)&Path);
    if(mExitRetained)return EFI_ABORTED;
    if(PathStatus!=EFI_SUCCESS||!Path||
       Path->Type!=HARDWARE_DEVICE_PATH||Path->SubType!=HW_VENDOR_DP||DevicePathNodeLength(Path)!=sizeof(VENDOR_DEVICE_PATH)||
       !CompareGuid(&((VENDOR_DEVICE_PATH *)Path)->Guid,&Vendor))continue;
    S=CloseFilesystem(Handles[I],FALSE);
    if(mExitRetained)return EFI_ABORTED;
    if(S!=EFI_SUCCESS)break;
  }
  if(Handles)gBS->FreePool(Handles);
  return S;
}
STATIC EFI_STATUS PartitionGate(VOID){
  if(!mPartitionExecuting||!mBlockBusy||!mBlockLive||mExitRetained||mResetReport.Prepared||mResetReport.Failed||mPartitionFailed||
     !mInstalled||!mContext.Attached||!mContext.Verified||mContext.TableMemory.Quarantined)return EFI_NOT_READY;
  return Read(0x50)==(UINT32)mTrl.DeviceAddress&&Read(0x54)==(UINT32)(mTrl.DeviceAddress>>32)&&
    !Read(0x58)&&!Read(0x78)?EFI_SUCCESS:EFI_DEVICE_ERROR;
}
STATIC BOOLEAN FilePartition(CONST PIANO_STORAGE_PARTITION *P){
  for(UINTN I=0;I<ARRAY_SIZE(mFilePartitions);++I){
    if(P&&P->Identity==&mFilePartitions[I]&&!CompareMem(P,&mFilePartitions[I],sizeof(*P)))return TRUE;
  }
  return FALSE;
}
STATIC BOOLEAN StorageWriteProtected(UINTN Index){
  return mPermanentWpStatus!=EFI_SUCCESS||mPowerOnWpStatus!=EFI_SUCCESS||mPermanentWp||mPowerOnWp||
    mCapabilities[Index].CacheStatus!=EFI_SUCCESS||mCapabilities[Index].UnitStatus!=EFI_SUCCESS||
    mCapabilities[Index].WriteProtected||mCapabilities[Index].UnitWriteProtect||!mCapabilities[Index].Fua;
}
EFI_STATUS PianoStorageOpen(CONST CHAR16 *Name,PIANO_STORAGE_PARTITION *P){
  if(!Name||!P||mExitRetained||!mBlockLive||mBlockBusy||mResetReport.Prepared||mResetReport.Failed||mPartitionFailed)return EFI_NOT_READY;
  STATIC CONST CHAR16 *Names[]={L"persist",L"sunuefi_esp",L"sunuefi_root"};UINTN Slot=0;
  while(Slot<ARRAY_SIZE(Names)&&StrCmp(Name,Names[Slot]))++Slot;
  if(Slot==ARRAY_SIZE(Names))return EFI_ACCESS_DENIED;
  if(mFilePartitions[Slot].Identity){*P=mFilePartitions[Slot];return EFI_SUCCESS;}
  EFI_HANDLE *Handles=NULL;UINTN Count=0,Matches=0;EFI_STATUS S=gBS->LocateHandleBuffer(ByProtocol,&gEfiPartitionInfoProtocolGuid,NULL,&Count,&Handles);
  if(S!=EFI_SUCCESS)return S;
  PIANO_STORAGE_PARTITION Found={0};
  UINTN FoundLun=0;
  for(UINTN I=0;I<Count;++I){
    EFI_PARTITION_INFO_PROTOCOL *Info=NULL;EFI_DEVICE_PATH_PROTOCOL *Path=NULL;EFI_BLOCK_IO_PROTOCOL *Block=NULL;
    if(gBS->HandleProtocol(Handles[I],&gEfiPartitionInfoProtocolGuid,(VOID **)&Info)!=EFI_SUCCESS||!Info||
       Info->Type!=PARTITION_TYPE_GPT||StrnCmp(Info->Info.Gpt.PartitionName,Name,36))continue;
    if(gBS->HandleProtocol(Handles[I],&gEfiDevicePathProtocolGuid,(VOID **)&Path)!=EFI_SUCCESS||!Path||
       Path->Type!=HARDWARE_DEVICE_PATH||Path->SubType!=HW_VENDOR_DP||DevicePathNodeLength(Path)!=sizeof(VENDOR_DEVICE_PATH))continue;
    EFI_GUID Vendor={0xA8675600,0x87D0,0x4A29,{0x9B,0x40,0x60,0,0,0,0,1}};
    if(!CompareGuid(&((VENDOR_DEVICE_PATH *)Path)->Guid,&Vendor))continue;
    UFS_DEVICE_PATH *U=(VOID *)((UINT8 *)Path+sizeof(VENDOR_DEVICE_PATH));
    if(U->Header.Type!=MESSAGING_DEVICE_PATH||U->Header.SubType!=MSG_UFS_DP||
       DevicePathNodeLength(&U->Header)!=sizeof(*U)||U->Pun||U->Lun>7)continue;
    HARDDRIVE_DEVICE_PATH *Hd=(VOID *)((UINT8 *)U+sizeof(*U));
    if(Hd->Header.Type!=MEDIA_DEVICE_PATH||Hd->Header.SubType!=MEDIA_HARDDRIVE_DP||
       DevicePathNodeLength(&Hd->Header)!=sizeof(*Hd)||Hd->MBRType!=MBR_TYPE_EFI_PARTITION_TABLE_HEADER||
       Hd->SignatureType!=SIGNATURE_TYPE_GUID||Info->Info.Gpt.EndingLBA<Info->Info.Gpt.StartingLBA||
       CompareMem(Hd->Signature,&Info->Info.Gpt.UniquePartitionGUID,sizeof(EFI_GUID))||
       Hd->PartitionStart!=Info->Info.Gpt.StartingLBA||Hd->PartitionSize!=Info->Info.Gpt.EndingLBA-Info->Info.Gpt.StartingLBA+1)continue;
    if(gBS->HandleProtocol(Handles[I],&gEfiBlockIoProtocolGuid,(VOID **)&Block)!=EFI_SUCCESS||!Block||!Block->Media||Block->Media->BlockSize!=4096)continue;
    UINTN LunIndex=0;while(LunIndex<mLunCount&&mLuns[LunIndex].Id!=U->Lun)++LunIndex;
    if(LunIndex==mLunCount||!mGpts[LunIndex].Entries||
       Info->Info.Gpt.StartingLBA<mGpts[LunIndex].FirstUsable||Info->Info.Gpt.EndingLBA>mGpts[LunIndex].LastUsable)continue;
    FoundLun=LunIndex;
    Found=(PIANO_STORAGE_PARTITION){U->Lun,4096,Block->Media->MediaId,Hd->PartitionStart,Hd->PartitionSize,Info->Info.Gpt.UniquePartitionGUID,&mFilePartitions[Slot]};++Matches;
  }
  gBS->FreePool(Handles);if(Matches!=1)return Matches?EFI_COMPROMISED_DATA:EFI_NOT_FOUND;
  if(!Found.Blocks||Found.First>MAX_UINT32||Found.Blocks-1>MAX_UINT32-Found.First)return EFI_UNSUPPORTED;
  if(StorageWriteProtected(FoundLun))return EFI_WRITE_PROTECTED;
  mFilePartitions[Slot]=Found;*P=Found;return EFI_SUCCESS;
}
STATIC EFI_STATUS StorageTransfer(CONST PIANO_STORAGE_PARTITION *P,UINT64 Block,UINTN Bytes,VOID *Buffer,BOOLEAN Writing){
  if(!P||!Buffer||!Bytes||Bytes%4096||Block>=P->Blocks||Bytes/4096>P->Blocks-Block)return EFI_INVALID_PARAMETER;
  if(!mBlockLive||mBlockBusy||mResetReport.Prepared||mResetReport.Failed||mExitRetained||mPartitionFailed)return EFI_NOT_READY;
  UINTN Index=0;while(Index<mLunCount&&mLuns[Index].Id!=P->Lun)++Index;if(Index==mLunCount)return EFI_NO_MEDIA;
  if(mLuns[Index].Block!=4096||P->First>mLuns[Index].Last||!P->Blocks||P->Blocks-1>mLuns[Index].Last-P->First||
     P->First>MAX_UINT32||Block>MAX_UINT32-P->First||Bytes/4096-1>MAX_UINT32-P->First-Block)return EFI_INVALID_PARAMETER;
  if(Writing&&StorageWriteProtected(Index))return EFI_WRITE_PROTECTED;
  EFI_TPL Old=gBS->RaiseTPL(TPL_CALLBACK);mBlockBusy=mPartitionExecuting=mProductExecuting=TRUE;
  mPartitionLun=P->Lun;mPartitionFirst=P->First+Block;mPartitionBlocks=Bytes/4096;
  EFI_STATUS S=PartitionGate();if(S==EFI_SUCCESS)S=ProductSmmuGuard(TRUE);
  for(UINTN At=0;S==EFI_SUCCESS && At<Bytes;){
    UINT32 Chunk=(UINT32)MIN(Bytes-At,UFS_DATA_DMA_BYTES);
    UINT8 Tag=mServiceTag++;
    UINT32 Lba=(UINT32)(mPartitionFirst+At/4096);
    if(Writing){
      S=BuildPartitionWrite(mTrl.Cpu,mTrl.Bytes,mUcd.Cpu,mUcd.Bytes,Tag,P->Lun,Lba,Chunk);
      if(S==EFI_SUCCESS)CopyMem(mData.Cpu,(UINT8 *)Buffer+At,Chunk);
    }else{
      S=PianoUfsBuildReadCommand(mTrl.Cpu,mTrl.Bytes,mUcd.Cpu,mUcd.Bytes,mUcd.DeviceAddress,mData.DeviceAddress,
        Chunk,Tag,P->Lun,PianoUfsReadLba10,Lba,(UINT16)(Chunk/4096));
    }
    if(S!=EFI_SUCCESS)break;
    S=Submit(Writing?"PARTITION_WRITE_FUA":"PARTITION_READ",Tag,FALSE);
    if(S==EFI_SUCCESS && mTransferred!=Chunk)S=EFI_BAD_BUFFER_SIZE;
    if(S==EFI_SUCCESS && !Writing){
      CONST UINT8 *Response=(CONST UINT8 *)mUcd.Cpu+PIANO_UFS_RESPONSE_OFFSET;
      if(Response[2]!=P->Lun || (Response[1]&0x60))S=EFI_DEVICE_ERROR;
    }
    if(S==EFI_SUCCESS && !Writing)CopyMem((UINT8 *)Buffer+At,mData.Cpu,Chunk);
    At+=Chunk;
  }
  if(S!=EFI_SUCCESS&&Writing)mPartitionFailed=TRUE;
  if(S==EFI_SUCCESS)S=ProductSmmuGuard(FALSE);
  mPartitionExecuting=mBlockBusy=mProductExecuting=FALSE;
  if(!mExitRetained)gBS->RestoreTPL(Old);
  return S;
}
EFI_STATUS PianoStorageWrite(CONST PIANO_STORAGE_PARTITION *P,UINT64 Block,UINTN Bytes,CONST VOID *Buffer){
  return FilePartition(P)?StorageTransfer(P,Block,Bytes,(VOID *)Buffer,TRUE):EFI_INVALID_PARAMETER;
}
STATIC EFI_STATUS StorageFlush(CONST PIANO_STORAGE_PARTITION *P){
  if(!mBlockLive||mBlockBusy||mResetReport.Prepared||mResetReport.Failed||mPartitionFailed)return EFI_NOT_READY;
  EFI_TPL Old=gBS->RaiseTPL(TPL_CALLBACK);mBlockBusy=mPartitionExecuting=mProductExecuting=TRUE;
  mPartitionLun=P->Lun;mPartitionFirst=P->First;mPartitionBlocks=P->Blocks;UINT8 Tag=mServiceTag++;
  ZeroMem(mTrl.Cpu,mTrl.Bytes);ZeroMem(mUcd.Cpu,mUcd.Bytes);UINT8 *T=mTrl.Cpu,*U=mUcd.Cpu;
  T[3]=0x11;T[8]=15;for(UINTN I=0;I<8;++I)T[16+I]=(UINT8)(mUcd.DeviceAddress>>(8*I));T[24]=16;T[26]=16;
  U[0]=1;U[2]=P->Lun;U[3]=Tag;U[16]=0x35;EFI_STATUS S=ProductSmmuGuard(TRUE);
  if(S==EFI_SUCCESS)S=Submit("PARTITION_SYNC",Tag,FALSE);
  if(S==EFI_SUCCESS)S=ProductSmmuGuard(FALSE);
  if(S!=EFI_SUCCESS)mPartitionFailed=TRUE;
  mPartitionExecuting=mBlockBusy=mProductExecuting=FALSE;gBS->RestoreTPL(Old);return S;
}
EFI_STATUS PianoStorageFlush(CONST PIANO_STORAGE_PARTITION *P){
  return FilePartition(P)?StorageFlush(P):EFI_INVALID_PARAMETER;
}

// Read the internal LUNs directly. Never put charger into mFilePartitions or
// issue a token that could be passed to PianoStorageWrite or Fastboot.
STATIC EFI_STATUS FindChargerPartition(UINT8 *Scratch,PIANO_STORAGE_PARTITION *Partition){
  STATIC CONST EFI_GUID Empty={0};
  UINTN Matches=0;
  for(UINTN I=0;I<mLunCount;++I){
    if(!mGpts[I].Entries)continue;
    if(mLuns[I].Block!=4096)return EFI_UNSUPPORTED;
    UINT8 Lun=mLuns[I].Id;
    EFI_STATUS S=ServiceRead(NULL,Lun,1,4096,Scratch);
    if(S!=EFI_SUCCESS)return S;
    PIANO_GPT_HEADER Header;
    S=PianoGptParseHeader(Scratch,4096,mLuns[I].Last,4096,&Header);
    if(S!=EFI_SUCCESS)return S;
    if(Header.HeaderCrc!=mGpts[I].HeaderCrc)return EFI_MEDIA_CHANGED;
    S=ServiceRead(NULL,Lun,Header.EntryLba,ALIGN_VALUE(Header.ArrayBytes,4096),Scratch);
    if(S!=EFI_SUCCESS)return S;
    UINTN Active;
    S=PianoGptCheckEntries(Scratch,Header.ArrayBytes,&Header,&Active);
    if(S!=EFI_SUCCESS)return S;
    for(UINTN J=0;J<Header.Entries;++J){
      CONST EFI_PARTITION_ENTRY *Entry=(CONST VOID *)(Scratch+J*Header.EntryBytes);
      if(CompareGuid(&Entry->PartitionTypeGUID,&Empty) ||
         StrnCmp(Entry->PartitionName,L"charger",ARRAY_SIZE(Entry->PartitionName)))continue;
      if(++Matches!=1 || CompareGuid(&Entry->UniquePartitionGUID,&Empty) ||
         Entry->EndingLBA<=Entry->StartingLBA)return EFI_COMPROMISED_DATA;
      if(StorageWriteProtected(I) || (Entry->Attributes&BIT60))return EFI_WRITE_PROTECTED;
      *Partition=(PIANO_STORAGE_PARTITION){.Lun=Lun,.BlockBytes=4096,.First=Entry->StartingLBA,
        .Blocks=Entry->EndingLBA-Entry->StartingLBA+1,.PartitionGuid=Entry->UniquePartitionGUID};
    }
  }
  return Matches==1?EFI_SUCCESS:EFI_NOT_FOUND;
}

STATIC EFI_STATUS MarkPowerOffCharging(UINT32 *Block){
  PIANO_STORAGE_PARTITION P;
  EFI_STATUS S=FindChargerPartition((UINT8 *)Block,&P);
  if(S!=EFI_SUCCESS)return S;
  UINT32 Header[4],*Check=Block+4096/sizeof(*Block);
  S=StorageTransfer(&P,0,4096,Check,FALSE);
  if(S!=EFI_SUCCESS)return S;
  if(Check[0]!=0x20240725 || Check[1]!=2 || Check[2]>1 || Check[3]!=1)return EFI_UNSUPPORTED;
  CopyMem(Header,Check,sizeof(Header));
  S=StorageTransfer(&P,1,4096,Block,FALSE);
  if(S!=EFI_SUCCESS)return S;
  if(Block[0]>2)return EFI_UNSUPPORTED;
  if(Block[0]==1)return EFI_SUCCESS;

  // ABL consumes the little-endian word at byte 0x1000 and changes it to 2.
  // Recheck both the stock header and every byte sharing its logical block.
  S=StorageTransfer(&P,0,4096,Check,FALSE);
  if(S!=EFI_SUCCESS)return S;
  if(CompareMem(Header,Check,sizeof(Header)))return EFI_MEDIA_CHANGED;
  S=StorageTransfer(&P,1,4096,Check,FALSE);
  if(S!=EFI_SUCCESS)return S;
  if(CompareMem(Block,Check,4096))return EFI_MEDIA_CHANGED;
  if(!PianoUsbExternalPower(mContext.Fdt))return EFI_NOT_READY;
  Block[0]=1;
  S=StorageTransfer(&P,1,4096,Block,TRUE);
  if(S==EFI_SUCCESS)S=StorageFlush(&P);
  if(S==EFI_SUCCESS)S=StorageTransfer(&P,1,4096,Check,FALSE);
  if(S==EFI_SUCCESS && CompareMem(Block,Check,4096))S=EFI_DEVICE_ERROR;
  if(S!=EFI_SUCCESS)mPartitionFailed=TRUE;
  return S;
}

EFI_STATUS PianoStoragePreparePowerOff(VOID){
  if(!mContext.RetiredUsbContract || !mContext.RetiredUsbContract->Valid ||
     mExitRetained || mPartitionFailed || mProductRetained || mResetReport.Started)return EFI_ACCESS_DENIED;
  if(!PianoUsbExternalPower(mContext.Fdt))return EFI_SUCCESS;
  UINT32 *Scratch=AllocatePool(PIANO_GPT_MAX_ARRAY_BYTES);
  EFI_STATUS S=Scratch?MarkPowerOffCharging(Scratch):EFI_OUT_OF_RESOURCES;
  if(mExitRetained)return EFI_ABORTED;
  if(Scratch)FreePool(Scratch);
  DEBUG((DEBUG_WARN,"SUNUEFI_POWEROFF_CHARGING status=%r\n",S));
  // Unrecognized media or a cable removal can skip the request. Never
  // proceed with a failed write, unverifiable readback, or unsafe transport.
  return mPartitionFailed || mProductRetained ? S : EFI_SUCCESS;
}
