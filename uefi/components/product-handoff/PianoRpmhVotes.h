// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once

#include <Uefi.h>

typedef struct {
  CHAR8      Name[8];
  UINT32     Address;
  UINT32     Active;
  UINT32     Submitted;
  UINT32     Dirty;
  UINT32     State;
  BOOLEAN    ActiveValid;
  BOOLEAN    SubmittedValid;
  EFI_STATUS Status;
} PIANO_RPMH_FIRMWARE_VOTE;

typedef struct {
  PIANO_RPMH_FIRMWARE_VOTE Resource[12];
} PIANO_RPMH_FIRMWARE_VOTES;

// Call once at TPL_APPLICATION after retiring the firmware clients, before
// ExitBootServices notifications. Values belong to the firmware's DRV2 cache:
// even a matching, idle pair is not a hardware acknowledgement.
EFI_STATUS
PianoRpmhReadFirmwareVotes (
  IN  EFI_BOOT_SERVICES           *Services,
  OUT PIANO_RPMH_FIRMWARE_VOTES   *Votes
  );
