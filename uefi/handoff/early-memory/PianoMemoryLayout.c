// SPDX-License-Identifier: BSD-2-Clause-Patent
// One bounded parser for the actual factory tree and later Linux reservation
// validation. No allocations, physical address dereferences, or owner claims.
#include "PianoMemoryLayout.h"
#include <Library/BaseMemoryLib.h>
#include <Library/BaseLib.h>
typedef struct {PIANO_MEMORY_LAYOUT_READ Read;VOID *Context;UINT32 Bytes,Strings,StringBytes;} READER;
STATIC UINT64 Be(CONST UINT8 *P,UINTN N){UINT64 V=0;for(UINTN I=0;I<N;++I)V=(V<<8)|P[I];return V;}
STATIC EFI_STATUS Read(READER *R,UINT32 At,UINTN N,VOID *Out){if(!N||N>256||At>R->Bytes||N>R->Bytes-At)return EFI_COMPROMISED_DATA;return R->Read(R->Context,At,N,Out);}
STATIC EFI_STATUS Word(READER *R,UINT32 At,UINT32 *V){UINT8 B[4];EFI_STATUS S=Read(R,At,4,B);if(S==EFI_SUCCESS)*V=(UINT32)Be(B,4);return S;}
// Only inspect complete, aligned words inside both the validated structure
// and the reader's last successful block. A refill can invalidate this view.
STATIC CONST UINT32 *StructureWords(CONST PIANO_MEMORY_LAYOUT_BLOCK *Block,
 UINT32 At,UINT32 End,UINT32 *Available){
 if(!Block||!Block->Valid||Block->Bytes>sizeof(Block->Words)||At<Block->Start)return NULL;
 UINT32 Offset=At-Block->Start;
 if((Offset&3)||Offset>=Block->Bytes)return NULL;
 *Available=MIN(Block->Bytes-Offset,End-At);
 return *Available>=4?Block->Words+Offset/4:NULL;
}

STATIC EFI_STATUS String(READER *R,UINT32 At,UINT32 End,CHAR8 *Out,UINT32 Capacity,UINT32 *Used){
 UINT32 Done=0;
 while(Done<Capacity&&At<End&&Done<End-At){
  UINT32 Here=At+Done;
  // The cold reader already fills an aligned 256-byte cache block. Consume
  // its bytes together without crossing that block, the string table, or Out.
  UINT32 Bytes=MIN(256U-(Here&255U),MIN(Capacity-Done,End-Here));
  EFI_STATUS S=Read(R,Here,Bytes,Out+Done);
  if(S!=EFI_SUCCESS)return S;

  for(UINT32 I=0;I<Bytes;++I){
   if(!Out[Done+I]){*Used=Done+I+1;return EFI_SUCCESS;}
  }
  Done+=Bytes;
 }
 return EFI_COMPROMISED_DATA;
}
STATIC EFI_STATUS Add(PIANO_MEMORY_SPAN *Rows,UINT32 *Count,UINT32 Max,UINT64 Base,UINT64 Bytes,UINT32 Flags){
 if(!Bytes)return EFI_SUCCESS;if(Base>MAX_UINT64-Bytes||*Count>=Max)return EFI_COMPROMISED_DATA;
 Rows[(*Count)++]=(PIANO_MEMORY_SPAN){Base,Bytes,Flags,0};return EFI_SUCCESS;
}
STATIC EFI_STATUS Pairs(READER *R,UINT32 At,UINT32 N,PIANO_MEMORY_SPAN *Rows,UINT32 *Count,UINT32 Max,UINT32 Flags){
 if(!N||N%16)return EFI_COMPROMISED_DATA;for(UINT32 X=0;X<N;X+=16){UINT8 B[16];EFI_STATUS S=Read(R,At+X,16,B);if(S!=EFI_SUCCESS)return S;S=Add(Rows,Count,Max,Be(B,8),Be(B+8,8),Flags);if(S!=EFI_SUCCESS)return S;}return EFI_SUCCESS;
}
STATIC BOOLEAN Compatible(CONST CHAR8 *P,UINT32 N,CONST CHAR8 *Wanted){
 UINTN Length=AsciiStrLen(Wanted);
 for(UINT32 At=0;At<N;){
  UINT32 End=At;
  while(End<N&&P[End])++End;
  if(End==N)return FALSE;
  if(End-At==Length&&!CompareMem(P+At,Wanted,Length))return TRUE;
  At=End+1;
 }
 return FALSE;
}

