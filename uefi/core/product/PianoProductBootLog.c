// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "PianoProductBootLog.h"
#include <Guid/GlobalVariable.h>
#include <Library/DebugLib.h>
#include <Library/UefiBootServicesTableLib.h>
#include <Library/UefiRuntimeServicesTableLib.h>
#include <Protocol/HiiFont.h>
#include "PianoChineseGlyphs.h"

#ifndef PIANO_PRODUCT_DISPLAY_TEST
#define PIANO_PRODUCT_DISPLAY_TEST 0
#endif
#if PIANO_PRODUCT_DISPLAY_TEST
#include <Library/BaseLib.h>
#include "PianoDisplayClockObserve.h"
STATIC struct {CONST CHAR8 *Name;UINT32 Stage;EFI_STATUS Status,GccStatus;UINT32 Gcc[2];} mCheckpoints[32];
STATIC UINT32 mCheckpointCount,mCheckpointReplayCalls;
#endif

enum { BootLogStorageRow = 3 };
STATIC CONST CHAR8 *mNames[]={"DISPLAY","PAYLOAD","INPUT","UFS","USB","MENU"};
STATIC CONST UINT8 mLetters[26][5]={
  {0x7e,0x11,0x11,0x11,0x7e},{0x7f,0x49,0x49,0x49,0x36},{0x3e,0x41,0x41,0x41,0x22},
  {0x7f,0x41,0x41,0x22,0x1c},{0x7f,0x49,0x49,0x49,0x41},{0x7f,0x09,0x09,0x09,0x01},
  {0x3e,0x41,0x49,0x49,0x7a},{0x7f,0x08,0x08,0x08,0x7f},{0x00,0x41,0x7f,0x41,0x00},
  {0x20,0x40,0x41,0x3f,0x01},{0x7f,0x08,0x14,0x22,0x41},{0x7f,0x40,0x40,0x40,0x40},
  {0x7f,0x02,0x0c,0x02,0x7f},{0x7f,0x04,0x08,0x10,0x7f},{0x3e,0x41,0x41,0x41,0x3e},
  {0x7f,0x09,0x09,0x09,0x06},{0x3e,0x41,0x51,0x21,0x5e},{0x7f,0x09,0x19,0x29,0x46},
  {0x46,0x49,0x49,0x49,0x31},{0x01,0x01,0x7f,0x01,0x01},{0x3f,0x40,0x40,0x40,0x3f},
  {0x1f,0x20,0x40,0x20,0x1f},{0x3f,0x40,0x38,0x40,0x3f},{0x63,0x14,0x08,0x14,0x63},
  {0x07,0x08,0x70,0x08,0x07},{0x61,0x51,0x49,0x45,0x43}
};
STATIC CONST UINT8 mDigits[10][5]={
  {0x3e,0x51,0x49,0x45,0x3e},{0x00,0x42,0x7f,0x40,0x00},{0x42,0x61,0x51,0x49,0x46},
  {0x21,0x41,0x45,0x4b,0x31},{0x18,0x14,0x12,0x7f,0x10},{0x27,0x45,0x45,0x45,0x39},
  {0x3c,0x4a,0x49,0x49,0x30},{0x01,0x71,0x09,0x05,0x03},{0x36,0x49,0x49,0x49,0x36},
  {0x06,0x49,0x49,0x29,0x1e}
};
STATIC struct {
  EFI_GRAPHICS_OUTPUT_PROTOCOL *Gop;
  PIANO_PRODUCT_BOOT_LOG_ALIVE Alive;
  UINT32 Width,Height,X,Y,Scale,Pitch,PanelWidth;
  EFI_STATUS Fault;
  CONST CHAR8 *Stage;
  EFI_STATUS StageStatus;
  UINT64 StageElapsedMs;
} mCanvas;

