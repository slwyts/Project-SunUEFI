// SPDX-License-Identifier: BSD-2-Clause-Patent
// Draw only into the inherited Piano framebuffer; no clocks, GPIOs or MMIO.
#include "../../components/product-support/Library/ProductBootManagerLib/ProductSplash.h"
#include "../../components/product-support/Library/ProductBootManagerLib/ProductSplashAssets.h"
#include "BootSelect.h"
#include "EarlyKeys.h"
#include "BootRequest.h"

// The freestanding renderer may lower aggregate initialization/copies to these
// routines. Volatile byte loops prevent recursive compiler substitutions.
void *memset(void *Target,int Value,unsigned long Bytes) {
  volatile unsigned char *P=Target;
  for(unsigned long I=0;I<Bytes;++I)P[I]=(unsigned char)Value;
  return Target;
}
void *memcpy(void *Target,const void *Source,unsigned long Bytes) {
  volatile unsigned char *To=Target;const unsigned char *From=Source;
  for(unsigned long I=0;I<Bytes;++I)To[I]=From[I];
  return Target;
}

#define KEY_HINT_Y 1880U
#define BUTTON_X 700U
#define BUTTON_WIDTH 1800U
#define BUTTON_HEIGHT 200U
#define WHITE 0xFFFFFFU
#define COUNTDOWN_PREFIX "AUTO START IN "

STATIC BOOLEAN EFIAPI Alive(VOID) {return TRUE;}
STATIC EFI_STATUS EFIAPI Fill(EFI_GRAPHICS_OUTPUT_PROTOCOL *Gop,EFI_GRAPHICS_OUTPUT_BLT_PIXEL *Pixel,
  EFI_GRAPHICS_OUTPUT_BLT_OPERATION Operation,UINTN SourceX,UINTN SourceY,
  UINTN X,UINTN Y,UINTN Width,UINTN Height,UINTN Delta) {
  (VOID)Gop;
  if(!Pixel || Operation!=EfiBltVideoFill || SourceX || SourceY || Delta ||
     !Width || !Height || X>=FRAME_WIDTH || Y>=FRAME_HEIGHT ||
     Width>FRAME_WIDTH-X || Height>FRAME_HEIGHT-Y)return EFI_INVALID_PARAMETER;
  UINT32 Color=(UINT32)Pixel->Blue|((UINT32)Pixel->Green<<8)|((UINT32)Pixel->Red<<16);
  volatile UINT32 *Frame=(volatile UINT32 *)(UINTN)FRAME_BASE;
  // With the MMU off, a pair of pixels must start on an 8-byte boundary.
  UINT64 Pair=Color|((UINT64)Color<<32);
  UINTN End=X+Width;
  for(UINTN Row=Y;Row<Y+Height;++Row) {
    volatile UINT32 *Line=Frame+Row*FRAME_WIDTH;
    UINTN Column=X;
    if(Column&1)Line[Column++]=Color;
    // The framebuffer and stride are 16-byte aligned. Keep even the first
    // paired store aligned and never write past the end of a scanline.
    if((Column&2) && End-Column>=2) {
      *(volatile UINT64 *)(Line+Column)=Pair;
      Column+=2;
    }
#if defined(__aarch64__)
    for(;Column+16<=End;Column+=16)
      __asm__ volatile(
        "stp %0, %0, [%1]\n"
        "stp %0, %0, [%1, #16]\n"
        "stp %0, %0, [%1, #32]\n"
        "stp %0, %0, [%1, #48]"
        ::"r"(Pair),"r"(Line+Column):"memory");
#endif
    for(;Column+1<End;Column+=2)
      *(volatile UINT64 *)(Line+Column)=Pair;
    if(Column<End)Line[Column]=Color;
  }
  return EFI_SUCCESS;
}

