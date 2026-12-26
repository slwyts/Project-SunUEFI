// Real native EBS/key/current-image functions + real provider/client/owners.
// Hardware, timer, memory and protocol boundaries are host fixtures only.
#include <setjmp.h>
#include <stdlib.h>
#define PIANO_PRODUCT_OWNERS_ENTRY OriginalOwnersMain
#include "PianoProductOwnersTest.c"
#include "../../uefi/components/product-handoff/PianoLateHandoff.h"
#include "../../uefi/components/os-boot/PianoLinuxEfiSession.h"
#include <openssl/sha.h>
#include <Library/PianoProductExitLib.h>
#include <Protocol/Timer.h>
#include <Protocol/Cpu.h>
#include <Protocol/Runtime.h>
#include <Library/DebugLib.h>
#include <Pi/PiDxeCis.h>
EFI_SYSTEM_TABLE *gST;static EFI_SYSTEM_TABLE SystemTable;
EFI_GUID gEfiLoadedImageProtocolGuid={.Data1=0x11};
EFI_GUID gEfiEventBeforeExitBootServicesGuid={.Data1=0x12};
EFI_GUID gEventExitBootServicesFailedGuid={.Data1=0x13};
static PIANO_LATE_HANDOFF Late;static EFI_LOADED_IMAGE_PROTOCOL Loaded;
static EFI_HANDLE Child=(VOID*)0x111,Parent=(VOID*)0x222;
static PIANO_PRODUCT_EXIT_PROTOCOL *Installed;
static UINTN scenario,locates,handles,installs,uninstalls,memchecks,memvalidations,efi_checks,before_events,exit_events,failed_events,timer_calls,interrupt_calls,locks;
static UINTN livechecks,diagnostic_rows;
static BOOLEAN diagnostic_logging;
static BOOLEAN live=TRUE,mExitBootServicesCalled,gMemoryMapTerminated;
static EFI_TPL gEfiCurrentTpl=TPL_APPLICATION;
static jmp_buf jump;
typedef struct {UINTN Signature;EFI_HANDLE Handle;BOOLEAN Started;EFI_LOADED_IMAGE_PROTOCOL Info;struct{UINT16 ImageType;}ImageContext;} LOADED_IMAGE_PRIVATE_DATA;
#define LOADED_IMAGE_PRIVATE_DATA_SIGNATURE SIGNATURE_32('l','d','r','i')
static LOADED_IMAGE_PRIVATE_DATA NativeImage,NextImage,*mCurrentImage;
typedef struct {UINTN Signature;LIST_ENTRY Link;EFI_MEMORY_TYPE Type;UINT64 Start,End;} MEMORY_MAP;
#define MEMORY_MAP_SIGNATURE SIGNATURE_32('m','m','a','p')
static LIST_ENTRY gMemoryMap;
static struct{BOOLEAN Runtime;}mMemoryTypeStatistics[EfiMaxMemoryType];
static EFI_TIMER_ARCH_PROTOCOL Timer,*gTimer=&Timer;
static VOID *gWatchdogTimer;
static UINTN watchdog_calls;
EFI_STATUS EFIAPI CoreSetWatchdogTimer(UINTN Timeout,UINT64 Code,UINTN Size,CHAR16 *Data){
  assert(gWatchdogTimer&&!Timeout&&!Code&&!Size&&!Data&&Owners.Report.Clean&&Late.Phase==PianoExitClean);
  assert(!watchdog_calls&&!before_events&&!timer_calls&&!mExitBootServicesCalled);
  ++watchdog_calls;
  return scenario==73?EFI_DEVICE_ERROR:EFI_SUCCESS;
}
static EFI_CPU_ARCH_PROTOCOL Cpu,*gCpu=&Cpu;
static EFI_RUNTIME_ARCH_PROTOCOL Rt,*gRuntime=&Rt;
static EFI_SYSTEM_TABLE *gDxeCoreST=&SystemTable;
VOID *EFIAPI CopyMem(VOID*A,CONST VOID*B,UINTN N){return memcpy(A,B,N);}
INTN EFIAPI CompareMem(CONST VOID*A,CONST VOID*B,UINTN N){return memcmp(A,B,N);}
UINTN EFIAPI Sha256GetContextSize(VOID){return sizeof(SHA256_CTX);}
BOOLEAN EFIAPI Sha256Init(VOID*C){return SHA256_Init(C)==1;}
BOOLEAN EFIAPI Sha256Update(VOID*C,CONST VOID*P,UINTN N){return SHA256_Update(C,P,N)==1;}
BOOLEAN EFIAPI Sha256Final(VOID*C,UINT8*H){return SHA256_Final(H,C)==1;}
BOOLEAN EFIAPI DebugPrintEnabled(VOID){return diagnostic_logging;}BOOLEAN EFIAPI DebugPrintLevelEnabled(UINTN Level){(VOID)Level;return diagnostic_logging;}
BOOLEAN EFIAPI DebugAssertEnabled(VOID){return TRUE;}
VOID EFIAPI DebugAssert(CONST CHAR8*File,UINTN Line,CONST CHAR8*Text){fprintf(stderr,"assert %s:%llu %s\n",File,(unsigned long long)Line,Text);abort();}
VOID EFIAPI DebugPrint(UINTN Level,CONST CHAR8*Format,...){
 (VOID)Level;assert(diagnostic_logging&&strstr(Format,"PIANO_LATE_HANDOFF"));++diagnostic_rows;
}
VOID EFIAPI CpuDeadLoop(VOID){longjmp(jump,2);}
VOID CoreAcquireMemoryLock(VOID){assert(!locks);++locks;}
VOID CoreReleaseMemoryLock(VOID){assert(locks==1);--locks;}
static BOOLEAN Alive(VOID*Context){assert(Context==&Late);++livechecks;return live;}
static VOID Fail(VOID*Context,EFI_STATUS Status){assert(Context==&Late&&Status!=EFI_SUCCESS);longjmp(jump,1);}
static EFI_STATUS Memory(VOID*Context,PIANO_LINUX_MEMORY_PROOF*P){assert(Context==&Late&&Tpl==TPL_APPLICATION&&!mExitBootServicesCalled);++memchecks;
 if(scenario==59&&memchecks==2){UsbState.Phase=PianoUsbServiceStopRequested;UsbState.Action=PianoUsbServiceActionReboot;}
 *P=(PIANO_LINUX_MEMORY_PROOF){.Revision=1,.Status=EFI_SUCCESS,.BootEpoch=((scenario==7||scenario==55)&&memchecks>=3)||(scenario==60&&memchecks==2)?2:1,.DramBytes=16ULL*1024*1024*1024,
 .NormalBytes=4ULL*1024*1024*1024,.FullDdr=scenario!=5&&scenario!=52,.FixedReservations=TRUE,.DynamicReservations=TRUE,.RuntimeRegions=TRUE,.CacheVerified=TRUE,.OwnershipVerified=TRUE};return EFI_SUCCESS;}
