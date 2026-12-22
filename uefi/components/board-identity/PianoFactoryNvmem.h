// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <Uefi.h>

typedef struct {
  CONST CHAR8 *Consumer;
  CONST CHAR8 *Provider;
  UINT32 ProviderBytes;
  CONST CHAR8 *Node;
  CONST CHAR8 *Name;
  UINT32 Size;
  EFI_PHYSICAL_ADDRESS Page;
} PIANO_FACTORY_CELL;

EFI_STATUS PianoReadFactoryFile(CHAR16 *Path,VOID *Data,UINTN Size);
EFI_STATUS PianoReserveFactoryCell(PIANO_FACTORY_CELL *Cell,CONST VOID *Data);
EFI_STATUS PianoAddFactoryCell(VOID *Tree,CONST PIANO_FACTORY_CELL *Cell);
