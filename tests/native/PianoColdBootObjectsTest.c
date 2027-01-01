// SPDX-License-Identifier: BSD-2-Clause-Patent
// Actual collector and real PrePi HOB library. CPU/LDR boundary is a fixture.
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>
#undef NULL
#include <PiPei.h>
#include <Library/PrePiLib.h>
#define PIANO_COLD_OBJECT_HOST_TEST 1
#include "../../uefi/handoff/early-memory/PianoColdBootObjects.c"
VOID *EFIAPI CopyMem(VOID *D,CONST VOID *S,UINTN N){return memmove(D,S,N);}VOID *EFIAPI ZeroMem(VOID *D,UINTN N){return memset(D,0,N);}INTN EFIAPI CompareMem(CONST VOID *A,CONST VOID *B,UINTN N){return memcmp(A,B,N);}INTN EFIAPI AsciiStrCmp(CONST CHAR8 *A,CONST CHAR8 *B){return strcmp(A,B);}
UINTN EFIAPI AsciiStrLen(CONST CHAR8 *S){return strlen(S);}
static UINTN Case,Loads;static UINT64 Counter=1000;static PIANO_COLD_BOOT_HANDOFF Handoff;static UINT8 Shim[64],Dtb[PIANO_COLD_DTB_MAX+4];static UINT32 DtbBytes;static CONST CHAR8 *ActualDtb;
static BOOLEAN NativeChanged;
static UINTN ColdLogs,ColdObjectLogs;static BOOLEAN Services=TRUE;
BOOLEAN EFIAPI DebugPrintEnabled(VOID){return TRUE;}BOOLEAN EFIAPI DebugPrintLevelEnabled(CONST UINTN Level){(VOID)Level;return TRUE;}
VOID EFIAPI DebugPrint(UINTN Level,CONST CHAR8 *Format,...){(VOID)Level;assert(Services);ColdLogs++;if(strstr(Format,"PIANO_COLD_OBJECT i="))ColdObjectLogs++;}
static BOOLEAN Alive(VOID){return Services;}
#include "../../uefi/core/product/PianoProductBootObjects.h"
static VOID *HobList;VOID *EFIAPI PrePeiGetHobList(VOID){return HobList;}EFI_STATUS EFIAPI PrePeiSetHobList(VOID *P){HobList=P;return EFI_SUCCESS;}
EFI_GUID *EFIAPI CopyGuid(EFI_GUID *D,CONST EFI_GUID *S){memcpy(D,S,sizeof(*D));return D;}
BOOLEAN EFIAPI CompareGuid(CONST EFI_GUID *A,CONST EFI_GUID *B){return !memcmp(A,B,sizeof(*A));}
BOOLEAN EFIAPI DebugAssertEnabled(VOID){return TRUE;}VOID EFIAPI DebugAssert(CONST CHAR8 *F,UINTN L,CONST CHAR8 *D){fprintf(stderr,"HOB assertion%s:%lu:%s\n",F,(unsigned long)L,D);abort();}
EFI_STATUS PianoColdHostCpu(PIANO_COLD_CPU *C){
 *C=(PIANO_COLD_CPU){0xa7110000,0xa764c000,4,0x30d01808,0xa7100800,0x3c0,1,0x81200000,0,++Counter,1000000000};
 if(Case==1)C->El=8;if(Case==2)C->Sctlr|=BIT0;if(Case==3)C->Sp=0xa8000000;if(Case==4)C->Pc=0xa8000000;
 if(Case==17&&Loads)C->Vbar+=2048;
 if((Case==18||Case==34)&&Loads){
  // Derive both edges from the real configured deadline and fixture clock.
  // Rounding upward ensures that the exact deadline is never below it by
  // one fractional tick when the counter is converted back to microseconds.
  UINT64 Usecs=PIANO_COLD_MAX_USECS-(Case==34?1U:0U);
  UINT64 Ticks=(Usecs*C->Frequency+999999ULL)/1000000ULL;
  Counter=C->Counter=mCold.Cpu.Counter+Ticks;
 }
 if(Case>=30&&Case<=33&&Loads&&!NativeChanged){
  // The batch CPU check must still reject a changed underlying native
  // descriptor after its unique FD/stack lookup has been cached.
  EFI_MEMORY_REGION_DESCRIPTOR *Rows;UINT8 Count;
  GetMemoryMap(&Rows,&Count);
  UINTN I=0;
  for(;I<Count;++I)if(!strcmp(Rows[I].Name,Case<32?"UEFI_FD":"UEFI_Stack"))break;
  assert(I<Count);
  if(Case&1)Rows[I].Address=0x70000000;
  else Rows[I].Name[0]='X';
  NativeChanged=TRUE;
 }
 return EFI_SUCCESS;
}
UINTN EFIAPI PianoSecRead32(UINT64 A,UINT32 *V,PIANO_SEC_READ_STATE *S){Loads++;S->Address=A;const UINT8 *P=NULL;
 if(Case==16&&Loads==2){S->Faulted=1;S->Far=A;return 1;}
 if(A>=PIANO_COLD_HANDOFF_ADDRESS&&A<PIANO_COLD_HANDOFF_ADDRESS+144)P=(UINT8*)&Handoff+(A-PIANO_COLD_HANDOFF_ADDRESS);
 else if(A>=Handoff.ShimBase&&A<Handoff.ShimBase+64)P=Shim+(A-Handoff.ShimBase);
 else if(A>=Handoff.Dtb&&A<Handoff.Dtb+sizeof(Dtb))P=Dtb+(A-Handoff.Dtb);else assert(FALSE);
 memcpy(V,P,4);if(Case==15&&Loads==36)Handoff.Dtb+=4;return 0;
}
UINTN EFIAPI PianoColdSecRead256(UINT64 A,UINT32 *P,PIANO_COLD_BATCH_STATE *S,UINTN N){assert(N&&N<=256&&!(N&3));S->Words=0;for(UINTN I=0;I<N/4;++I){UINTN E=PianoSecRead32(A+I*4,&P[I],&S->Read);if(E)return E;S->Words++;}return 0;}
static VOID Be(UINT8 *P,UINT32 V){P[0]=V>>24;P[1]=V>>16;P[2]=V>>8;P[3]=V;}
static VOID Be64(UINT8 *P,UINT64 V){Be(P,(UINT32)(V>>32));Be(P+4,(UINT32)V);}
static VOID MakeDtb(VOID){UINT32 At=56;Be(Dtb+At,1);At+=8;Be(Dtb+At,1);At+=4;memcpy(Dtb+At,"chosen",7);At+=8;
 CONST CHAR8 Names[]="linux,initrd-start\0linux,initrd-end\0";
 Be(Dtb+At,3);Be(Dtb+At+4,8);Be(Dtb+At+8,0);Be64(Dtb+At+12,0xa8600000);At+=20;
 Be(Dtb+At,3);Be(Dtb+At+4,8);Be(Dtb+At+8,sizeof("linux,initrd-start"));Be64(Dtb+At+12,0xa8700000);At+=20;
 Be(Dtb+At,2);Be(Dtb+At+4,2);Be(Dtb+At+8,9);At+=12;memcpy(Dtb+At,Names,sizeof(Names));DtbBytes=At+sizeof(Names);
 Be(Dtb,0xd00dfeed);Be(Dtb+4,DtbBytes);Be(Dtb+8,56);Be(Dtb+12,At);Be(Dtb+16,40);Be(Dtb+20,17);Be(Dtb+24,16);Be(Dtb+32,sizeof(Names));Be(Dtb+36,At-56);
}