static EFI_STATUS Validate(VOID*Context,CONST PIANO_LINUX_MEMORY_PROOF*P){assert(Context==&Late&&P->BootEpoch&&!mExitBootServicesCalled);++memvalidations;return scenario==6||(scenario==57&&memvalidations==2)?EFI_NOT_READY:EFI_SUCCESS;}
static EFI_STATUS MemoryWarning(VOID*Context,PIANO_LINUX_MEMORY_PROOF*P){
 assert(Context==&Late&&!mExitBootServicesCalled);(VOID)P;++memchecks;return EFI_WARN_STALE_DATA;
}
static EFI_STATUS EfiImage(VOID*Context,EFI_HANDLE Image,CONST EFI_LOADED_IMAGE_PROTOCOL*L){
 assert(Context==&Late&&!mExitBootServicesCalled&&!Calls);++efi_checks;
 return scenario!=51&&Image==Child&&L==&mCurrentImage->Info&&L->ParentHandle==(VOID*)0x3333?EFI_SUCCESS:EFI_ACCESS_DENIED;
}
static PIANO_RAW_LINUX_REPORT RawReport;
static BOOLEAN RawValidate(CONST PIANO_RAW_LINUX_REPORT*R,CONST PIANO_PRODUCT_OWNERS*O,EFI_HANDLE Image){
 return R==&RawReport&&O==&Owners&&Image==(scenario>=26&&scenario<=29?Parent:Child)&&Owners.Report.Clean&&scenario!=19;}
static EFI_STATUS EFIAPI Install(EFI_HANDLE*H,EFI_GUID*G,EFI_INTERFACE_TYPE Type,VOID*P){EFI_GUID Expected=PIANO_PRODUCT_EXIT_PROTOCOL_GUID;
 assert(Type==EFI_NATIVE_INTERFACE&&!memcmp(G,&Expected,sizeof(*G))&&!Installed&&Tpl==TPL_APPLICATION);Installed=P;*H=(VOID*)0x333;++installs;return EFI_SUCCESS;}
static EFI_STATUS EFIAPI Uninstall(EFI_HANDLE H,EFI_GUID*G,VOID*P){EFI_GUID Expected=PIANO_PRODUCT_EXIT_PROTOCOL_GUID;
 assert(H==(VOID*)0x333&&!memcmp(G,&Expected,sizeof(*G))&&P==Installed&&Tpl==TPL_APPLICATION);++uninstalls;
 if(scenario==17)return EFI_WARN_STALE_DATA;Installed=NULL;return EFI_SUCCESS;}
static EFI_STATUS EFIAPI Locate(EFI_GUID*G,VOID*Registration,VOID**Out){EFI_GUID Expected=PIANO_PRODUCT_EXIT_PROTOCOL_GUID;
 if(!memcmp(G,&Expected,sizeof(*G))){assert(!mExitBootServicesCalled);++locates;*Out=Installed;return Installed?EFI_SUCCESS:EFI_NOT_FOUND;}
 return locate(G,Registration,Out);}
