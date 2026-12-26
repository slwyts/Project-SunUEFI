#include <Library/SmBiosTableLib.h>

VOID
PlatformUpdateSmBiosTables (
  IN OUT EFI_SMBIOS_TABLES *SmBiosTables
  )
{
  if (SmBiosTables == NULL) {
    return;
  }

  if (SmBiosTables->Type1 != NULL) {
    SmBiosTables->Type1->Strings[5] = "Xiaomi Pad";
  }

  if (SmBiosTables->Type3 != NULL) {
    SmBiosTables->Type3->Table.Type = MiscChassisTablet;
  }

  if (SmBiosTables->Type4 != NULL) {
    SmBiosTables->Type4->Strings[0] = "SM8750";
    SmBiosTables->Type4->Strings[1] = "Qualcomm";
  }
}

VOID
PlatformSmBiosCleanUp (
  IN OUT EFI_SMBIOS_TABLES *SmBiosTables
  )
{
  (VOID)SmBiosTables;
}
