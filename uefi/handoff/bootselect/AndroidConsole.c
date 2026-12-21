// SPDX-License-Identifier: BSD-2-Clause-Patent
// The ABL handoff skips the arm64 EFI stub. Supply only its screen_info
// data, and only when the loaded GKI identifies the object unambiguously.
#include "BootSelect.h"

typedef struct {
  const uint8_t *Image;
  uint32_t Names, Markers, Tokens, Index, Offsets, Order, Count;
} SYMBOLS;

static uint32_t Word(const uint8_t *P) {
  return P[0] | (uint32_t)P[1] << 8 | (uint32_t)P[2] << 16 | (uint32_t)P[3] << 24;
}

static uint32_t Half(const uint8_t *P) {
  return P[0] | (uint32_t)P[1] << 8;
}

static uint32_t Align8(uint32_t N) { return (N + 7) & ~7U; }

static uint32_t NameLength(const uint8_t *K, uint32_t *Cursor, uint32_t End) {
  if (*Cursor >= End) return 0;
  uint32_t Len = K[(*Cursor)++];
  if (Len & 128) {
    if (*Cursor >= End) return 0;
    Len = (Len & 127) | (K[(*Cursor)++] << 7);
  }
  return Len <= End - *Cursor ? Len : 0;
}

// Android 15 GKI 6.6, scripts/kallsyms.c: a block of 256 names starts
// at each marker. The 256 token offsets follow the NUL-terminated tokens.
static int ReadTables(SYMBOLS *S, uint32_t Index, uint32_t Size) {
  const uint8_t *K = S->Image;
  if (Index < 512 || Index > Size - 512 || Half(K + Index)) return 0;
  uint32_t Last = Index;
  while (Last > Index - 8 && !K[Last - 1]) --Last;
  uint32_t LastOffset = Half(K + Index + 510);
  if (Last == Index || Last <= LastOffset) return 0;
  while (Last && K[Last - 1] && Index - Last < 256) --Last;
  if (Index - Last == 256 || Last < LastOffset) return 0;
  uint32_t Tokens = Last - LastOffset;
  if ((Tokens & 7) || Tokens < 16) return 0;
  for (unsigned I = 1; I < 256; ++I) {
    uint32_t Start = Half(K + Index + 2 * I);
    if (Start <= Half(K + Index + 2 * I - 2) || Start > LastOffset || K[Tokens + Start - 1]) return 0;
  }

  uint32_t End = Tokens;
  if (!Word(K + End - 4)) End -= 4;
  uint32_t Markers = End - 4;
  while (Markers >= 8 && End - Markers <= 16384 && Word(K + Markers)) {
    if (Word(K + Markers - 4) >= Word(K + Markers)) return 0;
    Markers -= 4;
  }
  uint32_t Blocks = (End - Markers) / 4;
  uint32_t Tail = Word(K + End - 4);
  if ((Markers & 7) || Blocks < 2 || Blocks > 4096 || Tail >= Markers) return 0;

  // Only the last (possibly partial) block separates the last marker
  // from the end of the names. Verify its exact length, including padding.
  uint32_t Limit = Markers - Tail;
  for (uint32_t Back = 8; Back <= 256 * 130 + 16 && Back <= Limit; Back += 8) {
    uint32_t At = (Limit - Back) & ~7U;
    uint32_t Count = Word(K + At);
    if (Count <= (Blocks - 1) * 256 || Count > Blocks * 256 || Word(K + At + 4)) continue;
    uint32_t Cursor = At + 8 + Tail;
    uint32_t I = (Blocks - 1) * 256;
    for (; I < Count; ++I) {
      uint32_t Len = NameLength(K, &Cursor, Markers);
      if (!Len) break;
      Cursor += Len;
    }
    if (I != Count || Align8(Cursor) != Markers) continue;
    uint32_t Order = Index + 512 + Align8(Count * 4) + 8;
    if (Order > Size || Count > (Size - Order) / 3) return 0;
    *S = (SYMBOLS){K, At + 8, Markers, Tokens, Index, Index + 512, Order, Count};
    return 1;
  }
  return 0;
}

// Only inspect one aligned sample per 512 bytes with the MMU off. Every
// token index contains one such sample of four increasing 16-bit offsets.
static int FindTables(SYMBOLS *S, uint32_t Size) {
  const uint8_t *K = S->Image;
  for (uint32_t Pos = 512; Pos + 8 <= Size; Pos += 512) {
    uint64_t Sample;
    __builtin_memcpy(&Sample, __builtin_assume_aligned(K + Pos, 8), sizeof(Sample));
    uint32_t A = (uint16_t)Sample, B = (uint16_t)(Sample >> 16);
    uint32_t C = (uint16_t)(Sample >> 32), D = Sample >> 48;
    if (!(A < B && B < C && C < D && D - A < 256)) continue;
    uint32_t Index = Pos;
    while (Pos - Index < 512 && Half(K + Index)) Index -= 8;
    if (Pos - Index < 512 && ReadTables(S, Index, Size)) return 1;
  }
  return 0;
}

