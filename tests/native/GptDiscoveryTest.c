// SPDX-License-Identifier: BSD-2-Clause-Patent
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define DEBUG(x) ((void)0)
#define CopyMem memcpy
#define PRIMARY_PART_HEADER_LBA 1
typedef struct {
  uint64_t MyLBA, AlternateLBA, PartitionEntryLBA;
} HEADER;
static unsigned valid, reads, writes;
static int PartitionValidGptTable(void *BlockIo, void *DiskIo, uint64_t Lba, HEADER *Out) {
  (void)BlockIo;
  (void)DiskIo;
  ++reads;
  if (Lba == 1 && (valid & 1)) {
    *Out = (HEADER){1, 99, 2};
    return 1;
  }
  if (Lba == 99 && (valid & 2)) {
    *Out = (HEADER){99, 1, 90};
    return 1;
  }
  return 0;
}
static int __attribute__((unused)) PartitionRestoreGptTable(void *BlockIo, void *DiskIo,
                                                            HEADER *Header) {
  (void)BlockIo;
  (void)DiskIo;
  (void)Header;
  ++writes;
  return 1;
}
static uint64_t discover(void) {
  HEADER Primary = {0}, Backup = {0}, *PrimaryHeader = &Primary, *BackupHeader = &Backup;
  void *BlockIo = 0, *DiskIo = 0;
  uint64_t LastBlock = 99;
#include "GptSelection.inc"
  return PrimaryHeader->PartitionEntryLBA;
Done:
  return 0;
}
int main(void) {
  for (valid = 0; valid < 4; ++valid) {
    reads = writes = 0;
    uint64_t Entries = discover();
    assert(Entries == ((valid & 1) ? 2 : (valid & 2) ? 90 : 0));
    assert(reads == 2 && writes == 0);
  }
  puts("Patched upstream GPT discovery: primary, backup, both and neither; zero repair writes.");
}