typedef struct {
 BOOLEAN Seen,Hypervisor,VmNode,Manager,GotVm,GotManager;
 UINT32 Reg,Interrupts;
 PIANO_GUNYAH_BOOT_INFO Info;
} GUNYAH;

STATIC EFI_STATUS GunyahProperty(READER *R,GUNYAH *G,UINT32 Depth,UINT32 Offset,UINT32 At,UINT32 N){
 CHAR8 Name[128];UINT32 Used;
 EFI_STATUS S=String(R,R->Strings+Offset,R->Strings+R->StringBytes,Name,sizeof(Name),&Used);
 if(S!=EFI_SUCCESS)return S;
 if(!AsciiStrCmp(Name,"compatible")&&N<=256){
  CHAR8 Value[256];
  S=Read(R,At,N,Value);
  if(S!=EFI_SUCCESS)return S;
  if(Depth==2)G->Hypervisor=!Value[N-1]&&Compatible(Value,N,"qcom,gunyah-hypervisor");
  else G->Manager=!Value[N-1]&&Compatible(Value,N,"gunyah-resource-manager");
 }else if(Depth==3){
  if(!AsciiStrCmp(Name,"reg")&&N==sizeof(G->Info.Resources))G->Reg=At;
  else if(!AsciiStrCmp(Name,"interrupts")&&N==sizeof(G->Info.Interrupts))G->Interrupts=At;
  else if(G->VmNode&&!AsciiStrCmp(Name,"qcom,vmid")&&N==4){
   S=Word(R,At,&G->Info.VmId);
   if(S!=EFI_SUCCESS)return S;
   G->GotVm=TRUE;
  }
 }
 return EFI_SUCCESS;
}