static VOID LongColdNode(UINT32 Length){
 // Put the name eight bytes before a cache boundary, ahead of /chosen.
 // Its terminator is the last accepted byte when Length is 127.
 UINT32 Next=ALIGN_VALUE(248+Length+1,4)+4,Added=Next-64;
 UINT32 Strings=ColdBe(Dtb+12),StructureBytes=ColdBe(Dtb+36);
 memmove(Dtb+Next,Dtb+64,DtbBytes-64);
 for(UINT32 At=64;At<244;At+=4)Be(Dtb+At,4);
 Be(Dtb+244,1);
 memset(Dtb+248,'n',Length);Dtb[248+Length]=0;
 memset(Dtb+249+Length,0,Next-4-(249+Length));
 Be(Dtb+Next-4,2);
 DtbBytes+=Added;
 Be(Dtb+4,DtbBytes);Be(Dtb+12,Strings+Added);Be(Dtb+36,StructureBytes+Added);
}

typedef struct {
 UINT8 Data[2048];
 UINT32 Bytes,FaultAt;
 UINTN NodeBoundaryReads,TableBoundaryReads;
} LAYOUT_STRING_FIXTURE;

static EFI_STATUS LayoutStringRead(VOID *Context,UINT32 At,UINTN Bytes,VOID *Out){
 LAYOUT_STRING_FIXTURE *Fixture=Context;
 assert(Bytes&&Bytes<=256&&At<=Fixture->Bytes&&Bytes<=Fixture->Bytes-At);
 if(Fixture->FaultAt>=At&&Fixture->FaultAt-At<Bytes&&Fixture->FaultAt)return EFI_DEVICE_ERROR;
 if(At==248){assert(Bytes==8);Fixture->NodeBoundaryReads++;}
 if(At==1020){assert(Bytes==4);Fixture->TableBoundaryReads++;}
 memcpy(Out,Fixture->Data+At,Bytes);
 return EFI_SUCCESS;
}

