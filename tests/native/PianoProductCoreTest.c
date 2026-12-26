// SPDX-License-Identifier: BSD-2-Clause-Patent
// Include the actual Core; GC removes startup hardware paths from this host test.
#define MDEPKG_NDEBUG
#include "../../uefi/core/product/PianoProductCore.c"
#define PIANO_PRODUCT_NATIVE_LATE 1
#define _PCD_GET_MODE_32_PcdMaximumLinkedListLength 1024
#include "LinkedList.c"
#include "ResetSystem.h"
#undef REPORT_STATUS_CODE
#define REPORT_STATUS_CODE(Type,Value) ((VOID)0)
#include "ResetSystem.c"
#include <assert.h>
#include <setjmp.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

EFI_BOOT_SERVICES *gBS;
EFI_SYSTEM_TABLE *gST;
EFI_RUNTIME_SERVICES *gRT;
EFI_GUID gEfiLoadedImageProtocolGuid={.Data1=1};
EFI_GUID gEfiGlobalVariableGuid={.Data1=3};
EFI_GUID gEdkiiPlatformSpecificResetHandlerProtocolGuid=EDKII_PLATFORM_SPECIFIC_RESET_HANDLER_PROTOCOL_GUID;
STATIC EFI_BOOT_SERVICES Services;
STATIC EFI_SYSTEM_TABLE System;
STATIC EFI_LOADED_IMAGE_PROTOCOL ChildLoaded;
STATIC EFI_LOADED_IMAGE_PROTOCOL ManagerLoaded,InnerLoaded;
STATIC UINT32 DeviceTree[10];
STATIC EFI_CONFIGURATION_TABLE FdtTable;
EFI_GUID gFdtTableGuid={.Data1=2};
STATIC PIANO_PRODUCT_RUNTIME_PROTOCOL Runtime;
STATIC PIANO_BOOT_POLICY_REPORT Policy;
STATIC jmp_buf Escape;
STATIC UINTN CoreId,ManagerId,ChildId,InnerId,EspId,OtherId;
#define CORE ((EFI_HANDLE)&CoreId)
#define MANAGER ((EFI_HANDLE)&ManagerId)
#define CHILD ((EFI_HANDLE)&ChildId)
#define INNER ((EFI_HANDLE)&InnerId)
#define ESP ((EFI_HANDLE)&EspId)
#define OTHER ((EFI_HANDLE)&OtherId)
STATIC UINT32 Count,Handles;
STATIC EFI_STATUS HandleStatus,FailureStatus;
STATIC EFI_STATUS EspStatus,LoadStatus,HostStatus;
STATIC EFI_STATUS DisarmStatus;
STATIC BOOLEAN UsbHostActive;
STATIC EFI_DEVICE_PATH_PROTOCOL BootPath;
STATIC BOOLEAN MenuLaunch,CheckFallback;
STATIC UINTN HostLeaves,BootCancels,Disarms;
STATIC PIANO_USB_SERVICE_ACTION BootUsbAction;
STATIC EFI_STATUS CodeStatus;
STATIC struct {MEMMAP_DEVICE_PATH Memory;EFI_DEVICE_PATH_PROTOCOL End;} KernelPath;
STATIC UINT8 UkiBytes[8192];
STATIC UINT8 KernelBytes[8192];
STATIC UINT32 FileLoads;
STATIC UINTN Restricts,DiagnosticPumps,DiagnosticStalls,RuntimePumps;
STATIC UINT32 RetainedObservers;
STATIC EFI_STATUS RestrictStatus;
STATIC BOOLEAN ExitDuringDiagnosticPump;
STATIC BOOLEAN ResetDuringDiagnosticPump,ResetReached;
STATIC EFI_STATUS RetireStatus;
STATIC UINT32 Retires,ResetArms;
STATIC PIANO_USB_SERVICE_ACTION DiagnosticAction;
STATIC BOOLEAN DiagnosticResetBlocked;
STATIC CONST CHAR16 *FailureDetail;
STATIC EFI_STATUS AndroidNvStatus,AndroidFsStatus,AndroidTouchStatus,AndroidPogoStatus;
STATIC UINT32 AndroidOrder[4],AndroidSteps;
STATIC BOOLEAN AndroidTesting;
STATIC BOOLEAN RequestReset,RejectExit,AtRuntime;
STATIC EFI_TPL CurrentTpl;
STATIC EFI_RESET_TYPE LoaderType;
STATIC UINT32 LoaderAction,VariableAttributes;
STATIC UINT64 Indications;
STATIC UINTN VariableSize,VariableSaves,ImageExits,HardwareResets;
STATIC EFI_STATUS SaveStatus;
STATIC jmp_buf LoaderExit;

VOID *EFIAPI AllocatePool(UINTN Size){return malloc(Size);}
VOID EFIAPI FreePool(VOID *Data){free(Data);}
BOOLEAN EFIAPI EfiAtRuntime(VOID){return AtRuntime;}
BOOLEAN EFIAPI EfiGoneVirtual(VOID){return FALSE;}
EFI_TPL EFIAPI EfiGetCurrentTpl(VOID){return CurrentTpl;}
VOID EFIAPI ResetCold(VOID){assert(AtRuntime&&!gST->BootServices);++HardwareResets;}
VOID EFIAPI ResetWarm(VOID){assert(FALSE);}
VOID EFIAPI ResetShutdown(VOID){assert(FALSE);}
VOID EFIAPI ResetPlatformSpecific(UINTN Bytes,VOID *Data){(VOID)Bytes;(VOID)Data;assert(FALSE);}
STATIC EFI_STATUS EFIAPI LocateReset(EFI_GUID *Guid,VOID *Registration,VOID **Interface){
  assert(Guid==&gEdkiiPlatformSpecificResetHandlerProtocolGuid&&!Registration);
  *Interface=&mPlatformSpecificResetHandler.ResetNotification;
  return EFI_SUCCESS;
}
STATIC EFI_STATUS EFIAPI ExitLoader(EFI_HANDLE Image,EFI_STATUS Status,UINTN Size,CHAR16 *Data){
  assert(Image==MANAGER&&Status==EFI_SUCCESS&&!Size&&!Data&&!LoaderAction);
  ++ImageExits;
  if(RejectExit)return EFI_INVALID_PARAMETER;
  longjmp(LoaderExit,1);
}
STATIC EFI_STATUS EFIAPI GetIndications(CHAR16 *Name,EFI_GUID *Guid,UINT32 *Attributes,UINTN *Size,VOID *Data){
  assert(Guid==&gEfiGlobalVariableGuid&&!memcmp(Name,L"OsIndications",sizeof(L"OsIndications")));
  assert(*Size==sizeof(Indications)&&!mLinuxActive);
  *Size=VariableSize;
  *Attributes=VariableAttributes;
  memcpy(Data,&Indications,sizeof(Indications));
  return EFI_SUCCESS;
}
STATIC EFI_STATUS EFIAPI SetIndications(CHAR16 *Name,EFI_GUID *Guid,UINT32 Attributes,UINTN Size,VOID *Data){
  assert(Guid==&gEfiGlobalVariableGuid&&!memcmp(Name,L"OsIndications",sizeof(L"OsIndications")));
  assert(Attributes==VariableAttributes&&Size==sizeof(Indications)&&!mLinuxActive);
  memcpy(&Indications,Data,Size);
  return EFI_SUCCESS;
}
EFI_STATUS PianoBootPolicyLoaderReset(UINT32 Action){
  assert(!mLinuxActive&&!mLinuxApplication.Busy&&!mLinuxBootDevice&&!LoaderAction);
  LoaderAction=Action;
  return EFI_SUCCESS;
}

