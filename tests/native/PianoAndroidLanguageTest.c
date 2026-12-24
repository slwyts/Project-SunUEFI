// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "../../uefi/components/language/PianoAndroidLanguage.c"
#include <assert.h>
#include <string.h>

EFI_GUID gEfiGlobalVariableGuid=EFI_GLOBAL_VARIABLE;
EFI_RUNTIME_SERVICES *gRT;
STATIC EFI_RUNTIME_SERVICES Services;

typedef struct {
  UINTN Bytes; // Zero means that the variable does not exist.
  UINT32 Attributes;
  CHAR8 Data[8];
} VARIABLE;
STATIC VARIABLE Platform,Imported;
STATIC CONST CHAR8 *File; // NULL means that the file does not exist.
STATIC UINTN Writes;
STATIC BOOLEAN PlatformReadOnly;

INTN EFIAPI CompareMem(CONST VOID *Left,CONST VOID *Right,UINTN Bytes){return memcmp(Left,Right,Bytes);}
BOOLEAN EFIAPI DebugPrintEnabled(VOID){return FALSE;}
BOOLEAN EFIAPI DebugPrintLevelEnabled(CONST UINTN Level){(VOID)Level;return FALSE;}
VOID EFIAPI DebugPrint(UINTN Level,CONST CHAR8 *Format,...){(VOID)Level;(VOID)Format;}

EFI_STATUS PianoReadFactoryFile(CHAR16 *Path,VOID *Data,UINTN Size){
  STATIC CONST CHAR16 Expected[]=L"\\sunuefi\\android-language";
  assert(!memcmp(Path,Expected,sizeof(Expected)));
  if(!File)return EFI_NOT_FOUND;
  if(strlen(File)!=Size)return EFI_VOLUME_CORRUPTED;
  memcpy(Data,File,Size);
  return EFI_SUCCESS;
}
STATIC VARIABLE *Find(EFI_GUID *Guid){
  return memcmp(Guid,&gEfiGlobalVariableGuid,sizeof(*Guid))?&Imported:&Platform;
}
STATIC EFI_STATUS EFIAPI GetVariable(CHAR16 *Name,EFI_GUID *Guid,UINT32 *Attributes,UINTN *Size,VOID *Data){
  VARIABLE *Variable=Find(Guid);
  (VOID)Name;(VOID)Attributes;
  if(!Variable->Bytes)return EFI_NOT_FOUND;
  UINTN Capacity=*Size;
  *Size=Variable->Bytes;
  if(Capacity<Variable->Bytes)return EFI_BUFFER_TOO_SMALL;
  memcpy(Data,Variable->Data,Variable->Bytes);
  return EFI_SUCCESS;
}
STATIC EFI_STATUS EFIAPI SetVariable(CHAR16 *Name,EFI_GUID *Guid,UINT32 Attributes,UINTN Size,VOID *Data){
  VARIABLE *Variable=Find(Guid);
  (VOID)Name;
  if(Variable==&Platform&&PlatformReadOnly)return EFI_WRITE_PROTECTED;
  assert(Size&&Size<=sizeof(Variable->Data));
  ++Writes;
  Variable->Bytes=Size;
  Variable->Attributes=Attributes;
  memcpy(Variable->Data,Data,Size);
  return EFI_SUCCESS;
}

STATIC BOOLEAN PlatformIs(CONST CHAR8 *Text){
  return Platform.Bytes==strlen(Text)+1&&!memcmp(Platform.Data,Text,Platform.Bytes);
}
STATIC VOID Boot(CONST CHAR8 *Android){File=Android;Writes=0;PianoAndroidLanguageImport();}
STATIC VOID ChooseInSettings(CONST CHAR8 *Text){Platform.Bytes=strlen(Text)+1;memcpy(Platform.Data,Text,Platform.Bytes);}

int main(void){
  gRT=&Services;
  Services.GetVariable=GetVariable;
  Services.SetVariable=SetVariable;

  // Without a valid file the saved language, or its absence, is left alone.
  STATIC CONST CHAR8 *CONST Invalid[]={NULL,"","en","fr-FR","zh-TW","en-us","en-US\n"};
  for(UINTN I=0;I<ARRAY_SIZE(Invalid);++I){
    Platform.Bytes=0;
    Boot(Invalid[I]);
    assert(!Platform.Bytes&&!Writes);
    ChooseInSettings("en-US");
    Boot(Invalid[I]);
    assert(PlatformIs("en-US")&&!Writes);
  }

  // The first import replaces the saved language and survives a reset.
  ChooseInSettings("fr-FR");
  Boot("en-US");
  assert(PlatformIs("en-US")&&(Platform.Attributes&EFI_VARIABLE_NON_VOLATILE)&&(Imported.Attributes&EFI_VARIABLE_NON_VOLATILE));
  Boot("en-US");
  assert(!Writes);

  // A choice in the firmware settings stays until Android changes.
  ChooseInSettings("zh-CN");
  Boot("en-US");
  assert(PlatformIs("zh-CN")&&!Writes);
  Boot(NULL);
  Boot("en-US");
  assert(PlatformIs("zh-CN")&&!Writes);
  Boot("zh-CN");
  Boot("en-US");
  assert(PlatformIs("en-US"));

  // A failed import is repeated.
  PlatformReadOnly=TRUE;
  Boot("zh-CN");
  assert(PlatformIs("en-US")&&!Writes);
  PlatformReadOnly=FALSE;
  Boot("zh-CN");
  assert(PlatformIs("zh-CN"));
  return 0;
}
