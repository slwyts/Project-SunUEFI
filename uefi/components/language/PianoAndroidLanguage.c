// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "PianoAndroidLanguage.h"
#include <PianoFactoryNvmem.h>
#include <Guid/GlobalVariable.h>
#include <Library/BaseMemoryLib.h>
#include <Library/DebugLib.h>
#include <Library/UefiRuntimeServicesTableLib.h>

// The file holds the language tag without a NUL. PlatformLang includes the NUL.
#define TAG_BYTES 5
STATIC CONST CHAR8 mLanguages[][TAG_BYTES+1]={"zh-CN","en-US"};

STATIC CHAR16 mImportedName[]=L"AndroidLanguage";
STATIC EFI_GUID mSunUefiGuid={0x8674c204,0x411e,0x41bd,{0xa0,0x9b,0x32,0xda,0x89,0xab,0xd8,0x40}};

STATIC BOOLEAN AlreadyImported(CONST CHAR8 *Tag) {
  CHAR8 Imported[TAG_BYTES];
  UINTN Size=sizeof(Imported);
  EFI_STATUS Status=gRT->GetVariable(mImportedName,&mSunUefiGuid,NULL,&Size,Imported);
  return Status==EFI_SUCCESS&&Size==sizeof(Imported)&&!CompareMem(Imported,Tag,sizeof(Imported));
}

VOID PianoAndroidLanguageImport(VOID) {
  CHAR8 Tag[TAG_BYTES];
  CONST CHAR8 *Language=NULL;
  EFI_STATUS Status=PianoReadFactoryFile(L"\\sunuefi\\android-language",Tag,sizeof(Tag));
  if(Status==EFI_SUCCESS){
    for(UINTN I=0;I<ARRAY_SIZE(mLanguages);++I)
      if(!CompareMem(Tag,mLanguages[I],sizeof(Tag)))Language=mLanguages[I];
    if(!Language)Status=EFI_COMPROMISED_DATA;
  }
  if(!Language){
    DEBUG((DEBUG_WARN,"PIANO_ANDROID_LANGUAGE unavailable status=%r\n",Status));
    return;
  }
  // A language chosen in the firmware settings stays until Android changes again.
  if(AlreadyImported(Tag))return;
  Status=gRT->SetVariable(EFI_PLATFORM_LANG_VARIABLE_NAME,&gEfiGlobalVariableGuid,
    EFI_VARIABLE_NON_VOLATILE|EFI_VARIABLE_BOOTSERVICE_ACCESS|EFI_VARIABLE_RUNTIME_ACCESS,
    TAG_BYTES+1,(VOID *)Language);
  // Remember only an applied value, so a failed import is repeated on the next boot.
  if(Status==EFI_SUCCESS)
    Status=gRT->SetVariable(mImportedName,&mSunUefiGuid,
      EFI_VARIABLE_NON_VOLATILE|EFI_VARIABLE_BOOTSERVICE_ACCESS,sizeof(Tag),Tag);
  DEBUG((DEBUG_WARN,"PIANO_ANDROID_LANGUAGE imported=%a status=%r\n",Language,Status));
}