static VOID LayoutProperty(UINT8 *Tree,UINT32 *At,UINT32 Name,CONST UINT8 *Value,UINT32 Bytes){
 Be(Tree+*At,3);Be(Tree+*At+4,Bytes);Be(Tree+*At+8,Name);
 memcpy(Tree+*At+12,Value,Bytes);
 *At=ALIGN_VALUE(*At+12+Bytes,4);
}

static VOID LayoutStringTree(LAYOUT_STRING_FIXTURE *Fixture,UINT32 NameLength,BOOLEAN UnterminatedTable){
 ZeroMem(Fixture,sizeof(*Fixture));
 UINT8 *Tree=Fixture->Data,Cells[4],Reg[16];
 CONST CHAR8 Names[]="#address-cells\0#size-cells\0device_type\0reg\0";
 UINT32 SizeName=sizeof("#address-cells");
 UINT32 TypeName=SizeName+sizeof("#size-cells");
 UINT32 RegName=TypeName+sizeof("device_type");
 UINT32 At=56;
 Be(Cells,2);Be64(Reg,0x80000000);Be64(Reg+8,0x1000000);
 Be(Tree+At,1);At+=8;
 LayoutProperty(Tree,&At,0,Cells,sizeof(Cells));
 LayoutProperty(Tree,&At,SizeName,Cells,sizeof(Cells));
 while(At<244){Be(Tree+At,4);At+=4;}
 assert(At==244);Be(Tree+At,1);At+=4;
 memset(Tree+At,'n',NameLength);Tree[At+NameLength]=0;
 At=ALIGN_VALUE(At+NameLength+1,4);Be(Tree+At,2);At+=4;

 Be(Tree+At,1);At+=4;memcpy(Tree+At,"memory",7);At+=8;
 LayoutProperty(Tree,&At,TypeName,(CONST UINT8 *)"memory",7);
 LayoutProperty(Tree,&At,RegName,Reg,sizeof(Reg));
 Be(Tree+At,2);At+=4;
 Be(Tree+At,1);At+=4;memcpy(Tree+At,"reserved-memory",16);At+=16;
 LayoutProperty(Tree,&At,0,Cells,sizeof(Cells));
 LayoutProperty(Tree,&At,SizeName,Cells,sizeof(Cells));
 Be(Tree+At,2);Be(Tree+At+4,2);Be(Tree+At+8,9);At+=12;

 // A property name also straddles a different cache boundary. Ending the
 // string table before its NUL must fail without reading the following byte.
 UINT32 StringBytes=UnterminatedTable?sizeof("#address-cells")-1:sizeof(Names);
 memcpy(Tree+1020,Names,StringBytes);
 Fixture->Bytes=1020+StringBytes;
 Be(Tree,0xd00dfeed);Be(Tree+4,Fixture->Bytes);Be(Tree+8,56);Be(Tree+12,1020);
 Be(Tree+16,40);Be(Tree+20,17);Be(Tree+24,16);
 Be(Tree+32,StringBytes);Be(Tree+36,At-56);
}

