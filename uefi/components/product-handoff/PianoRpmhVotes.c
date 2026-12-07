// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "PianoRpmhVotes.h"

#include <Library/BaseMemoryLib.h>

// CmdDbDxe 1.0 and RpmhDxe 1.1 as supplied by the Piano platform. Only
// query methods are visible here; in particular, Find does not take This.
typedef struct {
  UINT64  Revision;
  VOID    *Query;
  EFI_STATUS (EFIAPI *Address)(VOID *, CONST CHAR8 *, UINT32 *);
} CMD_DB_PROTOCOL;

typedef struct {
  UINT64  Revision;
  VOID    *Init;
  EFI_STATUS (EFIAPI *ValidDrv)(UINT32, BOOLEAN *);
  VOID    *TcsCommands, *CreateInternal, *CreateExplicit, *Create;
  VOID    *Invalidate, *RegisterCallback, *Delete;
  EFI_STATUS (EFIAPI *Find)(UINT32, VOID **);
} RPMH_PROTOCOL;

typedef struct {
  UINT32   Data;
  BOOLEAN  Valid;
  UINT32   Dirty;
} RPMH_VOTE;

typedef struct RPMH_DRV_VOTES RPMH_DRV_VOTES;
struct RPMH_DRV_VOTES {
  UINT32          Drv, State, Priority;
  RPMH_VOTE       AtRpmh, Local[3];
  RPMH_DRV_VOTES  *Next;
};

typedef struct {
  UINT32           Address;
  RPMH_DRV_VOTES   *Votes;
  VOID             *PdcVotes;
} RPMH_RESOURCE;

STATIC_ASSERT (OFFSET_OF (CMD_DB_PROTOCOL, Address) == 0x10, "CmdDbDxe address lookup");
STATIC_ASSERT (OFFSET_OF (RPMH_PROTOCOL, Find) == 0x50, "RpmhDxe resource lookup");
STATIC_ASSERT (OFFSET_OF (RPMH_RESOURCE, Votes) == 8 && sizeof (RPMH_RESOURCE) == 24, "RPMh record");
STATIC_ASSERT (OFFSET_OF (RPMH_DRV_VOTES, Local) == 0x18 && OFFSET_OF (RPMH_DRV_VOTES, Next) == 0x40, "RPMh DRV votes");
STATIC_ASSERT (sizeof (RPMH_VOTE) == 12 && OFFSET_OF (RPMH_VOTE, Dirty) == 8, "RPMh vote state");

enum { AppsDrv = 2, Arc = 3, Bcm = 5 };

STATIC EFI_GUID mCmdDbGuid = {0x1c34f691,0xd33d,0x4e14,{0xb8,0xf8,0x32,0xc6,0xc0,0x29,0xe9,0x5b}};
STATIC EFI_GUID mRpmhGuid = {0xe1d0b573,0xf29f,0x495d,{0x93,0x52,0xca,0x0d,0xd4,0x2a,0x0a,0x74}};

STATIC CONST struct {
  CHAR8   Name[8];
  UINT32  Accelerator;
} mResources[] = {
  {"xo.lvl", Arc}, {"cx.lvl", Arc}, {"mx.lvl", Arc},
  {"ACV", Bcm}, {"CN0", Bcm}, {"CN1", Bcm}, {"MC0", Bcm}, {"QUP1", Bcm},
  {"SH0", Bcm}, {"SH1", Bcm}, {"SN0", Bcm}, {"SN2", Bcm}
};
STATIC_ASSERT (ARRAY_SIZE (mResources) == ARRAY_SIZE (((PIANO_RPMH_FIRMWARE_VOTES *)0)->Resource), "RPMh resource count");

