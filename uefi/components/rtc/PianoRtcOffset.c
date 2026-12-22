// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "PianoRtcOffset.h"
#include <PianoFactoryNvmem.h>
#include <Library/DebugLib.h>
#include <Library/FdtLib.h>

STATIC CONST CHAR8 mProvider[]="xiaomi,piano-rtc-offset\0nvmem-rmem";
STATIC PIANO_FACTORY_CELL mRtc={
  .Consumer="qcom,pmk8350-rtc",.Provider=mProvider,.ProviderBytes=sizeof(mProvider),
  .Node="offset@0",.Name="offset",.Size=sizeof(UINT32)
};
STATIC UINT32 mOffset;
STATIC EFI_STATUS mStatus=EFI_NOT_STARTED;

EFI_STATUS PianoRtcOffsetInitialize(VOID) {
  if(mStatus!=EFI_NOT_STARTED)return mStatus;
  UINT64 Milliseconds;
  mStatus=PianoReadFactoryFile(L"\\time\\ats_2",&Milliseconds,sizeof(Milliseconds));
  if(mStatus==EFI_SUCCESS){
    // A zero/uninitialised or signed-negative Android offset is not UTC.
    if(Milliseconds<315964800000ULL||Milliseconds/1000>MAX_UINT32)mStatus=EFI_COMPROMISED_DATA;
    else{
      mOffset=(UINT32)(Milliseconds/1000);
      mStatus=PianoReserveFactoryCell(&mRtc,&mOffset);
    }
  }
  DEBUG((DEBUG_WARN,"PIANO_RTC_OFFSET source=persist/time/ats_2 status=%r readonly=1 available=%u\n",mStatus,mStatus==EFI_SUCCESS));
  return mStatus;
}

EFI_STATUS PianoRtcOffsetApplyDtb(VOID *Tree,UINTN Capacity) {
  if(!Tree||Capacity<40||Capacity>0x210000||FdtCheckHeader(Tree)||FdtTotalSize(Tree)>Capacity)return EFI_INVALID_PARAMETER;
  if(mStatus!=EFI_SUCCESS)return EFI_SUCCESS;
  if(FdtNodeOffsetByCompatible(Tree,-1,"xiaomi,piano")!=0)return EFI_SUCCESS;
  INT32 Rtc=FdtNodeOffsetByCompatible(Tree,-1,mRtc.Consumer);
  if(Rtc<0)return Rtc==-FDT_ERR_NOTFOUND?EFI_SUCCESS:EFI_COMPROMISED_DATA;
  // Explicit writable counters and existing storage keep their own policy.
  if(FdtGetProp(Tree,Rtc,"allow-set-time",NULL)||FdtGetProp(Tree,Rtc,"qcom,uefi-rtc-info",NULL))return EFI_SUCCESS;
  EFI_STATUS Status=PianoAddFactoryCell(Tree,&mRtc);
  if(Status==EFI_ALREADY_STARTED)return EFI_SUCCESS;
  if(Status==EFI_SUCCESS)
    DEBUG((DEBUG_WARN,"PIANO_RTC_DTB standard_nvmem=1 readonly=1 page=%lx offset_seconds=%u\n",mRtc.Page,mOffset));
  return Status;
}