static EFI_STATUS EFIAPI Handle(EFI_HANDLE H,EFI_GUID*G,VOID**Out){assert(H==Child&&G==&gEfiLoadedImageProtocolGuid&&!mExitBootServicesCalled);*Out=&mCurrentImage->Info;++handles;return EFI_SUCCESS;}
static EFI_STATUS EFIAPI TimerPeriod(EFI_TIMER_ARCH_PROTOCOL*This,UINT64 Period){assert(This==&Timer&&!Period&&Owners.Report.Clean&&Late.Phase==PianoExitClean);++timer_calls;return EFI_SUCCESS;}
static EFI_STATUS EFIAPI Disable(EFI_CPU_ARCH_PROTOCOL*This){assert(This==&Cpu&&gMemoryMapTerminated&&Owners.Report.Clean);++interrupt_calls;return EFI_SUCCESS;}
VOID CoreNotifySignalList(CONST EFI_GUID*G){
  if(G==&gEfiEventBeforeExitBootServicesGuid){assert(!gWatchdogTimer||watchdog_calls==1);assert(Owners.Report.Clean&&(Late.RetireCalls==1||((Late.RawMode||Late.ResetMode)&&!Late.RetireCalls)));++before_events;if(Late.RawMode||Late.ResetMode)++mMemoryMapKey;}
 else if(G==&gEfiEventExitBootServicesGuid){assert(gMemoryMapTerminated&&Owners.Report.Clean);++exit_events;}
 else if(G==&gEventExitBootServicesFailedGuid){assert(!gMemoryMapTerminated&&before_events==1);++failed_events;}
 else assert(!"unknown Core notification");}
VOID MemoryProtectionExitBootServicesCallback(VOID){assert(gMemoryMapTerminated);}
VOID SaveAndSetDebugTimerInterrupt(BOOLEAN Enabled){assert(!Enabled&&gMemoryMapTerminated);}
VOID CalculateEfiHdrCrc(EFI_TABLE_HEADER*Header){assert(Header==&SystemTable.Hdr&&gMemoryMapTerminated);}
#undef REPORT_STATUS_CODE
#define REPORT_STATUS_CODE(A,B) ((VOID)0)
#include "PianoActualNativeExit.h"
#define SIG SIGNATURE_32('P','L','E','S')
#include "PianoActualInitrdCopy.h"
#undef SIG
static UINTN initrd_slices;static PIANO_LINUX_EFI_SESSION Linux;
static UINT8 Initrd[131073],InitrdCopy[131073];
static EFI_STATUS InitrdSlice(VOID*C,UINTN Budget){assert(C==&Linux&&Budget==1000&&!mExitBootServicesCalled&&!Late.RetireCalls&&
 !Owners.Report.UsbStopped&&Policy.ProtocolInstalled&&UsbState.Phase==PianoUsbServiceListening);++initrd_slices;return EFI_SUCCESS;}
static BOOLEAN InitrdAlive(VOID*C){assert(C==&Linux);return live;}
static EFI_STATUS InitrdValidate(VOID*C,CONST PIANO_LINUX_MEMORY_PROOF*P){assert(C==&Linux&&P->BootEpoch==Late.Memory.BootEpoch);return EFI_SUCCESS;}
static EFI_STATUS InitrdBuffer(VOID*C,CONST PIANO_LINUX_MEMORY_PROOF*P,CONST VOID*Producer,VOID*Owner,CONST VOID*Base,UINT64 Bytes){
 assert(C==&Linux&&P->BootEpoch==Late.Memory.BootEpoch&&Producer==Initrd&&Owner==Initrd&&Base==Initrd&&Bytes==sizeof(Initrd));return EFI_SUCCESS;}