STATIC EFI_STATUS
CopyActiveVote (RPMH_PROTOCOL *Rpmh, PIANO_RPMH_FIRMWARE_VOTE *Vote)
{
  RPMH_RESOURCE *Resource = NULL;
  EFI_STATUS Status = Rpmh->Find (Vote->Address, (VOID **)&Resource);
  if (Status != EFI_SUCCESS)
    return Status;
  if (Resource == NULL)
    return EFI_NOT_FOUND;
  if (Resource->Address != Vote->Address)
    return EFI_COMPROMISED_DATA;

  // Find returns a borrowed list that may be moved by a later RPMh request.
  // A different DRV's cached vote is not this AP's request.
  CONST RPMH_DRV_VOTES *Ap = NULL, *Slow = Resource->Votes, *Fast = Slow;
  for (CONST RPMH_DRV_VOTES *Drv = Slow; Drv != NULL; Drv = Drv->Next) {
    if (Drv->Drv == AppsDrv) {
      if (Ap != NULL)
        return EFI_COMPROMISED_DATA;
      Ap = Drv;
    }
    if (Fast != NULL && Fast->Next != NULL) {
      Slow = Slow->Next;
      Fast = Fast->Next->Next;
      if (Slow == Fast)
        return EFI_COMPROMISED_DATA;
    } else {
      Fast = NULL;
    }
  }
  if (Ap == NULL)
    return EFI_NOT_FOUND;

  Vote->State = Ap->State;
  Vote->Dirty = Ap->Local[0].Dirty;
  Vote->ActiveValid = Ap->Local[0].Valid;
  Vote->SubmittedValid = Ap->AtRpmh.Valid;
  if (Vote->ActiveValid)
    Vote->Active = Ap->Local[0].Data;
  if (Vote->SubmittedValid)
    Vote->Submitted = Ap->AtRpmh.Data;
  return EFI_SUCCESS;
}

EFI_STATUS
PianoRpmhReadFirmwareVotes (EFI_BOOT_SERVICES *Services, PIANO_RPMH_FIRMWARE_VOTES *Votes)
{
  RPMH_PROTOCOL *Rpmh = NULL;
  CMD_DB_PROTOCOL *Db = NULL;
  BOOLEAN Valid = FALSE;
  if (Votes == NULL)
    return EFI_INVALID_PARAMETER;
  ZeroMem (Votes, sizeof (*Votes));
  for (UINTN I = 0; I < ARRAY_SIZE (mResources); ++I) {
    CopyMem (Votes->Resource[I].Name, mResources[I].Name, sizeof (mResources[I].Name));
    Votes->Resource[I].Status = EFI_NOT_STARTED;
  }
  if (Services == NULL || Services->RaiseTPL == NULL || Services->RestoreTPL == NULL ||
      Services->LocateProtocol == NULL)
    return EFI_INVALID_PARAMETER;
  EFI_STATUS Status = Services->LocateProtocol (&mCmdDbGuid, NULL, (VOID **)&Db);
  if (Status != EFI_SUCCESS)
    return Status;
  Status = Services->LocateProtocol (&mRpmhGuid, NULL, (VOID **)&Rpmh);
  if (Status != EFI_SUCCESS)
    return Status;
  if (Db == NULL || Db->Revision != 0x10000 || Db->Address == NULL || Rpmh == NULL ||
      Rpmh->Revision != 0x10001 || Rpmh->ValidDrv == NULL || Rpmh->Find == NULL)
    return EFI_UNSUPPORTED;
  Status = Rpmh->ValidDrv (AppsDrv, &Valid);
  if (Status != EFI_SUCCESS || !Valid)
    return Status == EFI_SUCCESS ? EFI_UNSUPPORTED : Status;

  for (UINTN I = 0; I < ARRAY_SIZE (mResources); ++I) {
    PIANO_RPMH_FIRMWARE_VOTE *V = &Votes->Resource[I];
    V->Status = Db->Address (Db, V->Name, &V->Address);
    if (V->Status != EFI_SUCCESS) {
      V->Address = 0;
    } else {
      if (V->Address == 0)
        V->Status = EFI_NOT_FOUND;
      else if (((V->Address >> 16) & 7) != mResources[I].Accelerator)
        V->Status = EFI_COMPROMISED_DATA;
    }
  }

  // The native Find only searches; it does not collect references or allocate.
  // Don't run keyboard or USB timer callbacks while copying those records.
  EFI_TPL Previous = Services->RaiseTPL (TPL_NOTIFY);
  for (UINTN I = 0; I < ARRAY_SIZE (mResources); ++I) {
    PIANO_RPMH_FIRMWARE_VOTE *V = &Votes->Resource[I];
    if (V->Status == EFI_SUCCESS)
      V->Status = CopyActiveVote (Rpmh, V);
  }
  Services->RestoreTPL (Previous);
  return EFI_SUCCESS;
}