EFI_STATUS PianoNvFileSave(BOOLEAN Freeze){
  if(!Freeze){++VariableSaves;return SaveStatus;}
  if(AndroidTesting){assert(AndroidSteps<ARRAY_SIZE(AndroidOrder));AndroidOrder[AndroidSteps++]=1;}
  return AndroidNvStatus;
}
EFI_STATUS PianoStorageCloseFilesystems(VOID){
  if(AndroidTesting){assert(AndroidSteps<ARRAY_SIZE(AndroidOrder));AndroidOrder[AndroidSteps++]=2;}
  return AndroidFsStatus;
}

STATIC EFI_STATUS EFIAPI Handle(EFI_HANDLE Image,EFI_GUID *Guid,VOID **Interface){
  assert(Guid==&gEfiLoadedImageProtocolGuid);++Handles;
  if(Image==MANAGER)*Interface=&ManagerLoaded;
  else if(Image==INNER)*Interface=&InnerLoaded;
  else {assert(Image==CHILD);*Interface=&ChildLoaded;}
  return HandleStatus;
}
INTN EFIAPI CompareMem(CONST VOID *A,CONST VOID *B,UINTN N){return memcmp(A,B,N);}
VOID *EFIAPI CopyMem(VOID *D,CONST VOID *S,UINTN N){return memmove(D,S,N);}
VOID *EFIAPI ZeroMem(VOID *D,UINTN N){return memset(D,0,N);}
UINT32 EFIAPI Fdt32ToCpu(UINT32 V){return __builtin_bswap32(V);}
INT32 EFIAPI FdtCheckHeader(CONST VOID *Tree){assert(Tree==DeviceTree);return 0;}
EFI_STATUS PianoProductMemoryValidateDtb(CONST VOID *Tree,UINTN Bytes){assert(Tree==DeviceTree&&Bytes==sizeof(DeviceTree));return EFI_SUCCESS;}
EFI_STATUS PianoProductMemoryValidateCode(CONST VOID *Base,UINT64 Bytes){assert((Base==ManagerLoaded.ImageBase&&Bytes==ManagerLoaded.ImageSize)||(Base==mLinuxApplication.BaseIdentity&&Bytes==mLinuxApplication.SizeIdentity));return CodeStatus;}
BOOLEAN PianoUsbControllerHostFailed(VOID){return FALSE;}
VOID PianoProductMemoryGetDiagnostic(PIANO_PRODUCT_MEMORY_DIAGNOSTIC *Report){memset(Report,0,sizeof(*Report));Report->CaptureStatus=Report->DtbStatus=EFI_NOT_STARTED;}
CONST PIANO_BOOT_POLICY_REPORT *PianoBootPolicyReport(VOID){return &Policy;}
BOOLEAN PianoSetStandardKeyNavigation(BOOLEAN Enable){(VOID)Enable;return FALSE;}
EFI_STATUS PianoUsbControllerServicePrepareBoot(CONST EFI_DEVICE_PATH_PROTOCOL *Path){
  assert(Path==&BootPath);++HostLeaves;return EFI_SUCCESS;
}
VOID PianoUsbControllerServiceFinishBoot(VOID){}
EFI_STATUS PianoBootPolicyCancelExit(VOID){++BootCancels;return EFI_SUCCESS;}
EFI_STATUS PianoStartBootOption(EFI_HANDLE Parent,EFI_HANDLE *Device,PIANO_FV_APPLICATION *Application,
  PIANO_BOOT_DISPATCH *Dispatch){
  assert(Parent==CORE&&Device==&mLinuxBootDevice&&Application==&mLinuxApplication&&!mLinuxActive);
  assert(Dispatch->SkipMenuInOrder==(mStartupTarget==2));
  Application->StartCalled=FALSE;
  if(MenuLaunch){Dispatch->StartedMenu=TRUE;*Device=NULL;return LoadStatus;}
  *Device=EspStatus==EFI_SUCCESS?ESP:NULL;
  if(EspStatus!=EFI_SUCCESS)return EspStatus;
  assert(Dispatch->Selection==Policy.BootSelection && Dispatch->PrepareSystem(&BootPath)==EFI_SUCCESS && mLinuxActive);
  Application->StartCalled=Dispatch->StartedSystem=TRUE;
  if(RequestReset){
    Application->Busy=TRUE;
    Application->StartReturned=FALSE;
    if(!setjmp(LoaderExit)){
      gRT->ResetSystem(LoaderType,EFI_SUCCESS,0,NULL);
      assert(!"ResetSystem returned to the loader");
    }
    Application->StartReturned=TRUE;
    Application->Busy=FALSE;
    Application->Image=NULL;
    Application->Start=Application->Cleanup=EFI_SUCCESS;
  }
  if(CheckFallback)assert(!Dispatch->CanTryNextSystem(LoadStatus));
  ++FileLoads;return LoadStatus;
}
EFI_STATUS PianoProductOwnersResolveReturnedAction(PIANO_PRODUCT_OWNERS *Owners){assert(Owners==&mOwners);return HostStatus;}
EFI_STATUS PianoLateHandoffDisarm(PIANO_LATE_HANDOFF *Late){
  assert(Late==&mLateHandoff&&Late->Phase==PianoExitArmed);++Disarms;
  if(DisarmStatus==EFI_SUCCESS)Late->Phase=PianoExitUnarmed;
  return DisarmStatus;
}
BOOLEAN PianoProductDisplayRetained(VOID){return (RetainedObservers&BIT0)!=0;}
BOOLEAN PianoDisplaySmmuRetained(VOID){return (RetainedObservers&BIT1)!=0;}
BOOLEAN PianoFrameBufferMappingRetained(VOID){return (RetainedObservers&BIT2)!=0;}
BOOLEAN PianoDisplayClockRetained(VOID){return (RetainedObservers&BIT3)!=0;}
BOOLEAN PianoProductDisplayOwnerRetained(VOID){return (RetainedObservers&BIT4)!=0;}
EFI_STATUS PianoUsbControllerRestrictToDiagnostics(BOOLEAN AllowReboot){
  ++Restricts;assert(!Count&&!RuntimePumps);
  if(!AllowReboot)DiagnosticResetBlocked=TRUE;
  return RestrictStatus;
}
EFI_STATUS PianoUsbControllerPumpDiagnostics(UINTN BudgetUs){
  assert(BudgetUs==1000&&Restricts>=1&&mFailureDiagnostics&&!Count&&!RuntimePumps);
  ++DiagnosticPumps;
  if(ExitDuringDiagnosticPump){mBootLogExited=TRUE;System.BootServices=NULL;return EFI_SUCCESS;}
  if(ResetDuringDiagnosticPump && !DiagnosticResetBlocked)return EFI_SUCCESS;
  return DiagnosticPumps==3?EFI_DEVICE_ERROR:EFI_SUCCESS;
}
EFI_STATUS PianoUsbControllerServiceGetStatus(PIANO_DWC3_SERVICE_STATUS *Usb){
  memset(Usb,0,sizeof(*Usb));Usb->Revision=1;Usb->Started=TRUE;Usb->HostActive=UsbHostActive;
  Usb->Phase=ResetDuringDiagnosticPump&&!DiagnosticResetBlocked?PianoUsbServiceStopRequested:PianoUsbServiceListening;
  Usb->Action=ResetDuringDiagnosticPump&&!DiagnosticResetBlocked?DiagnosticAction:PianoUsbServiceActionNone;
  if(BootUsbAction!=PianoUsbServiceActionNone){
    Usb->Phase=PianoUsbServiceStopRequested;Usb->Action=BootUsbAction;
  }
  return EFI_SUCCESS;
}
EFI_STATUS PianoProductOwnersRetire(PIANO_PRODUCT_OWNERS *Owners){
  assert(Owners==&mOwners&&!mFailureDiagnostics);++Retires;
  if(RetireStatus!=EFI_SUCCESS){Owners->Report.Retained=TRUE;return RetireStatus;}
  Owners->Report.Clean=TRUE;Owners->Report.AllowedAction=DiagnosticAction;
  return EFI_SUCCESS;
}
EFI_STATUS PianoLateHandoffArmReset(PIANO_LATE_HANDOFF *Late,EFI_HANDLE Image){
  assert(Late==&mLateHandoff&&Image==CORE&&Retires==1&&mOwners.Report.Clean);++ResetArms;return EFI_SUCCESS;
}
EFI_STATUS PianoResetExecute(CONST PIANO_PRODUCT_OWNERS *Owners,EFI_HANDLE Image){
  assert(Owners==&mOwners&&Image==CORE&&ResetArms==1&&Owners->Report.Clean);
  ResetReached=TRUE;longjmp(Escape,1);return EFI_ABORTED;
}
STATIC EFI_STATUS EFIAPI DiagnosticStall(UINTN Microseconds){
  assert(Microseconds==1000&&mFailureDiagnostics&&BootLogAlive());++DiagnosticStalls;return EFI_SUCCESS;
}
STATIC EFI_STATUS EFIAPI UnexpectedRuntimePump(PIANO_PRODUCT_RUNTIME_PROTOCOL *This,UINT32 Reason,UINTN BudgetUs){
  (VOID)This;(VOID)Reason;(VOID)BudgetUs;++RuntimePumps;assert(!"error screen must not dispatch runtime owners or actions");return EFI_DEVICE_ERROR;
}
CONST CHAR8 *PianoUfsStartupDiagnostic(VOID){return NULL;}
INTN EFIAPI AsciiStrCmp(CONST CHAR8 *A,CONST CHAR8 *B){return strcmp(A,B);}
INTN EFIAPI AsciiStrnCmp(CONST CHAR8 *A,CONST CHAR8 *B,UINTN N){return strncmp(A,B,N);}
UINT64 EFIAPI GetPerformanceCounter(VOID){assert(!"disabled boot log must not sample time");return 0;}
UINT64 EFIAPI GetTimeInNanoSecond(UINT64 Ticks){(VOID)Ticks;return 0;}
EFI_STATUS PianoProductBootLogStage(CONST CHAR8 *Name,EFI_STATUS Status,UINT64 Elapsed){
  (VOID)Name;(VOID)Status;(VOID)Elapsed;assert(!"boot log is disabled");return EFI_SUCCESS;
}
EFI_STATUS PianoProductBootLogMessage(CONST CHAR16 *Title,CONST CHAR16 *Detail,EFI_STATUS Status,BOOLEAN Failed){
  assert(Title&&Detail);if(Failed){FailureStatus=Status;FailureDetail=Detail;}return EFI_SUCCESS;
}
VOID EFIAPI CpuDeadLoop(VOID){longjmp(Escape,1);}

