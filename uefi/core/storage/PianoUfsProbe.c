// SPDX-License-Identifier: BSD-2-Clause-Patent
// Controller register/clock probe only. No UIC command, DMA, LUN or disk I/O.
#include <Uefi.h>
#include <Protocol/EFIClock.h>
#include <Library/UefiBootServicesTableLib.h>
#include <Library/FdtLib.h>
#include <Library/IoLib.h>
#include <Library/DebugLib.h>

#define HCI 0x01D84000U
#define GCC_UFS_PHY_GDSCR 0x00177004U
#define GCC_UFS_PHY_PHY_AUX_CBCR 0x001770BCU
#define GDSC_POWER_ON BIT31
#define GDSC_HW_CONTROL BIT1
#define GDSC_SW_COLLAPSE BIT0
#define CBCR_CLK_OFF BIT31
#define CBCR_CLK_ENABLE BIT0
STATIC EFI_STATUS (*mProbeAction)(CONST VOID *Fdt);
STATIC EFI_CLOCK_PROTOCOL *mHeldClock;
STATIC UINTN mHeldDomain,mHeldIds[10],mHeldCount;
STATIC BOOLEAN mDomainHeld,mRetain;
STATIC BOOLEAN mResetClockStarted,mResetClockClean;
STATIC EFI_STATUS mResetClockStatus=EFI_NOT_STARTED;
VOID PianoUfsRetainClocks(VOID){mRetain=TRUE;}
VOID PianoUfsStopClocks(VOID) {
  if(mResetClockStarted && !mResetClockClean){DEBUG((DEBUG_WARN,"SUNUEFI_UFS_RESET_CLOCK_LEGACY_DENIED retained=1 status=%r\n",mResetClockStatus));return;}
  if(mHeldClock==NULL)return;
  while(mHeldCount){--mHeldCount;mHeldClock->DisableClock(mHeldClock,mHeldIds[mHeldCount]);}
  if(mDomainHeld)mHeldClock->DisableClockPowerDomain(mHeldClock,mHeldDomain);
  mDomainHeld=FALSE;mHeldClock=NULL;mRetain=FALSE;
}
EFI_STATUS PianoUfsStopClocksForReset(VOID) {
  if(mResetClockStarted)return mResetClockClean?EFI_SUCCESS:mResetClockStatus;
  mResetClockStarted=TRUE;
  if(mHeldClock==NULL) {
    mResetClockStatus=(mHeldCount || mDomainHeld)?EFI_NOT_READY:EFI_SUCCESS;
    mResetClockClean=mResetClockStatus==EFI_SUCCESS;return mResetClockStatus;
  }
  if(mHeldClock->Version!=0x1000b || mHeldClock->DisableClock==NULL ||
     (VOID *)mHeldClock->DisableClockPowerDomain!=(VOID *)mHeldClock->DisableClock) {
    mResetClockStatus=EFI_UNSUPPORTED;return mResetClockStatus;
  }
  while(mHeldCount) {
    UINTN Index=mHeldCount-1;
    EFI_STATUS S=mHeldClock->DisableClock(mHeldClock,mHeldIds[Index]);
    DEBUG((DEBUG_WARN,"SUNUEFI_UFS_RESET_CLOCK index=%u id=%lu native=%r remaining=%u\n",(UINT32)Index,(UINT64)mHeldIds[Index],S,(UINT32)mHeldCount));
    if(S!=EFI_SUCCESS){mResetClockStatus=EFI_ERROR(S)?S:EFI_DEVICE_ERROR;return mResetClockStatus;}
    --mHeldCount; // Only proven exact-success releases leave the ledger.
  }
  if(mDomainHeld) {
    EFI_STATUS S=mHeldClock->DisableClockPowerDomain(mHeldClock,mHeldDomain);
    DEBUG((DEBUG_WARN,"SUNUEFI_UFS_RESET_GDSC id=%lu native=%r\n",(UINT64)mHeldDomain,S));
    if(S!=EFI_SUCCESS){mResetClockStatus=EFI_ERROR(S)?S:EFI_DEVICE_ERROR;return mResetClockStatus;}
    mDomainHeld=FALSE;
  }
  mHeldClock=NULL;mRetain=FALSE;mResetClockClean=TRUE;mResetClockStatus=EFI_SUCCESS;
  DEBUG((DEBUG_WARN,"SUNUEFI_UFS_RESET_CLOCKS owner_refs_released=1 remaining=0 global_clock_off_verified=0\n"));
  return EFI_SUCCESS;
}
VOID PianoUfsSetProbeAction(EFI_STATUS (*Action)(CONST VOID *Fdt)){mProbeAction=Action;}
STATIC UINT32 Be32(CONST UINT8 *P){return ((UINT32)P[0]<<24)|((UINT32)P[1]<<16)|((UINT32)P[2]<<8)|P[3];}
STATIC BOOLEAN Controller(CONST VOID *Fdt) {
  STATIC CONST UINT32 Reg[]={HCI,0x3000,0x01D88000,0x18000,0x01DA5000,0x2000,0x01DA4000,0x10};
  INT32 N=FdtPathOffset(Fdt,"/soc/ufshc@1d84000"),Len;if(N<0)return FALSE;
  CONST UINT8 *P=FdtGetProp(Fdt,N,"reg",&Len);if(P==NULL || Len!=sizeof(Reg))return FALSE;
  for(UINTN I=0;I<ARRAY_SIZE(Reg);++I)if(Be32(P+4*I)!=Reg[I])return FALSE;
  P=FdtGetProp(Fdt,N,"iommus",&Len);return P!=NULL && Len==12 && Be32(P+4)==0x60 && Be32(P+8)==0;
}
STATIC EFI_STATUS ReadRegister(UINT32 Offset,UINT32 *Value) {
  if(Value==NULL || !(Offset==0 || Offset==4 || Offset==8 || Offset==0x20 || Offset==0x24 ||
     Offset==0x30 || Offset==0x34 || Offset==0x50 || Offset==0x54 || Offset==0x58 || Offset==0x60 ||
     Offset==0x70 || Offset==0x74 || Offset==0x78 || Offset==0x80 || Offset==0xE4 || Offset==0x300))return EFI_ACCESS_DENIED;
  DEBUG((DEBUG_WARN,"SUNUEFI_UFS_REG_NEXT addr=%08x\n",HCI+Offset));
  *Value=MmioRead32(HCI+Offset);
  DEBUG((DEBUG_WARN,"SUNUEFI_UFS_REG offset=%02x value=%08x readonly=1\n",Offset,*Value));
  return EFI_SUCCESS;
}
VOID PianoProbeUfs(CONST VOID *Fdt) {
  if(mHeldClock!=NULL){DEBUG((DEBUG_WARN,"SUNUEFI_UFS_CLOCK_ALREADY_HELD\n"));return;}
  mRetain=FALSE;
  if(!Controller(Fdt)){DEBUG((DEBUG_WARN,"SUNUEFI_UFS_DT_REJECTED\n"));return;}
  EFI_CLOCK_PROTOCOL *Clock=NULL;EFI_GUID Guid=EFI_CLOCK_PROTOCOL_GUID;
  EFI_STATUS Status=gBS->LocateProtocol(&Guid,NULL,(VOID **)&Clock);
  if(EFI_ERROR(Status)){DEBUG((DEBUG_WARN,"SUNUEFI_UFS_CLOCK_PROTOCOL %r\n",Status));return;}
  // The captured ClockDxe uses these alias callbacks for typed resource IDs.
  // Verify this known ABI before using the less frequently tested GDSC calls.
  if(Clock->Version!=0x1000b || (VOID *)Clock->GetClockPowerDomainID!=(VOID *)Clock->GetClockID ||
     (VOID *)Clock->EnableClockPowerDomain!=(VOID *)Clock->EnableClock ||
     (VOID *)Clock->DisableClockPowerDomain!=(VOID *)Clock->DisableClock) {
    DEBUG((DEBUG_WARN,"SUNUEFI_UFS_CLOCK_ABI_REJECTED\n"));return;
  }
  STATIC CONST CHAR8 AuxClock[]="gcc_ufs_phy_phy_aux_clk";
  STATIC CONST CHAR8 *Names[]={"gcc_ufs_phy_ahb_clk","gcc_aggre_ufs_phy_axi_clk", "gcc_ufs_phy_axi_clk",
    "gcc_ufs_phy_unipro_core_clk","gcc_ufs_phy_ice_core_clk",AuxClock,
    "gcc_ufs_phy_rx_symbol_0_clk","gcc_ufs_phy_rx_symbol_1_clk","gcc_ufs_phy_tx_symbol_0_clk","tcsr_ufs_clkref_en"};
  UINTN Domain=0,Ids[ARRAY_SIZE(Names)];
  BOOLEAN InheritDomain=FALSE,InheritAux=FALSE;
#if defined(PIANO_UFS_PRODUCT_STORAGE) && PIANO_UFS_PRODUCT_STORAGE
  // ClockDxe counts only its own requests. Its last disable can collapse
  // a domain or gate a clock that ABL had already enabled for the next OS.
  UINT32 Gdsc=MmioRead32(GCC_UFS_PHY_GDSCR);
  UINT32 Aux=MmioRead32(GCC_UFS_PHY_PHY_AUX_CBCR);
  InheritDomain=(Gdsc & (GDSC_POWER_ON|GDSC_HW_CONTROL|GDSC_SW_COLLAPSE))==GDSC_POWER_ON;
  InheritAux=InheritDomain && (Aux & (CBCR_CLK_OFF|CBCR_CLK_ENABLE))==CBCR_CLK_ENABLE;
  DEBUG((DEBUG_INFO,"SUNUEFI_UFS_INHERITED domain=%u aux=%u\n",InheritDomain,InheritAux));
#endif
  if(!InheritDomain) {
    Status=Clock->GetClockPowerDomainID(Clock,"gcc_ufs_phy_gdsc",&Domain);
    if(Status==EFI_SUCCESS)Status=Clock->EnableClockPowerDomain(Clock,Domain);
    DEBUG((DEBUG_WARN,"SUNUEFI_UFS_DOMAIN %r\n",Status));
    if(Status!=EFI_SUCCESS)return;
  }
  mHeldClock=Clock;mHeldDomain=Domain;mDomainHeld=!InheritDomain;mHeldCount=0;
  for(UINTN I=0;I<ARRAY_SIZE(Names);++I) {
    if(Names[I]==AuxClock && InheritAux)continue;
    Status=Clock->GetClockID(Clock,Names[I],&Ids[I]);
    if(!EFI_ERROR(Status))Status=Clock->EnableClock(Clock,Ids[I]);
    DEBUG((DEBUG_WARN,"SUNUEFI_UFS_CLOCK %a %r\n",Names[I],Status));
    if(EFI_ERROR(Status))goto Cleanup;
    mHeldIds[mHeldCount++]=Ids[I];
  }
  STATIC CONST UINT32 Offsets[]={0,4,8,0x20,0x24,0x30,0x34,0x50,0x54,0x58,0x60,0x70,0x74,0x78,0x80,0xE4,0x300};
  for(UINTN I=0;I<ARRAY_SIZE(Offsets);++I){UINT32 Value;Status=ReadRegister(Offsets[I],&Value);if(EFI_ERROR(Status))break;}
  DEBUG((DEBUG_WARN,"SUNUEFI_UFS_PROBE_END %r physical_lun_access=0 dma_submitted=0\n",Status));
  if(!EFI_ERROR(Status) && mProbeAction!=NULL) {
    Status=mProbeAction(Fdt);DEBUG((DEBUG_WARN,"SUNUEFI_UFS_DMA_ACTION %r\n",Status));
  }
Cleanup:
  if(mRetain && !EFI_ERROR(Status)){DEBUG((DEBUG_WARN,"SUNUEFI_UFS_CLOCK_RETAINED blockio_lifetime=1\n"));return;}
  PianoUfsStopClocks();
}