static VOID LayoutStringBoundaries(VOID){
 LAYOUT_STRING_FIXTURE Fixture;
 PIANO_MEMORY_LAYOUT Layout,Cached;
 PIANO_MEMORY_LAYOUT_BLOCK Block={.Valid=TRUE,.Bytes=sizeof(Block.Words)};
 LayoutStringTree(&Fixture,127,FALSE);
 assert(PianoMemoryLayoutRead(LayoutStringRead,&Fixture,Fixture.Bytes,&Layout)==EFI_SUCCESS);
 assert(Layout.RamCount==1&&Layout.DramBytes==0x1000000&&Fixture.NodeBoundaryReads==1&&Fixture.TableBoundaryReads==2);

 // An in-block token cannot authorize any part of the following block.
 memcpy(Block.Words,Fixture.Data,sizeof(Block.Words));
 assert(PianoMemoryLayoutReadFactory(LayoutStringRead,&Fixture,Fixture.Bytes,&Cached,NULL,&Block)==EFI_SUCCESS);
 assert(!memcmp(&Cached,&Layout,sizeof(Layout)));
 Fixture.FaultAt=256;
 assert(PianoMemoryLayoutReadFactory(LayoutStringRead,&Fixture,Fixture.Bytes,&Cached,NULL,&Block)==EFI_DEVICE_ERROR);

 LayoutStringTree(&Fixture,128,FALSE);
 assert(PianoMemoryLayoutRead(LayoutStringRead,&Fixture,Fixture.Bytes,&Layout)==EFI_COMPROMISED_DATA);
 assert(Fixture.NodeBoundaryReads==1&&Fixture.TableBoundaryReads==1);
 memcpy(Block.Words,Fixture.Data,sizeof(Block.Words));
 assert(PianoMemoryLayoutReadFactory(LayoutStringRead,&Fixture,Fixture.Bytes,&Cached,NULL,&Block)==EFI_COMPROMISED_DATA);

 LayoutStringTree(&Fixture,127,TRUE);
 assert(PianoMemoryLayoutRead(LayoutStringRead,&Fixture,Fixture.Bytes,&Layout)==EFI_COMPROMISED_DATA);
 assert(Fixture.NodeBoundaryReads==0&&Fixture.TableBoundaryReads==1);
}

static VOID LayoutNode(UINT8 *Tree,UINT32 *At,CONST CHAR8 *Name){
 UINT32 Bytes=(UINT32)strlen(Name)+1;
 Be(Tree+*At,1);
 memcpy(Tree+*At+4,Name,Bytes);
 *At=ALIGN_VALUE(*At+4+Bytes,4);
}

