// SPDX-License-Identifier: BSD-2-Clause-Patent
// One actual Lease + Reader + Guard pipeline. Only EFI/CPU/ARM-call boundaries
// are host fixtures. Root's GCC adapter is compiled verbatim by the Python test.
enum { ClockEventCapacity = 8192 };
#include "PianoDisplayClockFixture.h"
#include "ActualClockObjectComparison.h"

#ifdef PIANO_OBSERVE_HELD_CLOCK
BOOLEAN EFIAPI DebugPrintEnabled(VOID) { return TRUE; }
BOOLEAN EFIAPI DebugPrintLevelEnabled(CONST UINTN Level) {
  (VOID)Level;
  return TRUE;
}
VOID EFIAPI DebugPrint(UINTN Level, CONST CHAR8 *Format, ...) {
  (VOID)Level;
  (VOID)Format;
  assert(Services);
}

static VOID ObserveHeldClock(VOID) {
  EFI_STATUS Observed = PianoProductDisplayClockObserve("actual-product-held", GlobalAlive);
  CONST PIANO_DISPLAY_CLOCK_SNAPSHOT *Snapshot = &PianoDisplayClockGetReport()->Snapshot[0];
  assert(Observed == EFI_NOT_READY && Snapshot->ClockReferenceHeld &&
         !Snapshot->ControllerBusHeld && !Snapshot->DpuDomainClockHeld);
  assert(Snapshot->HeldBorrow == EFI_SUCCESS && Snapshot->HeldScope == EFI_SUCCESS &&
         Snapshot->HeldReturn == EFI_SUCCESS && Snapshot->DispccMappingQualified);
  assert(Snapshot->HeldBefore.Token == Snapshot->HeldAfter.Token &&
         Snapshot->HeldBefore.ClockId == FIXTURE_ID && !mDisplay.Lease.BorrowToken);
  assert(!mDisplay.Lease.Report.Retained && EnableCalls == 1 && !DisableCalls &&
         GccCalls == 4 && GccLoads == 20);
  for (UINT32 I = 2; I < 16; ++I)
    assert(!Snapshot->Register[I].Attempts && Snapshot->Register[I].ReadStatus[0] == EFI_NOT_STARTED);
  assert(Snapshot->Register[2].Skip == PianoClockControllerPowerUnproven);
}

// The observer requires a newly acquired or an inherited clock reference.
enum { Cases = 2, ExpectedGccCalls = 5, ExpectedGccLoads = 24 };
#else
enum { Cases = 20, ExpectedGccCalls = 3, ExpectedGccLoads = 12 };
#endif