EFI_STATUS PianoMemoryLayoutReadFactory(PIANO_MEMORY_LAYOUT_READ Callback,VOID *Context,
 UINT32 Bytes,PIANO_MEMORY_LAYOUT *L,PIANO_GUNYAH_BOOT_INFO *Gunyah,
 CONST PIANO_MEMORY_LAYOUT_BLOCK *Structure){
 GUNYAH G={0};
 BOOLEAN Capture=FALSE;
 if(Gunyah)ZeroMem(Gunyah,sizeof(*Gunyah));
 if(!Callback||!L||Bytes<40||Bytes>0x200000)return EFI_INVALID_PARAMETER;ZeroMem(L,sizeof(*L));READER R={Callback,Context,Bytes,0,0};UINT8 H[40];EFI_STATUS S=Read(&R,0,40,H);if(S!=EFI_SUCCESS)return S;
 UINT32 Struct=(UINT32)Be(H+8,4),Strings=(UINT32)Be(H+12,4),Reserve=(UINT32)Be(H+16,4),StringBytes=(UINT32)Be(H+32,4),StructBytes=(UINT32)Be(H+36,4);
 if(Be(H,4)!=0xd00dfeed||Be(H+4,4)!=Bytes||Be(H+20,4)!=17||Be(H+24,4)>17||Struct<40||(Struct&3)||Struct>Bytes||StructBytes>Bytes-Struct||!StructBytes||Strings<40||Strings>Bytes||StringBytes>Bytes-Strings||!StringBytes||Reserve<40||(Reserve&7)||Reserve>Bytes||Bytes-Reserve<16||
    (Struct<Strings+StringBytes&&Strings<Struct+StructBytes))return EFI_COMPROMISED_DATA;
 R.Strings=Strings;R.StringBytes=StringBytes;UINT32 ReserveEnd=MIN(Struct,Strings);BOOLEAN EndReserve=FALSE;
 for(UINT32 At=Reserve;At<=ReserveEnd&&ReserveEnd-At>=16;At+=16){UINT8 B[16];S=Read(&R,At,16,B);if(S!=EFI_SUCCESS)return S;UINT64 Base=Be(B,8),N=Be(B+8,8);if(!Base&&!N){EndReserve=TRUE;break;}S=Add(L->Fixed,&L->ReservedCount,PIANO_MEMORY_LAYOUT_MAX_RESERVED,Base,N,0);if(S!=EFI_SUCCESS)return S;}
 if(!EndReserve)return EFI_COMPROMISED_DATA;
 UINT32 At=Struct,End=Struct+StructBytes,Depth=0,RootAddress=0,RootSize=0,ReservedAddress=0,ReservedSize=0,ReservedNodes=0,DdrNodes=0;
 BOOLEAN Memory=FALSE,Reserved=FALSE,Ddr=FALSE,MemoryType=FALSE,Reuse=FALSE,NoMap=FALSE,Pool=FALSE,Enabled=TRUE,Dynamic=FALSE,Done=FALSE;
 UINT32 RegAt=0,RegBytes=0;
 while(At<=End&&End-At>=4){
  UINT32 Token,Available=0;
  CONST UINT32 *Words=StructureWords(Structure,At,End,&Available);
  if(Words)Token=__builtin_bswap32(Words[0]);
  else{
   S=Word(&R,At,&Token);
   if(S!=EFI_SUCCESS)return S;
  }
  At+=4;
  if(Token==1){
   CHAR8 Buffer[128];
   CONST CHAR8 *Name=NULL;
   UINT32 Used=0;
   if(Words){
    UINT32 Limit=MIN(Available-4,sizeof(Buffer));
    Name=(CONST CHAR8 *)(Words+1);
    while(Used<Limit&&Name[Used])++Used;
    if(Used<Limit)++Used;
    else Name=NULL;
   }
   if(!Name){
    S=String(&R,At,End,Buffer,sizeof(Buffer),&Used);
    if(S!=EFI_SUCCESS)return S;
    Name=Buffer;
   }
   if(!Depth&&Name[0])return EFI_COMPROMISED_DATA;
   if(Depth==1&&Gunyah&&!G.Seen&&!AsciiStrCmp(Name,"hypervisor"))G.Seen=Capture=TRUE;
   if(Capture&&Depth==2){
    G.VmNode=!AsciiStrCmp(Name,"qcom,gunyah-vm");
    G.Manager=FALSE;
    G.Reg=G.Interrupts=0;
   }
   if(Depth==1){Memory=!AsciiStrCmp(Name,"memory")||(AsciiStrLen(Name)>=7&&!CompareMem(Name,"memory@",7));Reserved=!AsciiStrCmp(Name,"reserved-memory");Ddr=!AsciiStrCmp(Name,"ddr-regions");if((Reserved&&++ReservedNodes!=1)||(Ddr&&++DdrNodes!=1))return EFI_COMPROMISED_DATA;MemoryType=FALSE;RegAt=RegBytes=0;}
   if(Reserved&&Depth==2){Reuse=NoMap=Pool=Dynamic=FALSE;Enabled=TRUE;RegAt=RegBytes=0;}
   if(++Depth>64)return EFI_COMPROMISED_DATA;At=ALIGN_VALUE(At+Used,4);
  }else if(Token==2){
   if(!Depth)return EFI_COMPROMISED_DATA;
   if(Capture&&Depth==3&&G.Manager&&G.Reg&&G.Interrupts){
    // Bind both properties to one direct child, regardless of property order.
    if(G.GotManager||Read(&R,G.Reg,sizeof(G.Info.Resources),G.Info.Resources)!=EFI_SUCCESS||
       Read(&R,G.Interrupts,sizeof(G.Info.Interrupts),G.Info.Interrupts)!=EFI_SUCCESS)
     Capture=FALSE;
    else G.GotManager=TRUE;
   }
   if(Capture&&Depth==2){
    G.Info.Valid=G.Hypervisor&&G.GotManager&&G.GotVm;
    Capture=FALSE;
   }
   if(Depth==2&&Memory){if(!MemoryType)return EFI_COMPROMISED_DATA;S=Pairs(&R,RegAt,RegBytes,L->Ram,&L->RamCount,PIANO_MEMORY_LAYOUT_MAX_RAM,0);if(S!=EFI_SUCCESS)return S;}
   if(Depth==3&&Reserved){if(Reuse&&NoMap)return EFI_COMPROMISED_DATA;if(RegBytes){S=Pairs(&R,RegAt,RegBytes,L->Fixed,&L->ReservedCount,PIANO_MEMORY_LAYOUT_MAX_RESERVED,Enabled&&Reuse&&!NoMap&&Pool?PIANO_MEMORY_LAYOUT_CMA:0);if(S!=EFI_SUCCESS)return S;}else if(Dynamic)++L->FutureLinuxDynamicConstraints;}
   if(Depth==2)Memory=Reserved=Ddr=FALSE;--Depth;
  }else if(Token==3){
   UINT32 N,Offset;
   if(!Depth||End-At<8)return EFI_COMPROMISED_DATA;
   if(Words&&Available>=12){
    N=__builtin_bswap32(Words[1]);
    Offset=__builtin_bswap32(Words[2]);
   }else{
    UINT8 Header[8];
    S=Read(&R,At,sizeof(Header),Header);
    if(S!=EFI_SUCCESS)return S;
    N=(UINT32)Be(Header,4);
    Offset=(UINT32)Be(Header+4,4);
   }
   At+=8;
   if(N>End-At||Offset>=StringBytes)return EFI_COMPROMISED_DATA;
   if(Capture&&(Depth==2||Depth==3))
    Capture=GunyahProperty(&R,&G,Depth,Offset,At,N)==EFI_SUCCESS;
   if(Depth==1||((Memory||Ddr)&&Depth==2)||(Reserved&&(Depth==2||Depth==3))){CHAR8 Name[128];UINT32 Used;S=String(&R,Strings+Offset,Strings+StringBytes,Name,sizeof(Name),&Used);if(S!=EFI_SUCCESS)return S;
    if((Depth==1||(Reserved&&Depth==2))&&(!AsciiStrCmp(Name,"#address-cells")||!AsciiStrCmp(Name,"#size-cells"))){UINT32 V;if(N!=4)return EFI_COMPROMISED_DATA;S=Word(&R,At,&V);if(S!=EFI_SUCCESS)return S;if(Depth==1){if(!AsciiStrCmp(Name,"#address-cells"))RootAddress=V;else RootSize=V;}else{if(!AsciiStrCmp(Name,"#address-cells"))ReservedAddress=V;else ReservedSize=V;}}
    else if(Memory&&Depth==2&&!AsciiStrCmp(Name,"device_type")){CHAR8 Value[7];if(N!=7)return EFI_COMPROMISED_DATA;S=Read(&R,At,N,Value);if(S!=EFI_SUCCESS)return S;MemoryType=!CompareMem(Value,"memory",7);}
    else if(Memory&&Depth==2&&(!AsciiStrCmp(Name,"ddr_size")||!AsciiStrCmp(Name,"ddr_manufacturer_id")||!AsciiStrCmp(Name,"ddr_device_type"))){
     UINT32 Bit=!AsciiStrCmp(Name,"ddr_size")?BIT0:!AsciiStrCmp(Name,"ddr_manufacturer_id")?BIT1:BIT2;
     UINT32 V;if(N!=4||(L->DdrProperties&Bit))return EFI_COMPROMISED_DATA;S=Word(&R,At,&V);if(S!=EFI_SUCCESS)return S;
     if(Bit==BIT0)L->DdrSize=V;else if(Bit==BIT1)L->DdrManufacturerId=V;else L->DdrDeviceType=V;L->DdrProperties|=Bit;
    }
    else if(Ddr&&Depth==2&&AsciiStrLen(Name)>=6&&!CompareMem(Name,"region",6)){
     if(AsciiStrLen(Name)!=7||Name[6]<'0'||(UINT32)(UINT8)Name[6]>='0'+PIANO_MEMORY_LAYOUT_MAX_DDR_REGIONS)return EFI_UNSUPPORTED;
     UINT32 Index=(UINT32)(Name[6]-'0');if(N!=sizeof(L->DdrRegion[0])||(L->DdrRegions&(1U<<Index)))return EFI_COMPROMISED_DATA;
     S=Read(&R,At,N,L->DdrRegion[Index]);if(S!=EFI_SUCCESS)return S;L->DdrRegions|=1U<<Index;
    }
    else if(((Memory&&Depth==2)||(Reserved&&Depth==3))&&!AsciiStrCmp(Name,"reg")){if(RegBytes)return EFI_COMPROMISED_DATA;RegAt=At;RegBytes=N;}
    else if(Reserved&&Depth==2&&!AsciiStrCmp(Name,"ranges")&&N)return EFI_UNSUPPORTED;
    else if(Reserved&&Depth==3){
     if(!AsciiStrCmp(Name,"reusable")){if(N)return EFI_COMPROMISED_DATA;Reuse=TRUE;}
     else if(!AsciiStrCmp(Name,"no-map")){if(N)return EFI_COMPROMISED_DATA;NoMap=TRUE;}
     else if(!AsciiStrCmp(Name,"size")){UINT8 Value[8];if(N!=8)return EFI_COMPROMISED_DATA;S=Read(&R,At,N,Value);if(S!=EFI_SUCCESS)return S;if(!Be(Value,8))return EFI_COMPROMISED_DATA;Dynamic=TRUE;}
     else if(!AsciiStrCmp(Name,"compatible")){CHAR8 Value[256];if(!N||N>sizeof(Value))return EFI_COMPROMISED_DATA;S=Read(&R,At,N,Value);if(S!=EFI_SUCCESS)return S;Pool=Compatible(Value,N,"shared-dma-pool");}
     else if(!AsciiStrCmp(Name,"status")){CHAR8 Value[16];if(!N||N>sizeof(Value))return EFI_COMPROMISED_DATA;S=Read(&R,At,N,Value);if(S!=EFI_SUCCESS)return S;Enabled=(N==5&&!CompareMem(Value,"okay",5))||(N==3&&!CompareMem(Value,"ok",3));}
    }
   }At=ALIGN_VALUE(At+N,4);if(At>End)return EFI_COMPROMISED_DATA;
  }else if(Token==4)continue;
  else if(Token==9){if(Depth)return EFI_COMPROMISED_DATA;Done=TRUE;break;}
  else return EFI_COMPROMISED_DATA;
 }
 if(!Done||!L->RamCount||RootAddress!=2||RootSize!=2||ReservedNodes!=1||ReservedAddress!=2||ReservedSize!=2)return EFI_COMPROMISED_DATA;
 for(UINT32 I=0;I<L->RamCount;++I){PIANO_MEMORY_SPAN *A=&L->Ram[I];if(A->Bytes>MAX_UINT64-L->DramBytes)return EFI_COMPROMISED_DATA;L->DramBytes+=A->Bytes;for(UINT32 J=0;J<I;++J){PIANO_MEMORY_SPAN *B=&L->Ram[J];if(A->Base<B->Base+B->Bytes&&B->Base<A->Base+A->Bytes)return EFI_COMPROMISED_DATA;}}
 if(Gunyah&&G.Info.Valid)CopyMem(Gunyah,&G.Info,sizeof(*Gunyah));
 return EFI_SUCCESS;
}

EFI_STATUS PianoMemoryLayoutRead(PIANO_MEMORY_LAYOUT_READ Callback,VOID *Context,UINT32 Bytes,PIANO_MEMORY_LAYOUT *L){
 return PianoMemoryLayoutReadFactory(Callback,Context,Bytes,L,NULL,NULL);
}