static VOID LayoutGunyah(VOID){
 LAYOUT_STRING_FIXTURE F;
 LayoutStringTree(&F,127,FALSE);
 PIANO_MEMORY_LAYOUT Baseline,Layout;
 assert(PianoMemoryLayoutRead(LayoutStringRead,&F,F.Bytes,&Baseline)==EFI_SUCCESS);

 UINT8 *Tree=F.Data;
 UINT32 At=ColdBe(Tree+12),Name=ColdBe(Tree+32);
 CONST CHAR8 Names[]="compatible\0qcom,vmid\0reg\0interrupts";
 UINT32 Vmid=Name+sizeof("compatible"),Reg=Vmid+sizeof("qcom,vmid"),Irq=Reg+sizeof("reg");
 memcpy(Tree+At+Name,Names,sizeof(Names));
 F.Bytes+=sizeof(Names);
 Be(Tree+4,F.Bytes);Be(Tree+32,Name+sizeof(Names));
 At=56+ColdBe(Tree+36)-8; // Insert the hypervisor before the root's closing tag.
 CONST UINT8 Hypervisor[]="qcom,gunyah-hypervisor-1.0\0qcom,gunyah-hypervisor";
 CONST UINT8 Manager[]="gunyah-resource-manager";
 CONST UINT8 Vm[]={0,0,0,3},Resources[16]={1,2,3,4},Interrupts[24]={5,6,7,8};
 // An unrelated property has its length at byte 508 and name offset at 512.
 while(At<504){Be(Tree+At,4);At+=4;}
 assert(At==504);
 LayoutProperty(Tree,&At,Irq,Interrupts,sizeof(Interrupts));
 LayoutNode(Tree,&At,"hypervisor");
 LayoutProperty(Tree,&At,Name,Hypervisor,sizeof(Hypervisor));
 LayoutNode(Tree,&At,"qcom,gunyah-vm");
 LayoutProperty(Tree,&At,Vmid,Vm,sizeof(Vm));
 Be(Tree+At,2);At+=4;
 PIANO_GUNYAH_BOOT_INFO Info,Empty={0};
 for(UINTN I=0;I<2;++I){
  LayoutNode(Tree,&At,I?"manager@2":"manager@1");
  LayoutProperty(Tree,&At,Reg,Resources,sizeof(Resources));
  // Keep the injected fault out of the node name reader's 256-byte window.
  if(!I)while((At+12)%256){Be(Tree+At,4);At+=4;}
  UINT32 InterruptsAt=At+12;
  LayoutProperty(Tree,&At,Irq,Interrupts,sizeof(Interrupts));
  LayoutProperty(Tree,&At,Name,Manager,sizeof(Manager));
  Be(Tree+At,2);At+=4;
  assert(At+12<=ColdBe(Tree+12));
  Be(Tree+At,2);Be(Tree+At+4,2);Be(Tree+At+8,9);
  Be(Tree+36,At+12-56);
  assert(PianoMemoryLayoutReadFactory(LayoutStringRead,&F,F.Bytes,&Layout,&Info,NULL)==EFI_SUCCESS);
  assert(!memcmp(&Layout,&Baseline,sizeof(Layout)));
  if(I){assert(!memcmp(&Info,&Empty,sizeof(Info)));break;}
  assert(Info.Valid&&Info.VmId==3&&!memcmp(Info.Resources,Resources,sizeof(Resources)));
  assert(!memcmp(Info.Interrupts,Interrupts,sizeof(Interrupts)));

  PIANO_MEMORY_LAYOUT_BLOCK Block={.Start=256,.Bytes=256,.Valid=TRUE};
  memcpy(Block.Words,Tree+Block.Start,Block.Bytes);
  F.FaultAt=512;
  assert(PianoMemoryLayoutReadFactory(LayoutStringRead,&F,F.Bytes,&Layout,&Info,&Block)==EFI_DEVICE_ERROR);
  assert(!memcmp(&Info,&Empty,sizeof(Info)));
  // A failed optional property must not drop the RAM inventory or leak partial data.
  F.FaultAt=InterruptsAt;
  assert(PianoMemoryLayoutReadFactory(LayoutStringRead,&F,F.Bytes,&Layout,&Info,NULL)==EFI_SUCCESS);
  assert(!memcmp(&Layout,&Baseline,sizeof(Layout))&&!memcmp(&Info,&Empty,sizeof(Info)));
  assert(PianoMemoryLayoutRead(LayoutStringRead,&F,F.Bytes,&Layout)==EFI_SUCCESS);
  F.FaultAt=0;
 }
}

static EFI_STATUS ReadCapturedTree(VOID *Context,UINT32 At,UINTN Bytes,VOID *Out){
 assert(Context==Dtb&&At<=DtbBytes&&Bytes<=DtbBytes-At);
 memcpy(Out,Dtb+At,Bytes);
 return EFI_SUCCESS;
}

static VOID ReadBudgetBoundaries(VOID){
 // Exercise the real ColdRead guards using an already admitted address.
 // Seed only the accounting edge, then restore the complete diagnostic report
 // so these rejected calls cannot affect the later publication assertions.
 PIANO_COLD_BOOT_OBJECT_REPORT Saved=mCold;
 UINTN ActualLoads=Loads;
 UINT32 Out[2]={0x12345678,0x9abcdef0};
 mCold.Loads=PIANO_COLD_TOTAL_MAX/4-1;
 assert(ColdRead(PIANO_COLD_HANDOFF_ADDRESS,sizeof(Out),Out)==EFI_TIMEOUT);
 assert(mCold.Loads==PIANO_COLD_TOTAL_MAX/4-1&&Loads==ActualLoads);
 assert(mCold.GuardBatches==Saved.GuardBatches&&Out[0]==0x12345678&&Out[1]==0x9abcdef0);

 mCold.Loads=PIANO_COLD_TOTAL_MAX/4;
 assert(ColdRead(PIANO_COLD_HANDOFF_ADDRESS,sizeof(Out[0]),Out)==EFI_TIMEOUT);
 assert(mCold.Loads==PIANO_COLD_TOTAL_MAX/4&&Loads==ActualLoads);
 assert(mCold.GuardBatches==Saved.GuardBatches&&Out[0]==0x12345678&&Out[1]==0x9abcdef0);
 mCold=Saved;
}

