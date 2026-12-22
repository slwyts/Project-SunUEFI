// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "PianoSpeakerCalibration.h"
#include "PianoFactoryNvmem.h"
#include <Library/BaseMemoryLib.h>
#include <Library/DebugLib.h>
#include <Library/FdtLib.h>
#include <Library/MemoryAllocationLib.h>

STATIC CONST CHAR8 mProvider[]="xiaomi,piano-speaker-calibration\0nvmem-rmem";
STATIC PIANO_FACTORY_CELL mSpeakers={
  .Consumer="qcom,q6apm-lpass-dais",.Provider=mProvider,.ProviderBytes=sizeof(mProvider),
  .Node="foursemi-re25@0",.Name="foursemi-re25",.Size=4*sizeof(UINT32)
};
STATIC EFI_STATUS mStatus=EFI_NOT_STARTED;

EFI_STATUS PianoSpeakerCalibrationInitialize(VOID) {
  if(mStatus!=EFI_NOT_STARTED)return mStatus;
  // Preserve the four little-endian Q12 values in factory order. The DSP
  // driver applies the speaker-specific limits independently per channel.
  UINT32 Re25[4];
  mStatus=PianoReadFactoryFile(L"\\audio\\fsalgo_rdc.bin",Re25,sizeof(Re25));
  if(mStatus==EFI_SUCCESS)mStatus=PianoReserveFactoryCell(&mSpeakers,Re25);
  DEBUG((DEBUG_INFO,"PIANO_SPEAKER_CALIBRATION source=persist/audio/fsalgo_rdc.bin status=%r\n",mStatus));
  return mStatus;
}

VOID PianoSpeakerCalibrationApplyDtb(VOID *Tree,UINTN Capacity) {
  if(mStatus!=EFI_SUCCESS||!Tree||Capacity<40||Capacity>0x210000||FdtCheckHeader(Tree)||
     FdtTotalSize(Tree)>Capacity||FdtNodeOffsetByCompatible(Tree,-1,"xiaomi,piano")!=0)return;

  // Optional calibration must not leave a partial provider or overwrite
  // mandatory fixups if libfdt runs out of space.
  UINTN Bytes=FdtTotalSize(Tree);
  VOID *Copy=AllocateCopyPool(Bytes,Tree);
  if(!Copy)return;
  EFI_STATUS Status=PianoAddFactoryCell(Copy,&mSpeakers);
  if(Status==EFI_SUCCESS&&(UINT64)FdtOffsetDtStrings(Copy)+FdtSizeDtStrings(Copy)>0x200000)
    Status=EFI_BUFFER_TOO_SMALL;
  if(Status==EFI_SUCCESS)CopyMem(Tree,Copy,Bytes);
  FreePool(Copy);
  DEBUG((DEBUG_INFO,"PIANO_SPEAKER_DTB status=%r\n",Status));
}