STATIC VOID FlushFrame(VOID) {
#if defined(__aarch64__)
  UINT64 Sctlr,Ctr;
  __asm__ volatile("mrs %0, sctlr_el1\n mrs %1, ctr_el0":"=r"(Sctlr),"=r"(Ctr));
  if(Sctlr&(1ULL<<2)) {
    UINT64 Line=4ULL<<((Ctr>>16)&15),End=FRAME_BASE+(UINT64)FRAME_WIDTH*FRAME_HEIGHT*4;
    for(UINT64 Address=FRAME_BASE;Address<End;Address+=Line)
      __asm__ volatile("dc cvac, %0"::"r"(Address):"memory");
  }
  __asm__ volatile("dsb sy":::"memory");
#endif
}
STATIC int CanDraw(VOID) {
#if defined(__aarch64__)
  UINT64 El,Sctlr;__asm__ volatile("mrs %0, CurrentEL":"=r"(El));
  if(El!=4)return 0;
  __asm__ volatile("mrs %0, sctlr_el1":"=r"(Sctlr));
  if(Sctlr&1)return 0;
#endif
  return 1;
}

// The logo and subtitle remain visible above the picker. Replay just the
// original hint glyphs after clearing the controls, without another full fill.
STATIC EFI_STATUS EFIAPI RestoreHints(EFI_GRAPHICS_OUTPUT_PROTOCOL *Gop,EFI_GRAPHICS_OUTPUT_BLT_PIXEL *Pixel,
  EFI_GRAPHICS_OUTPUT_BLT_OPERATION Operation,UINTN SourceX,UINTN SourceY,
  UINTN X,UINTN Y,UINTN Width,UINTN Height,UINTN Delta) {
  if(Y<KEY_HINT_Y)return EFI_SUCCESS;
  return Fill(Gop,Pixel,Operation,SourceX,SourceY,X,Y,Width,Height,Delta);
}

STATIC VOID DrawBrand(EFI_GRAPHICS_OUTPUT_PROTOCOL_BLT Blt) {
  EFI_GRAPHICS_OUTPUT_MODE_INFORMATION Info={0};
  Info.HorizontalResolution=FRAME_WIDTH;Info.VerticalResolution=FRAME_HEIGHT;
  Info.PixelFormat=PixelBlueGreenRedReserved8BitPerColor;Info.PixelsPerScanLine=FRAME_WIDTH;
  EFI_GRAPHICS_OUTPUT_PROTOCOL_MODE Mode={0};Mode.Info=&Info;Mode.SizeOfInfo=sizeof(Info);
  EFI_GRAPHICS_OUTPUT_PROTOCOL Gop={0};Gop.Mode=&Mode;Gop.Blt=Blt;
  PIANO_SPLASH_REPORT Report;
  if(PianoProductDrawSplash(&Gop,Alive,&Report)!=EFI_SUCCESS)return;
}

STATIC VOID Rect(UINT32 X,UINT32 Y,UINT32 W,UINT32 H,UINT32 Rgb) {
  EFI_GRAPHICS_OUTPUT_BLT_PIXEL P={(UINT8)Rgb,(UINT8)(Rgb>>8),(UINT8)(Rgb>>16),0};
  Fill(NULL,&P,EfiBltVideoFill,0,0,X,Y,W,H,0);
}

STATIC UINT32 ButtonY(unsigned Index) {return 1170+Index*250;}

// DrawButtons covers both buttons completely. Leave their interiors and
// borders untouched until then, and defer the UEFI hints until handoff.
STATIC EFI_STATUS EFIAPI PickerBrand(EFI_GRAPHICS_OUTPUT_PROTOCOL *Gop,EFI_GRAPHICS_OUTPUT_BLT_PIXEL *Pixel,
  EFI_GRAPHICS_OUTPUT_BLT_OPERATION Operation,UINTN SourceX,UINTN SourceY,
  UINTN X,UINTN Y,UINTN Width,UINTN Height,UINTN Delta) {
  if(Y>=KEY_HINT_Y)return EFI_SUCCESS;
  if(!X && !Y && Width==FRAME_WIDTH && Height==FRAME_HEIGHT) {
    UINT32 Top=0,Right=BUTTON_X+BUTTON_WIDTH;
    for(unsigned I=0;I<2;++I) {
      UINT32 Row=ButtonY(I);
      Rect(0,Top,FRAME_WIDTH,Row-Top,WHITE);
      Rect(0,Row,BUTTON_X,BUTTON_HEIGHT,WHITE);
      Rect(Right,Row,FRAME_WIDTH-Right,BUTTON_HEIGHT,WHITE);
      Top=Row+BUTTON_HEIGHT;
    }
    Rect(0,Top,FRAME_WIDTH,FRAME_HEIGHT-Top,WHITE);
    return EFI_SUCCESS;
  }
  return Fill(Gop,Pixel,Operation,SourceX,SourceY,X,Y,Width,Height,Delta);
}