static VOID Run(UINTN N){Case=N;MakeDtb();Handoff=(PIANO_COLD_BOOT_HANDOFF){.Magic=PIANO_COLD_HANDOFF_MAGIC,.Dtb=0xa8500000,.EntryEl=4,.ExtensionMagic=PIANO_COLD_EXTENSION_MAGIC,.Version=1,.Bytes=144,.Counter=10,.Frequency=1000000000,.ShimBase=0xa8000000,.ShimBytes=0x400,.FdSource=0xa8000400,.FdBase=0xa7100000,.FdBytes=0x300000,.EntrySp=0xa9000000,.EntryPc=0xa8000040,.Flags=127};
 if(N==24||N==26){FILE *F=fopen(ActualDtb,"rb");assert(F);DtbBytes=(UINT32)fread(Dtb,1,PIANO_COLD_DTB_MAX,F);assert(feof(F)&&(N==26||DtbBytes==1110810));fclose(F);}
 if(N==25){UINT32 Strings=(UINT32)Dtb[12]<<24|((UINT32)Dtb[13]<<16)|((UINT32)Dtb[14]<<8)|Dtb[15];UINT32 Bytes=DtbBytes-Strings-1;memmove(Dtb+Strings+2,Dtb+Strings,Bytes);DtbBytes=Strings+2+Bytes;Be(Dtb+4,DtbBytes);Be(Dtb+12,Strings+2);Be(Dtb+32,Bytes);assert(Dtb[DtbBytes-1]==0&&(DtbBytes&3));}
 if(N==27||N==28)LongColdNode(N==27?127:128);
 if(N==29){UINT32 Strings=ColdBe(Dtb+12);memset(Dtb+Strings,'x',DtbBytes-Strings);}
 memcpy(Shim+8,&Handoff.FdBase,8);memcpy(Shim+16,&Handoff.FdBytes,8);UINT32 Magic=0x644d5241;memcpy(Shim+56,&Magic,4);
 if(N==5)Handoff.ExtensionMagic=0;if(N==6)Handoff.Version=2;if(N==7)Handoff.Reserved=1;if(N==8)Handoff.Flags|=128;
 if(N==9)Handoff.FdSource+=16;if(N==10)Handoff.EntryPc=Handoff.ShimBase+Handoff.ShimBytes;
 if(N==11){Handoff.ShimBase=0xa7ffef00;Handoff.ShimBytes=0x100;Handoff.FdSource=PIANO_COLD_HANDOFF_ADDRESS;}
 if(N==12){Handoff.ShimBase=0xa70ffc00;Handoff.FdSource=0xa7100000;Handoff.EntryPc=Handoff.ShimBase+64;Handoff.Flags&=~64ULL;}
 if(N==13)Handoff.Counter=2000;if(N==14)Shim[56]^=1;if(N==19)Dtb[0]^=1;if(N==20)Be(Dtb+20,18);
 Handoff.Crc32=PianoColdHandoffCrc(&Handoff);if(N==21)Handoff.Crc32^=1;
 EFI_STATUS E=PianoColdBootObjectsObserve();CONST PIANO_COLD_BOOT_OBJECT_REPORT *R=PianoColdBootObjectsReport();
 if(N==0)ReadBudgetBoundaries();
 if(N==18)assert(E==EFI_TIMEOUT&&R->Reason==PianoColdReasonBudget&&R->ElapsedUsecs==PIANO_COLD_MAX_USECS&&Loads==36&&R->GuardBatches==1);
 if(N==34)assert(E==EFI_SUCCESS&&R->ElapsedUsecs==PIANO_COLD_MAX_USECS-1);
 if(N==26){assert(E==EFI_SUCCESS);PIANO_MEMORY_LAYOUT First,Second;
  assert(PianoColdBootObjectsMemoryLayout(&First)==EFI_SUCCESS);
  assert(R->Gunyah.Valid&&R->Gunyah.VmId==3);
  PIANO_GUNYAH_BOOT_INFO Info;
  assert(PianoMemoryLayoutReadFactory(ReadCapturedTree,Dtb,DtbBytes,&Second,&Info,NULL)==EFI_SUCCESS);
  assert(!memcmp(&First,&Second,sizeof(First))&&!memcmp(&R->Gunyah,&Info,sizeof(Info)));
  EFI_STATUS Repeat=PianoColdBootObjectsMemoryLayout(&Second);if(Repeat!=EFI_SUCCESS)fprintf(stderr,"capture repeat status=%llx loads=%u usecs=%llu batches=%u\n",(unsigned long long)Repeat,R->Loads,(unsigned long long)R->ElapsedUsecs,R->GuardBatches);assert(Repeat==EFI_SUCCESS&&!memcmp(&First,&Second,sizeof(First)));
  assert(First.RamCount&&First.ReservedCount>=47&&First.FutureLinuxDynamicConstraints==14&&PianoColdBootObjectsValidate(R)==EFI_SUCCESS);
  printf("Complete factory DT guarded memory capture: bytes%u RAM%u fixed%u future%u batches%u words%u limit%u\n",DtbBytes,First.RamCount,First.ReservedCount,First.FutureLinuxDynamicConstraints,R->GuardBatches,R->Loads,PIANO_COLD_TOTAL_MAX/4);fflush(stdout);return;
 }
 if(N==0||N==12||N==22||N==23||N==18||N==5||N==24||N==25||N==27||N==34){
  if(N==24){PIANO_MEMORY_LAYOUT Layout;assert(PianoColdBootObjectsMemoryLayout(&Layout)==EFI_SUCCESS);}
  if(N!=18&&N!=5)assert(E==EFI_SUCCESS&&R->Coherent&&R->Epoch==10&&R->DtbBytes==DtbBytes&&R->InitrdStart==(N==24?0xb5d77000:0xa8600000)&&R->InitrdEnd==(N==24?0xb7ffe7dc:0xa8700000)&&R->Count==13&&PianoColdBootObjectsValidate(R)==EFI_SUCCESS);
  else assert(E!=EFI_SUCCESS&&!R->Coherent&&PianoColdBootObjectsValidate(R)==EFI_NOT_READY);
  VOID *Space=mmap((VOID*)0xbd980000,0x10000,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS|MAP_FIXED_NOREPLACE,-1,0);assert(Space==(VOID*)0xbd980000);
  HobList=HobConstructor(Space,0x10000,Space,(UINT8*)Space+0x10000);
  if(N==22||N==23){EFI_HOB_HANDOFF_INFO_TABLE *P=HobList;UINT64 Before=P->EfiFreeMemoryBottom;if(N==22)P->Header.HobType=0;else P->EfiFreeMemoryTop=Before;
   assert(PianoColdBootObjectsPublishHob()!=EFI_SUCCESS&&P->EfiFreeMemoryBottom==Before&&!PianoColdBootObjectsReport()->Published);return;
  }
  assert(PianoColdBootObjectsPublishHob()==EFI_SUCCESS&&PianoColdBootObjectsReport()->Published);if(N!=18&&N!=5)assert(PianoColdBootObjectsReport()->Count==14&&PianoColdBootObjectsValidate(PianoColdBootObjectsReport())==EFI_SUCCESS);
  if(N==24){
   const UINT8 Resources[]={0x4f,0x29,0x60,0x27,0xdb,0x60,0x55,0x89,0x4f,0x29,0x60,0x27,0xdb,0x60,0x4c,0x85};
   assert(R->Gunyah.Valid&&R->Gunyah.VmId==3&&!memcmp(R->Gunyah.Resources,Resources,sizeof(Resources)));
   assert(R->CacheHits>100);
   printf("Actual1.1MiB FDT chosen/Gunyah: batches%u words%u fills%u hits%u\n",R->GuardBatches,R->Loads,R->CacheFills,R->CacheHits);fflush(stdout);
  }
  EFI_HOB_GUID_TYPE *Guid=(VOID*)((UINT8*)HobList+sizeof(EFI_HOB_HANDOFF_INFO_TABLE));assert(Guid->Header.HobType==EFI_HOB_TYPE_GUID_EXTENSION);PIANO_COLD_BOOT_OBJECT_REPORT *Saved=(VOID*)(Guid+1);assert(!memcmp(Saved,PianoColdBootObjectsReport(),sizeof(*Saved)));
  {
   STATIC CONST EFI_GUID SiliciumEntryArgHobGuid={0xDAEE82E6,0x8090,0x4E72,{0xBF,0xB9,0x78,0xC1,0x3C,0xD4,0xE3,0x59}};
   EFI_HOB_GUID_TYPE *EntryHob=NULL;
   EFI_PEI_HOB_POINTERS Walk;Walk.Raw=GET_NEXT_HOB(Guid);
   while(!END_OF_HOB_LIST(Walk)){
    if(GET_HOB_TYPE(Walk)==EFI_HOB_TYPE_GUID_EXTENSION&&CompareGuid(&Walk.Guid->Name,&SiliciumEntryArgHobGuid)){
     assert(!EntryHob);EntryHob=Walk.Guid;
    }
    Walk.Raw=GET_NEXT_HOB(Walk);
   }
   if(E==EFI_SUCCESS){
    assert(EntryHob&&EntryHob->Header.HobLength==sizeof(EFI_HOB_GUID_TYPE)+3*sizeof(UINT64));
    UINT64 *EntryArgs=GET_GUID_HOB_DATA(EntryHob);
    assert(EntryArgs[0]==Handoff.Dtb&&EntryArgs[1]==0&&EntryArgs[2]==0);
   }else{
    assert(!EntryHob);
   }
  }
  assert(PianoProductBootObjectsReemit(Alive)==E&&PianoProductBootObjectsStatus()==EFI_SUCCESS&&PianoProductBootObjectsSnapshot());assert(ColdLogs>=10&&ColdObjectLogs==Saved->Count);
  UINT32 Count=Saved->Count;memset(Saved,0,sizeof(*Saved));assert(PianoProductBootObjectsReemit(Alive)==E&&ColdObjectLogs==2*Count); // replay frozen cache, no second physical/HOB read
  *Saved=*PianoColdBootObjectsReport();Services=FALSE;UINTN Before=ColdLogs;assert(PianoProductBootObjectsReemit(Alive)==EFI_ABORTED&&ColdLogs==Before);Services=TRUE;
  Saved->Objects[0].Bytes=0;Saved->ReportCrc32=PianoColdObjectsCrc(Saved);assert(PianoColdBootObjectsValidate(Saved)==EFI_COMPROMISED_DATA);
  assert(PianoColdBootObjectsPublishHob()==EFI_NOT_READY);
 }else{assert(E!=EFI_SUCCESS&&R->Finished&&!R->Coherent&&PianoColdBootObjectsValidate(R)!=EFI_SUCCESS);if(N==5)assert(R->Reason==PianoColdReasonLegacyHandoff);if(N==16)assert(R->RecoveredFaults==1&&R->Reason==PianoColdReasonRead);if(N==18)assert(E==EFI_TIMEOUT&&R->Reason==PianoColdReasonBudget&&R->ElapsedUsecs>=PIANO_COLD_MAX_USECS);if(N==28||N==29)assert(E==EFI_COMPROMISED_DATA&&R->Reason==PianoColdReasonDtb);if(N>=30&&N<=33)assert(NativeChanged&&E==EFI_NOT_READY&&R->Reason==PianoColdReasonRead&&Loads==36);}
 assert(!R->MemoryOwnershipGranted&&!R->HighDdrPublished&&!R->AuthorityReady&&R->Loads==Loads);assert(PianoColdBootObjectsObserve()==EFI_ALREADY_STARTED);
}
int main(int Argc,char **Argv){
 assert(Argc==2||Argc==3);
 LayoutStringBoundaries();
 LayoutGunyah();
 if(Argc==3){assert(!strcmp(Argv[1],"--memory"));ActualDtb=Argv[2];Run(26);return 0;}
 BOOLEAN Synthetic=!strcmp(Argv[1],"--synthetic");
 ActualDtb=Synthetic?NULL:Argv[1];
 UINTN Cases=0;
 for(UINTN I=0;I<35;++I){
  if(I==26||(Synthetic&&I==24))continue; // Case26 is the separate memory-pair fixture.
  pid_t P=fork();assert(P>=0);
  if(!P){Run(I);_exit(0);}
  int S;assert(waitpid(P,&S,0)==P);
  if(!WIFEXITED(S)||WEXITSTATUS(S)){fprintf(stderr,"cold objects case%lu failed\n",(unsigned long)I);return 1;}
  ++Cases;
 }
 if(Synthetic)puts("Historical captured chosen/Gunyah case skipped: private DT unavailable");
 printf("Actual cold BootObjects:%lu native-map/CPU/ABI/chosen/string-boundary/fault/budget/HOB cases; no permissions/device\n",(unsigned long)Cases);
 return 0;
}