static void Setup(void){
 fresh();if((scenario>=21&&scenario<50)||scenario==58||scenario==72)without_usb();assert(PianoProductOwnersInitialize(&Owners,&Config)==EFI_SUCCESS);
  Policy.RequestedCoreAction=(scenario==40||scenario==41)?PianoUsbServiceActionReboot:scenario>=24?PianoUsbServiceActionBoot:PianoUsbServiceActionContinue;
  if(scenario==40||scenario==41)assert(PianoProductOwnersRequestUiReboot(&Owners)==EFI_SUCCESS);
  else if(scenario>=24&&scenario<50)assert(PianoProductOwnersRequestFileBoot(&Owners,(VOID *)0x701,(VOID *)0x702)==EFI_SUCCESS);
  else if(scenario>=50){ /* Actual EFI leaf is recorded at its first EBS. */ }
 else assert(PianoProductOwnersRequestUiAction(&Owners,PianoUsbServiceActionContinue)==EFI_SUCCESS);
 Bs.Hdr.Signature=EFI_BOOT_SERVICES_SIGNATURE;Bs.Hdr.HeaderSize=sizeof(Bs);
 Bs.InstallProtocolInterface=Install;Bs.UninstallProtocolInterface=Uninstall;Bs.HandleProtocol=Handle;Bs.LocateProtocol=Locate;
 SystemTable.BootServices=&Bs;gST=&SystemTable;
 Loaded=(EFI_LOADED_IMAGE_PROTOCOL){.Revision=EFI_LOADED_IMAGE_PROTOCOL_REVISION,.ParentHandle=Parent,.SystemTable=&SystemTable,
  .ImageBase=(VOID*)0x500000,.ImageSize=0x4000,.ImageCodeType=EfiLoaderCode,.ImageDataType=EfiLoaderData};
 NativeImage=(LOADED_IMAGE_PRIVATE_DATA){.Signature=LOADED_IMAGE_PRIVATE_DATA_SIGNATURE,.Handle=Child,.Started=TRUE,.Info=Loaded,.ImageContext={EFI_IMAGE_SUBSYSTEM_EFI_APPLICATION}};
 // Actual native accessor and provider see the same real loaded identity.
 Loaded=NativeImage.Info;mCurrentImage=&NativeImage;
 gMemoryMap.ForwardLink=gMemoryMap.BackLink=&gMemoryMap;Timer.SetTimerPeriod=TimerPeriod;Cpu.DisableInterrupt=Disable;
}
static VOID ReplayDiagnostic(void){
 // Replay must remain usable without services, even after a successful EBS.
 PIANO_LATE_HANDOFF Saved=Late;
 EFI_BOOT_SERVICES *Boot=gBS;BOOLEAN WasLive=live;
 UINTN Lookups=locates,Handles=handles,Checks=memchecks,Validations=memvalidations;
 UINTN Efi=efi_checks,OwnerCalls=Calls,Live=livechecks,Timers=timer_calls;
 gBS=NULL;live=FALSE;diagnostic_logging=TRUE;diagnostic_rows=0;
 PianoLateHandoffReemitDiagnostic(NULL);
 PIANO_LATE_HANDOFF Invalid={0};PianoLateHandoffReemitDiagnostic(&Invalid);
 PianoLateHandoffReemitDiagnostic(&Late);
 assert(diagnostic_rows==2&&!memcmp(&Saved,&Late,sizeof(Late)));
 assert(locates==Lookups&&handles==Handles&&memchecks==Checks&&memvalidations==Validations&&
   efi_checks==Efi&&Calls==OwnerCalls&&livechecks==Live&&timer_calls==Timers&&!locks);
 diagnostic_logging=FALSE;gBS=Boot;live=WasLive;
}
int main(int argc,char**argv){assert(argc==2);scenario=strtoul(argv[1],NULL,10);assert(scenario<30||scenario==40||scenario==41||(scenario>=50&&scenario<=73));Setup();
  BOOLEAN NestedRaw=scenario>=26&&scenario<=29;
  BOOLEAN RawCase=(scenario>=18&&scenario<=20)||(scenario>=24&&scenario<=29);
 PIANO_LATE_HANDOFF_ENV Env={.Context=&Late,.Services=&Bs,.SystemTable=&SystemTable,.ParentImage=Parent,.Owners=&Owners,
  .BootServicesAlive=Alive,.CheckMemory=Memory,.ValidateMemory=Validate,.FailStop=Fail};
  if(RawCase){if(!NestedRaw)Env.ParentImage=Child;Env.ValidateRaw=RawValidate;}
  if(scenario==40||scenario==41)Env.ParentImage=Child;
  if(scenario>=50){Env.ValidateEfiImage=EfiImage;NativeImage.Info.ParentHandle=(VOID*)0x3333;}
 assert(PianoLateHandoffInitialize(&Late,&Env)==EFI_SUCCESS&&Late.Phase==PianoExitUnarmed&&installs==1);
 assert(!Late.Diagnostic.EnterCalls&&!strcmp(Late.Diagnostic.Stage,"not-entered"));
 ReplayDiagnostic();
  locates=0;
  if(scenario==51||scenario>=71)gWatchdogTimer=&Timer;
  if(scenario==73){
    int Fatal=setjmp(jump);
    if(!Fatal)CoreExitBootServices(Child,mMemoryMapKey);
    assert(Fatal&&watchdog_calls==1&&Owners.Report.Clean&&!before_events&&!gMemoryMapTerminated);
    return 0;
  }
  if(scenario==71||scenario==72){
    // Linux allows one memory-map refresh after its first EBS call. Device
    // retirement must not consume a third call when that first key is stale.
    assert(CoreExitBootServices(Child,mMemoryMapKey-1)==EFI_INVALID_PARAMETER&&!gMemoryMapTerminated);
    assert(Late.RetireCalls==1&&Owners.Report.Clean&&before_events==1&&!exit_events);
    if(scenario==72)assert(!Owners.Report.UsbStopped&&Owners.Report.UsbStartupFailedClean&&!UsbStatusReads);
    UINTN SavedCalls=Calls,SavedMemory=memchecks,SavedChecks=efi_checks,SavedHandles=handles,SavedLocates=locates;
    assert(CoreExitBootServices(Child,mMemoryMapKey)==EFI_SUCCESS&&gMemoryMapTerminated);
    assert(Late.RetireCalls==1&&Owners.Report.Clean&&before_events==1&&exit_events==1);
    assert(watchdog_calls==1&&Calls==SavedCalls&&memchecks==SavedMemory&&efi_checks==SavedChecks&&handles==SavedHandles&&locates==SavedLocates);
    puts(scenario==72?"Standard EFI without USB: stale first map completes EBS after Linux's single refresh":"Standard EFI with USB: stale first map completes EBS after Linux's single refresh");return 0;
  }
  if(scenario>=50){
    if(scenario==53){UsbState.Phase=PianoUsbServiceStopRequested;UsbState.Action=PianoUsbServiceActionReboot;}
    if(scenario==54)ShutdownStatus=EFI_DEVICE_ERROR;
    int Fatal=setjmp(jump);EFI_STATUS Result=Fatal?EFI_ABORTED:CoreExitBootServices(Child,mMemoryMapKey);
    if(scenario==51||scenario==52||scenario==53){
      assert(!Fatal&&Result==(scenario==51?EFI_ACCESS_DENIED:scenario==52?EFI_NOT_READY:EFI_ABORTED)&&!Calls&&!before_events&&!Late.RetireCalls&&!watchdog_calls);
      assert(Owners.Report.Origin==(scenario==53?PianoProductRequestUsb:PianoProductRequestNone));
      assert(Late.Diagnostic.EnterCalls==1&&Late.Diagnostic.Image==Child&&
        Late.Diagnostic.Phase==PianoExitUnarmed&&!Late.Diagnostic.ExitCalls&&!Late.Diagnostic.RetireCalls);
      assert(!strcmp(Late.Diagnostic.Stage,scenario==51?"arm-validate-image":scenario==52?"memory-proof":"owners-request"));
      assert(Late.Diagnostic.Status==(scenario==52?EFI_SUCCESS:Result)&&Late.Diagnostic.Result==Result);
      ReplayDiagnostic();
      if(scenario==51){
        Tpl=TPL_CALLBACK;
        assert(Installed->BeforeExit(Installed,Child,&NativeImage.Info,mMemoryMapKey)==EFI_UNSUPPORTED);
        assert(!strcmp(Late.Diagnostic.Stage,"arm-tpl")&&Late.Diagnostic.Status==EFI_UNSUPPORTED);
        Tpl=TPL_APPLICATION;UINT64 Size=NativeImage.Info.ImageSize;NativeImage.Info.ImageSize=0;
        assert(Installed->BeforeExit(Installed,Child,&NativeImage.Info,mMemoryMapKey)==EFI_COMPROMISED_DATA);
        assert(!strcmp(Late.Diagnostic.Stage,"arm-image")&&Late.Diagnostic.EnterCalls==3);
        NativeImage.Info.ImageSize=Size;ReplayDiagnostic();
      }
      if(scenario==52){
        // Preserve a callback warning as well as the refusal returned to EFI.
        Late.Env.CheckMemory=MemoryWarning;
        assert(CoreExitBootServices(Child,mMemoryMapKey)==EFI_DEVICE_ERROR);
        assert(!strcmp(Late.Diagnostic.Stage,"memory-check")&&Late.Diagnostic.EnterCalls==2&&
          Late.Diagnostic.Status==EFI_WARN_STALE_DATA&&Late.Diagnostic.Result==EFI_DEVICE_ERROR);
        ReplayDiagnostic();
      }
      return 0;
    }
    if(scenario==54||scenario==55){assert(Fatal&&Late.Retained&&!before_events&&!gMemoryMapTerminated);return 0;}
    if(scenario==59){assert(Fatal&&Late.Retained&&!Calls&&!before_events&&Owners.Report.Origin==PianoProductRequestUsb);return 0;}
    if(scenario==57||scenario==60){
      assert(!Fatal&&Result==EFI_NOT_READY&&!Calls&&!before_events&&!Late.RetireCalls);
      assert(Late.Phase==PianoExitUnarmed&&!Late.Image&&!Late.Identity&&Owners.Report.Origin==PianoProductRequestNone);
      assert(!Owners.Report.EfiImage&&!Owners.Report.EfiIdentity&&Owners.Report.Phase==PianoProductOwnersRunning);
      assert(!strcmp(Late.Diagnostic.Stage,scenario==57?"memory-validate":"memory-epoch")&&
        Late.Diagnostic.Status==EFI_NOT_READY&&Late.Diagnostic.Result==EFI_NOT_READY&&
        Late.Diagnostic.Phase==PianoExitArmed&&Late.Diagnostic.EnterCalls==1);
      ReplayDiagnostic();
      // The manager unloads the first leaf and starts a genuinely different
      // loaded object, without returning to Core or calling Disarm itself.
      NextImage=NativeImage;Child=(VOID*)0x7777;NextImage.Handle=Child;
      NextImage.Info.ImageBase=(VOID*)0x780000;NextImage.Info.ImageSize=0x5000;
      NativeImage.Started=FALSE;NativeImage.Info.ImageBase=NULL;mCurrentImage=&NextImage;
      assert(CoreExitBootServices(Child,mMemoryMapKey)==EFI_INVALID_PARAMETER&&Late.RetireCalls==1&&Owners.Report.Clean);
      assert(Late.Image==Child&&Late.Identity==&NextImage.Info&&Owners.Report.EfiIdentity==&NextImage.Info&&efi_checks==2);
      UINTN SavedCalls=Calls,SavedMemory=memchecks,SavedChecks=efi_checks;
      assert(CoreExitBootServices(Child,mMemoryMapKey)==EFI_SUCCESS&&gMemoryMapTerminated);
      assert(Calls==SavedCalls&&memchecks==SavedMemory&&efi_checks==SavedChecks);
      assert(!strcmp(Late.Diagnostic.Stage,"ready")&&Late.Diagnostic.EnterCalls==2&&
        Late.Diagnostic.ExitCalls==1&&Late.Diagnostic.RetireCalls==1&&Late.Diagnostic.Phase==PianoExitClean);
      ReplayDiagnostic();
      puts("Standard EFI manager retry: refused first leaf is unbound before unload; distinct second leaf exits successfully");
      return 0;
    }
    assert(!Fatal&&Result==EFI_INVALID_PARAMETER&&Late.RetireCalls==1&&Owners.Report.Clean&&before_events==1);
    assert(Owners.Report.Origin==PianoProductRequestEfi&&Owners.Report.EfiImage==Child&&Owners.Report.EfiIdentity==&NativeImage.Info);
    assert(!Owners.Report.FileContext&&!Owners.Report.FileToken&&!Owners.Report.BootActionConsumed);
    UINTN SavedCalls=Calls,SavedMemory=memchecks,SavedChecks=efi_checks,SavedHandles=handles;
    if(scenario==56||scenario>=61){
      if(scenario==56)NativeImage.Info.ImageBase=(VOID*)0x7777;
      if(scenario==61)gEfiCurrentTpl=Tpl=TPL_CALLBACK;
      if(scenario==63)NativeImage.Started=FALSE;
      if(scenario==64)NativeImage.Info.ImageSize=0;
      if(scenario==65)Installed->ObserveClean=NULL;
      if(scenario==66)NativeImage.Info.DeviceHandle=(VOID*)0x9999;
      if(scenario==67)gMemoryMapTerminated=TRUE;
      MEMORY_MAP BadRuntime={.Signature=MEMORY_MAP_SIGNATURE,.Type=EfiRuntimeServicesData,.Start=0x80000001,.End=0x80001fff};
      if(scenario==69){
        BadRuntime.Link.ForwardLink=BadRuntime.Link.BackLink=&gMemoryMap;
        gMemoryMap.ForwardLink=gMemoryMap.BackLink=&BadRuntime.Link;
        mMemoryTypeStatistics[EfiRuntimeServicesData].Runtime=TRUE;
      }
      int Stopped=setjmp(jump);
      if(!Stopped){
        if(scenario==68)PianoProductExitBootServicesResult(EFI_DEVICE_ERROR,FALSE);
        else if(scenario==70)PianoProductExitBootServicesResult(EFI_WARN_STALE_DATA,FALSE);
        else CoreExitBootServices(scenario==62?(VOID*)0x9999:Child,mMemoryMapKey);
        assert(!"retired EBS failure must not return to the boot manager");
      }
      assert(Stopped&&Late.Retained&&Calls==SavedCalls&&memchecks==SavedMemory&&efi_checks==SavedChecks&&handles==SavedHandles);
      assert(gMemoryMapTerminated==(scenario==67));return 0;
    }
    assert(CoreExitBootServices(Child,mMemoryMapKey)==EFI_SUCCESS&&gMemoryMapTerminated);
    assert(Calls==SavedCalls&&memchecks==SavedMemory&&efi_checks==SavedChecks&&handles==SavedHandles);
    assert(!strcmp(Late.Diagnostic.Stage,"ready")&&Late.Diagnostic.EnterCalls==1&&
      Late.Diagnostic.ExitCalls==1&&Late.Diagnostic.RetireCalls==1&&Late.Diagnostic.Phase==PianoExitClean);
    ReplayDiagnostic();
    puts("Standard EFI leaf: current-image admission, real owners retirement, foreign image refusal and CPU-only retry passed");return 0;
  }
  if(scenario==40||scenario==41){
    assert(PianoLateHandoffArmReset(&Late,Child)==EFI_NOT_READY);
    assert(PianoProductOwnersRetire(&Owners)==EFI_SUCCESS);
    assert(PianoLateHandoffArmReset(&Late,Parent)==EFI_ACCESS_DENIED);
    assert(PianoLateHandoffArmReset(&Late,Child)==EFI_SUCCESS&&Late.ResetMode&&!Late.RawMode&&!memchecks);
    assert(PianoLateHandoffDisarm(&Late)==EFI_ACCESS_DENIED);
    assert(CoreExitBootServices(Child,mMemoryMapKey-1)==EFI_INVALID_PARAMETER&&Late.Phase==PianoExitClean&&before_events==1);
    UINTN SavedCalls=Calls,SavedLocates=locates,SavedHandles=handles;
    if(scenario==41){Owners.Report.ResetTarget++;int Fatal=setjmp(jump);if(!Fatal)CoreExitBootServices(Child,mMemoryMapKey);assert(Fatal&&!gMemoryMapTerminated);return 0;}
    assert(CoreExitBootServices(Child,mMemoryMapKey)==EFI_SUCCESS&&gMemoryMapTerminated&&!memchecks&&Calls==SavedCalls&&locates==SavedLocates&&handles==SavedHandles);
    puts("Reset Core EBS: retired root only, standard key retry, no OS memory permission passed");return 0;
  }
 if(RawCase){
  RawReport=(PIANO_RAW_LINUX_REPORT){.Revision=1,.Epoch=123,.Image=NestedRaw?Parent:Child,.Identity=NestedRaw?&Loaded:&NativeImage.Info,
   .ExitImage=Child,.ExitIdentity=&NativeImage.Info,.Token=(VOID*)0x444};
  if(NestedRaw)NativeImage.Info.ParentHandle=(VOID *)0x3333; // The boot manager's real child, not the Core frame.
  assert(PianoLateHandoffArmRaw(&Late,Child,&RawReport)==EFI_ACCESS_DENIED&&!memchecks&&!Calls);
  assert(PianoProductOwnersRetire(&Owners)==EFI_SUCCESS&&Owners.Report.Clean);
  if(scenario>=24)assert(PianoProductOwnersUsbRetired(&Owners)&&!Owners.Report.UsbStopped&&!UsbStatusReads&&
   Owners.Report.UsbStartupFailedClean&&!Owners.Report.BootActionConsumed&&!strcmp(Order,"PXApsIM"));
  PIANO_RAW_LINUX_REPORT Forged=RawReport;
  assert(PianoLateHandoffArmRaw(&Late,Child,&Forged)==EFI_ACCESS_DENIED);
  assert(PianoLateHandoffArmRaw(&Late,Parent,&RawReport)==EFI_ACCESS_DENIED);
  if(scenario==27)RawReport.ExitIdentity=&Loaded;
  if(scenario==25)Owners.Report.UsbStartupFailedClean=FALSE;
  EFI_STATUS Armed=PianoLateHandoffArmRaw(&Late,Child,&RawReport);
  if(scenario==27){assert(Armed==EFI_COMPROMISED_DATA&&!Late.RawMode&&!memchecks);return 0;}
  if(scenario==19||scenario==25){assert(Armed==EFI_ACCESS_DENIED&&!Late.RawMode&&!memchecks);return 0;}
  assert(Armed==EFI_SUCCESS&&Late.RawMode&&!Late.Memory.FullDdr&&!memchecks);
  assert(Late.Image==RawReport.ExitImage&&Late.Identity==RawReport.ExitIdentity&&Late.RawSnapshot.Image==Env.ParentImage);
  assert(PianoLateHandoffDisarm(&Late)==EFI_ACCESS_DENIED);
  if(NestedRaw)assert(CoreExitBootServices(Parent,mMemoryMapKey)==EFI_ACCESS_DENIED&&Late.Phase==PianoExitArmed&&!before_events);
  if(scenario==28){NativeImage.Info.DeviceHandle=(VOID *)0x7777;assert(CoreExitBootServices(Child,mMemoryMapKey)==EFI_ACCESS_DENIED&&!before_events&&!memchecks);return 0;}
  UINTN Saved=Calls,ProofChecks=StartupValidations;
  assert(CoreExitBootServices(Child,mMemoryMapKey-1)==EFI_INVALID_PARAMETER&&Late.Phase==PianoExitClean&&before_events==1&&Calls==Saved&&!memchecks&&!Late.RetireCalls);
  UINTN SavedLocates=locates,SavedHandles=handles;
  if(scenario==20||scenario==29){if(scenario==29)RawReport.ExitImage=Parent;else RawReport.Kernel=0xdead;int Fatal=setjmp(jump);if(!Fatal)CoreExitBootServices(Child,mMemoryMapKey);assert(Fatal&&!gMemoryMapTerminated);return 0;}
  assert(CoreExitBootServices(Child,mMemoryMapKey)==EFI_SUCCESS&&gMemoryMapTerminated&&Calls==Saved&&!memchecks&&!Late.RetireCalls&&StartupValidations==ProofChecks&&locates==SavedLocates&&handles==SavedHandles);
  puts("Raw Core EBS: trusted pre-retired report, no full-DDR claim, standard key retry, immutable authority passed");return 0;
 }
 if(scenario==15){PIANO_LATE_HANDOFF Other={0};assert(PianoLateHandoffInitialize(&Other,&Env)==EFI_ALREADY_STARTED&&installs==1&&!Other.Signature);return 0;}
 // Provider snapshots the actual current native loaded object via Handle.
 Loaded=NativeImage.Info;
 if(scenario!=2){EFI_STATUS A=PianoLateHandoffArm(&Late,Child);
  if(scenario==5||scenario==6){assert(A==EFI_NOT_READY&&!Calls&&!timer_calls);return 0;}assert(A==EFI_SUCCESS);}
 // Arm's identity must be identical to the native getter pointer, as on Mu.
 if(scenario==1)mMemoryMapKey=11;
 if(scenario==3){assert(CoreExitBootServices((VOID*)0x999,mMemoryMapKey-1)==EFI_ACCESS_DENIED&&!Calls&&!before_events&&!timer_calls);return 0;}
 if(scenario==4){gEfiCurrentTpl=Tpl=TPL_CALLBACK;assert(CoreExitBootServices(Child,mMemoryMapKey-1)==EFI_UNSUPPORTED&&!Calls&&!before_events&&!timer_calls);return 0;}
 if(scenario==8)UsbStatus=EFI_WARN_STALE_DATA;
 if(scenario==9)ProofValid=FALSE;
 if(scenario==22)StartupValidateStatus=EFI_ACCESS_DENIED;
 if(scenario==10)NativeImage.Started=FALSE;
 if(scenario==11)NativeImage.Info.ImageBase=(VOID*)0x999000;
 if(scenario==12){assert(PianoLateHandoffDisarm(&Late)==EFI_SUCCESS&&!Calls);return 0;}
 if(scenario==16||scenario==17){assert(PianoLateHandoffDisarm(&Late)==EFI_SUCCESS);int Stopped=setjmp(jump);
  if(!Stopped){EFI_STATUS E=PianoLateHandoffShutdown(&Late);assert(scenario==16&&E==EFI_SUCCESS&&!Late.Installed&&!Installed&&uninstalls==1);}
  else assert(scenario==17&&Late.Retained&&Late.Installed&&Installed&&uninstalls==1);return 0;}
 if(scenario==13)Installed=NULL;
 if(scenario==0){
  memset(Initrd,0x5a,sizeof(Initrd));Linux.Signature=SIGNATURE_32('P','L','E','S');Linux.Busy=TRUE;
  Linux.Env.Context=&Linux;Linux.Env.BootServicesAlive=InitrdAlive;
  Linux.HasCpu=TRUE;Linux.Cpu=(PIANO_CPU_INPUT_ENV){.Context=&Linux,.BootServicesAlive=InitrdAlive,.ServiceSlice=InitrdSlice,.ValidateMemory=InitrdValidate,.ValidateBuffer=InitrdBuffer};
  Linux.SourceMemory=Late.Memory;Linux.Sources[2].Context=Initrd;Linux.Sources[2].Bytes=sizeof(Initrd);
  Linux.Views[2]=Initrd;Linux.Owners[2]=Initrd;Linux.Loans[2]=Initrd;
  EFI_DEVICE_PATH_PROTOCOL End={END_DEVICE_PATH_TYPE,END_ENTIRE_DEVICE_PATH_SUBTYPE,{4,0}};UINTN N=sizeof(InitrdCopy);
  assert(LoadInitrd(&Linux.Load,&End,FALSE,&N,InitrdCopy)==EFI_SUCCESS&&N==sizeof(Initrd)&&!memcmp(Initrd,InitrdCopy,N)&&initrd_slices==4&&!Calls&&!Late.RetireCalls);
 }
 EFI_STATUS Status=EFI_SUCCESS;int Fatal=setjmp(jump);if(!Fatal)Status=CoreExitBootServices(Child,10);
 if(scenario==7||scenario==8||scenario==9||scenario==22){assert(Fatal&&Late.Retained&&!before_events&&!timer_calls);return 0;}
 if(scenario==2||scenario==10||scenario==11||scenario==13){assert(!Fatal&&Status==(scenario==13?EFI_NOT_READY:EFI_ACCESS_DENIED)&&!Calls&&!before_events&&!timer_calls);return 0;}
 assert(!Fatal&&Status==EFI_INVALID_PARAMETER&&Late.RetireCalls==1&&Owners.Report.Clean&&before_events==1&&failed_events==1&&timer_calls==1);
 assert(!strcmp(Order,scenario>=21?"PXApsIM":"PURXApsIM")&&!gMemoryMapTerminated&&mMemoryMapKey==(scenario==1?12:11));
 if(scenario>=21)assert(!UsbStatusReads&&!Owners.Report.UsbStopped&&Owners.Report.UsbStartupFailedClean&&PianoProductOwnersUsbRetired(&Owners));
 UINTN SavedCalls=Calls,SavedLocates=locates,SavedHandles=handles,SavedMemory=memchecks,SavedProofChecks=StartupValidations;
 if(scenario==14)Owners.Report.Clean=FALSE;
 if(scenario==23)StartupProof.TablePhysical+=4096;
 Fatal=setjmp(jump);if(!Fatal)Status=CoreExitBootServices(Child,mMemoryMapKey);
 if(scenario==14||scenario==23){assert(Fatal&&!gMemoryMapTerminated&&Calls==SavedCalls&&locates==SavedLocates&&handles==SavedHandles&&memchecks==SavedMemory&&StartupValidations==SavedProofChecks);return 0;}
 assert(!Fatal&&Status==EFI_SUCCESS&&gMemoryMapTerminated&&gBS==NULL&&SystemTable.BootServices==NULL&&Rt.AtRuntime);
 assert(Late.RetireCalls==1&&Calls==SavedCalls&&locates==SavedLocates&&handles==SavedHandles&&memchecks==SavedMemory&&StartupValidations==SavedProofChecks&&before_events==1&&exit_events==1&&timer_calls==2&&interrupt_calls==1);
 printf("Actual native late EBS case%lu: real Owners retirement before BeforeNotify; stale-key retry has zero lookup/HAL/alloc/checkmemory; no device\n",(unsigned long)scenario);return 0;
}
