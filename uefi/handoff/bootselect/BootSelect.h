/* SPDX-License-Identifier: BSD-2-Clause-Patent */
#ifndef PIANO_BOOT_SELECT_H
#define PIANO_BOOT_SELECT_H
#include <stddef.h>
#include <stdint.h>

#define PIANO_SELECT_NORMAL 0
#define PIANO_SELECT_RECOVERY 1 /* Legacy name for the EDK2/menu request, not Mi Recovery. */
#define PIANO_SELECT_INVALID_METADATA (-1)
#define PIANO_SELECT_MAX_FDT 0x200000U
#define FRAME_BASE 0xFC800000ULL
#define FRAME_WIDTH 3200U
#define FRAME_HEIGHT 2136U

typedef struct {
  char Magic[16];
  uint32_t Version, Size;
  uint64_t SelectorOffset, OriginalImageSize;
  uint32_t OriginalCode0, OriginalCode1;
  uint64_t BootShimOffset, BootShimBytes, FdBytes, AppOffset, AppBytes, ContainerBytes;
  uint8_t AppSha256[32];
} PIANO_BOOT_SELECT_META;

_Static_assert(sizeof(PIANO_BOOT_SELECT_META) == 128, "metadata ABI");
_Static_assert(offsetof(PIANO_BOOT_SELECT_META, AppSha256) == 96, "metadata digest offset");

int PianoBootSelectParseFdt(const void *Fdt, size_t Available);
int PianoBootSelectMetadataValid(const PIANO_BOOT_SELECT_META *Meta, uint64_t SelectorBytes);
int PianoBootSelectRecoveryLayout(const PIANO_BOOT_SELECT_META *Meta, uint64_t ImageBase,
  uint64_t SelectorBytes, uint64_t Dtb, uint64_t DtbBytes, uint64_t Initrd, uint64_t InitrdBytes);
int PianoBootSelectEntry(const PIANO_BOOT_SELECT_META *Meta, const void *Fdt,
  uint64_t ImageBase, uint64_t SelectorBytes);
typedef struct {
  uint8_t *Image;
  uint32_t Span, Entry;
  uint8_t *VideoArg;
} PIANO_ANDROID_BOOT;

#define PIANO_VFB_ARG "video=vfb:640x400,bpp=32,memsize=3072000"
int PianoAndroidConsole(const PIANO_ANDROID_BOOT *Boot);
unsigned PianoEarlyChoose(unsigned DefaultTarget, int KeysAllowed, const PIANO_ANDROID_BOOT *Android);
void PianoBootSelectCleanPoC(void *Start, uint64_t Bytes);
#endif