STATIC VOID Text(CONST CHAR8 *String,UINT32 X,UINT32 Y,UINT32 Scale,UINT32 Rgb) {
  for(UINT32 I=0;String[I];++I) {
    UINT8 Ch=(UINT8)String[I];CONST UINT8 *G=NULL;
    if(Ch>='a'&&Ch<='z')Ch=(UINT8)(Ch-'a'+'A');
    if(Ch>='A'&&Ch<='Z')G=mLetters[Ch-'A'];
    else if(Ch>='0'&&Ch<='9')G=mDigits[Ch-'0'];
    if(!G)continue;
    for(UINT32 Column=0;Column<5;++Column) {
      UINT32 Row=0;
      while(Row<7) {
        if(!(G[Column]&(1U<<Row))) {++Row;continue;}
        UINT32 First=Row;
        while(Row<7 && (G[Column]&(1U<<Row)))++Row;
        Rect(X+(I*6+Column)*Scale,Y+First*Scale,Scale,(Row-First)*Scale,Rgb);
      }
    }
  }
}

STATIC VOID DrawButtons(unsigned Target) {
  for(unsigned I=0;I<2;++I) {
    int Selected=(Target!=0)==(I!=0);
    UINT32 Y=ButtonY(I);
    UINT32 Edge=Selected?0x4273E2:0xE7EAF0;
    Rect(BUTTON_X,Y,BUTTON_WIDTH,4,Edge);
    Rect(BUTTON_X,Y+BUTTON_HEIGHT-4,BUTTON_WIDTH,4,Edge);
    Rect(BUTTON_X,Y+4,4,BUTTON_HEIGHT-8,Edge);
    Rect(BUTTON_X+BUTTON_WIDTH-4,Y+4,4,BUTTON_HEIGHT-8,Edge);
    Rect(BUTTON_X+4,Y+4,BUTTON_WIDTH-8,BUTTON_HEIGHT-8,Selected?0xEEF4FF:0xF8F9FB);
    Text(I?"UEFI":"ANDROID",810,Y+55,13,Selected?0x2254B5:0x383D46);
    if(Selected)Text("SELECTED",1950,Y+68,8,0x4273E2);
  }
}

STATIC VOID DrawCountdown(unsigned Previous,unsigned Seconds) {
  if(Previous==Seconds)return;
  CHAR8 Digit[]={(CHAR8)('0'+Seconds),0};
  UINT32 X=700+(sizeof(COUNTDOWN_PREFIX)-1)*6*8;
  if(Previous)Rect(X,1710,40,56,WHITE);
  Text(Digit,X,1710,8,0x656B75);
  if(Seconds>Previous)Rect(700+600*Previous,1805,600*(Seconds-Previous),8,0x4273E2);
  else Rect(700+600*Seconds,1805,600*(Previous-Seconds),8,0xE9EDF3);
}

STATIC VOID DrawKeys(int HaveKeys,BOOLEAN Clear) {
  Text(HaveKeys?"VOLUME UP  ANDROID     VOLUME DOWN  UEFI":"CONTINUING SAVED STARTUP",
       192,1910,6,Clear?WHITE:0x656B75);
  if(HaveKeys)Text("POWER  CONFIRM     THIS CHOICE IS FOR THIS BOOT ONLY",192,2010,5,Clear?WHITE:0x848A94);
}