STATIC EFI_GRAPHICS_OUTPUT_BLT_PIXEL Color(UINT8 R,UINT8 G,UINT8 B){
  EFI_GRAPHICS_OUTPUT_BLT_PIXEL Pixel={B,G,R,0};return Pixel;
}
STATIC EFI_STATUS Rect(EFI_GRAPHICS_OUTPUT_BLT_PIXEL Pixel,UINT32 X,UINT32 Y,UINT32 W,UINT32 H){
  if(mCanvas.Fault!=EFI_SUCCESS)return mCanvas.Fault;
  if(!mCanvas.Alive())return mCanvas.Fault=EFI_ABORTED;
  if(!W||!H||X>=mCanvas.Width||Y>=mCanvas.Height||W>mCanvas.Width-X||H>mCanvas.Height-Y)
    return mCanvas.Fault=EFI_BAD_BUFFER_SIZE;
  EFI_STATUS Status=mCanvas.Gop->Blt(mCanvas.Gop,&Pixel,EfiBltVideoFill,0,0,X,Y,W,H,0);
  if(!mCanvas.Alive())return mCanvas.Fault=EFI_ABORTED;
  if(Status!=EFI_SUCCESS)mCanvas.Fault=EFI_ERROR(Status)?Status:EFI_DEVICE_ERROR;
  return mCanvas.Fault;
}
STATIC CONST UINT8 *Glyph(CHAR8 Ch){
  STATIC CONST UINT8 Space[5]={0},Dash[5]={8,8,8,8,8};
  STATIC CONST UINT8 Colon[5]={0x00,0x36,0x36,0x00,0x00},Comma[5]={0x00,0x50,0x30,0x00,0x00};
  if(Ch>='a'&&Ch<='z')Ch=(CHAR8)(Ch-'a'+'A');
  if(Ch>='A'&&Ch<='Z')return mLetters[Ch-'A'];
  if(Ch>='0'&&Ch<='9')return mDigits[Ch-'0'];
  if(Ch==':')return Colon;
  if(Ch==',')return Comma;
  return Ch=='-'?Dash:Space;
}
STATIC EFI_STATUS Text(CONST CHAR8 *String,UINT32 X,UINT32 Y,EFI_GRAPHICS_OUTPUT_BLT_PIXEL Pixel){
  UINT32 Scale=mCanvas.Scale;
  for(UINT32 I=0;String[I];++I){
    CONST UINT8 *G=Glyph(String[I]);
    for(UINT32 Column=0;Column<5;++Column){
      UINT32 Row=0;
      while(Row<7){
        if(!(G[Column]&(1U<<Row))){++Row;continue;}
        UINT32 First=Row;
        while(Row<7&&(G[Column]&(1U<<Row)))++Row;
        EFI_STATUS Status=Rect(Pixel,X+(I*6+Column)*Scale,Y+First*Scale,Scale,(Row-First)*Scale);
        if(Status!=EFI_SUCCESS)return Status;
      }
    }
  }
  return EFI_SUCCESS;
}
EFI_STATUS PianoProductDisplayCheckpoint(CONST CHAR8 *Name,UINT32 Stage){
#if PIANO_PRODUCT_DISPLAY_TEST
  if(!mCanvas.Gop||!mCanvas.Alive||!mCanvas.Alive())return EFI_NOT_READY;
  UINT32 Gcc[2]={0};
  EFI_STATUS GccStatus=PianoDisplayClockSampleGcc(mCanvas.Alive,Gcc);
  if(PianoDisplayClockRetained()||!mCanvas.Alive()){CpuDeadLoop();return EFI_ABORTED;}
  STATIC CONST UINT8 Colors[][3]={{32,64,160},{0,130,100},{180,80,0},{130,40,160},{20,110,170}};
  UINT32 Index=Stage%(sizeof(Colors)/sizeof(Colors[0]));
  EFI_STATUS Status=Rect(Color(Colors[Index][0],Colors[Index][1],Colors[Index][2]),0,0,mCanvas.Width,mCanvas.Height);
  if(Status==EFI_SUCCESS)Status=Rect(Color(245,245,245),mCanvas.Width/8,mCanvas.Height/4,mCanvas.Width*3/4,mCanvas.Height/2);
  UINT32 SavedScale=mCanvas.Scale,Number=mCheckpointCount+1;
  CHAR8 NumberText[3]={(CHAR8)('0'+Number/10),(CHAR8)('0'+Number%10),0};
  mCanvas.Scale=mCanvas.Width/80;
  if(Status==EFI_SUCCESS)Status=Text(NumberText,mCanvas.Width/6,mCanvas.Height/3,Color(20,20,20));
  mCanvas.Scale=mCanvas.Width/180;
  if(Status==EFI_SUCCESS)Status=Text(Name,mCanvas.Width/6,mCanvas.Height/2,Color(20,20,20));
  mCanvas.Scale=SavedScale;
  DEBUG((DEBUG_WARN,"PIANO_DISPLAY_CHECKPOINT name=%a stage=%u status=%r gop=%p base=%lx mode=%u\n",
    Name,Stage,Status,mCanvas.Gop,mCanvas.Gop->Mode->FrameBufferBase,mCanvas.Gop->Mode->Mode));
  if(mCheckpointCount<ARRAY_SIZE(mCheckpoints)){
    mCheckpoints[mCheckpointCount].Name=Name;
    mCheckpoints[mCheckpointCount].Stage=Stage;
    mCheckpoints[mCheckpointCount].GccStatus=GccStatus;
    mCheckpoints[mCheckpointCount].Gcc[0]=Gcc[0];mCheckpoints[mCheckpointCount].Gcc[1]=Gcc[1];
    mCheckpoints[mCheckpointCount++].Status=Status;
  }
  if(Status==EFI_SUCCESS && mCanvas.Alive())Status=gBS->Stall(3000000);
  return Status;
#else
  (VOID)Name;(VOID)Stage;return EFI_SUCCESS;
#endif
}
VOID PianoProductDisplayCheckpointReplay(VOID){
#if PIANO_PRODUCT_DISPLAY_TEST
  // GUI file reads can overwrite the early RAM ring. Reemit cached results
  // through the existing GUI pump; no timer, display call or new owner.
  if((++mCheckpointReplayCalls%1024)!=1)return;
  for(UINT32 I=0;I<mCheckpointCount;++I)
    DEBUG((DEBUG_WARN,"PIANO_DISPLAY_CHECKPOINT_SAVED id=%u name=%a stage=%u status=%r gcc=%r ahb=%08x axi=%08x\n",
      I+1,mCheckpoints[I].Name,mCheckpoints[I].Stage,mCheckpoints[I].Status,
      mCheckpoints[I].GccStatus,mCheckpoints[I].Gcc[0],mCheckpoints[I].Gcc[1]));
#endif
}
STATIC BOOLEAN Equal(CONST CHAR8 *A,CONST CHAR8 *B){
  while(*A&&*A==*B){++A;++B;}return *A==*B;
}
STATIC CONST CHAR8 *State(EFI_STATUS Status){
  if(Status==EFI_SUCCESS)return "OK";
  if(Status==EFI_NOT_STARTED)return "WAIT";
  if(Status==EFI_NOT_READY)return "NOT READY";
  if(Status==EFI_NOT_FOUND||Status==EFI_UNSUPPORTED)return "UNAVAILABLE";
  return "FAILED";
}
STATIC VOID Decimal(UINT64 Value,CHAR8 Out[24]){
  CHAR8 Reverse[20];UINT32 Count=0;
  do{Reverse[Count++]=(CHAR8)('0'+Value%10);Value/=10;}while(Value);
  for(UINT32 I=0;I<Count;++I)Out[I]=Reverse[Count-I-1];
  Out[Count++]=' ';Out[Count++]='M';Out[Count++]='S';Out[Count]=0;
}
STATIC VOID Hex(EFI_STATUS Value,CHAR8 Out[19]){
  STATIC CONST CHAR8 Digits[]="0123456789ABCDEF";
  UINT64 Bits=(UINT64)Value;Out[0]='0';Out[1]='X';
  for(UINT32 I=0;I<16;++I)Out[2+I]=Digits[(Bits>>((15-I)*4))&15];
  Out[18]=0;
}
STATIC UINT32 Length(CONST CHAR8 *String){UINT32 Count=0;while(String[Count])++Count;return Count;}
STATIC EFI_STATUS DrawRow(UINT32 Row,CONST CHAR8 *Label,CONST CHAR8 *Elapsed,CONST CHAR8 *Code){
  UINT32 Scale=mCanvas.Scale,Y=mCanvas.Y+Row*mCanvas.Pitch;
  EFI_GRAPHICS_OUTPUT_BLT_PIXEL White=Color(255,255,255),Ink=Color(48,48,48),Muted=Color(100,100,100),Orange=Color(238,121,0);
  EFI_STATUS Status=Rect(White,mCanvas.X,Y,mCanvas.PanelWidth,mCanvas.Pitch);
  if(Status!=EFI_SUCCESS)return Status;
  Status=Rect(Orange,mCanvas.X,Y+2*Scale,3*Scale,3*Scale);if(Status!=EFI_SUCCESS)return Status;
  UINT32 X=mCanvas.X+6*Scale;
  Status=Text(mNames[Row],X,Y,Ink);if(Status!=EFI_SUCCESS)return Status;
  Status=Text(Label,X+9*6*Scale,Y,Ink);if(Status!=EFI_SUCCESS)return Status;
  Status=Text(Elapsed,X+23*6*Scale,Y,Muted);if(Status!=EFI_SUCCESS)return Status;
  UINT32 ElapsedColumns=Length(Elapsed);if(ElapsedColumns<8)ElapsedColumns=8;
  return Text(Code,X+(23+ElapsedColumns+2)*6*Scale,Y,Muted);
}
EFI_STATUS PianoProductBootLogInitialize(EFI_GRAPHICS_OUTPUT_PROTOCOL *Gop,PIANO_PRODUCT_BOOT_LOG_ALIVE Alive){
  if(!Gop||!Gop->Blt||!Gop->Mode||!Gop->Mode->Info||!Alive)return EFI_INVALID_PARAMETER;
  if(!Alive())return EFI_ABORTED;
  UINT32 Width=Gop->Mode->Info->HorizontalResolution,Height=Gop->Mode->Info->VerticalResolution;
  if(Width<480||Height<320||Width>8192||Height>8192)return EFI_UNSUPPORTED;
  UINT32 Short=Width<Height?Width:Height,Scale=Short/400;
  if(!Scale)Scale=1;
  // Leave room for the splash wordmark and the setup/key hints.
  UINT32 PanelRows=10*ARRAY_SIZE(mNames);
  UINT32 Top=Height*60/100,Bottom=Height*79/100;
  if(Bottom-Top<PanelRows)Top=Bottom-PanelRows;
  while(Scale>1&&(402*Scale>Width-32||PanelRows*Scale>Bottom-Top))--Scale;
  mCanvas.Gop=Gop;mCanvas.Alive=Alive;mCanvas.Width=Width;mCanvas.Height=Height;
  mCanvas.Scale=Scale;mCanvas.Pitch=10*Scale;mCanvas.PanelWidth=402*Scale;
  mCanvas.X=Width*6/100;mCanvas.Y=Top;mCanvas.Fault=EFI_SUCCESS;
  mCanvas.Stage=NULL;mCanvas.StageStatus=EFI_NOT_STARTED;mCanvas.StageElapsedMs=0;
  for(UINT32 Row=0;Row<ARRAY_SIZE(mNames);++Row){
    EFI_STATUS Status=DrawRow(Row,"--","-- MS","--");if(Status!=EFI_SUCCESS)return Status;
  }
  return EFI_SUCCESS;
}
EFI_STATUS PianoProductBootLogStage(CONST CHAR8 *Name,EFI_STATUS Status,UINT64 ElapsedMs){
  if(!Name)return EFI_INVALID_PARAMETER;
  if(!mCanvas.Gop||!mCanvas.Alive)return EFI_NOT_STARTED;
  if(mCanvas.Fault!=EFI_SUCCESS)return mCanvas.Fault;
  CONST CHAR8 *Label=State(Status);
  UINT32 Row=0;while(Row<ARRAY_SIZE(mNames)&&!Equal(Name,mNames[Row]))++Row;
  // Reuse the UFS row for a precise failure phase; do not add screen clutter.
  STATIC CONST struct {CONST CHAR8 *Name,*Label;} UfsFailures[]={
    {"UFS LINK","LINK FAILED"},{"UFS SMMU","SMMU FAILED"},
    {"UFS DMA","DMA FAILED"},{"UFS NOP","NOP FAILED"},
    {"UFS POWER","POWER FAILED"},{"UFS QUERY","QUERY FAILED"},{"UFS CAPACITY","CAPACITY FAIL"},
    {"UFS DATA DMA","DATA DMA FAIL"},{"UFS LUNS","LUN LIST FAIL"},
    {"UFS CAPACITY 0","CAPACITY 0"},{"UFS CAPACITY 1","CAPACITY 1"},
    {"UFS CAPACITY 2","CAPACITY 2"},{"UFS CAPACITY 3","CAPACITY 3"},
    {"UFS CAPACITY 4","CAPACITY 4"},{"UFS CAPACITY 5","CAPACITY 5"},
    {"UFS CAPACITY 6","CAPACITY 6"},{"UFS CAPACITY 7","CAPACITY 7"},
    {"UFS GPT","GPT FAILED"},{"UFS BLOCKIO","BLOCKIO FAIL"},
    {"UFS VOLUME","VOLUME FAIL"}};
  if(Row==ARRAY_SIZE(mNames))for(UINTN I=0;I<ARRAY_SIZE(UfsFailures);++I) {
    if(Equal(Name,UfsFailures[I].Name)){Row=BootLogStorageRow;Label=UfsFailures[I].Label;break;}
  }
  if(Row==ARRAY_SIZE(mNames))return EFI_INVALID_PARAMETER;
  // Keep a canonical static name: callers may pass a temporary string.
  CONST CHAR8 *Stage=mNames[Row];
  for(UINTN I=0;I<ARRAY_SIZE(UfsFailures);++I)
    if(Equal(Name,UfsFailures[I].Name)){Stage=UfsFailures[I].Name;break;}
  CHAR8 Elapsed[24],Code[19];Decimal(ElapsedMs,Elapsed);Hex(Status,Code);
  EFI_STATUS Paint=DrawRow(Row,Label,Elapsed,
    Status==EFI_SUCCESS||Status==EFI_NOT_STARTED?"--":Code);
  if(Paint==EFI_SUCCESS){mCanvas.Stage=Stage;mCanvas.StageStatus=Status;mCanvas.StageElapsedMs=ElapsedMs;}
  return Paint;
}
// Callers pass the English text, which is also the key of its translation.
STATIC CONST struct {CONST CHAR16 *English,*Chinese;} mMessages[]={
  {L"Boot menu did not exit",
   L"启动菜单退出失败"},
  {L"USB device still in use, could not disconnect safely",
   L"USB 设备仍在使用，未能安全断开"},
  {L"Settings could not be saved",
   L"设置未能保存"},
  {L"Some files or drivers are still open",
   L"仍有文件或驱动没有关闭"},
  {L"Touchscreen driver did not stop safely",
   L"触屏驱动未能安全退出"},
  {L"Keyboard driver did not stop safely",
   L"键盘驱动未能安全退出"},
  {L"Storage driver did not stop safely",
   L"存储驱动未能安全退出"},
  {L"System handoff failed",
   L"系统交接失败"},
  {L"Storage failed to start",
   L"存储初始化失败"},
  {L"USB failed to start",
   L"USB 初始化失败"},
  {L"Input failed to start",
   L"输入初始化失败"},
  {L"Boot files unavailable",
   L"引导文件不可用"},
  {L"Could not restart the device",
   L"未能重启设备"},
  {L"Could not start the system",
   L"未能启动系统"},
  {L"Handing over to the system",
   L"正在交接系统"},
  {L"Saving settings and closing storage",
   L"正在保存设置并关闭存储"},
  {L"System resources did not stop safely",
   L"系统资源未能安全退出"},
  {L"Linux kernel or device tree unavailable",
   L"Linux 内核或设备树不可用"},
  {L"Could not read the device memory layout",
   L"无法读取本机内存布局"},
  {L"Device tree memory or reserved regions do not match",
   L"设备树内存或保留区不匹配"},
  {L"System handoff check failed",
   L"系统交接检查失败"},
  {L"Could not exit firmware services",
   L"无法退出固件服务"},
  {L"Boot timed out",
   L"启动超时"},
  {L"The system boot loader is not responding",
   L"系统引导程序未响应"},
  {L"Starting the system",
   L"正在启动系统"},
  {L"Starting Android",
   L"正在启动 Android"},
  {L"Please wait",
   L"请稍候"},
  {L"System boot loader did not load or hand over",
   L"系统引导程序未能加载或交接"},
  {L"USB device still in use",
   L"USB 设备仍在使用"},
  {L"Unplug the USB device and try again",
   L"请拔下 USB 设备后重试"},
  {L"Could not start from the boot order",
   L"无法按启动顺序启动"},
  {L"Back to the menu, please check the boot entries",
   L"已返回菜单，请检查启动项"},
  {L"Linux boot identity check failed, update the firmware and boot image",
   L"Linux 启动身份检查失败，请更新固件和启动镜像"},
  {L"Linux not found, update the boot image",
   L"未找到 Linux，请更新启动镜像"},
  {L"Timed out reading the Linux boot image",
   L"读取 Linux 启动镜像超时"},
  {L"Unsupported Linux boot image format, update the image",
   L"Linux 启动镜像格式不受支持，请更新镜像"},
  {L"Preparing to start",
   L"正在准备启动"},
  {L"Esc: boot options  F12: firmware settings",
   L"Esc：启动选项  F12：固件设置"},
  {L"Hold the power button to restart",
   L"长按电源重启"},
  {L"Press volume up on the selection screen for Android",
   L"在选择画面按音量上进入 Android"},
};
STATIC enum {
  BootLogBothLanguages, // PlatformLang is not restored from persist yet.
  BootLogChinese,
  BootLogEnglish
} mLanguage;
VOID PianoProductBootLogReadLanguage(VOID){
  STATIC CONST CHAR8 Expected[]="zh-CN";
  CHAR8 Value[sizeof(Expected)];
  UINTN Size=sizeof(Value);
  EFI_STATUS Status=gRT->GetVariable(EFI_PLATFORM_LANG_VARIABLE_NAME,&gEfiGlobalVariableGuid,NULL,&Size,Value);
  // Same rule as the SimpleInit menu. The terminating NUL is optional.
  BOOLEAN Chinese=Status==EFI_SUCCESS&&(Size==sizeof(Expected)||Size==sizeof(Expected)-1);
  for(UINTN I=0;Chinese&&I<Size;++I)Chinese=Value[I]==Expected[I];
  // Missing or unreadable keeps the product default.
  if(Status!=EFI_SUCCESS&&Status!=EFI_BUFFER_TOO_SMALL)Chinese=TRUE;
  mLanguage=Chinese?BootLogChinese:BootLogEnglish;
}
STATIC EFI_STATUS DrawMessage(CONST CHAR16 *String,UINT32 *Start,UINT32 Y,UINT32 Scale,EFI_GRAPHICS_OUTPUT_BLT_PIXEL Ink){
  UINT32 X=*Start;
  for(UINTN I=0;String&&String[I];++I){
    CHAR16 Ch=String[I];CONST EFI_WIDE_GLYPH *Wide=NULL;
    for(UINTN G=0;G<ARRAY_SIZE(mPianoWideGlyphs);++G)if(mPianoWideGlyphs[G].UnicodeWeight==Ch){Wide=&mPianoWideGlyphs[G];break;}
    UINT32 Columns=Wide?16:8,Rows=Wide?19:7;
    if(X+(Columns+1)*Scale>=mCanvas.Width)return EFI_BAD_BUFFER_SIZE;
    for(UINT32 Row=0;Row<Rows;++Row)for(UINT32 Col=0;Col<Columns;++Col){
      BOOLEAN On=Wide?(((Col<8?Wide->GlyphCol1[Row]:Wide->GlyphCol2[Row])&(0x80>>(Col%8)))!=0):
        (Col<5&&(Glyph((CHAR8)Ch)[Col]&(1U<<Row)));
      if(On){EFI_STATUS S=Rect(Ink,X+Col*Scale,Y+(Wide?Row:Row*2+3)*Scale,Scale,Wide?Scale:2*Scale);if(S!=EFI_SUCCESS)return S;}
    }
    X+=(Columns+1)*Scale;
  }
  *Start=X;
  return EFI_SUCCESS;
}
STATIC EFI_STATUS MessageText(CONST CHAR16 *English,BOOLEAN Chinese,UINT32 X,UINT32 Y,UINT32 Scale,EFI_GRAPHICS_OUTPUT_BLT_PIXEL Ink){
  if(Chinese&&English)for(UINTN M=0;M<ARRAY_SIZE(mMessages);++M){
    CONST CHAR16 *Key=mMessages[M].English,*Rest=English;
    while(*Key&&*Key==*Rest){++Key;++Rest;}
    // A storage failure appends its codes after two spaces; draw them unchanged.
    if(*Key||(*Rest&&(Rest[0]!=L' '||Rest[1]!=L' ')))continue;
    EFI_STATUS S=DrawMessage(mMessages[M].Chinese,&X,Y,Scale,Ink);
    return S==EFI_SUCCESS?DrawMessage(Rest,&X,Y,Scale,Ink):S;
  }
  return DrawMessage(English,&X,Y,Scale,Ink);
}
STATIC EFI_STATUS MessageBlock(CONST CHAR16 *Title,CONST CHAR16 *Detail,BOOLEAN Failed,BOOLEAN Chinese,UINT32 X,UINT32 Y,UINT32 Scale){
  EFI_STATUS S=MessageText(Title,Chinese,X,Y,Scale+1,Color(40,44,50));if(S!=EFI_SUCCESS)return S;
  if(!Detail && !Failed)return MessageText(L"Please wait",Chinese,X,Y+34*Scale,Scale,Color(80,84,90));
  S=MessageText(Detail,Chinese,X,Y+34*Scale,Scale,Color(80,84,90));if(S!=EFI_SUCCESS)return S;
  if(!Failed)return MessageText(L"Please wait",Chinese,X,Y+64*Scale,Scale,Color(110,114,120));
  S=MessageText(L"Hold the power button to restart",Chinese,X,Y+72*Scale,Scale,Color(50,54,60));if(S!=EFI_SUCCESS)return S;
  return MessageText(L"Press volume up on the selection screen for Android",Chinese,X,Y+100*Scale,Scale,Color(50,54,60));
}
EFI_STATUS PianoProductBootLogMessage(CONST CHAR16 *Title,CONST CHAR16 *Detail,EFI_STATUS Status,BOOLEAN Failed){
  if(!mCanvas.Gop||!mCanvas.Alive||!Title)return EFI_NOT_STARTED;
  UINT32 Scale=MIN(mCanvas.Width,mCanvas.Height)/440;if(!Scale)Scale=1;
  UINT32 X=mCanvas.Width*7/100,Y=mCanvas.Height*26/100;
  EFI_STATUS S=Rect(Color(255,255,255),0,0,mCanvas.Width,mCanvas.Height);if(S!=EFI_SUCCESS)return S;
  S=Rect(Color(238,121,0),X,Y-10*Scale,20*Scale,2*Scale);if(S!=EFI_SUCCESS)return S;
  if(mLanguage==BootLogBothLanguages){
    S=MessageBlock(Title,Detail,Failed,TRUE,X,Y,Scale);if(S!=EFI_SUCCESS)return S;
    Y+=140*Scale;
  }
  S=MessageBlock(Title,Detail,Failed,mLanguage==BootLogChinese,X,Y,Scale);if(S!=EFI_SUCCESS||!Failed)return S;
  CHAR8 Code[19];Hex(Status,Code);UINT32 Saved=mCanvas.Scale;mCanvas.Scale=Scale;
  UINT32 CodeY=Y+140*Scale;
  // The failure page replaces the progress panel. Carry its matching failed
  // stage onto this page so the concrete storage step is not lost on clear.
  if(mCanvas.Stage && mCanvas.StageStatus==Status && Status!=EFI_SUCCESS && Status!=EFI_NOT_STARTED){
    CHAR8 Elapsed[24];Decimal(mCanvas.StageElapsedMs,Elapsed);
    S=Text(mCanvas.Stage,X,CodeY,Color(120,124,130));
    if(S==EFI_SUCCESS)S=Text(Elapsed,X+(Length(mCanvas.Stage)+2)*6*Scale,CodeY,Color(120,124,130));
    CodeY=Y+158*Scale;
  }
  if(S==EFI_SUCCESS)S=Text(Code,X,CodeY,Color(120,124,130));
  mCanvas.Scale=Saved;return S;
}