STATIC VOID Reset(VOID){
  memset(&Services,0,sizeof(Services));memset(&System,0,sizeof(System));
  memset(&mOwners,0,sizeof(mOwners));memset(&mLateHandoff,0,sizeof(mLateHandoff));
  memset(&mLinuxApplication,0,sizeof(mLinuxApplication));memset(&Policy,0,sizeof(Policy));
  memset(&Runtime,0,sizeof(Runtime));Runtime.Pump=UnexpectedRuntimePump;mOwners.Config.Runtime=&Runtime;
  memset(&ChildLoaded,0,sizeof(ChildLoaded));
  Services.HandleProtocol=Handle;gBS=&Services;gST=&System;System.BootServices=gBS;
  mBootLogEnabled=mBootLogExited=FALSE;mBootLogStage="MENU";
  mStartupTarget=0;
  mLinuxActive=TRUE;mLinuxBootDevice=ESP;
  mLinuxApplication.Image=MANAGER;mLinuxApplication.StartCalled=TRUE;
  ChildLoaded=(EFI_LOADED_IMAGE_PROTOCOL){.Revision=EFI_LOADED_IMAGE_PROTOCOL_REVISION,
    .ParentHandle=MANAGER,.DeviceHandle=NULL,.SystemTable=&System,.ImageBase=&ChildId,
    .ImageSize=4096,.ImageCodeType=EfiLoaderCode,.ImageDataType=EfiLoaderData};
  ManagerLoaded=ChildLoaded;ManagerLoaded.ParentHandle=CORE;ManagerLoaded.DeviceHandle=ESP;
  ManagerLoaded.ImageBase=&ManagerId;
  mLinuxApplication.LoadedIdentity=&ManagerLoaded;mLinuxApplication.BaseIdentity=ManagerLoaded.ImageBase;
  mLinuxApplication.SizeIdentity=ManagerLoaded.ImageSize;mLinuxApplication.Busy=TRUE;
  InnerLoaded=ChildLoaded;InnerLoaded.ImageBase=&InnerId;
  memset(DeviceTree,0,sizeof(DeviceTree));DeviceTree[1]=__builtin_bswap32(sizeof(DeviceTree));
  FdtTable=(EFI_CONFIGURATION_TABLE){gFdtTableGuid,DeviceTree};System.ConfigurationTable=&FdtTable;System.NumberOfTableEntries=1;
  Policy.RequestedCoreAction=PianoUsbServiceActionBoot;
  Count=Handles=0;HandleStatus=EFI_SUCCESS;
  FailureStatus=EFI_NOT_STARTED;
  FailureDetail=NULL;
  EspStatus=LoadStatus=EFI_SUCCESS;HostStatus=EFI_NOT_READY;FileLoads=0;
  MenuLaunch=CheckFallback=FALSE;HostLeaves=BootCancels=Disarms=0;
  DisarmStatus=EFI_SUCCESS;BootUsbAction=PianoUsbServiceActionNone;UsbHostActive=FALSE;
  mHandoffFailure=NULL;mHandoffStage="not-started";
  Restricts=DiagnosticPumps=DiagnosticStalls=RuntimePumps=RetainedObservers=0;
  RestrictStatus=EFI_NOT_READY;ExitDuringDiagnosticPump=FALSE;mFailureDiagnostics=FALSE;mFailureStatus=EFI_NOT_STARTED;
  ResetDuringDiagnosticPump=ResetReached=FALSE;RetireStatus=EFI_SUCCESS;Retires=ResetArms=0;
  DiagnosticAction=PianoUsbServiceActionReboot;
  DiagnosticResetBlocked=FALSE;
  CodeStatus=EFI_SUCCESS;
  memset(&KernelPath,0,sizeof(KernelPath));
  KernelPath.Memory.Header=(EFI_DEVICE_PATH_PROTOCOL){HARDWARE_DEVICE_PATH,HW_MEMMAP_DP,{sizeof(MEMMAP_DEVICE_PATH),0}};
  KernelPath.Memory.MemoryType=EfiLoaderData;
  KernelPath.Memory.StartingAddress=(UINTN)mLinuxApplication.BaseIdentity;
  KernelPath.Memory.EndingAddress=(UINTN)mLinuxApplication.BaseIdentity+mLinuxApplication.SizeIdentity-1;
  KernelPath.End=(EFI_DEVICE_PATH_PROTOCOL){END_DEVICE_PATH_TYPE,END_ENTIRE_DEVICE_PATH_SUBTYPE,{4,0}};
}
STATIC VOID Put16(UINT8 *P,UINT16 V){P[0]=(UINT8)V;P[1]=(UINT8)(V>>8);}
STATIC VOID Put32(UINT8 *P,UINT32 V){Put16(P,(UINT16)V);Put16(P+2,(UINT16)(V>>16));}
STATIC VOID DirectKernel(VOID){
  memset(UkiBytes,0,sizeof(UkiBytes));
  Put16(UkiBytes,0x5a4d);Put32(UkiBytes+60,64);Put32(UkiBytes+64,0x4550);
  Put16(UkiBytes+68,0xaa64);Put16(UkiBytes+70,1);Put16(UkiBytes+84,112);
  UINT8 *Opt=UkiBytes+88;Put16(Opt,0x20b);Put32(Opt+56,sizeof(UkiBytes));Put32(Opt+60,512);Put16(Opt+68,10);
  UINT8 *Section=Opt+112;memcpy(Section,".linux",6);Put32(Section+8,1024);Put32(Section+12,4096);
  UINT8 *Kernel=UkiBytes+4096;
  Put16(Kernel,0x5a4d);Put32(Kernel+60,64);Put32(Kernel+64,0x4550);
  Put16(Kernel+68,0xaa64);Put16(Kernel+70,1);Put16(Kernel+84,112);Put16(Kernel+86,2);
  Opt=Kernel+88;Put16(Opt,0x20b);Put32(Opt+16,4096);Put32(Opt+32,4096);Put32(Opt+36,512);
  Put32(Opt+56,8192);Put32(Opt+60,512);Put16(Opt+68,10);
  Section=Opt+112;memcpy(Section,".text",5);Put32(Section+8,512);Put32(Section+12,4096);
  Put32(Section+16,512);Put32(Section+20,512);Put32(Section+36,0x60000020);
  mLinuxApplication.BaseIdentity=UkiBytes;mLinuxApplication.SizeIdentity=sizeof(UkiBytes);
  KernelPath.Memory.StartingAddress=(UINTN)Kernel;KernelPath.Memory.EndingAddress=(UINTN)Kernel+1023;
  memset(KernelBytes,0,sizeof(KernelBytes));memcpy(KernelBytes+4096,Kernel+512,512);
  ManagerLoaded.ImageBase=KernelBytes;ManagerLoaded.ImageSize=sizeof(KernelBytes);
  ManagerLoaded.FilePath=&KernelPath.Memory.Header;
}
STATIC VOID EfiAdmission(VOID){
  Reset();assert(ValidateInstalledEfiImage(CORE,CHILD,&ChildLoaded)==EFI_SUCCESS&&!Count);
  Reset();ChildLoaded.ParentHandle=INNER;ChildLoaded.DeviceHandle=NULL;
  assert(ValidateInstalledEfiImage(CORE,CHILD,&ChildLoaded)==EFI_SUCCESS&&!Count);
#define BAD_EFI(Change) do{Reset();Change;assert(ValidateInstalledEfiImage(CORE,CHILD,&ChildLoaded)!=EFI_SUCCESS&&!Count);}while(0)
  BAD_EFI(mLinuxActive=FALSE);BAD_EFI(mLinuxApplication.StartReturned=TRUE);
  BAD_EFI(mLinuxApplication.Busy=FALSE);BAD_EFI(mLinuxApplication.EbsObserved=TRUE);
  BAD_EFI(ManagerLoaded.ParentHandle=OTHER);BAD_EFI(ManagerLoaded.DeviceHandle=OTHER);
  BAD_EFI(mLinuxApplication.LoadedIdentity=&ChildLoaded);BAD_EFI(ManagerLoaded.ImageSize++);
  BAD_EFI(ChildLoaded.ParentHandle=CORE);
  BAD_EFI(ChildLoaded.ParentHandle=CHILD);BAD_EFI(ChildLoaded.Revision=0);
  BAD_EFI(ChildLoaded.ParentHandle=INNER;InnerLoaded.ParentHandle=CHILD);
  BAD_EFI(System.NumberOfTableEntries=0);BAD_EFI(Policy.RequestedCoreAction=PianoUsbServiceActionReboot);
#undef BAD_EFI
  Reset();ChildLoaded.DeviceHandle=OTHER;
  assert(ValidateInstalledEfiImage(CORE,CHILD,&ChildLoaded)==EFI_SUCCESS);
  Reset();DirectKernel();assert(ValidateInstalledEfiImage(CORE,MANAGER,&ManagerLoaded)==EFI_SUCCESS);
#define BAD_DIRECT(Change) do{Reset();DirectKernel();Change;assert(ValidateInstalledEfiImage(CORE,MANAGER,&ManagerLoaded)!=EFI_SUCCESS);}while(0)
  BAD_DIRECT(ManagerLoaded.ParentHandle=OTHER);BAD_DIRECT(ManagerLoaded.DeviceHandle=OTHER);
  BAD_DIRECT(ManagerLoaded.FilePath=NULL);BAD_DIRECT(KernelPath.Memory.MemoryType=EfiConventionalMemory);
  BAD_DIRECT(KernelPath.Memory.StartingAddress--);BAD_DIRECT(KernelPath.Memory.EndingAddress+=2);
  BAD_DIRECT(ManagerLoaded.ImageSize++);BAD_DIRECT(UkiBytes[4096]=0);
  BAD_DIRECT(UkiBytes[200]='x');BAD_DIRECT(Put32(UkiBytes+208,8192));
  BAD_DIRECT(KernelBytes[4096]^=1);
  BAD_DIRECT(KernelPath.End.Type=HARDWARE_DEVICE_PATH);BAD_DIRECT(CodeStatus=EFI_ACCESS_DENIED);
#undef BAD_DIRECT
}
STATIC VOID UkiLoadFailure(VOID){
  CONST EFI_STATUS Errors[]={EFI_NOT_FOUND,EFI_TIMEOUT,EFI_LOAD_ERROR,EFI_SUCCESS};
  for(UINTN I=0;I<ARRAY_SIZE(Errors);++I){
    Reset();mLinuxActive=FALSE;LoadStatus=Errors[I];
    if(!setjmp(Escape)){(VOID)StartInstalledLinux(CORE);assert(!"failed UKI must not return to a countdown");}
    assert(FileLoads==1&&!mLinuxActive&&!mLinuxBootDevice&&mHandoffFailure);
    assert(!strcmp(mHandoffStage,"linux-boot-manager"));
    assert(FailureStatus==(Errors[I]==EFI_SUCCESS?EFI_ABORTED:Errors[I]));
    assert(!mOwners.Report.RetiredMask&&!mLateHandoff.RetireCalls);
  }
  Reset();EspStatus=EFI_NOT_FOUND;
  if(!setjmp(Escape)){(VOID)StartInstalledLinux(CORE);assert(!"missing ESP must not retry");}
  assert(!FileLoads&&FailureStatus==EFI_NOT_FOUND);
  Reset();MenuLaunch=TRUE;Policy.BootSelection=PianoBootAutomatic;
  assert(StartInstalledLinux(CORE)==EFI_NOT_READY&&!FileLoads&&!HostLeaves&&!BootCancels);
  Reset();mStartupTarget=2;EspStatus=EFI_NOT_FOUND;Policy.BootSelection=PianoBootAutomatic;
  assert(StartInstalledLinux(CORE)==EFI_NOT_READY&&!FileLoads&&!HostLeaves&&BootCancels==1);
}
STATIC VOID LoaderReset(VOID){
  Reset();
  EFI_RUNTIME_SERVICES Rt={.ResetSystem=RuntimeServiceResetSystem,
    .GetVariable=GetIndications,.SetVariable=SetIndications};
  gRT=&Rt;
  Services.LocateProtocol=LocateReset;
  Services.Exit=ExitLoader;
  mOwners.Report.Phase=PianoProductOwnersRunning;
  mOwners.Report.Initialized=TRUE;
  CurrentTpl=TPL_APPLICATION;
  assert(RegisterInstalledSystemReset()==EFI_SUCCESS);

  // Only the current loader at application TPL can unwind to the parent.
  CurrentTpl=TPL_NOTIFY;
  gRT->ResetSystem(EfiResetCold,EFI_SUCCESS,0,NULL);
  CurrentTpl=TPL_APPLICATION;
  Policy.Pumping=TRUE;
  gRT->ResetSystem(EfiResetCold,EFI_SUCCESS,0,NULL);
  Policy.Pumping=FALSE;
  mLateHandoff.Phase=PianoExitRetiring;
  gRT->ResetSystem(EfiResetCold,EFI_SUCCESS,0,NULL);
  mLateHandoff.Phase=PianoExitUnarmed;
  assert(!ImageExits&&!mLoaderResetAction&&!HardwareResets);
  RejectExit=TRUE;
  gRT->ResetSystem(EfiResetCold,EFI_SUCCESS,0,NULL);
  assert(ImageExits==1&&!mLoaderResetAction);
  RejectExit=FALSE;

  mLinuxActive=FALSE;
  VariableAttributes=EFI_VARIABLE_NON_VOLATILE|EFI_VARIABLE_BOOTSERVICE_ACCESS|EFI_VARIABLE_RUNTIME_ACCESS;
  VariableSize=sizeof(Indications);
  RequestReset=TRUE;
  LoaderType=EfiResetCold;
  Indications=BIT63|EFI_OS_INDICATIONS_BOOT_TO_FW_UI;
  assert(StartInstalledLinux(CORE)==EFI_NOT_READY&&LoaderAction==PIANO_PRODUCT_ACTION_SETUP);
  assert(Indications==BIT63&&VariableSaves==1&&!mLoaderResetAction&&!Retires);
  LoaderAction=0;mLinuxApplication.Image=MANAGER;
  assert(StartInstalledLinux(CORE)==EFI_NOT_READY&&LoaderAction==PIANO_PRODUCT_ACTION_REQUEST_REBOOT);
  LoaderAction=0;mLinuxApplication.Image=MANAGER;LoaderType=EfiResetShutdown;
  assert(StartInstalledLinux(CORE)==EFI_NOT_READY&&LoaderAction==PIANO_PRODUCT_ACTION_REQUEST_SHUTDOWN);
  assert(!mResetNotifyDepth&&!HardwareResets&&ImageExits==4&&VariableSaves==1);

  Indications=EFI_OS_INDICATIONS_BOOT_TO_FW_UI;
  VariableSize=4;
  assert(!TakeFirmwareSetup(FALSE));
  VariableSize=sizeof(Indications);VariableAttributes^=EFI_VARIABLE_NON_VOLATILE;
  assert(!TakeFirmwareSetup(FALSE)&&VariableSaves==1);
  VariableAttributes|=EFI_VARIABLE_NON_VOLATILE;
  assert(TakeFirmwareSetup(FALSE)&&!TakeFirmwareSetup(FALSE)&&VariableSaves==2);
  SaveStatus=EFI_NOT_STARTED;
  Indications=EFI_OS_INDICATIONS_BOOT_TO_FW_UI;
  assert(!TakeFirmwareSetup(FALSE)&&!Indications);
  Indications=EFI_OS_INDICATIONS_BOOT_TO_FW_UI;
  assert(TakeFirmwareSetup(TRUE)&&!Indications);

  LoaderAction=0;mLinuxApplication.Image=MANAGER;HostStatus=EFI_SUCCESS;
  assert(StartInstalledLinux(CORE)==EFI_SUCCESS&&!LoaderAction&&!mLoaderResetAction);
  // The runtime event alone is too early for the real reset.
  AtRuntime=TRUE;
  gRT->ResetSystem(EfiResetCold,EFI_SUCCESS,0,NULL);
  assert(!HardwareResets);
  gST->BootServices=NULL;
  gRT->ResetSystem(EfiResetCold,EFI_SUCCESS,0,NULL);
  assert(HardwareResets==1&&ImageExits==5);
}
STATIC VOID PrepareFallback(VOID){
  Reset();mLateHandoff.Phase=PianoExitArmed;
  mOwners.Report.Initialized=TRUE;mOwners.Report.Phase=PianoProductOwnersRunning;
  mOwners.Report.RegisteredStartedMask=PIANO_OWNER_USB;
  Policy.BootSelection=PianoBootAutomatic;Policy.Initialized=Policy.ProtocolInstalled=TRUE;
  mLinuxApplication.Busy=FALSE;mLinuxApplication.Image=NULL;
}
STATIC VOID BootFallback(VOID){
  PrepareFallback();
  assert(CanTryNextInstalledSystem(EFI_LOAD_ERROR)&&!mLinuxActive&&Disarms==1);
  assert(mLateHandoff.Phase==PianoExitUnarmed&&mLinuxApplication.StartCalled);

  PrepareFallback();UsbHostActive=TRUE;
  assert(CanTryNextInstalledSystem(EFI_LOAD_ERROR)&&!mLinuxActive&&Disarms==1);

  PrepareFallback();Policy.PendingAction=PIANO_PRODUCT_ACTION_SIMPLEINIT;
  assert(!CanTryNextInstalledSystem(EFI_LOAD_ERROR)&&Disarms==1);
  PrepareFallback();mOwners.Report.RegisteredStartedMask=0;HostStatus=EFI_ACCESS_DENIED;
  assert(!CanTryNextInstalledSystem(EFI_LOAD_ERROR)&&Disarms==1);

  PrepareFallback();BootUsbAction=PianoUsbServiceActionReboot;HostStatus=EFI_SUCCESS;
  CheckFallback=TRUE;LoadStatus=EFI_LOAD_ERROR;
  assert(StartInstalledLinux(CORE)==EFI_SUCCESS&&Disarms==1);
  assert(FileLoads==1&&HostLeaves==1&&!BootCancels&&!mLinuxActive&&!mLinuxBootDevice);

  PrepareFallback();DisarmStatus=EFI_DEVICE_ERROR;
  if(!setjmp(Escape)){(VOID)CanTryNextInstalledSystem(EFI_LOAD_ERROR);assert(!"failed disarm must prevent fallback");}
  assert(Disarms==1&&FailureStatus==EFI_DEVICE_ERROR);
  PrepareFallback();mLinuxApplication.EbsObserved=TRUE;mBootLogExited=TRUE;
  if(!setjmp(Escape)){(VOID)CanTryNextInstalledSystem(EFI_LOAD_ERROR);assert(!"cannot return after ExitBootServices");}
  assert(!Disarms&&mFailureStatus==EFI_LOAD_ERROR);
}
STATIC VOID PrepareErrorDiagnostics(VOID){
  Reset();Services.Stall=DiagnosticStall;RestrictStatus=EFI_SUCCESS;
  mOwners.Report.Initialized=TRUE;mOwners.Report.Phase=PianoProductOwnersRunning;
  mOwners.Config.StartedOwnerMask=PIANO_OWNER_USB|PIANO_OWNER_UFS;
}
EFI_STATUS PianoTouchStop(VOID *Context,PIANO_PRODUCT_INPUT_RETIRE_REPORT *Report){
  (VOID)Context;
  if(AndroidTesting){
    assert(Report);
    assert(AndroidSteps<ARRAY_SIZE(AndroidOrder));
    AndroidOrder[AndroidSteps++]=3;
    return AndroidTouchStatus;
  }
  if(Report){Report->Started=Report->Returned=FALSE;Report->Clean=TRUE;Report->Retained=FALSE;Report->Status=EFI_NOT_STARTED;}
  return EFI_NOT_STARTED;
}
EFI_STATUS PianoPogoStop(VOID *Context,PIANO_PRODUCT_INPUT_RETIRE_REPORT *Report){
  (VOID)Context;
  if(AndroidTesting){
    assert(Report);
    assert(AndroidSteps<ARRAY_SIZE(AndroidOrder));
    AndroidOrder[AndroidSteps++]=4;
    return AndroidPogoStatus;
  }
  if(Report){Report->Started=Report->Returned=FALSE;Report->Clean=TRUE;Report->Retained=FALSE;Report->Status=EFI_NOT_STARTED;}
  return EFI_NOT_STARTED;
}
STATIC UINTN EarlyStops;
STATIC EFI_STATUS StopEarlyPogo(VOID *Context,PIANO_PRODUCT_INPUT_RETIRE_REPORT *Report){
  assert(!Context && !mOwners.Report.Initialized && !Restricts && !mEarlyPogoStop);
  ++EarlyStops;
  Report->Started=Report->Returned=TRUE;
  Report->Clean=EarlyStops==1;Report->Retained=!Report->Clean;
  return Report->Status=Report->Clean?EFI_SUCCESS:EFI_DEVICE_ERROR;
}
STATIC VOID ErrorDiagnostics(VOID){
  for(UINTN I=1;I<=2;++I){
    Reset();mBootLogStage="UFS";mEarlyPogoStop=StopEarlyPogo;
    if(!setjmp(Escape)){FailStop(EFI_LOAD_ERROR);assert(FALSE);}
    assert(EarlyStops==I && !mEarlyPogoStop && mOwners.Report.Retained==(I==2));
    assert(!ResetReached && !Retires && mFailureStatus==EFI_LOAD_ERROR);
  }
  Reset();mBootLogExited=TRUE;mEarlyPogoStop=StopEarlyPogo;
  if(!setjmp(Escape)){FailStop(EFI_LOAD_ERROR);assert(FALSE);}
  assert(EarlyStops==2 && !Restricts);
  mEarlyPogoStop=NULL;
  PrepareErrorDiagnostics();
  if(!setjmp(Escape)){InstalledSystemWatchdogExpired(3000000000ULL);assert(FALSE);}
  assert(FailureStatus==EFI_TIMEOUT&&!Restricts&&!Retires&&!ResetReached);
  PrepareErrorDiagnostics();
  if(!setjmp(Escape)){FailStop(EFI_LOAD_ERROR);assert(!"error screen ends at the CPU halt");}
  assert(Restricts==1&&DiagnosticPumps==3&&DiagnosticStalls==2&&!mFailureDiagnostics);
  assert(mFailureStatus==EFI_LOAD_ERROR&&FailureStatus==EFI_LOAD_ERROR&&!Count&&!Handles&&!RuntimePumps);
  assert(!mOwners.Report.RetiredMask&&!mOwners.Report.Clean&&!mLateHandoff.RetireCalls);

  PrepareErrorDiagnostics();ResetDuringDiagnosticPump=TRUE;HostStatus=EFI_SUCCESS;
  mLinuxActive=FALSE;mLinuxApplication.Busy=FALSE;mLateHandoff.Env.ParentImage=CORE;
  if(!setjmp(Escape)){FailStop(EFI_OUT_OF_RESOURCES);assert(!"acknowledged reset must leave failure diagnostics");}
  assert(ResetReached&&Retires==1&&ResetArms==1&&!RuntimePumps);

  PrepareErrorDiagnostics();ResetDuringDiagnosticPump=TRUE;HostStatus=EFI_SUCCESS;
  DiagnosticAction=PianoUsbServiceActionContinue;
  mLinuxActive=FALSE;mLinuxApplication.Busy=FALSE;mLateHandoff.Env.ParentImage=CORE;
  if(!setjmp(Escape))FailStop(EFI_OUT_OF_RESOURCES);
  assert(ResetReached&&Retires==1&&ResetArms==1&&!RuntimePumps);

  PrepareErrorDiagnostics();ResetDuringDiagnosticPump=TRUE;DiagnosticAction=PianoUsbServiceActionBoot;
  mLinuxActive=FALSE;mLinuxApplication.Busy=FALSE;mLateHandoff.Env.ParentImage=CORE;
  if(!setjmp(Escape))FailStop(EFI_OUT_OF_RESOURCES);
  assert(!ResetReached&&!Retires&&!ResetArms&&!RuntimePumps);

  PrepareErrorDiagnostics();ResetDuringDiagnosticPump=TRUE;HostStatus=EFI_SUCCESS;RetireStatus=EFI_DEVICE_ERROR;
  mLinuxActive=FALSE;mLinuxApplication.Busy=FALSE;mLateHandoff.Env.ParentImage=CORE;
  if(!setjmp(Escape)){FailStop(EFI_OUT_OF_RESOURCES);assert(!"failed cleanup must halt without reset");}
  assert(!ResetReached&&Retires==1&&!ResetArms&&mOwners.Report.Retained);

  PrepareErrorDiagnostics();RestrictStatus=EFI_NOT_READY;
  if(!setjmp(Escape))FailStop(EFI_LOAD_ERROR);
  assert(Restricts==1&&!DiagnosticPumps&&!DiagnosticStalls&&!RuntimePumps&&!Count);

  PrepareErrorDiagnostics();ExitDuringDiagnosticPump=TRUE;
  if(!setjmp(Escape))FailStop(EFI_LOAD_ERROR);
  assert(Restricts==1&&DiagnosticPumps==1&&!DiagnosticStalls&&!mFailureDiagnostics&&!Count&&!RuntimePumps);

#define UNSAFE_DIAGNOSTICS(Change) do{ \
  PrepareErrorDiagnostics();Change; \
  if(!setjmp(Escape)){FailStop(EFI_LOAD_ERROR);assert(!"unsafe error screen must halt");} \
  assert(!Restricts&&!DiagnosticPumps&&!DiagnosticStalls&&!RuntimePumps&&!Count&&!Handles&&!mFailureDiagnostics); \
  assert(mFailureStatus==EFI_LOAD_ERROR); \
}while(0)
  UNSAFE_DIAGNOSTICS(mOwners.Report.ServicesLost=TRUE);
  UNSAFE_DIAGNOSTICS(mOwners.Report.UsbStopped=TRUE);
  UNSAFE_DIAGNOSTICS(mOwners.Report.Usb.Attempted=TRUE);
  UNSAFE_DIAGNOSTICS(mOwners.Report.RetiredMask=PIANO_OWNER_USB);
  UNSAFE_DIAGNOSTICS(mOwners.Report.OuterTplHeld=TRUE);
  for(UINTN I=0;I<5;++I){UNSAFE_DIAGNOSTICS(RetainedObservers=1U<<I);}
  UNSAFE_DIAGNOSTICS(mBootLogExited=TRUE);
  UNSAFE_DIAGNOSTICS(System.BootServices=NULL);
  UNSAFE_DIAGNOSTICS(gST=NULL);
  UNSAFE_DIAGNOSTICS(gBS=NULL);
  UNSAFE_DIAGNOSTICS(Services.Stall=NULL);