static VOID Run(UINTN Number){
 // Same semantic object with deliberately different representation padding.
 DCR_OBJECT A,B;memset(&A,0xa5,sizeof(A));memset(&B,0x5a,sizeof(B));
 A.Role=B.Role=PianoClockReadClientRef;A.Base=B.Base=CLIENT_REF;A.Bytes=B.Bytes=24;A.Anchor=B.Anchor=NODE+0x58;
 assert(memcmp(&A,&B,sizeof(A))&&DcrSameObject(&A,&B));
 B.Role=PianoClockReadClient;assert(!DcrSameObject(&A,&B));B.Role=A.Role;B.Base++;assert(!DcrSameObject(&A,&B));B.Base=A.Base;B.Bytes++;assert(!DcrSameObject(&A,&B));B.Bytes=A.Bytes;B.Anchor++;assert(!DcrSameObject(&A,&B));
 Case=Number;Image=mmap((VOID*)(UINTN)BASE,IMAGE_BYTES,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS|MAP_FIXED_NOREPLACE,-1,0);assert(Image==(VOID*)(UINTN)BASE);
 Heap=mmap((VOID*)(UINTN)HEAP,0x4000,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS|MAP_FIXED_NOREPLACE,-1,0);assert(Heap==(VOID*)(UINTN)HEAP);
 memcpy(Image,File,IMAGE_BYTES);Relocate();Put64(BASE+0x3fe48,BASE+0x283a0);Put64(BASE+0x3f5f0,HEAP);Put64(BASE+0x3fed8,HEAP);Put64(BASE+0x3fed0,HEAP+0x2000);
 Put64(HEAP+0x10,HEAP+0x2000);Put64(HEAP+0x2010,BASE+0x25533);Put64(HEAP+0x2018,HEAP);Put64(NODE+0x58,0);Put16(NODE+0x50,0);Put16(NODE+0x52,0);
 if(Case==1){Put64(NODE+0x58,CLIENT_REF);Put64(CLIENT_REF+8,HEAP);Put16(NODE+0x50,2);Put16(CLIENT_REF+0x10,2);Ahb=0x08000003;}
 if(Case==9)Image[0x1004]^=1;
 Bs=(EFI_BOOT_SERVICES){.RaiseTPL=Raise,.RestoreTPL=Restore,.LocateProtocol=Locate,.LocateHandleBuffer=Handles,.HandleProtocol=Handle,.GetMemoryMap=Map,.FreePool=Free,.CreateEventEx=Create,.CloseEvent=Close};Ds.GetMemorySpaceDescriptor=Gcd;Cpu.RegisterInterruptHandler=Register;
 Loaded=(EFI_LOADED_IMAGE_PROTOCOL){.Revision=EFI_LOADED_IMAGE_PROTOCOL_REVISION,.ImageBase=Image,.ImageSize=IMAGE_BYTES,.ImageCodeType=EfiBootServicesCode,.ImageDataType=EfiBootServicesData};
 mDisplay.Alive=GlobalAlive;mDisplay.Attempted=TRUE;
 PIANO_DISPLAY_CLOCK_READ_ENV ReaderEnv={.Context=&mDisplay,.Services=&Bs,.DxeServices=&Ds,.BootServicesAlive=ReadAlive,.Lease=&mDisplay.Lease};assert(PianoDisplayClockReadInitialize(&mDisplay.Reader,&ReaderEnv)==EFI_SUCCESS);
 PIANO_DISPLAY_CLOCK_LEASE_ENV LeaseEnv={.Context=&mDisplay.Reader,.Services=&Bs,.BootServicesAlive=LeaseAlive,.ReadCpu=PianoDisplayClockReadCpu,.ReadGcc=Gcc,.GetReadFailureEvidence=PianoDisplayClockReadFailureEvidence};
 EFI_STATUS E=PianoDisplayClockLeaseAcquire(&mDisplay.Lease,&LeaseEnv);
 mDisplay.Status=E;
 if(Case>=12&&Case<=19){
  assert(E!=EFI_SUCCESS&&!GetCalls&&!EnableCalls&&!EnabledCalls&&!OnCalls&&!DisableCalls&&!GccCalls&&!mDisplay.Lease.Report.Held&&!mDisplay.Lease.Report.OwnedReferences);
  if(Case==12||Case==14||Case==16||Case==19){assert(E==EFI_NOT_READY&&mDisplay.Lease.Report.CleanSourceRefusal&&!mDisplay.Lease.Report.Retained&&!mDisplay.Lease.PinnedCopy&&!mDisplay.Lease.Exit&&!mDisplay.Reader.Report.Sessions&&!Loads&&!EventCount);
   assert(mDisplay.Lease.Report.ReadFailureEvidenceStatus==EFI_SUCCESS&&mDisplay.Lease.Report.ReadFailureEvidence.Sequence==1);
   EFI_STATUS CloseStatus=PianoDisplayClockReadClose(&mDisplay.Reader);PIANO_PRODUCT_DISPLAY_STARTUP_REPORT Start={0};CopyAcquire(&Start);
   if(Case==12||Case==19){assert(CloseStatus==EFI_SUCCESS&&!mDisplay.Reader.PinnedCopy&&PoolAllocations==PoolFrees&&Start.KnownNoSideEffects&&!Start.Retained&&!Start.ServicesLost);PIANO_DISPLAY_CLOCK_LEASE_READ_FAILURE_EVIDENCE F={0};assert(PianoDisplayClockReadFailureEvidence(&mDisplay.Reader,BASE+0x1000,256,E,&F)==EFI_NOT_READY);}
   else{assert(CloseStatus!=EFI_SUCCESS&&!Start.KnownNoSideEffects&&Start.Retained);if(Case==16)assert(!Services&&BsCalls==LastLostBsCalls);}
  }else{assert(mDisplay.Lease.Report.Retained&&!mDisplay.Lease.Report.Released);PIANO_PRODUCT_DISPLAY_STARTUP_REPORT Start={0};CopyAcquire(&Start);assert(!Start.KnownNoSideEffects&&Start.Retained);
   if(Case==13)assert(mDisplay.Lease.Report.CleanSourceRefusal&&mDisplay.Lease.PinnedCopy&&mDisplay.Reader.PinnedCopy);
   if(Case==15)assert(!Services&&BsCalls==LastLostBsCalls&&mDisplay.Reader.Report.ServicesLost);
   if(Case==17)assert(!mDisplay.Lease.Report.CleanSourceRefusal&&mDisplay.Reader.Report.Sessions==1&&mDisplay.Reader.Report.Guard.MappingStatus==EFI_NOT_READY);
   if(Case==18)assert(!mDisplay.Lease.Report.CleanSourceRefusal&&mDisplay.Reader.Report.Retained&&mDisplay.Reader.Report.Guard.Retained&&mDisplay.Reader.Report.Sessions==1);
  }return;
 }
 if((Case==0||Case==1)&&E!=EFI_SUCCESS)fprintf(stderr,"pipeline case%lu status=%lx identity=%lx before=%lx get=%lx enable=%lx held=%u retained=%u reader=%lx readerIdentity=%lx map=%lx end=%lx nextText=%lx role=%u addr=%lx object=%lx/%lx guard=%lx/%lx counts=%lu/%lu/%lu/%lu gcc=%lu\n",(unsigned long)Case,(unsigned long)E,(unsigned long)mDisplay.Lease.Report.Identity,(unsigned long)mDisplay.Lease.Report.Before,(unsigned long)mDisplay.Lease.Report.GetId,(unsigned long)mDisplay.Lease.Report.Enable,mDisplay.Lease.Report.Held,mDisplay.Lease.Report.Retained,(unsigned long)mDisplay.Reader.Report.Status,(unsigned long)mDisplay.Reader.Report.IdentityStatus,(unsigned long)mDisplay.Reader.Report.MapStatus,(unsigned long)mDisplay.Reader.Report.EndStatus,(unsigned long)mDisplay.Reader.NextText,mDisplay.Reader.Report.Role,(unsigned long)mDisplay.Reader.Report.Address,(unsigned long)mDisplay.Reader.Report.ObjectBase,(unsigned long)mDisplay.Reader.Report.ObjectBytes,(unsigned long)mDisplay.Reader.Report.Guard.Status,(unsigned long)mDisplay.Reader.Report.Guard.CleanupStatus,(unsigned long)GetCalls,(unsigned long)EnableCalls,(unsigned long)EnabledCalls,(unsigned long)OnCalls,(unsigned long)GccCalls);
 if(Case==0||Case==1||Case==7||Case==8){
  assert(E==EFI_SUCCESS&&mDisplay.Lease.Report.Held&&!mDisplay.Lease.Report.Retained&&mDisplay.Lease.Report.OwnedReferences==1&&GetCalls==1&&EnableCalls==1&&EnabledCalls==1&&OnCalls==1&&GccCalls==2);
  assert(mDisplay.Lease.Report.Baseline.Total[0]==(Case==1?2:0)&&mDisplay.Lease.Report.Acquired.Total[0]==(Case==1?3:1)&&mDisplay.Lease.Report.Acquired.PerClient[0]==(Case==1?3:1));
  assert(mDisplay.Lease.Report.EnabledObserved==TRUE&&mDisplay.Lease.Report.OnObserved==(Case==1?TRUE:FALSE));
  assert(NativeAllocated==(Case==1?0:24)&&!mDisplay.Reader.PinnedCopy&&!mDisplay.Lease.PinnedCopy&&GccLoads==8);
#ifdef PIANO_OBSERVE_HELD_CLOCK
  ObserveHeldClock();
#endif
  E=PianoDisplayClockLeaseRelease(&mDisplay.Lease);
  if(Case==0||Case==1){assert(E==EFI_SUCCESS&&mDisplay.Lease.Report.Released&&!mDisplay.Lease.Report.Held&&!mDisplay.Lease.Report.Retained&&!mDisplay.Lease.Exit&&mDisplay.Lease.Report.OwnedReferences==0&&DisableCalls==1&&GccCalls==ExpectedGccCalls&&GccLoads==ExpectedGccLoads);
   assert(Get16(NODE+0x50)==(Case==1?2:0)&&Get16(CLIENT_REF+0x10)==(Case==1?2:0));assert(*(UINT64*)(UINTN)(NODE+0x58)==CLIENT_REF); // Disable did not free/unlink.
   assert(PianoDisplayClockReadClose(&mDisplay.Reader)==EFI_SUCCESS&&!mDisplay.Reader.Report.Retained&&EventCount==EventClosed&&PoolAllocations==PoolFrees&&!Handlers[0]&&!Handlers[3]);
  }else{assert(E!=EFI_SUCCESS&&mDisplay.Lease.Report.Retained&&!mDisplay.Lease.Report.Released&&DisableCalls==1);UINTN Before=BsCalls;assert(PianoDisplayClockLeaseRelease(&mDisplay.Lease)==EFI_ACCESS_DENIED&&BsCalls==Before);}
 }else{
  assert(E!=EFI_SUCCESS&&mDisplay.Lease.Report.Retained&&!DisableCalls&&!mDisplay.Lease.Report.Released);
  if(Case==2||Case==4||Case==6)assert(GetCalls==1&&!EnableCalls&&!mDisplay.Lease.Report.Held);
  if(Case==3||Case==5||Case==10||Case==11)assert(GetCalls==1&&EnableCalls==1);
  if(Case==9)assert(!GetCalls&&!EnableCalls&&!GccCalls);
  if(Case==3||Case==4){assert(!Services&&mDisplay.Reader.Report.Retained&&mDisplay.Reader.Report.ServicesLost);UINTN Before=BsCalls;assert(PianoDisplayClockReadClose(&mDisplay.Reader)==EFI_ACCESS_DENIED&&PianoDisplayClockLeaseRelease(&mDisplay.Lease)==EFI_ACCESS_DENIED&&BsCalls==Before&&Before==LastLostBsCalls);}
  if(Case==5)assert(m.Report.Retained&&mDisplay.Lease.Report.AfterGcc.Retained&&mDisplay.Retained&&mDisplay.Lease.Report.Held);
  if(Case==6)assert(mDisplay.Reader.Report.Retained&&PianoDisplayClockReadClose(&mDisplay.Reader)==EFI_ACCESS_DENIED);
 }
 assert(!mDisplay.Reader.Report.MemoryOwnershipGranted&&!mDisplay.Reader.Report.Guard.MemoryOwnershipGranted);
 // Retained fixtures deliberately keep exact events/FV copies alive until
 // process exit, as the actual driver-lifetime contract requires.
}
int main(int Argc, char **Argv) {
  assert(Argc == 2);
  FILE *F = fopen(Argv[1], "rb");
  assert(F);
  File = malloc(IMAGE_BYTES);
  assert(fread(File, 1, IMAGE_BYTES, F) == IMAGE_BYTES && fgetc(F) == EOF);
  fclose(F);
  for (UINTN I = 0; I < Cases; ++I) {
    pid_t P = fork();
    assert(P >= 0);
    if (!P) {
      Run(I);
      _exit(0);
    }
    int Status;
    assert(waitpid(P, &Status, 0) == P);
    if (!WIFEXITED(Status) || WEXITSTATUS(Status)) {
      fprintf(stderr, "Display clock pipeline case %lu failed\n", (unsigned long)I);
      return 1;
    }
  }
  free(File);
  printf("Passed %d display clock pipeline cases\n", Cases);
  return 0;
}
