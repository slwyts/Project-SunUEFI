// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "../../uefi/core/product/PianoProductBootLog.h"
#include "../../uefi/components/product-support/Library/ProductBootManagerLib/ProductSplash.h"
#include <Guid/GlobalVariable.h>
#include <Library/UefiRuntimeServicesTableLib.h>
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

STATIC EFI_GRAPHICS_OUTPUT_BLT_PIXEL *Pixels;
STATIC UINT32 Width,Height,Calls,FailAt,LoseAt,PanelX,PanelY,Pitch,PanelClears;
STATIC BOOLEAN Live;
STATIC EFI_STATUS Inject;
STATIC BOOLEAN EFIAPI Alive(VOID){return Live;}
STATIC EFI_STATUS EFIAPI Blt(EFI_GRAPHICS_OUTPUT_PROTOCOL *G,EFI_GRAPHICS_OUTPUT_BLT_PIXEL *Pixel,
  EFI_GRAPHICS_OUTPUT_BLT_OPERATION Op,UINTN Sx,UINTN Sy,UINTN X,UINTN Y,UINTN W,UINTN H,UINTN Delta){
  (VOID)G;assert(Live&&Pixel);assert(Op==EfiBltVideoFill&&!Sx&&!Sy&&!Delta);
  assert(X<Width&&Y<Height&&W&&H&&W<=Width-X&&H<=Height-Y);
  ++Calls;if(Calls==LoseAt)Live=FALSE;if(Calls==FailAt)return Inject;
  if(Pixel->Red==255&&Pixel->Green==255&&Pixel->Blue==255&&H%10==0&&W==402*(H/10)){
    if(!PanelClears){PanelX=(UINT32)X;PanelY=(UINT32)Y;Pitch=(UINT32)H;}++PanelClears;
  }
  for(UINTN Row=Y;Row<Y+H;++Row)for(UINTN Column=X;Column<X+W;++Column)Pixels[Row*Width+Column]=*Pixel;
  return EFI_SUCCESS;
}
STATIC VOID Reset(UINT32 W,UINT32 H){
  free(Pixels);Width=W;Height=H;Pixels=malloc((UINTN)W*H*sizeof(*Pixels));assert(Pixels);
  memset(Pixels,0xa5,(UINTN)W*H*sizeof(*Pixels));
  Calls=FailAt=LoseAt=PanelX=PanelY=Pitch=PanelClears=0;Live=TRUE;Inject=EFI_DEVICE_ERROR;
}
EFI_GUID gEfiGlobalVariableGuid=EFI_GLOBAL_VARIABLE;
STATIC CONST CHAR8 *Language;
STATIC UINTN LanguageBytes;
STATIC EFI_STATUS LanguageStatus;
STATIC EFI_STATUS EFIAPI GetVariable(CHAR16 *Name,EFI_GUID *Guid,UINT32 *Attributes,UINTN *Size,VOID *Data){
  (VOID)Attributes;assert(!memcmp(Name,L"PlatformLang",sizeof(L"PlatformLang"))&&!memcmp(Guid,&gEfiGlobalVariableGuid,sizeof(*Guid)));
  if(LanguageStatus!=EFI_SUCCESS)return LanguageStatus;
  if(*Size<LanguageBytes){*Size=LanguageBytes;return EFI_BUFFER_TOO_SMALL;}
  memcpy(Data,Language,LanguageBytes);*Size=LanguageBytes;return EFI_SUCCESS;
}
STATIC EFI_RUNTIME_SERVICES Runtime={.GetVariable=GetVariable};
EFI_RUNTIME_SERVICES *gRT=&Runtime;
STATIC VOID ReadLanguage(EFI_STATUS Status,CONST CHAR8 *Value,UINTN Bytes){
  LanguageStatus=Status;Language=Value;LanguageBytes=Bytes;PianoProductBootLogReadLanguage();
}
#define READ_LANGUAGE(Text) ReadLanguage(EFI_SUCCESS,Text,sizeof(Text))
STATIC CONST CHAR16 StorageFailure[]=L"Storage failed to start  L7 OCSFF TFF RFF SFF KFF AFF QFF FFF N4294967295 PFF";
STATIC EFI_GRAPHICS_OUTPUT_BLT_PIXEL *FailurePage(VOID){
  assert(PianoProductBootLogMessage(L"Could not start the system",StorageFailure,EFI_DEVICE_ERROR,TRUE)==EFI_SUCCESS);
  UINTN Bytes=(UINTN)Width*Height*sizeof(*Pixels);
  EFI_GRAPHICS_OUTPUT_BLT_PIXEL *Copy=malloc(Bytes);assert(Copy);memcpy(Copy,Pixels,Bytes);return Copy;
}
// Decode the rendered 5x7 pixels independently to check the text contract,
// including the actual error bit and the full UINT64 elapsed value.
typedef struct {CHAR8 Ch;UINT8 Columns[5];} TEST_GLYPH;
STATIC CONST TEST_GLYPH Alphabet[]={
  {'0',{0x3e,0x51,0x49,0x45,0x3e}},{'1',{0x00,0x42,0x7f,0x40,0x00}},
  {'2',{0x42,0x61,0x51,0x49,0x46}},{'3',{0x21,0x41,0x45,0x4b,0x31}},
  {'4',{0x18,0x14,0x12,0x7f,0x10}},{'5',{0x27,0x45,0x45,0x45,0x39}},
  {'6',{0x3c,0x4a,0x49,0x49,0x30}},{'7',{0x01,0x71,0x09,0x05,0x03}},
  {'8',{0x36,0x49,0x49,0x49,0x36}},{'9',{0x06,0x49,0x49,0x29,0x1e}},
  {'A',{0x7e,0x11,0x11,0x11,0x7e}},{'B',{0x7f,0x49,0x49,0x49,0x36}},
  {'C',{0x3e,0x41,0x41,0x41,0x22}},{'P',{0x7f,0x09,0x09,0x09,0x06}},
  {'D',{0x7f,0x41,0x41,0x22,0x1c}},{'E',{0x7f,0x49,0x49,0x49,0x41}},
  {'F',{0x7f,0x09,0x09,0x09,0x01}},{'I',{0x00,0x41,0x7f,0x41,0x00}},
  {'K',{0x7f,0x08,0x14,0x22,0x41}},{'L',{0x7f,0x40,0x40,0x40,0x40}},
  {'M',{0x7f,0x02,0x0c,0x02,0x7f}},{'N',{0x7f,0x04,0x08,0x10,0x7f}},
  {'O',{0x3e,0x41,0x41,0x41,0x3e}},{'Q',{0x3e,0x41,0x51,0x21,0x5e}},
  {'R',{0x7f,0x09,0x19,0x29,0x46}},
  {'S',{0x46,0x49,0x49,0x49,0x31}},{'T',{0x01,0x01,0x7f,0x01,0x01}},
  {'U',{0x3f,0x40,0x40,0x40,0x3f}},{'V',{0x1f,0x20,0x40,0x20,0x1f}},
  {'W',{0x3f,0x40,0x38,0x40,0x3f}},{'X',{0x63,0x14,0x08,0x14,0x63}},
  {'Y',{0x07,0x08,0x70,0x08,0x07}},{'-',{8,8,8,8,8}},{' ',{0,0,0,0,0}}
};
STATIC VOID ExpectTextAt(UINT32 X,UINT32 Y,UINT32 Scale,CONST CHAR8 *Expected){
  assert(Scale&&X<Width&&Y<Height&&7*Scale<=Height-Y);
  assert(strlen(Expected)*6*Scale<=Width-X);
  for(UINT32 I=0;Expected[I];++I){UINT8 Columns[5]={0};
    for(UINT32 C=0;C<5;++C)for(UINT32 R=0;R<7;++R){
      EFI_GRAPHICS_OUTPUT_BLT_PIXEL P=Pixels[(Y+R*Scale)*Width+X+(I*6+C)*Scale];
      if(P.Red!=255||P.Green!=255||P.Blue!=255)Columns[C]|=(UINT8)(1U<<R);
    }
    BOOLEAN Matched=FALSE;
    for(UINTN G=0;G<ARRAY_SIZE(Alphabet);++G)if(Alphabet[G].Ch==Expected[I]){
      Matched=memcmp(Columns,Alphabet[G].Columns,sizeof(Columns))==0;break;
    }
    assert(Matched);
  }
}
STATIC VOID ExpectText(UINT32 Row,UINT32 CharacterColumn,CONST CHAR8 *Expected){
  UINT32 Scale=Pitch/10,Y=PanelY+Row*Pitch,X=PanelX+6*Scale+CharacterColumn*6*Scale;
  ExpectTextAt(X,Y,Scale,Expected);
}
STATIC VOID ExpectCode(UINT32 Row,CONST CHAR8 *Elapsed,CONST CHAR8 *Expected){
  UINT32 Columns=(UINT32)strlen(Elapsed);if(Columns<8)Columns=8;
  ExpectText(Row,23+Columns+2,Expected);
}
STATIC VOID Preview(CONST CHAR8 *Path){
  FILE *F=fopen(Path,"wb");assert(F);assert(fprintf(F,"P6\n%u %u\n255\n",Width,Height)>0);
  for(UINTN I=0;I<(UINTN)Width*Height;++I){
    UINT8 Rgb[3]={Pixels[I].Red,Pixels[I].Green,Pixels[I].Blue};assert(fwrite(Rgb,1,3,F)==3);
  }assert(!fclose(F));
}
// Before the variables are restored a failure shows the Chinese page and, below
// it, the English one. Afterwards only the language in PlatformLang is drawn.
STATIC VOID Languages(EFI_GRAPHICS_OUTPUT_PROTOCOL *Gop,CONST CHAR8 *Path){
  assert(PianoProductBootLogInitialize(Gop,Alive)==EFI_SUCCESS);
  UINT32 Scale=MIN(Width,Height)/440,X=Width*7/100,Y=Height*26/100;
  UINTN Page=(UINTN)Width*Height*sizeof(*Pixels),Block=(UINTN)Width*130*Scale*sizeof(*Pixels);
  EFI_GRAPHICS_OUTPUT_BLT_PIXEL *Both=FailurePage();
  ExpectTextAt(X,Y+280*Scale,Scale,"0X8000000000000007");
  if(Path){char Name[1024];snprintf(Name,sizeof(Name),"%s-both.ppm",Path);Preview(Name);}
  READ_LANGUAGE("zh-CN");EFI_GRAPHICS_OUTPUT_BLT_PIXEL *Chinese=FailurePage();
  ExpectTextAt(X,Y+140*Scale,Scale,"0X8000000000000007");
  READ_LANGUAGE("en-US");EFI_GRAPHICS_OUTPUT_BLT_PIXEL *English=FailurePage();
  ExpectTextAt(X,Y+140*Scale,Scale,"0X8000000000000007");
  if(Path){char Name[1024];snprintf(Name,sizeof(Name),"%s-english.ppm",Path);Preview(Name);}
  assert(memcmp(Chinese+(UINTN)Y*Width,English+(UINTN)Y*Width,Block));
  assert(!memcmp(Both+(UINTN)Y*Width,Chinese+(UINTN)Y*Width,Block));
  assert(!memcmp(Both+(UINTN)(Y+140*Scale)*Width,English+(UINTN)Y*Width,Block));
  CONST struct {EFI_STATUS Status;CONST CHAR8 *Value;UINTN Bytes;BOOLEAN Chinese;} Cases[]={
    {EFI_SUCCESS,"zh-CN",5,TRUE},{EFI_SUCCESS,"zh-CN",6,TRUE},{EFI_NOT_FOUND,NULL,0,TRUE},{EFI_DEVICE_ERROR,NULL,0,TRUE},
    {EFI_SUCCESS,"",0,FALSE},{EFI_SUCCESS,"en",3,FALSE},{EFI_SUCCESS,"fr-FR",6,FALSE},{EFI_SUCCESS,"zh-TW",6,FALSE},
    {EFI_SUCCESS,"zh-Hans-CN",11,FALSE}};
  for(UINTN I=0;I<ARRAY_SIZE(Cases);++I){
    ReadLanguage(Cases[I].Status,Cases[I].Value,Cases[I].Bytes);
    EFI_GRAPHICS_OUTPUT_BLT_PIXEL *Actual=FailurePage();
    assert(!memcmp(Actual,Cases[I].Chinese?Chinese:English,Page));free(Actual);
  }
  free(Both);free(Chinese);free(English);
  READ_LANGUAGE("zh-CN");
}
int main(int Argc,char **Argv){
  EFI_GRAPHICS_OUTPUT_MODE_INFORMATION Info={0};EFI_GRAPHICS_OUTPUT_PROTOCOL_MODE Mode={0};
  EFI_GRAPHICS_OUTPUT_PROTOCOL Gop={0};Mode.Info=&Info;Gop.Mode=&Mode;Gop.Blt=Blt;
  assert(PianoProductBootLogStage("DISPLAY",EFI_SUCCESS,0)==EFI_NOT_STARTED);
  Reset(3200,2136);Info.HorizontalResolution=Width;Info.VerticalResolution=Height;
  PIANO_SPLASH_REPORT Splash;assert(PianoProductDrawSplash(&Gop,Alive,&Splash)==EFI_SUCCESS);
  assert(PianoProductBootLogInitialize(&Gop,Alive)==EFI_SUCCESS&&PanelClears==6);
  assert(PanelX==Width*6/100&&PanelX==Splash.HintX&&Pitch==50&&PanelY==1281&&PanelY+6*Pitch<Splash.HintY);
  assert(PanelY>Splash.WordmarkY+7*Splash.WordmarkScale+Height/65+7*(Height/350));
  Languages(&Gop,Argc==2?Argv[1]:NULL);
  assert(PianoProductDrawSplash(&Gop,Alive,&Splash)==EFI_SUCCESS);
  assert(PianoProductBootLogInitialize(&Gop,Alive)==EFI_SUCCESS);
  STATIC CONST CHAR8 *Names[]={"DISPLAY","PAYLOAD","INPUT","UFS","USB","MENU"};
  for(UINT32 Row=0;Row<ARRAY_SIZE(Names);++Row){
    ExpectText(Row,0,Names[Row]);
    ExpectText(Row,9,"--");
  }
  assert(PianoProductBootLogStage("DISPLAY",EFI_SUCCESS,0)==EFI_SUCCESS);ExpectText(0,9,"OK");ExpectText(0,23,"0 MS");ExpectCode(0,"0 MS","--");
  assert(PianoProductBootLogStage("PAYLOAD",EFI_SUCCESS,MAX_UINT64)==EFI_SUCCESS);ExpectText(1,23,"18446744073709551615 MS");ExpectCode(1,"18446744073709551615 MS","--");
  assert(PianoProductBootLogStage("INPUT",EFI_NOT_READY,412)==EFI_SUCCESS);ExpectText(2,9,"NOT READY");ExpectText(2,23,"412 MS");ExpectCode(2,"412 MS","0X8000000000000006");
  assert(PianoProductBootLogStage("INPUT",EFI_NOT_STARTED,500)==EFI_SUCCESS);ExpectText(2,9,"WAIT");ExpectCode(2,"500 MS","--");
  assert(PianoProductBootLogStage("UFS",EFI_UNSUPPORTED,600)==EFI_SUCCESS);ExpectText(3,9,"UNAVAILABLE");ExpectCode(3,"600 MS","0X8000000000000003");
  assert(PianoProductBootLogStage("UFS CAPACITY",EFI_DEVICE_ERROR,528)==EFI_SUCCESS);ExpectText(3,9,"CAPACITY FAIL");ExpectCode(3,"528 MS","0X8000000000000007");
  assert(PianoProductBootLogStage("USB",EFI_DEVICE_ERROR,710)==EFI_SUCCESS);ExpectText(4,9,"FAILED");ExpectCode(4,"710 MS","0X8000000000000007");
  assert(PianoProductBootLogStage("MENU",EFI_WARN_UNKNOWN_GLYPH,725)==EFI_SUCCESS);ExpectText(5,9,"FAILED");ExpectCode(5,"725 MS","0X0000000000000001");
  UINT32 Previous=Calls;assert(PianoProductBootLogStage("not-a-stage",EFI_SUCCESS,1)==EFI_INVALID_PARAMETER&&Calls==Previous);
  assert(PianoProductBootLogStage("SMEM",EFI_NOT_READY,0)==EFI_INVALID_PARAMETER&&Calls==Previous);
  assert(PianoProductBootLogStage(NULL,EFI_SUCCESS,1)==EFI_INVALID_PARAMETER&&Calls==Previous);
  if(Argc==2){
    assert(PianoProductBootLogStage("PAYLOAD",EFI_SUCCESS,18)==EFI_SUCCESS);
    assert(PianoProductBootLogStage("INPUT",EFI_SUCCESS,426)==EFI_SUCCESS);
    assert(PianoProductBootLogStage("UFS CAPACITY",EFI_DEVICE_ERROR,528)==EFI_SUCCESS);
    assert(PianoProductBootLogStage("USB",EFI_SUCCESS,1132)==EFI_SUCCESS);
    assert(PianoProductBootLogStage("MENU",EFI_NOT_STARTED,1140)==EFI_SUCCESS);Preview(Argv[1]);
    assert(PianoProductBootLogMessage(L"Preparing to start",L"Esc: boot options  F12: firmware settings",EFI_SUCCESS,FALSE)==EFI_SUCCESS);
    char Preparing[1024];snprintf(Preparing,sizeof(Preparing),"%s-preparing.ppm",Argv[1]);Preview(Preparing);
    assert(PianoProductBootLogStage("UFS CAPACITY 0",EFI_DEVICE_ERROR,528)==EFI_SUCCESS);
    assert(PianoProductBootLogMessage(L"Could not start the system",L"Storage failed to start  L0 OCS00 T21 R01 S02 K02 A04 Q02 F00 N0 P33",EFI_DEVICE_ERROR,TRUE)==EFI_SUCCESS);
    UINT32 Scale=MIN(Width,Height)/440,X=Width*7/100,Y=Height*26/100;
    ExpectTextAt(X,Y+140*Scale,Scale,"UFS CAPACITY 0");
    ExpectTextAt(X+((UINT32)strlen("UFS CAPACITY 0")+2)*6*Scale,Y+140*Scale,Scale,"528 MS");
    ExpectTextAt(X,Y+158*Scale,Scale,"0X8000000000000007");
    char Failure[1024];snprintf(Failure,sizeof(Failure),"%s-failure.ppm",Argv[1]);Preview(Failure);

    assert(PianoProductBootLogMessage(L"Could not start the system",L"Boot files unavailable",EFI_NOT_FOUND,TRUE)==EFI_SUCCESS);
    ExpectTextAt(X,Y+140*Scale,Scale,"0X800000000000000E");
    ExpectTextAt(X,Y+158*Scale,Scale,"                  ");

    // The previous matching failed stage must not survive renderer initialization.
    assert(PianoProductBootLogInitialize(&Gop,Alive)==EFI_SUCCESS);
    assert(PianoProductBootLogMessage(L"Could not start the system",L"Storage failed to start",EFI_DEVICE_ERROR,TRUE)==EFI_SUCCESS);
    ExpectTextAt(X,Y+140*Scale,Scale,"0X8000000000000007");
    ExpectTextAt(X,Y+158*Scale,Scale,"                  ");

    CONST EFI_STATUS NonFailures[]={EFI_SUCCESS,EFI_NOT_STARTED};
    CONST CHAR8 *Codes[]={"0X0000000000000000","0X8000000000000013"};
    for(UINTN I=0;I<ARRAY_SIZE(NonFailures);++I){
      assert(PianoProductBootLogStage("UFS QUERY",NonFailures[I],528)==EFI_SUCCESS);
      assert(PianoProductBootLogMessage(L"Could not start the system",L"Storage failed to start",NonFailures[I],TRUE)==EFI_SUCCESS);
      ExpectTextAt(X,Y+140*Scale,Scale,Codes[I]);
      ExpectTextAt(X,Y+158*Scale,Scale,"                  ");
    }
    assert(PianoProductBootLogMessage(L"Could not start the system",L"Device tree memory or reserved regions do not match",EFI_ACCESS_DENIED,TRUE)==EFI_SUCCESS);
    char MemoryFailure[1024];snprintf(MemoryFailure,sizeof(MemoryFailure),"%s-memory.ppm",Argv[1]);Preview(MemoryFailure);
    assert(PianoProductBootLogMessage(L"Could not start the system",L"Touchscreen driver did not stop safely",EFI_DEVICE_ERROR,TRUE)==EFI_SUCCESS);
    char TouchFailure[1024];snprintf(TouchFailure,sizeof(TouchFailure),"%s-touch.ppm",Argv[1]);Preview(TouchFailure);
    assert(PianoProductBootLogMessage(L"Could not start the system",L"Keyboard driver did not stop safely",EFI_DEVICE_ERROR,TRUE)==EFI_SUCCESS);
    char KeyboardFailure[1024];snprintf(KeyboardFailure,sizeof(KeyboardFailure),"%s-keyboard.ppm",Argv[1]);Preview(KeyboardFailure);
  }
  CONST UINT32 Sizes[][2]={{480,320},{800,600},{3200,320},{480,2136}};
  for(UINTN I=0;I<ARRAY_SIZE(Sizes);++I){
    Reset(Sizes[I][0],Sizes[I][1]);Info.HorizontalResolution=Width;Info.VerticalResolution=Height;
    assert(PianoProductDrawSplash(&Gop,Alive,&Splash)==EFI_SUCCESS);
    assert(PianoProductBootLogInitialize(&Gop,Alive)==EFI_SUCCESS&&PanelClears==6);
    assert(PanelY+6*Pitch<Splash.HintY);
    assert(PanelX==Width*6/100&&PanelX==Splash.HintX);
    assert(PianoProductBootLogStage("UFS",EFI_NOT_FOUND,MAX_UINT64)==EFI_SUCCESS);ExpectText(3,9,"UNAVAILABLE");ExpectText(3,23,"18446744073709551615 MS");ExpectCode(3,"18446744073709551615 MS","0X800000000000000E");
  }
  for(UINT32 Case=0;Case<4;++Case){
    Reset(800,600);Info.HorizontalResolution=Width;Info.VerticalResolution=Height;
    assert(PianoProductBootLogInitialize(&Gop,Alive)==EFI_SUCCESS);
    if(Case==0){FailAt=Calls+10;Inject=EFI_DEVICE_ERROR;}
    if(Case==1){FailAt=Calls+10;Inject=EFI_WARN_UNKNOWN_GLYPH;}
    if(Case==2)LoseAt=Calls+10;
    if(Case==3)Live=FALSE;
    EFI_STATUS Expected=Case<2?EFI_DEVICE_ERROR:EFI_ABORTED;
    assert(PianoProductBootLogStage("USB",EFI_SUCCESS,1)==Expected);
    Previous=Calls;assert(PianoProductBootLogStage("USB",EFI_SUCCESS,1)==Expected&&Calls==Previous);
  }
  Reset(800,600);Info.HorizontalResolution=Width;Info.VerticalResolution=Height;FailAt=10;Inject=EFI_NOT_READY;
  assert(PianoProductBootLogInitialize(&Gop,Alive)==EFI_NOT_READY);Previous=Calls;
  assert(PianoProductBootLogStage("DISPLAY",EFI_SUCCESS,0)==EFI_NOT_READY&&Calls==Previous);
  assert(PianoProductBootLogInitialize(NULL,Alive)==EFI_INVALID_PARAMETER);
  assert(PianoProductBootLogInitialize(&Gop,NULL)==EFI_INVALID_PARAMETER);
  Info.HorizontalResolution=400;Previous=Calls;
  assert(PianoProductBootLogInitialize(&Gop,Alive)==EFI_UNSUPPORTED&&Calls==Previous);
  Live=FALSE;assert(PianoProductBootLogInitialize(&Gop,Alive)==EFI_ABORTED&&Calls==Previous);
  free(Pixels);puts("Boot-log GOP pixels, visible stages, failure status, bounds and Blt/EBS fences passed");return 0;
}