// kallsyms_seqs_of_names stores 24-bit big-endian indices into the
// address-sorted table. Compare in place, without expanding a symbol buffer.
static int Compare(const SYMBOLS *S, uint32_t Rank, const char *Name,
                   uint32_t *Id, char *Type, int *Diff) {
  const uint8_t *K = S->Image;
  const uint8_t *Order = K + S->Order + 3 * Rank;
  *Id = (Order[0] << 16) | (Order[1] << 8) | Order[2];
  if (*Id >= S->Count) return 0;
  uint32_t Skip = Word(K + S->Markers + (*Id / 256) * 4);
  if (Skip >= S->Markers - S->Names) return 0;
  uint32_t P = S->Names + Skip, Len;
  for (unsigned I = 0; ; ++I) {
    Len = NameLength(K, &P, S->Markers);
    if (!Len) return 0;
    if (I == *Id % 256) break;
    P += Len;
  }
  *Type = 0;
  for (unsigned I = 0; I < Len; ++I) {
    uint32_t T = S->Tokens + Half(K + S->Index + K[P + I] * 2);
    while (T < S->Index && K[T]) {
      if (!*Type) *Type = K[T];
      else if ((*Diff = K[T] - *Name) != 0) return 1;
      else ++Name;
      ++T;
    }
  }
  *Diff = -*Name;
  return *Type != 0;
}

static int Lookup(const SYMBOLS *S, const char *Name, uint32_t *Offset, uint32_t *Next) {
  uint32_t Low = 0, High = S->Count;
  while (Low < High) {
    uint32_t Mid = (Low + High) / 2, Id;
    char Type;
    int Diff;
    if (!Compare(S, Mid, Name, &Id, &Type, &Diff)) return 0;
    if (Diff < 0) Low = Mid + 1;
    else if (Diff > 0) High = Mid;
    else {
      *Offset = Word(S->Image + S->Offsets + 4 * Id);
      if (Next) {
        // Only a unique global data object can be a write target.
        if (Type != 'D' || Id + 1 >= S->Count) return 0;
        *Next = Word(S->Image + S->Offsets + 4 * (Id + 1));
        if (Mid && (!Compare(S, Mid - 1, Name, &Id, &Type, &Diff) || Diff >= 0)) return 0;
        if (Mid + 1 < S->Count && (!Compare(S, Mid + 1, Name, &Id, &Type, &Diff) || Diff <= 0)) return 0;
      }
      return 1;
    }
  }
  return 0;
}

static uint8_t *ScreenInfo(const PIANO_ANDROID_BOOT *Boot) {
  SYMBOLS S = {.Image = Boot->Image};
  uint32_t Text, Entry, Start, End, Span, Info, Next, Setup, NullTty;
  if (!FindTables(&S, Boot->Span) ||
      !Lookup(&S, "_text", &Text, NULL) || Text ||
      !Lookup(&S, "primary_entry", &Entry, NULL) || Entry != Boot->Entry ||
      !Lookup(&S, "_end", &Span, NULL) || Span != Boot->Span ||
      !Lookup(&S, "_sdata", &Start, NULL) || Start <= Entry ||
      !Lookup(&S, "_edata", &End, NULL) || End > Span ||
      !Lookup(&S, "efi_earlycon_setup", &Setup, NULL) || Setup >= Start ||
      !Lookup(&S, "ttynull_init", &NullTty, NULL) || NullTty >= Start ||
      !Lookup(&S, "screen_info", &Info, &Next) || Info < Start || Info >= End ||
      (Info & 7) || Next != Info + 64 || Next > End) return NULL;
  for (unsigned I = 0; I < 64; ++I)
    if (Boot->Image[Info + I]) return NULL;
  return Boot->Image + Info;
}

static void Set16(uint8_t *P, uint32_t Value) {
  P[0] = Value;
  P[1] = Value >> 8;
}

static void Set32(uint8_t *P, uint32_t Value) {
  Set16(P, Value);
  Set16(P + 2, Value >> 16);
}

int PianoAndroidConsole(const PIANO_ANDROID_BOOT *Boot) {
  // ABL reserves the full display in RAM. Let ttynull retire the console
  // before the Android display driver takes over the splash buffer.
  static const char Arg[] = "earlycon=efifb,ram";
  enum { Pitch = FRAME_WIDTH * 4 };
  _Static_assert(sizeof(Arg) <= sizeof(PIANO_VFB_ARG), "bootargs slot");
  uint8_t *Info = ScreenInfo(Boot);
  if (!Info) return 0;

  // Linux include/uapi/linux/screen_info.h, 32-bit BGRX EFI framebuffer.
  Info[15] = 0x70;
  Set16(Info + 18, FRAME_WIDTH);
  Set16(Info + 20, FRAME_HEIGHT);
  Set16(Info + 22, 32);
  Set32(Info + 24, FRAME_BASE);
  Set32(Info + 28, Pitch * FRAME_HEIGHT);
  Set16(Info + 36, Pitch);
  Info[38] = Info[40] = Info[42] = Info[44] = 8;
  Info[39] = 16;
  Info[41] = 8;
  Info[45] = 24;
  Info[50] = 1;
  Info[54] = 1;
  for (unsigned I = 0; I < sizeof(PIANO_VFB_ARG) - 1; ++I)
    Boot->VideoArg[I] = I < sizeof(Arg) - 1 ? Arg[I] : ' ';
  PianoBootSelectCleanPoC(Info, 64);
  PianoBootSelectCleanPoC(Boot->VideoArg, sizeof(PIANO_VFB_ARG) - 1);
  return 1;
}