#undef UNSAFE_DIAGNOSTICS
  for(UINTN I=0;I<2;++I){
    PrepareErrorDiagnostics();mOwners.Report.Retained=TRUE;
    if(I)mOwners.Report.Pogo.Started=TRUE;else mOwners.Report.Touch.Started=TRUE;
    if(!setjmp(Escape))FailStop(EFI_DEVICE_ERROR);
    CONST CHAR16 *Expected=I?L"Keyboard driver did not stop safely":L"Touchscreen driver did not stop safely";
    UINTN Length=0;while(Expected[Length])++Length;
    assert(FailureDetail&&!memcmp(FailureDetail,Expected,(Length+1)*sizeof(CHAR16)));
    assert(Restricts==1&&DiagnosticPumps==3&&DiagnosticResetBlocked&&!RuntimePumps);
  }
  PrepareErrorDiagnostics();mOwners.Report.PolicyStopped=TRUE;mOwners.Report.RetiredMask=PIANO_OWNER_POLICY;
  mOwners.Report.Retained=TRUE;mOwners.Report.Phase=PianoProductOwnersRetained;
  mLateHandoff.Busy=mLateHandoff.Retained=TRUE;mLateHandoff.Phase=PianoExitRetained;mLateHandoff.RetireCalls=1;
  if(!setjmp(Escape))FailStop(EFI_DEVICE_ERROR);
  assert(Restricts==1&&DiagnosticPumps==3&&DiagnosticResetBlocked&&!Retires&&!ResetReached);
}
STATIC VOID AndroidQuiesce(VOID){
  AndroidTesting=TRUE;
  AndroidNvStatus=EFI_SUCCESS;AndroidFsStatus=EFI_SUCCESS;
  AndroidTouchStatus=EFI_SUCCESS;AndroidPogoStatus=EFI_SUCCESS;
  AndroidSteps=0;memset(AndroidOrder,0,sizeof(AndroidOrder));
  assert(mAndroidQuiesce.PrepareForAndroid(&mAndroidQuiesce)==EFI_SUCCESS);
  assert(AndroidSteps==4 && AndroidOrder[0]==1 && AndroidOrder[1]==2 && AndroidOrder[2]==3 && AndroidOrder[3]==4);

  AndroidNvStatus=EFI_NOT_STARTED;AndroidSteps=0;
  assert(mAndroidQuiesce.PrepareForAndroid(&mAndroidQuiesce)==EFI_SUCCESS);
  assert(AndroidSteps==4);

  AndroidNvStatus=EFI_DEVICE_ERROR;AndroidSteps=0;
  assert(mAndroidQuiesce.PrepareForAndroid(&mAndroidQuiesce)==EFI_DEVICE_ERROR);
  assert(AndroidSteps==1);

  AndroidNvStatus=EFI_SUCCESS;AndroidFsStatus=EFI_DEVICE_ERROR;AndroidSteps=0;
  assert(mAndroidQuiesce.PrepareForAndroid(&mAndroidQuiesce)==EFI_DEVICE_ERROR);
  assert(AndroidSteps==2);
  AndroidTesting=FALSE;
}
int main(int Argc,char **Argv){
  assert(Argc==2);
  if(!strcmp(Argv[1],"efi-admission"))EfiAdmission();
  else if(!strcmp(Argv[1],"loader-reset"))LoaderReset();
  else if(!strcmp(Argv[1],"uki-load-failure"))UkiLoadFailure();
  else if(!strcmp(Argv[1],"boot-fallback"))BootFallback();
  else if(!strcmp(Argv[1],"error-diagnostics"))ErrorDiagnostics();
  else if(!strcmp(Argv[1],"android-quiesce"))AndroidQuiesce();
  else assert(!"unknown test case");
  puts("Actual resident Core UKI admission and failure diagnostics passed");return 0;
}