unsigned PianoEarlyChoose(unsigned DefaultTarget,int KeysAllowed,const PIANO_ANDROID_BOOT *Android) {
  if(!CanDraw())return DefaultTarget;
  UINT64 Frequency=PianoEarlyFrequency();
  if(Frequency<1000000 || Frequency>2000000000ULL) {
    if(DefaultTarget){DrawBrand(Fill);FlushFrame();}
    return DefaultTarget;
  }
  PIANO_EARLY_KEYS Keys;
  UINT8 Stable=0,Candidate=0,Now=0;
  int HaveKeys=KeysAllowed && PianoEarlyKeysStart(&Keys);
  if(HaveKeys && !PianoEarlyKeysSample(&Keys,&Stable))HaveKeys=0;
  Candidate=Stable;
  unsigned Selected=DefaultTarget,Seconds=3,Shown=3,Samples=0;
  DrawBrand(PickerBrand);
  Text("SELECT STARTUP",700,1050,9,0x565B63);
  DrawButtons(Selected);
  Text(COUNTDOWN_PREFIX "  SECONDS",700,1710,8,0x656B75);
  DrawCountdown(0,Seconds);
  DrawKeys(HaveKeys,FALSE);
  FlushFrame();
  // Count the full three seconds after the first frame has reached memory.
  UINT64 Start=PianoEarlyCounter(),Deadline=Start+Frequency*3,LastPoll=Start,PowerPressed=0;
  // ABL's power-on key may still be held. Initial held keys never select or
  // confirm. Require fresh debounced edges after the initial snapshot.
  for(;;) {
    UINT64 NowTicks=PianoEarlyCounter();
    if(NowTicks>=Deadline)break;
    Seconds=(unsigned)((Deadline-NowTicks+Frequency-1)/Frequency);
    if(Seconds!=Shown) {DrawCountdown(Shown,Seconds);Shown=Seconds;FlushFrame();}
    if(HaveKeys && NowTicks-LastPoll>=Frequency/50) {
      LastPoll=NowTicks;
      if(!PianoEarlyKeysSample(&Keys,&Now)) {
        DrawKeys(HaveKeys,TRUE);
        HaveKeys=0;DrawKeys(HaveKeys,FALSE);FlushFrame();continue;
      }
      if(Now!=Candidate) {Candidate=Now;Samples=1;continue;}
      if(Samples<2)++Samples;
      if(Samples<2 || Stable==Now)continue;
      UINT8 Pressed=Now&~Stable,Released=Stable&~Now;
      // Chords remain reserved for the OEM paths. ABL already owns power-on
      // Recovery/Fastboot detection, and we never emit a direction for a chord.
      if(!(Now&PIANO_EARLY_KEY_POWER) &&
         (Now&(PIANO_EARLY_KEY_UP|PIANO_EARLY_KEY_DOWN))!=
             (PIANO_EARLY_KEY_UP|PIANO_EARLY_KEY_DOWN)) {
        if(Pressed&(PIANO_EARLY_KEY_UP|PIANO_EARLY_KEY_DOWN)) {
          unsigned Next=(Pressed&PIANO_EARLY_KEY_UP)?PIANO_BOOT_REQUEST_NONE:PIANO_BOOT_REQUEST_LINUX;
          if((Next!=0)!=(Selected!=0))DrawButtons(Next);
          Selected=Next;
          DrawCountdown(Shown,3);
          Shown=3;
          FlushFrame();
          Deadline=PianoEarlyCounter()+Frequency*3;
        }
      }
      if(Pressed&PIANO_EARLY_KEY_POWER)PowerPressed=NowTicks;
      if((Released&PIANO_EARLY_KEY_POWER) && PowerPressed &&
         NowTicks-PowerPressed<Frequency && !(Now&(PIANO_EARLY_KEY_UP|PIANO_EARLY_KEY_DOWN)))break;
      Stable=Now;
    }
    __asm__ volatile("yield");
  }
  // The UEFI menu can enter this same Android image later. Linux uses a
  // separate device tree. Only clear the picker for immediate Android entry.
  if (Android && PianoAndroidConsole(Android) && !Selected) {
    Rect(0,0,FRAME_WIDTH,FRAME_HEIGHT,0);
    FlushFrame();
    return Selected;
  }
  Text(COUNTDOWN_PREFIX "  SECONDS",700,1710,8,WHITE);
  Rect(700+(sizeof(COUNTDOWN_PREFIX)-1)*6*8,1710,40,56,WHITE);
  Rect(700,1805,1800,8,WHITE);
  CONST CHAR8 *Message=Selected?"STARTING UEFI":"STARTING ANDROID";
  Text(Message,700,1710,8,0x656B75);
  FlushFrame();
  if(Selected) {
    Text("SELECT STARTUP",700,1050,9,WHITE);
    for(unsigned I=0;I<2;++I)Rect(BUTTON_X,ButtonY(I),BUTTON_WIDTH,BUTTON_HEIGHT,WHITE);
    Text(Message,700,1710,8,WHITE);
    DrawKeys(HaveKeys,TRUE);
    DrawBrand(RestoreHints);
    FlushFrame();
  }
  return Selected;
}
