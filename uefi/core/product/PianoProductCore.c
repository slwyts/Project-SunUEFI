// SPDX-License-Identifier: BSD-2-Clause-Patent
// One resident product parent owns all applications and service lifetimes.
#include "PianoProductCore.h"
#include "PianoBootOptions.h"
#include "PianoProductPayload.h"
#include "PianoProductOwners.h"
#include "PianoRawLinuxBoot.h"
#include "Components/os-boot/PianoUkiImage.h"
#include "PianoFastbootBlockRead.h"
#include "PianoKeysLifecycle.h"
#include "PianoRamPartition.h"
#include "PianoUfsProductVolume.h"
#include "PianoProductSmem.h"
#include "PianoReset.h"
#include "PianoExt4.h"
#include "PianoStorageIo.h"
#include "PianoNvFile.h"
#include "PianoAndroidLanguage.h"
#include "PianoBluetoothAddress.h"
#include "PianoRtcOffset.h"
#include "PianoSpeakerCalibration.h"
#include "PianoWifiAddress.h"
#include "PianoProductBootObjects.h"
#include "PianoProductMemory.h"
#include "PianoProductBootLog.h"
#include "PianoProductDisplayObserve.h"
#include "PianoDisplaySmmuObserve.h"
#include "PianoFrameBufferMappingObserve.h"
#include "PianoDisplayClockObserve.h"
#include "PianoProductDisplayOwner.h"
#include "PianoPogoService.h"
#include "PianoTouchService.h"
#include "LateHandoff/PianoLateHandoff.h"
#include "LateHandoff/PianoDeviceTreeFixup.h"
#include <Guid/EventGroup.h>
#include <Guid/Fdt.h>
#include <Guid/GlobalVariable.h>
#include <Protocol/PlatformSpecificResetHandler.h>
#include <Library/UefiBootServicesTableLib.h>
#include <Library/UefiRuntimeServicesTableLib.h>
#include <Library/BaseLib.h>
#include <Library/BaseMemoryLib.h>
#include <Library/DebugLib.h>
#include <Library/TimerLib.h>
#include <Library/PrintLib.h>
#include <Library/FdtLib.h>
VOID PianoProbeFoundation(VOID);
VOID PianoNativeSetObserver(VOID (*Observer)(CONST CHAR8 *,BOOLEAN));
VOID PianoProbeUfs(CONST VOID *Fdt);
VOID PianoUfsSetProbeAction(EFI_STATUS (*Action)(CONST VOID *));
EFI_STATUS PianoUfsReadOnlyDmaExperiment(CONST VOID *Fdt);
CONST CHAR8 *PianoUfsStartupStage(VOID);
CONST CHAR8 *PianoUfsStartupDiagnostic(VOID);
EFI_STATUS PianoStartKeys(CONST VOID *Fdt);
BOOLEAN PianoSetStandardKeyNavigation(BOOLEAN Enable);
STATIC PIANO_PRODUCT_OWNERS mOwners;
STATIC CONST EFI_GUID mAndroidBootGuid={0x2f6c1a4e,0x8b3d,0x4c57,{0xa1,0xe9,0x6d,0x0b,0x7f,0x3c,0x5a,0x21}};
STATIC PIANO_FV_APPLICATION mAndroidApplication;
STATIC PIANO_LATE_HANDOFF mLateHandoff;
STATIC PIANO_FV_APPLICATION mLinuxApplication;
STATIC EFI_HANDLE mLinuxBootDevice;
STATIC BOOLEAN mLinuxActive;
STATIC UINT32 mLoaderResetAction;
STATIC CONST CHAR8 *mEfiImageStage="not-started";
STATIC EFI_STATUS mEfiImageStatus=EFI_NOT_STARTED;
STATIC EFI_STATUS mFailureStatus=EFI_NOT_STARTED;
STATIC BOOLEAN mFailureDiagnostics;
STATIC BOOLEAN mUfsAttempted,mUfsStarted,mInputStarted;
STATIC PIANO_PRODUCT_INPUT_STOP mEarlyPogoStop;
STATIC EFI_STATUS mUfsStatus=EFI_NOT_STARTED;
STATIC UINT64 mCounterFrequency,mCounterStart,mCounterEnd;
STATIC PIANO_RAM_PARTITION_REPORT mRamInventory;
STATIC PIANO_UFS_PRODUCT_VOLUME mProductVolume;
STATIC PIANO_PRODUCT_DISPLAY_STARTUP_REPORT mDisplayStartup;
STATIC PIANO_SMMU_RETIRED_USB_PROOF mStartupUsbProof;
STATIC UINT32 mStartupTarget;
STATIC volatile BOOLEAN mBootLogExited;
STATIC EFI_EVENT mBootLogExitEvent;
STATIC BOOLEAN mBootLogEnabled,mBootLogCounterDown;
STATIC UINT64 mBootLogStart;
STATIC CONST CHAR8 *mBootLogStage="PAYLOAD";
STATIC CONST CHAR8 *mHandoffStage="not-started";
STATIC CONST CHAR16 *mHandoffFailure;
STATIC VOID BootLogReturned(VOID);
STATIC VOID FailStop(EFI_STATUS Status);
STATIC VOID RetireCoreAction(VOID);
STATIC VOID ResetCore(EFI_HANDLE Image);
STATIC BOOLEAN EFIAPI BootLogAlive(VOID) {
  return !mBootLogExited && !mOwners.Report.ServicesLost && gST!=NULL && gST->BootServices==gBS;
}
STATIC VOID EFIAPI BootLogExit(EFI_EVENT Event,VOID *Context) {
  (VOID)Event;(VOID)Context;mBootLogExited=TRUE;PianoProductDisplayFenceExit();
}
STATIC VOID BootLogStage(CONST CHAR8 *Name,EFI_STATUS Status) {
  mBootLogStage=Name;
  if(!mBootLogEnabled || !BootLogAlive())return;
  UINT64 Counter=GetPerformanceCounter();
  UINT64 Delta=mBootLogCounterDown?mBootLogStart-Counter:Counter-mBootLogStart;
  UINT64 ElapsedMs=GetTimeInNanoSecond(Delta)/1000000;
  DEBUG((DEBUG_WARN,"PIANO_PRODUCT_STAGE name=%a status=%r elapsed_ms=%lu\n",Name,Status,ElapsedMs));
  EFI_STATUS Paint=PianoProductBootLogStage(Name,Status,ElapsedMs);
  if(!BootLogAlive())CpuDeadLoop();
  if(Paint!=EFI_SUCCESS) {
    mBootLogEnabled=FALSE;
    DEBUG((DEBUG_WARN,"PIANO_PRODUCT_BOOTLOG status=%r stage=%a painting_disabled=1\n",Paint,Name));
  }
}
STATIC VOID BootLogStart(VOID) {
  EFI_GRAPHICS_OUTPUT_PROTOCOL *Gop=NULL;UINT64 First,Last;
  if(!BootLogAlive())CpuDeadLoop();
  UINT64 Frequency=GetPerformanceCounterProperties(&First,&Last);
  if(!Frequency || First==Last)return;
  mBootLogCounterDown=First>Last;mBootLogStart=GetPerformanceCounter();
  EFI_STATUS Status=gBS->CreateEventEx(EVT_NOTIFY_SIGNAL,TPL_NOTIFY,BootLogExit,NULL,
    &gEfiEventExitBootServicesGuid,&mBootLogExitEvent);
  if(!BootLogAlive())CpuDeadLoop();
  if(Status!=EFI_SUCCESS || mBootLogExitEvent==NULL){BootLogReturned();return;}
  Status=gBS->LocateProtocol(&gEfiGraphicsOutputProtocolGuid,NULL,(VOID **)&Gop);
  if(!BootLogAlive())CpuDeadLoop();
  if(Status==EFI_SUCCESS)Status=PianoProductBootLogInitialize(Gop,BootLogAlive);
  if(!BootLogAlive())CpuDeadLoop();
  mBootLogEnabled=Status==EFI_SUCCESS;
  BootLogStage("DISPLAY",Status);BootLogStage("PAYLOAD",EFI_NOT_STARTED);
}
STATIC VOID BootLogReturned(VOID) {
  // A returned application can be unloaded by BDS; its event callback must
  // not outlive that image. Retained/fail-stop and EBS paths never return.
  mBootLogEnabled=FALSE;
  if(mBootLogExitEvent!=NULL) {
    if(!BootLogAlive())CpuDeadLoop();
    EFI_STATUS Status=gBS->CloseEvent(mBootLogExitEvent);
    if(!BootLogAlive())CpuDeadLoop();
    if(Status!=EFI_SUCCESS)CpuDeadLoop();
    mBootLogExitEvent=NULL;
  }
}
STATIC EFI_STATUS ProductReportStatus(VOID *Context,PIANO_FB_SEND Send,VOID *SendContext) {
  if(Context!=NULL || Send==NULL)return EFI_INVALID_PARAMETER;
  if(!BootLogAlive())return EFI_ABORTED;

  // Export saved startup evidence independently of the ramoops console. These
  // getters do not reread SMEM, probe devices, or authorize a Linux handoff.
  PIANO_PRODUCT_MEMORY_DIAGNOSTIC Memory;
  PIANO_DEVICE_TREE_FIXUP_DIAGNOSTIC Fixup;
  PianoProductMemoryGetDiagnostic(&Memory);
  PianoDeviceTreeFixupGetDiagnostic(&Fixup);

  // Fastboot INFO payloads are at most 64 bytes, including the INFO prefix.
  // The USB service has space for these rows plus its transport/log status.
  CHAR8 Lines[32][64];
  UINTN Count=0;
#define STATUS_LINE(...) AsciiSPrint(Lines[Count++],sizeof(Lines[0]),__VA_ARGS__)
  STATUS_LINE("INFOfixup stage=%a calls=%u",Fixup.Stage,Fixup.Calls);
  STATUS_LINE("INFOfixup status=%016lx flags=%x",Fixup.Status,Fixup.Flags);
  STATUS_LINE("INFOmem capture=%a",Memory.CaptureStage);
  STATUS_LINE("INFOmem status=%016lx index=%lx",Memory.CaptureStatus,Memory.CaptureIndex);
  STATUS_LINE("INFOdtb stage=%a",Memory.DtbStage);
  STATUS_LINE("INFOdtb status=%016lx index=%lx",Memory.DtbStatus,Memory.DtbIndex);
  STATUS_LINE("INFOcold hob=%016lx state=%016lx",Memory.ColdHobStatus,Memory.ColdStatus);
  STATUS_LINE("INFOcold publish=%016lx",Memory.ColdPublishStatus);
  STATUS_LINE("INFOcold native=%u rows=%u",Memory.ColdNativeCount,Memory.ColdCount);
  STATUS_LINE("INFOcold ram=%u reserved=%u",Memory.ColdRamCount,Memory.ColdReservedCount);
  STATUS_LINE("INFOcold bytes=%lx",Memory.ColdDramBytes);
  STATUS_LINE("INFOcold epoch=%lx input=%lx",Memory.ColdEpoch,Memory.ColdInputFingerprint);
  STATUS_LINE("INFOobjects hob=%016lx valid=%016lx",Memory.ObjectsHobStatus,Memory.ObjectsValidateStatus);
  STATUS_LINE("INFOobjects state=%016lx publish=%016lx",Memory.ObjectsStatus,Memory.ObjectsPublishStatus);
  STATUS_LINE("INFOobjects reason=%u count=%u loads=%u",Memory.ObjectsReason,Memory.ObjectsCount,Memory.ObjectsLoads);
  STATUS_LINE("INFOobjects epoch=%lx usecs=%lu",Memory.ObjectsEpoch,Memory.ObjectsElapsedUsecs);
  STATUS_LINE("INFOobjects handoff=%016lx dtb=%016lx",Memory.ObjectsHandoffStatus,Memory.ObjectsDtbStatus);
  STATUS_LINE("INFOearly hob=%016lx state=%016lx",Memory.EarlyHobStatus,Memory.EarlyStatus);
  STATUS_LINE("INFOearly publish=%016lx smem=%016lx",Memory.EarlyPublishStatus,Memory.SmemStatus);
  STATUS_LINE("INFOflags op=%u oc=%u ef=%u ep=%u ec=%u",Memory.ObjectsPublished,Memory.ObjectsCoherent,Memory.EarlyFinished,Memory.EarlyPublished,Memory.EarlyColdStateVerified);
  STATUS_LINE("INFOearly payload=%u faults=%u",Memory.EarlyRawPayloadBytes,Memory.EarlyRecoveredFaults);
  STATUS_LINE("INFOsmem version=%u banks=%u entries=%u",Memory.SmemRamVersion,Memory.SmemBankCount,Memory.SmemRawEntryCount);
  STATUS_LINE("INFOsmem reason=%u parsed=%u payload=%u",Memory.SmemReason,Memory.SmemParsed,Memory.RawPayloadCoherent);
  STATUS_LINE("INFOefi %a %016lx",mEfiImageStage,mEfiImageStatus);
  STATUS_LINE("INFOlate %a %016lx",mLateHandoff.Diagnostic.Stage,mLateHandoff.Diagnostic.Result);
  STATUS_LINE("INFOexit phase=%u entries=%u retires=%u",mLateHandoff.Phase,mLateHandoff.Diagnostic.EnterCalls,mLateHandoff.RetireCalls);
  STATUS_LINE("INFOcheck %a %016lx",Memory.CheckStage,Memory.CheckStatus);
  STATUS_LINE("INFOrange base=%lx bytes=%lx",Memory.CheckBase,Memory.CheckBytes);
  STATUS_LINE("INFOfailure stage=%a status=%016lx",mBootLogStage,mFailureStatus);
  STATUS_LINE("INFOowners phase=%u retired=%x",mOwners.Report.Phase,mOwners.Report.RetiredMask);
  STATUS_LINE("INFOstartup target=%u diagnostics=%u",mStartupTarget,mFailureDiagnostics);
  STATUS_LINE("INFOsmem metadata=%u repeated=%u early=%016lx",Memory.SmemRepeatedMetadataEqual,Memory.SmemRepeatedPayloadEqual,PianoProductEarlySmemStatus());
#undef STATUS_LINE

  for(UINTN Index=0;Index<Count;++Index) {
    if(!BootLogAlive())return EFI_ABORTED;
    EFI_STATUS Status=Send(SendContext,Lines[Index],AsciiStrLen(Lines[Index]));
    if(!BootLogAlive())return EFI_ABORTED;
    if(Status!=EFI_SUCCESS)return Status;
  }
  return EFI_SUCCESS;
}
STATIC EFI_STATUS ProductDebugReplay(VOID *Context) {
  if(Context!=NULL)return EFI_INVALID_PARAMETER;
  EFI_STATUS Memory=PianoProductSmemReemit(NULL);
  EFI_STATUS Display=PianoProductDisplayReemit(BootLogAlive);
  EFI_STATUS Translation=PianoDisplaySmmuReemit(BootLogAlive);
  EFI_STATUS CpuMapping=PianoFrameBufferMappingReemit(BootLogAlive);
  EFI_STATUS Clock=PianoDisplayClockReemit(BootLogAlive);
  EFI_STATUS DisplayOwner=PianoProductDisplayReplay();
  (VOID)PianoProductBootObjectsReemit(BootLogAlive);
  if(!BootLogAlive())return EFI_ABORTED;
  // Replay the saved handoff checks last so a bounded RAM-log tail retains
  // the actual refusal even after the startup inventories above are repeated.
  DEBUG((DEBUG_WARN,"PIANO_EFI_IMAGE_SAVED stage=%a status=%r\n",mEfiImageStage,mEfiImageStatus));
  PianoProductMemoryReemitDiagnostic();
  PianoLateHandoffReemitDiagnostic(&mLateHandoff);
  PianoTouchReplay();
  PianoPogoReplay();
  if(PianoProductDisplayRetained())return Display==EFI_SUCCESS?EFI_COMPROMISED_DATA:Display;
  if(PianoDisplaySmmuRetained())return Translation==EFI_SUCCESS?EFI_COMPROMISED_DATA:Translation;
  if(PianoFrameBufferMappingRetained())return CpuMapping==EFI_SUCCESS?EFI_COMPROMISED_DATA:CpuMapping;
  if(PianoDisplayClockRetained())return Clock==EFI_SUCCESS?EFI_COMPROMISED_DATA:Clock;
  if(PianoProductDisplayOwnerRetained())return DisplayOwner==EFI_SUCCESS?EFI_COMPROMISED_DATA:DisplayOwner;
  // Unavailable GOP inventory remains diagnostic output. It must not prevent
  // export of a valid saved memory report or create a readiness claim.
  return Memory;
}
STATIC VOID ObserveDisplay(CONST CHAR8 *Phase) {
  EFI_STATUS Status=PianoProductDisplayObserve(Phase,BootLogAlive);
  if(!BootLogAlive())FailStop(EFI_ABORTED);
  if(PianoProductDisplayRetained())FailStop(Status==EFI_SUCCESS?EFI_COMPROMISED_DATA:Status);
  Status=PianoDisplaySmmuObserve(Phase,BootLogAlive);
  if(!BootLogAlive())FailStop(EFI_ABORTED);
  if(PianoDisplaySmmuRetained())FailStop(Status==EFI_SUCCESS?EFI_COMPROMISED_DATA:Status);
  Status=PianoFrameBufferMappingObserve(Phase,BootLogAlive);
  if(!BootLogAlive())FailStop(EFI_ABORTED);
  if(PianoFrameBufferMappingRetained())FailStop(Status==EFI_SUCCESS?EFI_COMPROMISED_DATA:Status);
  Status=PianoProductDisplayClockObserve(Phase,BootLogAlive);
  if(!BootLogAlive())FailStop(EFI_ABORTED);
  if(PianoDisplayClockRetained())FailStop(Status==EFI_SUCCESS?EFI_COMPROMISED_DATA:Status);
  if(PianoProductDisplayOwnerRetained())FailStop(Status==EFI_SUCCESS?EFI_COMPROMISED_DATA:Status);
}
STATIC VOID ObserveNative(CONST CHAR8 *Name,BOOLEAN Before) {
  CHAR8 Phase[32];
  if(Name==NULL)FailStop(EFI_INVALID_PARAMETER);
  if(AsciiStrCmp(Name,"ClockDxe")==0)
    (VOID)PianoProductDisplayCheckpoint(Before?"BEFORE CLOCK":"AFTER CLOCK",Before?0:1);
  AsciiSPrint(Phase,sizeof(Phase),"%a:%a",Before?"pre":"post",Name);
  EFI_STATUS Status=PianoDisplaySmmuObserve(Phase,BootLogAlive);
  if(!BootLogAlive())FailStop(EFI_ABORTED);
  if(PianoDisplaySmmuRetained())FailStop(Status==EFI_SUCCESS?EFI_COMPROMISED_DATA:Status);
  Status=PianoFrameBufferMappingObserve(Phase,BootLogAlive);
  if(!BootLogAlive())FailStop(EFI_ABORTED);
  if(PianoFrameBufferMappingRetained())FailStop(Status==EFI_SUCCESS?EFI_COMPROMISED_DATA:Status);
  Status=PianoDisplayClockObserve(Phase,BootLogAlive);
  if(!BootLogAlive())FailStop(EFI_ABORTED);
  if(PianoDisplayClockRetained())FailStop(Status==EFI_SUCCESS?EFI_COMPROMISED_DATA:Status);
}
STATIC VOID ReportRequiredBackends(VOID) {
  // Required remains true. Missing real hardware/startup is visible rather
  // than converted into a silent build-time feature switch or fake Ready.
  STATIC CONST CHAR8 *Names[]={"touchscreen","runtime_nv_write","ufs_blockio_write","download_1GiB","general_os_boot"};
  for(UINTN I=0;I<ARRAY_SIZE(Names);++I)
    DEBUG((DEBUG_WARN,"PIANO_PRODUCT_BACKEND name=%a required=1 initialized=0 status=%r release_ready=0\n",Names[I],EFI_NOT_READY));
}
STATIC EFI_STATUS InitUfs(CONST VOID *Fdt) {
  mUfsAttempted=TRUE;mUfsStatus=PianoUfsReadOnlyDmaExperiment(Fdt);
  mUfsStarted=mUfsStatus==EFI_SUCCESS;return mUfsStatus;
}
STATIC BOOLEAN FailureDiagnosticsSafe(VOID) {
  if(!BootLogAlive() || !gBS->Stall || PianoProductDisplayRetained() ||
     PianoDisplaySmmuRetained() || PianoFrameBufferMappingRetained() ||
     PianoDisplayClockRetained() || PianoProductDisplayOwnerRetained())return FALSE;
  CONST PIANO_PRODUCT_OWNERS_REPORT *Owners=&mOwners.Report;
  // A failed input or image owner does not own the USB worker. Only USB
  // retirement, lost services or a held non-APP context prevent diagnostics.
  return !Owners->ServicesLost && !Owners->UsbStopped && !Owners->Usb.Attempted &&
    !(Owners->RetiredMask&PIANO_OWNER_USB) && !Owners->OuterTplHeld;
}
STATIC BOOLEAN FailureRebootSafe(VOID) {
  CONST PIANO_PRODUCT_OWNERS_REPORT *O=&mOwners.Report;
  return FailureDiagnosticsSafe() && O->Initialized && !O->Busy && !O->Retained && !O->Clean &&
    !O->RetiredMask && !O->PolicyStopped && O->Phase<PianoProductOwnersRetiring &&
    !mLateHandoff.Busy && !mLateHandoff.Retained && !mLateHandoff.RetireCalls &&
    mLateHandoff.Phase==PianoExitUnarmed && mLateHandoff.Env.ParentImage && !mLinuxActive &&
    !mLinuxApplication.Busy && !mLinuxApplication.Retained &&
    !mAndroidApplication.Busy && !mAndroidApplication.Retained;
}
STATIC VOID RunFailureDiagnostics(VOID) {
  if(!FailureDiagnosticsSafe() || PianoUsbControllerRestrictToDiagnostics(FailureRebootSafe())!=EFI_SUCCESS)return;
  mFailureDiagnostics=TRUE;
  // Keep only the existing USB worker alive. The runtime pump can touch
  // input, storage and boot actions whose failure brought us here.
  while(FailureDiagnosticsSafe()) {
    if(PianoUsbControllerPumpDiagnostics(1000)!=EFI_SUCCESS || !FailureDiagnosticsSafe())break;
    PIANO_DWC3_SERVICE_STATUS Usb={0};
    if(PianoUsbControllerServiceGetStatus(&Usb)!=EFI_SUCCESS || !FailureDiagnosticsSafe())break;
    if(Usb.Phase==PianoUsbServiceStopRequested) {
      if(Usb.Revision!=1 || Usb.Retained || Usb.ServicesLost || Usb.Busy ||
         (Usb.Action!=PianoUsbServiceActionReboot && Usb.Action!=PianoUsbServiceActionContinue) ||
         !FailureRebootSafe()) {
        if(PianoUsbControllerRestrictToDiagnostics(FALSE)!=EFI_SUCCESS)break;
        continue;
      }
      // The USB service publishes this action only after its OKAY has left
      // the IN endpoint. Reuse normal retirement; never reset around DMA.
      mFailureDiagnostics=FALSE;
      RetireCoreAction();
      ResetCore(mLateHandoff.Env.ParentImage);
      break;
    }
    if(gBS->Stall(1000)!=EFI_SUCCESS)break;
  }
  mFailureDiagnostics=FALSE;
}
STATIC VOID FailStop(EFI_STATUS Status) {
  mFailureStatus=Status;
  DEBUG((DEBUG_ERROR,"PIANO_START_FAILED stage=%a handoff=%a status=%r recovery=hold-power-reboot-volume-up-Android\n",mBootLogStage,mHandoffStage,Status));
  // A retained observer may still own an exception handler or have lost its
  // service lifetime. Do not make another display/protocol call on that path.
  if(!PianoProductDisplayRetained() && !PianoDisplaySmmuRetained() &&
     !PianoFrameBufferMappingRetained() && !PianoDisplayClockRetained() &&
     !PianoProductDisplayOwnerRetained()){
    // Before registration only the core can unwind the keyboard power-up.
    if(mEarlyPogoStop && BootLogAlive()){
      PIANO_PRODUCT_INPUT_STOP Stop=mEarlyPogoStop;
      mEarlyPogoStop=NULL;
      mOwners.Report.PogoStatus=Stop(NULL,&mOwners.Report.Pogo);
      if(mOwners.Report.PogoStatus!=EFI_SUCCESS || !mOwners.Report.Pogo.Clean)
        mOwners.Report.Retained=TRUE;
    }
    BootLogStage(mBootLogStage,Status);
    CONST CHAR16 *Detail=mHandoffFailure?mHandoffFailure:L"Boot menu did not exit";
    if(PianoUsbControllerHostFailed())Detail=L"USB device still in use, could not disconnect safely";
    else if(mOwners.Report.Retained){
      if(EFI_ERROR(mOwners.Report.NvStatus)&&mOwners.Report.NvStatus!=EFI_NOT_STARTED)Detail=L"Settings could not be saved";
      else if(EFI_ERROR(mOwners.Report.FilesystemsStatus))Detail=L"Some files or drivers are still open";
      else if(mOwners.Report.Usb.HostWasActive&&mOwners.Report.Usb.HostStopStatus!=EFI_SUCCESS)Detail=L"USB device still in use, could not disconnect safely";
      else if(EFI_ERROR(mOwners.Report.UsbStatus)&&mOwners.Report.UsbStatus!=EFI_NOT_STARTED)Detail=L"USB device still in use, could not disconnect safely";
      else if(mOwners.Report.Touch.Started&&!mOwners.Report.Touch.Clean)Detail=L"Touchscreen driver did not stop safely";
      else if(mOwners.Report.Pogo.Started&&!mOwners.Report.Pogo.Clean)Detail=L"Keyboard driver did not stop safely";
      else Detail=mOwners.Report.Ufs.Failed?L"Storage driver did not stop safely":L"System handoff failed";
    }else if(!AsciiStrnCmp(mBootLogStage,"UFS",3))Detail=L"Storage failed to start";
    else if(!AsciiStrCmp(mBootLogStage,"USB"))Detail=L"USB failed to start";
    else if(!AsciiStrCmp(mBootLogStage,"INPUT"))Detail=L"Input failed to start";
    else if(!AsciiStrCmp(mBootLogStage,"PAYLOAD"))Detail=L"Boot files unavailable";
    CHAR16 StorageDetail[112];
    if(!mUfsStarted && !AsciiStrnCmp(mBootLogStage,"UFS",3)){
      CONST CHAR8 *Diagnostic=PianoUfsStartupDiagnostic();
      if(Diagnostic && Diagnostic[0]){
        UINTN I=0,J=0;
        while(Detail[I] && I<ARRAY_SIZE(StorageDetail)-3){StorageDetail[I]=Detail[I];++I;}
        StorageDetail[I++]=' ';StorageDetail[I++]=' ';
        while(Diagnostic[J] && I<ARRAY_SIZE(StorageDetail)-1)StorageDetail[I++]=(UINT8)Diagnostic[J++];
        StorageDetail[I]=0;Detail=StorageDetail;
      }
    }
    BOOLEAN Reboot=mOwners.Report.RequestedAction==PianoUsbServiceActionReboot ||
      mOwners.Report.RequestedAction==PianoUsbServiceActionContinue;
    if(BootLogAlive())(VOID)PianoProductBootLogMessage(Reboot?L"Could not restart the device":L"Could not start the system",Detail,Status,TRUE);
  }
  RunFailureDiagnostics();
#ifdef __aarch64__
  __asm__ volatile("msr daifset, #15" ::: "memory");
#endif
  CpuDeadLoop();
}
STATIC BOOLEAN LateServicesAlive(VOID *Context) {
  (VOID)Context;
  return !mOwners.Report.ServicesLost && gST!=NULL && gST->BootServices==gBS;
}
STATIC VOID LateFailStop(VOID *Context,EFI_STATUS Status) {
  (VOID)Context;FailStop(Status);
}
EFI_STATUS PianoProductLateArm(VOID *Context,EFI_HANDLE Image,CONST EFI_LOADED_IMAGE_PROTOCOL *Identity) {
  (VOID)Context;
  if(Image==NULL || Identity==NULL)return EFI_INVALID_PARAMETER;
  EFI_STATUS Status=PianoLateHandoffArm(&mLateHandoff,Image);
  if(Status!=EFI_SUCCESS)return Status;
  if(mLateHandoff.Identity!=Identity) {
    Status=PianoLateHandoffDisarm(&mLateHandoff);
    if(Status!=EFI_SUCCESS)FailStop(Status);
    return EFI_COMPROMISED_DATA;
  }
  return EFI_SUCCESS;
}
EFI_STATUS PianoProductLateDisarm(VOID *Context,EFI_HANDLE Image) {
  (VOID)Context;
  if(Image==NULL || mLateHandoff.Image!=Image)return EFI_ACCESS_DENIED;
  return PianoLateHandoffDisarm(&mLateHandoff);
}
STATIC UINT64 NowUs(VOID *Context) {
  (VOID)Context;UINT64 Counter=GetPerformanceCounter();
  UINT64 Ticks=mCounterEnd>=mCounterStart?Counter-mCounterStart:mCounterStart-Counter;
  UINT64 Whole=Ticks/mCounterFrequency,Part=Ticks%mCounterFrequency;
  if(Whole>MAX_UINT64/1000000 || Part>MAX_UINT64/1000000)return MAX_UINT64;
  return Whole*1000000+Part*1000000/mCounterFrequency;
}
STATIC EFI_STATUS StopInput(VOID *Context,PIANO_PRODUCT_INPUT_RETIRE_REPORT *Report) {
  (VOID)Context;if(Report==NULL)return EFI_INVALID_PARAMETER;
  ZeroMem(Report,sizeof(*Report));Report->Revision=1;Report->Started=mInputStarted;
  if(!mInputStarted)return Report->Status=EFI_NOT_READY;
  PIANO_KEYS_RETIRE_REPORT Keys;EFI_STATUS Status=PianoStopKeysForProduct(&Keys);
  Report->Returned=Keys.Returned;Report->Clean=Keys.Clean;Report->Retained=Keys.Retained;
  Report->Timer=Keys.TimerCancel!=EFI_SUCCESS?Keys.TimerCancel:Keys.TimerClose;
  Report->Protocols=Keys.Disconnect!=EFI_SUCCESS?Keys.Disconnect:Keys.Uninstall!=EFI_SUCCESS?Keys.Uninstall:Keys.WaitClose;
  Report->Status=Status;if(Status==EFI_SUCCESS && Keys.Clean)mInputStarted=FALSE;return Status;
}
STATIC VOID RetireCoreAction(VOID) {
  EFI_STATUS Status=PianoProductOwnersResolveReturnedAction(&mOwners);
  if(Status!=EFI_SUCCESS)FailStop(Status);
  (VOID)PianoProductBootLogMessage(L"Handing over to the system",L"Saving settings and closing storage",EFI_SUCCESS,FALSE);
  mHandoffStage="owners-retire";mHandoffFailure=L"System resources did not stop safely";
  Status=PianoProductOwnersRetire(&mOwners);
  if(Status!=EFI_SUCCESS || !mOwners.Report.Clean)FailStop(Status);
}
STATIC VOID ResetCore(EFI_HANDLE Image) {
  if(mOwners.Report.AllowedAction!=PianoUsbServiceActionReboot &&
     mOwners.Report.AllowedAction!=PianoUsbServiceActionContinue)FailStop(EFI_ACCESS_DENIED);
  EFI_STATUS Status=PianoLateHandoffArmReset(&mLateHandoff,Image);
  if(Status==EFI_SUCCESS)Status=PianoResetExecute(&mOwners,Image);
  FailStop(Status);
}
// The same installed-image and USB paths retain the existing retirement order.
STATIC EFI_STATUS CompleteCoreAction(EFI_HANDLE Image) {
  RetireCoreAction();
  EFI_STATUS Status;
  if(mOwners.Report.AllowedAction==PianoUsbServiceActionReboot || mOwners.Report.AllowedAction==PianoUsbServiceActionContinue) {
    ResetCore(Image);
  }
  if(mOwners.Report.AllowedAction==PianoUsbServiceActionBoot){
    CONST PIANO_RAW_LINUX_REPORT *Raw=NULL;
    mHandoffStage="linux-prepare";mHandoffFailure=L"Linux kernel or device tree unavailable";
    Status=PianoRawLinuxPrepare(&mOwners,Image,Image,&Raw);
    if(Status!=EFI_SUCCESS&&BootLogAlive()){
      PIANO_PRODUCT_MEMORY_DIAGNOSTIC Memory;PianoProductMemoryGetDiagnostic(&Memory);
      if(EFI_ERROR(Memory.CaptureStatus)&&Memory.CaptureStatus!=EFI_NOT_STARTED)mHandoffFailure=L"Could not read the device memory layout";
      else if(EFI_ERROR(Memory.DtbStatus)&&Memory.DtbStatus!=EFI_NOT_STARTED)mHandoffFailure=L"Device tree memory or reserved regions do not match";
      DEBUG((DEBUG_ERROR,"PIANO_LINUX_PREPARE_FAILED status=%r memory=%a/%r dtb=%a/%r\n",
        Status,Memory.CaptureStage,Memory.CaptureStatus,Memory.DtbStage,Memory.DtbStatus));
    }
    if(Status==EFI_SUCCESS){mHandoffStage="linux-arm";mHandoffFailure=L"System handoff check failed";Status=PianoLateHandoffArmRaw(&mLateHandoff,Image,Raw);}
    if(Status==EFI_SUCCESS){mHandoffStage="linux-enter";mHandoffFailure=L"Could not exit firmware services";Status=PianoRawLinuxEnter(Raw);}
    FailStop(Status==EFI_SUCCESS?EFI_ABORTED:Status);
  }
  FailStop(EFI_UNSUPPORTED);
  return EFI_ABORTED;
}
STATIC BOOLEAN EfiLoadedValid(CONST EFI_LOADED_IMAGE_PROTOCOL *L){
  return L && L->Revision>=EFI_LOADED_IMAGE_PROTOCOL_REVISION && L->SystemTable==gST &&
    L->ImageBase && L->ImageSize && L->ImageSize<=MAX_UINTN-(UINTN)L->ImageBase &&
    ((L->ImageCodeType==EfiLoaderCode && L->ImageDataType==EfiLoaderData) ||
     (L->ImageCodeType==EfiBootServicesCode && L->ImageDataType==EfiBootServicesData));
}
STATIC EFI_STATUS ValidateBootDeviceTree(CONST VOID *Tree){
  if(!Tree||((UINTN)Tree&7)||FdtCheckHeader(Tree)||FdtTotalSize(Tree)>0x200000)return EFI_NOT_READY;
  return PianoProductMemoryValidateDtb(Tree,FdtTotalSize(Tree));
}
STATIC EFI_STATUS ValidateEfiDeviceTree(VOID){
  if(gST->NumberOfTableEntries>1024 || (gST->NumberOfTableEntries&&!gST->ConfigurationTable))return EFI_COMPROMISED_DATA;
  CONST VOID *Tree=NULL;
  for(UINTN I=0;I<gST->NumberOfTableEntries;++I){
    if(!CompareMem(&gST->ConfigurationTable[I].VendorGuid,&gFdtTableGuid,sizeof(EFI_GUID))){
      if(Tree)return EFI_COMPROMISED_DATA;Tree=gST->ConfigurationTable[I].VendorTable;
    }
  }
  // ACPI OSes (Windows) and non-FDT EFI loaders (macOS UniXNU) do not install gFdtTableGuid.
  if(!Tree)return EFI_SUCCESS;
  return ValidateBootDeviceTree(Tree);
}
STATIC EFI_STATUS EfiImageResult(CONST CHAR8 *Stage,EFI_STATUS Status){
  mEfiImageStage=Stage;mEfiImageStatus=Status;
  return Status;
}
STATIC EFI_STATUS ValidateDirectKernel(CONST EFI_LOADED_IMAGE_PROTOCOL *Image){
  // systemd-stub's direct entry reuses its firmware-created handle, retaining
  // the ESP and parent while replacing ImageBase/Size and FilePath for Linux.
  CONST MEMMAP_DEVICE_PATH *Path=(CONST VOID *)Image->FilePath;
  if(!Path||Path->Header.Type!=HARDWARE_DEVICE_PATH||Path->Header.SubType!=HW_MEMMAP_DP||
     (Path->Header.Length[0]|((UINT16)Path->Header.Length[1]<<8))!=sizeof(*Path)||
     Path->MemoryType!=EfiLoaderData)return EFI_ACCESS_DENIED;
  CONST EFI_DEVICE_PATH_PROTOCOL *End=(CONST VOID *)(Path+1);
  if(End->Type!=END_DEVICE_PATH_TYPE||End->SubType!=END_ENTIRE_DEVICE_PATH_SUBTYPE||
     End->Length[0]!=sizeof(*End)||End->Length[1])return EFI_ACCESS_DENIED;
  EFI_STATUS Status=PianoProductMemoryValidateCode(mLinuxApplication.BaseIdentity,
    mLinuxApplication.SizeIdentity);
  if(Status!=EFI_SUCCESS)return Status;
  PIANO_BOOT_SOURCE Source;PIANO_BOOT_IMAGE Kernel;
  Status=PianoUkiImageKernel(mLinuxApplication.BaseIdentity,
    (UINTN)mLinuxApplication.SizeIdentity,&Source);
  if(Status!=EFI_SUCCESS)return Status;
  UINT64 Base=(UINTN)Source.Context;
  // Older systemd versions used an exclusive end. Both forms must identify
  // this exact embedded file, not merely another address inside the UKI.
  if(Path->StartingAddress!=Base||Path->EndingAddress<Base||
     (Path->EndingAddress-Base!=Source.Bytes-1&&Path->EndingAddress-Base!=Source.Bytes))
    return EFI_ACCESS_DENIED;
  Status=PianoFastbootBootParse(&Source,&Kernel);
  if(Status!=EFI_SUCCESS)return Status;
  if(Kernel.Kind!=PianoBootArm64Pe||Image->ImageSize!=Kernel.Pe.ImageBytes)return EFI_ACCESS_DENIED;
  Status=PianoProductMemoryValidateCode(Image->ImageBase,Image->ImageSize);
  if(Status!=EFI_SUCCESS)return Status;
  return PianoUkiImageVerifyCode(&Source,Image->ImageBase,(UINTN)Image->ImageSize);
}
STATIC BOOLEAN ApplicationRunning(CONST PIANO_FV_APPLICATION *App) {
  return App->Image && App->Busy && App->StartCalled && !App->StartReturned &&
    !App->EbsObserved && !App->Retained;
}
STATIC BOOLEAN InstalledSystemRunning(VOID) {
  return mLinuxActive && mLinuxBootDevice && ApplicationRunning(&mLinuxApplication);
}
STATIC EFI_STATUS ValidateAndroidImage(EFI_HANDLE Parent,EFI_HANDLE Image,CONST EFI_LOADED_IMAGE_PROTOCOL *Identity){
  // Only the firmware-volume application started by Core may hand over to
  // the stock kernel. The application never launches a child EFI loader.
  CONST PIANO_FV_APPLICATION *App=&mAndroidApplication;
  if(mLinuxActive || !ApplicationRunning(App) || Image!=App->Image || Identity!=App->LoadedIdentity)
    return EfiImageResult("android-state",EFI_ACCESS_DENIED);
  EFI_LOADED_IMAGE_PROTOCOL *Loaded=NULL;
  EFI_STATUS Status=gBS->HandleProtocol(Image,&gEfiLoadedImageProtocolGuid,(VOID **)&Loaded);
  if(!BootLogAlive())return EFI_ABORTED;
  if(Status!=EFI_SUCCESS)return EfiImageResult("android-protocol",Status);
  if(!EfiLoadedValid(Loaded) || Loaded!=Identity || Loaded->ParentHandle!=Parent ||
     Loaded->ImageBase!=App->BaseIdentity || Loaded->ImageSize!=App->SizeIdentity)
    return EfiImageResult("android-identity",EFI_ACCESS_DENIED);
  // Android uses the ABL device tree, not an EFI configuration table.
  return EfiImageResult("android-device-tree",ValidateBootDeviceTree(mOwners.Config.Fdt));
}
STATIC EFI_STATUS ValidateInstalledEfiImage(VOID *Context,EFI_HANDLE Image,CONST EFI_LOADED_IMAGE_PROTOCOL *Identity){
  if(!Context || !Image || Image==Context)return EfiImageResult("image",EFI_ACCESS_DENIED);
  CONST PIANO_BOOT_POLICY_REPORT *Policy=PianoBootPolicyReport();
  if(!Policy || Policy->RequestedCoreAction!=PianoUsbServiceActionBoot || Policy->Retained || Policy->ServicesLost ||
     Policy->Dispatching || Policy->Pumping || Policy->ActiveAction!=PIANO_PRODUCT_ACTION_NONE)return EfiImageResult("policy",EFI_NOT_READY);
  if(Policy->BootSelection==PianoBootStockAndroid)return ValidateAndroidImage(Context,Image,Identity);
  if(!InstalledSystemRunning())return EfiImageResult("uki-state",EFI_ACCESS_DENIED);
  EFI_LOADED_IMAGE_PROTOCOL *Uki=NULL,*Current=NULL;
  EFI_STATUS Status=gBS->HandleProtocol(mLinuxApplication.Image,&gEfiLoadedImageProtocolGuid,(VOID **)&Uki);
  if(!BootLogAlive())return EFI_ABORTED;if(Status!=EFI_SUCCESS)return EfiImageResult("uki-protocol",Status);
  if(!EfiLoadedValid(Uki) || Uki!=mLinuxApplication.LoadedIdentity ||
      Uki->ParentHandle!=(EFI_HANDLE)Context || Uki->DeviceHandle!=mLinuxBootDevice)return EfiImageResult("uki-identity",EFI_ACCESS_DENIED);
  if(Uki->ImageBase!=mLinuxApplication.BaseIdentity||Uki->ImageSize!=mLinuxApplication.SizeIdentity){
    if(Image!=mLinuxApplication.Image||Identity!=Uki)return EfiImageResult("uki-image",EFI_ACCESS_DENIED);
    Status=ValidateDirectKernel(Uki);
    if(Status!=EFI_SUCCESS)return EfiImageResult("direct-kernel",Status);
  }
  EFI_HANDLE Seen[32];EFI_HANDLE CurrentImage=Image;
  // systemd-boot loads a UKI which enters its embedded kernel. Inner frames
  // may lack a device handle; the outer loader must retain its boot device.
  for(UINTN Depth=0;Depth<ARRAY_SIZE(Seen);++Depth){
    for(UINTN N=0;N<Depth;++N)if(Seen[N]==CurrentImage)return EfiImageResult("parent-cycle",EFI_ACCESS_DENIED);
    Seen[Depth]=CurrentImage;
    Status=gBS->HandleProtocol(CurrentImage,&gEfiLoadedImageProtocolGuid,(VOID **)&Current);
    if(!BootLogAlive())return EFI_ABORTED;if(Status!=EFI_SUCCESS)return EfiImageResult("child-protocol",Status);
    if(!EfiLoadedValid(Current) || (!Depth && Current!=Identity))
      return EfiImageResult("child-identity",EFI_ACCESS_DENIED);
    if(CurrentImage==mLinuxApplication.Image)
      return EfiImageResult("device-tree",Current==Uki?ValidateEfiDeviceTree():EFI_ACCESS_DENIED);
    if(!Current->ParentHandle || Current->ParentHandle==(EFI_HANDLE)Context)return EfiImageResult("parent",EFI_ACCESS_DENIED);
    CurrentImage=Current->ParentHandle;
  }
  return EfiImageResult("parent-depth",EFI_ACCESS_DENIED);
}
STATIC VOID EFIAPI InstalledSystemReset(EFI_RESET_TYPE Type,EFI_STATUS Status,UINTN Bytes,VOID *Data) {
  (VOID)Status;(VOID)Bytes;(VOID)Data;
  if(Type!=EfiResetCold && Type!=EfiResetWarm && Type!=EfiResetShutdown && Type!=EfiResetPlatformSpecific)return;
  if(!BootLogAlive() || !InstalledSystemRunning() || !gBS || !gBS->Exit || mLoaderResetAction ||
     mLateHandoff.Phase!=PianoExitUnarmed || mLateHandoff.Busy || mLateHandoff.Retained ||
     mOwners.Report.Phase!=PianoProductOwnersRunning || mOwners.Report.Busy || mOwners.Report.Retained)return;
  CONST PIANO_BOOT_POLICY_REPORT *Policy=PianoBootPolicyReport();
  if(Policy->RequestedCoreAction!=PianoUsbServiceActionBoot || Policy->Pumping ||
     Policy->Dispatching || Policy->Retained || Policy->ServicesLost)return;

  // Exit accepts only the current StartImage frame. Success resumes the
  // parent without triggering BootOrder fallback. A nested caller cannot
  // leave a reset request behind for a later, unrelated loader return.
  mLoaderResetAction=Type==EfiResetShutdown?PIANO_PRODUCT_ACTION_REQUEST_SHUTDOWN:PIANO_PRODUCT_ACTION_REQUEST_REBOOT;
  gBS->Exit(mLinuxApplication.Image,EFI_SUCCESS,0,NULL);
  mLoaderResetAction=PIANO_PRODUCT_ACTION_NONE;
}
STATIC EFI_STATUS RegisterInstalledSystemReset(VOID) {
  EDKII_PLATFORM_SPECIFIC_RESET_HANDLER_PROTOCOL *Handler=NULL;
  EFI_STATUS Status=gBS->LocateProtocol(&gEdkiiPlatformSpecificResetHandlerProtocolGuid,NULL,(VOID **)&Handler);
  if(Status!=EFI_SUCCESS)return Status;
  if(!Handler || !Handler->RegisterResetNotify)return EFI_UNSUPPORTED;
  return Handler->RegisterResetNotify(Handler,InstalledSystemReset);
}
STATIC BOOLEAN TakeFirmwareSetup(BOOLEAN FromLoader) {
  UINT64 Indications;
  UINTN Size=sizeof(Indications);
  UINT32 Attributes;
  EFI_STATUS Status=gRT->GetVariable(EFI_OS_INDICATIONS_VARIABLE_NAME,&gEfiGlobalVariableGuid,
                                     &Attributes,&Size,&Indications);
  if(Status!=EFI_SUCCESS || Size!=sizeof(Indications) ||
     Attributes!=(EFI_VARIABLE_NON_VOLATILE|EFI_VARIABLE_BOOTSERVICE_ACCESS|EFI_VARIABLE_RUNTIME_ACCESS) ||
     !(Indications&EFI_OS_INDICATIONS_BOOT_TO_FW_UI))return FALSE;

  Indications&=~EFI_OS_INDICATIONS_BOOT_TO_FW_UI;
  Status=gRT->SetVariable(EFI_OS_INDICATIONS_VARIABLE_NAME,&gEfiGlobalVariableGuid,
                          Attributes,Size,&Indications);
  if(Status==EFI_SUCCESS)Status=PianoNvFileSave(FALSE);
  // An old request on a read-only volume must not force Setup every boot.
  // A live loader can still open Setup without a persistent variable store.
  DEBUG((Status==EFI_SUCCESS?DEBUG_INFO:DEBUG_WARN,"PIANO_FIRMWARE_SETUP loader=%u save=%r\n",FromLoader,Status));
  return FromLoader || Status==EFI_SUCCESS;
}
STATIC VOID EFIAPI InstalledSystemWatchdogExpired(UINT64 Time) {
  (VOID)Time;
  // The architectural watchdog runs at TPL_NOTIFY. It cannot safely retire
  // disk or USB here, and returning lets the driver reset with live DMA.
  DEBUG((DEBUG_ERROR,"PIANO_BOOT_WATCHDOG timeout=300 recovery=hold-power-reboot-volume-up-Android\n"));
  if(BootLogAlive() && !PianoProductDisplayRetained() && !PianoDisplaySmmuRetained() &&
     !PianoFrameBufferMappingRetained() && !PianoDisplayClockRetained() &&
     !PianoProductDisplayOwnerRetained())
    (VOID)PianoProductBootLogMessage(L"Boot timed out",L"The system boot loader is not responding",EFI_TIMEOUT,TRUE);
#ifdef __aarch64__
  __asm__ volatile("msr daifset, #15" ::: "memory");
#endif
  CpuDeadLoop();
  for(;;){}
}
STATIC EFI_STATUS PrepareInstalledSystem(CONST EFI_DEVICE_PATH_PROTOCOL *Path) {
  EFI_STATUS Status=PianoUsbControllerServicePrepareBoot(Path);
  if(Status!=EFI_SUCCESS)return Status;
  mLinuxActive=TRUE;
  mEfiImageStage="not-started";
  mEfiImageStatus=EFI_NOT_STARTED;
  (VOID)PianoProductBootLogMessage(L"Starting the system",NULL,EFI_SUCCESS,FALSE);
  return EFI_SUCCESS;
}
STATIC VOID FinishSystemAttempt(CONST PIANO_FV_APPLICATION *App,EFI_STATUS Status) {
  mLinuxActive=FALSE;
  if(!gBS || !BootLogAlive() || App->Retained || App->EbsObserved ||
     mLateHandoff.Retained || mLateHandoff.RetireCalls || mLateHandoff.Phase==PianoExitClean)
    FailStop(Status);
  if(mLateHandoff.Phase==PianoExitArmed){
    EFI_STATUS Disarm=PianoLateHandoffDisarm(&mLateHandoff);
    if(Disarm!=EFI_SUCCESS)FailStop(Disarm);
  }
}
STATIC BOOLEAN CanTryNextInstalledSystem(EFI_STATUS Status) {
  FinishSystemAttempt(&mLinuxApplication,Status);
  if(mLateHandoff.Phase!=PianoExitUnarmed || mLateHandoff.Busy ||
     mOwners.Report.Phase!=PianoProductOwnersRunning || mOwners.Report.Busy ||
     mOwners.Report.Clean || mOwners.Report.Retained || mOwners.Report.RetiredMask ||
     mOwners.Report.Origin!=PianoProductRequestNone)
    return FALSE;
  CONST PIANO_BOOT_POLICY_REPORT *Policy=PianoBootPolicyReport();
  if(!Policy || !Policy->Initialized || !Policy->ProtocolInstalled || Policy->Retained ||
     Policy->ServicesLost || Policy->Dispatching || Policy->Pumping ||
     Policy->ActiveAction!=PIANO_PRODUCT_ACTION_NONE || Policy->PendingAction!=PIANO_PRODUCT_ACTION_NONE ||
     Policy->RequestedCoreAction!=PianoUsbServiceActionBoot)
    return FALSE;
  if(mOwners.Report.RegisteredStartedMask&PIANO_OWNER_USB){
    PIANO_DWC3_SERVICE_STATUS Usb={0};
    if(PianoUsbControllerServiceGetStatus(&Usb)!=EFI_SUCCESS ||
       Usb.Revision!=1 || !Usb.Started || Usb.Phase!=PianoUsbServiceListening ||
       Usb.Action!=PianoUsbServiceActionNone || Usb.Retained || Usb.ServicesLost ||
       Usb.Busy || Usb.BulkActive || Usb.WorkPending)
      return FALSE;
  } else if(PianoProductOwnersResolveReturnedAction(&mOwners)!=EFI_NOT_READY) {
    // Revalidate the startup rollback proof before retrying without USB.
    return FALSE;
  }
  return TRUE;
}
STATIC EFI_STATUS ReturnToBootMenu(EFI_STATUS Status,CONST CHAR16 *Title,CONST CHAR16 *Detail) {
  if(Title && Detail){
    (VOID)PianoProductBootLogMessage(Title,Detail,Status,FALSE);
    gBS->Stall(2000000);
  }
  EFI_STATUS Cancel=PianoBootPolicyCancelExit();
  if(Cancel!=EFI_SUCCESS)FailStop(Cancel);
  return EFI_NOT_READY;
}
STATIC EFI_STATUS StartAndroid(EFI_HANDLE Image){
  mHandoffStage="android-boot";mHandoffFailure=L"System boot loader did not load or hand over";
  EFI_STATUS Status=PianoUsbControllerServiceLeaveHost();
  if(Status==EFI_NOT_READY)return ReturnToBootMenu(Status,L"USB device still in use",L"Unplug the USB device and try again");
  if(Status!=EFI_SUCCESS)FailStop(Status);
  (VOID)PianoProductBootLogMessage(L"Starting Android",NULL,EFI_SUCCESS,FALSE);
  mEfiImageStage="not-started";mEfiImageStatus=EFI_NOT_STARTED;
  Status=PianoFvApplicationRun(Image,&mAndroidBootGuid,NULL,0x2000000,&mAndroidApplication);
  FinishSystemAttempt(&mAndroidApplication,Status);
  EFI_STATUS Pending=PianoProductOwnersResolveReturnedAction(&mOwners);
  if(Pending!=EFI_NOT_READY)return Pending;
  if(Status==EFI_NOT_FOUND)return ReturnToBootMenu(Status,L"Could not start the system",L"Boot files unavailable");
  FailStop(Status==EFI_SUCCESS?EFI_ABORTED:Status);
  return EFI_ABORTED;
}
STATIC EFI_STATUS StartInstalledLinux(EFI_HANDLE Image){
  mHandoffStage="linux-boot-manager";mHandoffFailure=L"System boot loader did not load or hand over";
  mEfiImageStage="not-started";mEfiImageStatus=EFI_NOT_STARTED;
  CONST PIANO_BOOT_POLICY_REPORT *Policy=PianoBootPolicyReport();
  PIANO_BOOT_DISPATCH Dispatch={.Selection=Policy->BootSelection,.Number=Policy->BootOptionNumber,
    .SkipMenuInOrder=mStartupTarget==2,
    .DevicePath=Policy->BootDevicePath,.Options=Policy->BootOptions,.OptionsBytes=Policy->BootOptionsBytes,
    .PrepareSystem=PrepareInstalledSystem,.FinishSystem=PianoUsbControllerServiceFinishBoot,
    .CanTryNextSystem=CanTryNextInstalledSystem,.WatchdogExpired=InstalledSystemWatchdogExpired};
  EFI_STATUS Status;
  {
    BOOLEAN PreviousNavigation=PianoSetStandardKeyNavigation(TRUE);
    mLinuxActive=FALSE;
    Status=PianoStartBootOption(Image,&mLinuxBootDevice,&mLinuxApplication,&Dispatch);
    FinishSystemAttempt(&mLinuxApplication,Status);
    PianoSetStandardKeyNavigation(PreviousNavigation);
  }
  DEBUG((DEBUG_WARN,"PIANO_BOOT_MANAGER_RETURN status=%r\n",Status));
  UINT32 ResetAction=mLoaderResetAction;
  mLoaderResetAction=PIANO_PRODUCT_ACTION_NONE;
  if(ResetAction && (Status!=EFI_SUCCESS || !Dispatch.StartedSystem || !mLinuxApplication.StartReturned ||
     mLinuxApplication.Busy || mLinuxApplication.Cleanup!=EFI_SUCCESS || mLinuxApplication.Start!=EFI_SUCCESS))
    FailStop(Status==EFI_SUCCESS?EFI_COMPROMISED_DATA:Status);
  EFI_STATUS LinuxStatus=Status==EFI_SUCCESS?EFI_ABORTED:Status;
  mLinuxBootDevice=NULL;
  if(Dispatch.StartedMenu){
    if(Status!=EFI_SUCCESS && Status!=EFI_ABORTED)FailStop(Status);
    return EFI_NOT_READY;
  }
  // Preserve a real host action that arrived while the UKI was loading. A
  // failed local boot must never create another menu/countdown automatically.
  Status=PianoProductOwnersResolveReturnedAction(&mOwners);
  if(Status==EFI_NOT_READY){
    if(ResetAction){
      // A temporary UEFI boot can return to Android on a physical reset.
      // Serve the firmware UI request in this session, after loader cleanup.
      if(ResetAction==PIANO_PRODUCT_ACTION_REQUEST_REBOOT && TakeFirmwareSetup(TRUE))
        ResetAction=PIANO_PRODUCT_ACTION_SETUP;
      Status=PianoBootPolicyLoaderReset(ResetAction);
      if(Status!=EFI_SUCCESS)FailStop(Status);
      return EFI_NOT_READY;
    }
    if(Dispatch.SystemBlocked){
      if(LinuxStatus==EFI_NOT_READY)return ReturnToBootMenu(LinuxStatus,L"USB device still in use",L"Unplug the USB device and try again");
      FailStop(LinuxStatus);
    }
    if(Dispatch.Selection==PianoBootAutomatic && !Dispatch.StartedSystem){
      return LinuxStatus==EFI_NOT_FOUND?ReturnToBootMenu(LinuxStatus,NULL,NULL):
        ReturnToBootMenu(LinuxStatus,L"Could not start from the boot order",L"Back to the menu, please check the boot entries");
    }
    if(mEfiImageStatus!=EFI_SUCCESS&&mEfiImageStatus!=EFI_NOT_STARTED)
      mHandoffFailure=L"Linux boot identity check failed, update the firmware and boot image";
    else if(LinuxStatus==EFI_NOT_FOUND)mHandoffFailure=L"Linux not found, update the boot image";
    else if(LinuxStatus==EFI_TIMEOUT)mHandoffFailure=L"Timed out reading the Linux boot image";
    else if(LinuxStatus==EFI_UNSUPPORTED||LinuxStatus==EFI_LOAD_ERROR)mHandoffFailure=L"Unsupported Linux boot image format, update the image";
    FailStop(LinuxStatus);
  }
  return Status;
}
EFI_STATUS EFIAPI PianoProductCoreEntry(EFI_HANDLE Image,EFI_SYSTEM_TABLE *SystemTable) {
  if(Image==NULL || SystemTable==NULL)return EFI_INVALID_PARAMETER;
  BootLogStart();
  // Use the device tree from the validated BootShim handoff.
  CONST VOID *Fdt=NULL;
  EFI_STATUS Status=PianoProductReadBootHandoff(&Fdt,&mStartupTarget);
  if(Status==EFI_SUCCESS && Fdt==NULL)Status=EFI_COMPROMISED_DATA;
  BootLogStage("PAYLOAD",Status);
  if(Status!=EFI_SUCCESS){BootLogReturned();return Status;}
  ReportRequiredBackends();
  Status=PianoResetInitialize(Fdt);
  DEBUG((DEBUG_WARN,"PIANO_RESET_LAYOUT status=%r\n",Status));
  (VOID)PianoProductBootObjectsReemit(BootLogAlive);
  if(!BootLogAlive())FailStop(EFI_ABORTED);
  ObserveDisplay("before-foundation");
  if(mStartupTarget==1)(VOID)PianoProductDisplayCheckpoint("BEFORE DRIVERS",0);
  PianoNativeSetObserver(ObserveNative);
  PianoProbeFoundation();
  PianoNativeSetObserver(NULL);
  if(!BootLogAlive())FailStop(EFI_ABORTED);
  ObserveDisplay("after-foundation");
  if(mStartupTarget==1)(VOID)PianoProductDisplayCheckpoint("AFTER DRIVERS",2);
  mDisplayStartup=(PIANO_PRODUCT_DISPLAY_STARTUP_REPORT){.Revision=1,.KnownNoSideEffects=TRUE,.Status=EFI_NOT_STARTED};
  DEBUG((DEBUG_WARN,"PIANO_PRODUCT_DISPLAY_START status=%r inherited_gop=1 display_owner_refs=0 unused_cesta_media_startup_deferred=1 dcd_startup_dependencies_deferred=1 runtime_clock_api_preserved=1\n",mDisplayStartup.Status));
  ObserveDisplay("after-display-lease");
  // ClockDxe and RPMh are available after the foundation probe. Start the
  // keyboard boot ROM while discovering memory and storage, before USB.
  EFI_STATUS PogoStart=PianoPogoStart(Fdt);BOOLEAN PogoStarted=PogoStart==EFI_SUCCESS;
  DEBUG((DEBUG_WARN,"PIANO_PRODUCT_POGO_START status=%r owner=%u\n",PogoStart,PogoStarted));
  if(PogoStarted){
    mEarlyPogoStop=PianoPogoStop;
    PianoPogoAdvancePower();
  }
  // SEC already captured SMEM before enabling translation. Keep that report
  // for diagnostics; a second DXE read neither authorizes RAM nor gates boot.
  (VOID)PianoProductCaptureEarlySmem();
  // Bind the exact native Env implementation before calling its audited ABI.
  // This is a DDR/preloaded inventory, never permission to map or allocate RAM.
  Status=PianoRamPartitionInventory(FALSE,&mRamInventory);
  DEBUG((DEBUG_WARN,"PIANO_PRODUCT_RAM_ABI status=%r present=%u identity=%u abi=%u native_get_calls=0\n",
    Status,mRamInventory.Present,mRamInventory.IdentityVerified,mRamInventory.AbiVerified));
  if(mRamInventory.Retained || Status==EFI_ABORTED)FailStop(Status);
  if(Status==EFI_SUCCESS && mRamInventory.IdentityVerified && mRamInventory.AbiVerified) {
    Status=PianoRamPartitionInventory(TRUE,&mRamInventory);
    DEBUG((DEBUG_WARN,"PIANO_PRODUCT_RAM_INVENTORY status=%r valid=%u banks=%u preloaded=%lu fallback=%u ownership=0 high_allocation=0\n",
      Status,mRamInventory.DataValid,mRamInventory.BankCount,mRamInventory.PreloadedCount,mRamInventory.PotentialFallback));
    if(mRamInventory.Retained || Status==EFI_ABORTED)FailStop(Status);
    if(Status==EFI_SUCCESS && mRamInventory.DataValid) {
      for(UINTN I=0;I<mRamInventory.BankCount;++I)
        DEBUG((DEBUG_WARN,"PIANO_PRODUCT_RAM_BANK index=%u base=%lx bytes=%lx ownership=0\n",
          (UINT32)I,mRamInventory.Banks[I].Base,mRamInventory.Banks[I].AvailableLength));
      for(UINTN I=0;I<mRamInventory.PreloadedCount;++I)
        DEBUG((DEBUG_WARN,"PIANO_PRODUCT_RAM_PRELOADED index=%u base=%lx bytes=%lx raw_type=%u\n",
          (UINT32)I,mRamInventory.Preloaded[I].Base,mRamInventory.Preloaded[I].Size,mRamInventory.Preloaded[I].RawType));
    }
  }
  BootLogStage("INPUT",EFI_NOT_STARTED);
  Status=PianoStartKeys(Fdt);mInputStarted=Status==EFI_SUCCESS;BootLogStage("INPUT",Status);
  DEBUG((DEBUG_WARN,"PIANO_PRODUCT_INPUT_START status=%r started=%u\n",Status,mInputStarted));
  if(Status!=EFI_SUCCESS)FailStop(Status);
  // UFS connects its partitions as soon as it publishes the disk handles.
  Status=PianoExt4Register(Image,SystemTable);
  DEBUG((DEBUG_WARN,"PIANO_EXT4_DRIVER_BINDING status=%r\n",Status));
  PianoPogoAdvancePower();
  // The actual probe owns the clock/GDSC bring-up before the persistent UFS
  // action. Product never relies on an inherited ABL clock being sufficient.
  BootLogStage("UFS",EFI_NOT_STARTED);
  PianoUfsSetProbeAction(InitUfs);PianoProbeUfs(Fdt);BootLogStage("UFS",mUfsStatus);
  ObserveDisplay("after-ufs");
  if(mStartupTarget==1)(VOID)PianoProductDisplayCheckpoint("AFTER UFS",3);
  DEBUG((DEBUG_WARN,"PIANO_PRODUCT_UFS_START attempted=%u status=%r started=%u original_media_readonly=1\n",mUfsAttempted,mUfsStatus,mUfsStarted));
  if(!mUfsAttempted || !mUfsStarted){mBootLogStage=PianoUfsStartupStage();FailStop(mUfsStatus);}
  PianoPogoAdvancePower();
  PIANO_UFS_WINDOW_IO ProductStorageIo={0};
  mBootLogStage="UFS VOLUME";
  Status=PianoUfsProductTransportIo(&mProductVolume,&ProductStorageIo);
  if(Status!=EFI_SUCCESS)FailStop(Status);
  Status=PianoUfsProductVolumeOpen(&mProductVolume,&ProductStorageIo);
  DEBUG((DEBUG_WARN,"PIANO_PRODUCT_STORAGE_DISCOVERY status=%r provisioned=%u readonly_originals=1 format_performed=0\n",
    Status,mProductVolume.State.Provisioned));
  if(mProductVolume.State.Quarantined || mProductVolume.State.NeedsRecovery)FailStop(Status);
  if(Status==EFI_SUCCESS) {
    Status=PianoUfsProductTransportPublish(&mProductVolume);
    if(Status!=EFI_SUCCESS)FailStop(Status);
    DEBUG((DEBUG_WARN,"PIANO_PRODUCT_STORAGE_FAT_PUBLISHED writable=1 container_headers_excluded=1 nv_slots_private=1\n"));
  } else if(Status!=EFI_NOT_FOUND)FailStop(Status);
  mBootLogStage="UFS";
  Status=PianoNvFileStart();
  DEBUG((DEBUG_WARN,"PIANO_NV_FILE_BACKEND status=%r\n",Status));
  PianoAndroidLanguageImport();
  PianoProductBootLogReadLanguage();
  PianoPogoAdvancePower();
  (VOID)PianoBluetoothAddressInitialize();
  (VOID)PianoRtcOffsetInitialize();
  (VOID)PianoSpeakerCalibrationInitialize();
  (VOID)PianoWifiAddressInitialize();
  Status=PianoFastbootBlockReadInit();if(Status!=EFI_SUCCESS)FailStop(Status);
  CONST PIANO_FB_STORAGE *Storage=PianoFastbootBlockReadStorage();
  if(Storage==NULL || Storage->Ready(Storage->Context)!=EFI_SUCCESS)FailStop(EFI_NOT_READY);
  mCounterFrequency=GetPerformanceCounterProperties(&mCounterStart,&mCounterEnd);
  if(!mCounterFrequency || mCounterStart==mCounterEnd)FailStop(EFI_UNSUPPORTED);
  PIANO_DWC3_SERVICE_CONFIG UsbConfig={.Context=NULL,.NowUs=NowUs,.Storage=Storage,
    .BeforeRamlog=ProductDebugReplay,.ReportStatus=ProductReportStatus,.DeferConnect=mStartupTarget==2};
  BootLogStage("USB",EFI_NOT_STARTED);
  Status=PianoRawLinuxRegister(Image,SystemTable);if(Status!=EFI_SUCCESS)FailStop(Status);
  Status=PianoUsbControllerServiceStart(Fdt,&UsbConfig);BootLogStage("USB",Status);
  BOOLEAN UsbStarted=Status==EFI_SUCCESS;
  DEBUG((DEBUG_WARN,"PIANO_PRODUCT_USB_START status=%r controller_started=%u foreground_loop=0\n",Status,UsbStarted));
  if(!UsbStarted){
    EFI_STATUS Proof=Status==EFI_TIMEOUT?PianoUsbControllerGetStartupFailureProof(Fdt,&mStartupUsbProof):EFI_NOT_READY;
    if(Proof!=EFI_SUCCESS || !mStartupUsbProof.Valid)FailStop(Status);
    DEBUG((DEBUG_WARN,"PIANO_PRODUCT_USB_STARTUP_ROLLBACK start_status=%r proof_status=%r esp_boot_available=1 usb_available=0\n",Status,Proof));
  }
  ObserveDisplay("after-usb");
  BootLogStage("MENU",EFI_NOT_STARTED);
  Status=PianoBootPolicyInitialize(Image);if(Status!=EFI_SUCCESS)FailStop(Status);
  Status=PianoRefreshBootOptions();
  if(Status!=EFI_SUCCESS)DEBUG((DEBUG_WARN,"PIANO_BOOT_OPTIONS_REFRESH status=%r menu_fallback=1\n",Status));
  // Fdt was validated against the BootShim handoff and mapped input at PAYLOAD.
  INT32 Chosen=FdtPathOffset(Fdt,"/chosen"),BootArgsBytes=0;
  CONST CHAR8 *BootArgs=Chosen<0?NULL:FdtGetProp(Fdt,Chosen,"bootargs",&BootArgsBytes);
  Status=PianoBootPolicySetEntryBootArgs(BootArgs,BootArgsBytes>0?(UINTN)BootArgsBytes:0);
  if(Status!=EFI_SUCCESS)FailStop(Status);
  Status=PianoBootPolicySetStartupTarget(mStartupTarget);if(Status!=EFI_SUCCESS)FailStop(Status);
  if(!UsbStarted){Status=PianoBootPolicySetUsbStartupFailure(Fdt,&mStartupUsbProof);if(Status!=EFI_SUCCESS)FailStop(Status);}
  EFI_GUID Guid=PIANO_PRODUCT_RUNTIME_PROTOCOL_GUID;PIANO_PRODUCT_RUNTIME_PROTOCOL *Runtime=NULL;
  Status=gBS->LocateProtocol(&Guid,NULL,(VOID **)&Runtime);
  if(Status!=EFI_SUCCESS || Runtime==NULL || Runtime->Revision!=PIANO_PRODUCT_RUNTIME_REVISION)FailStop(EFI_NOT_READY);
  // Touch and keyboard transfers begin in the shared pump after registration.
  PianoPogoAdvancePower();
  EFI_STATUS TouchStart=PianoTouchStart(Fdt);BOOLEAN TouchStarted=TouchStart==EFI_SUCCESS;
  DEBUG((DEBUG_WARN,"PIANO_PRODUCT_TOUCH_START status=%r owner=%u\n",TouchStart,TouchStarted));
  // Touch owns the GPI channels and closes their domain before USB and UFS.
  PIANO_PRODUCT_OWNERS_CONFIG Config={.Revision=1,.Fdt=Fdt,.ExpectedOwnerMask=PIANO_OWNER_ALL_MASK,
    .StartedOwnerMask=(PIANO_OWNER_CORE_MASK&~(UsbStarted?0:PIANO_OWNER_USB))|(mDisplayStartup.Held?PIANO_OWNER_DISPLAY:0)|(PogoStarted?PIANO_OWNER_POGO:0)|(TouchStarted?(PIANO_OWNER_TOUCH|PIANO_OWNER_GPI):0),
    .AbsentOwnerMask=PIANO_OWNER_USB_HOST|(PogoStarted?0:PIANO_OWNER_POGO)|(TouchStarted?0:(PIANO_OWNER_TOUCH|PIANO_OWNER_GPI))|(UsbStarted?0:PIANO_OWNER_USB)|(mDisplayStartup.Held?0:PIANO_OWNER_DISPLAY),
    .StartupUsbProof=UsbStarted?NULL:&mStartupUsbProof,
    .Runtime=Runtime,.InputContext=NULL,.StopInput=StopInput,.PogoContext=NULL,.StopPogo=mEarlyPogoStop,.TouchContext=NULL,.StopTouch=PianoTouchStop,
    .DisplayContext=mDisplayStartup.LeaseContext,.StopDisplay=PianoProductDisplayStop,.DisplayStartup=mDisplayStartup};
  Status=PianoProductOwnersInitialize(&mOwners,&Config);if(Status!=EFI_SUCCESS)FailStop(Status);
  mEarlyPogoStop=NULL;
  PIANO_LATE_HANDOFF_ENV Late={.Context=Image,.Services=gBS,.SystemTable=SystemTable,
    .ParentImage=Image,.Owners=&mOwners,.BootServicesAlive=LateServicesAlive,
    .CheckMemory=PianoProductMemoryCheck,.ValidateMemory=PianoProductMemoryValidate,.FailStop=LateFailStop,
    .ValidateRaw=PianoRawLinuxPrepared,.ValidateEfiImage=ValidateInstalledEfiImage};
  Status=PianoLateHandoffInitialize(&mLateHandoff,&Late);if(Status!=EFI_SUCCESS)FailStop(Status);
  Status=PianoDeviceTreeFixupInstall(BootLogAlive,PianoProductMemoryValidateDtb);if(Status!=EFI_SUCCESS)FailStop(Status);
  Status=RegisterInstalledSystemReset();
  if(Status!=EFI_SUCCESS)DEBUG((DEBUG_WARN,"PIANO_LOADER_RESET registration=%r\n",Status));
  // Queue a single F12 action without changing the boot picker's default.
  if(TakeFirmwareSetup(FALSE)){
    Status=Runtime->RequestAction(Runtime,PIANO_PRODUCT_ACTION_SETUP);
    if(Status!=EFI_SUCCESS)DEBUG((DEBUG_WARN,"PIANO_FIRMWARE_SETUP request=%r\n",Status));
  }
  DEBUG((DEBUG_WARN,"PIANO_PRODUCT_LATE_EXIT provider_bound=1 phase=unarmed standard_efi=1\n"));
  // Proprietary DXE drivers and core hardware owners have finished initializing
  // inside low 4 GiB. Promote unreserved, non-CMA cold DDR rows to standard
  // EfiConventionalMemory so Linux, Windows and macOS loaders can allocate freely.
  Status=PianoProductMemoryPromoteHighConventional();
  if(Status!=EFI_SUCCESS)DEBUG((DEBUG_WARN,"PIANO_MEMORY_PROMOTE_SKIP status=%r\n",Status));
  Status=PianoLoadDriverOptions(Image);
  if(Status!=EFI_SUCCESS)DEBUG((DEBUG_WARN,"PIANO_DRIVER_OPTIONS status=%r\n",Status));
  CONST UINTN StartupKeysMs=1000;
  (VOID)PianoProductBootLogMessage(L"Preparing to start",L"Esc: boot options  F12: firmware settings",EFI_SUCCESS,FALSE);
  UINT64 WindowStart=NowUs(NULL);
  Status=PianoBootPolicyStartupWindow(StartupKeysMs);
  if(Status!=EFI_SUCCESS)FailStop(Status);
  BOOLEAN UsbActive=UsbStarted && !PianoBootPolicyReport()->Usb.Deferred;
  DEBUG((DEBUG_WARN,"PIANO_PRODUCT_BOOT_WINDOW status=%r budget_ms=%u f12_setup=1 esc_boot_menu=1 volume_boot_menu=1 usb_pumped=%u entry_hint=%u default_action=%u target=%u elapsed_ms=%lu\n",Status,
    (UINT32)StartupKeysMs,UsbActive,(UINT32)PianoBootPolicyReport()->Entry,PianoBootPolicyReport()->StartupDefaultAction,mStartupTarget,
    (NowUs(NULL)-WindowStart)/1000));
  DEBUG((DEBUG_WARN,"PIANO_PRODUCT_CORE_READY one_shared_core=1 auto_simpleinit=%u auto_stable=%u f12_setup=1 usb_background=%u\n",
    (UINT32)(PianoBootPolicyReport()->StartupDefaultAction==PIANO_PRODUCT_ACTION_SIMPLEINIT),(UINT32)(PianoBootPolicyReport()->StartupDefaultAction==PIANO_PRODUCT_ACTION_REQUEST_BOOT_STABLE),UsbActive));
  BootLogStage("MENU",EFI_SUCCESS);
  if(mStartupTarget==1)(VOID)PianoProductDisplayCheckpoint("BEFORE SIMPLEINIT",4);
  for(;;) {
    Status=PianoBootPolicyRun();
    // Firmware settings may have changed PlatformLang.
    PianoProductBootLogReadLanguage();
    PianoDwc3ServiceReplayStartup();
    if(Status==EFI_END_OF_FILE) {
      CONST PIANO_BOOT_POLICY_REPORT *Policy=PianoBootPolicyReport();
      if(Policy && (Policy->RequestedCoreAction==PianoUsbServiceActionReboot ||
         Policy->RequestedCoreAction==PianoUsbServiceActionContinue)){
        Status=CompleteCoreAction(Image);
        FailStop(Status==EFI_SUCCESS?EFI_ABORTED:Status);
      }
      // An acknowledged host action can arrive while a UI return is pending.
      // Observe its real service ledger before using an older UI reason.
      Status=PianoProductOwnersResolveReturnedAction(&mOwners);
      if(Status==EFI_NOT_READY && PianoBootPolicyReport()->RequestedCoreAction==PianoUsbServiceActionBoot) {
        Status=Policy->BootSelection==PianoBootStockAndroid?StartAndroid(Image):StartInstalledLinux(Image);
        if(Status==EFI_NOT_READY)continue;
      }
      if(Status!=EFI_SUCCESS)FailStop(Status);
      // RAM boot cannot use the external host filesystem.
      if(mOwners.Report.RequestedAction==PianoUsbServiceActionBoot){
        EFI_STATUS Host=PianoUsbControllerServiceLeaveHost();
        if(Host==EFI_NOT_READY){
          (VOID)ReturnToBootMenu(Host,L"USB device still in use",L"Unplug the USB device and try again");
          continue;
        }
        if(Host!=EFI_SUCCESS)FailStop(Host);
      }
      Status=CompleteCoreAction(Image);
      FailStop(Status==EFI_SUCCESS?EFI_ABORTED:Status);
    }
    if(Status!=EFI_SUCCESS && Status!=EFI_ABORTED)FailStop(Status);
    Status=Runtime->Pump(Runtime,PIANO_PRODUCT_PUMP_APP,1000);
    if(Status!=EFI_SUCCESS && Status!=EFI_NOT_READY)FailStop(Status);
    gBS->Stall(1000);
  }
}
