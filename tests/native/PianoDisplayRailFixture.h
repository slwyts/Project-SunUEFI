// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once

UINT64 EFIAPI DivU64x32Remainder(UINT64 D, UINT32 V, UINT32 *R) {
  if (R)
    *R = (UINT32)(D % V);
  return D / V;
}
UINTN EFIAPI AsciiStrnLenS(CONST CHAR8 *S, UINTN N) {
  UINTN I = 0;
  while (I < N && S[I])
    ++I;
  return I;
}
UINTN EFIAPI StrnLenS(CONST CHAR16 *S, UINTN N) {
  UINTN I = 0;
  while (I < N && S[I])
    ++I;
  return I;
}
UINT16 EFIAPI ReadUnaligned16(CONST VOID *P) {
  UINT16 V;
  memcpy(&V, P, 2);
  return V;
}
UINT32 EFIAPI ReadUnaligned32(CONST VOID *P) {
  UINT32 V;
  memcpy(&V, P, 4);
  return V;
}
BOOLEAN EFIAPI DebugPrintEnabled(VOID) { return TRUE; }
BOOLEAN EFIAPI DebugPrintLevelEnabled(CONST UINTN L) {
  (VOID) L;
  return TRUE;
}
BOOLEAN EFIAPI DebugAssertEnabled(VOID) { return TRUE; }
VOID EFIAPI DebugAssert(CONST CHAR8 *F, UINTN L, CONST CHAR8 *D) {
  fprintf(stderr, "assert%s:%lu %s\n", F, (unsigned long)L, D);
  abort();
}
VOID EFIAPI DebugPrint(UINTN L, CONST CHAR8 *Fmt, ...) {
  assert(Services && L);
  CHAR8 B[256];
  VA_LIST A;
  VA_START(A, Fmt);
  UINTN N = AsciiVSPrint(B, sizeof(B), Fmt, A);
  VA_END(A);
  assert(N && N < 180 && B[N - 1] == '\n');
  Logs++;
}

static VOID MakeGraph(UINT64 Client, UINT64 Offset, CONST CHAR8 *NameText) {
  UINT64 Resource = HEAP_BASE + Offset, Def = Resource + 0x100, Node = Resource + 0x180,
         Rail = Resource + 0x200, NameAddress = Resource + 0x400, Context = Resource + 0x500;
  Put64(Client + 0x20, Resource);
  Put32(Client + 0x30, 0x40);
  Put32(Client + 0x68, 0);
  Put32(Client + 0x38, 0x38);
  Put32(Client + 0x50, 0x38);
  Put64(Client + 0x88, NPA_BASE + 0x9714);
  Put64(Resource, Def);
  Put64(Resource + 0x10, Node);
  Put64(Resource + 0x28, VCS_BASE + 0x98d8);
  Put32(Resource + 0x30, 0x38);
  Put32(Resource + 0x40, 0x38);
  Put32(Resource + 0x44, 0);
  Put64(Def, NameAddress);
  Put64(Def + 0x28, Rail);
  Put64(Node + 8, VCS_BASE + 0x6a8c);
  Put64(Node + 0x18, Rail);
  Put64(Rail + 0xb8, Resource);
  Put64(Rail + 0x78, NameAddress);
  Put64(Rail + 0x20, VCS_BASE + 0xa2c0);
  Put32(Rail + 0x30, 0x38);
  Put64(Rail + 0x28, Context);
  Put64(Context + 0x10, HEAP_BASE + 0x9000);
  Put32(HEAP_BASE + 0x9000, 2);
  Put64(HEAP_BASE + 0x9008, HEAP_BASE + 0x9040);
  memcpy((VOID *)(UINTN)NameAddress, NameText, strlen(NameText) + 1);
}
static VOID StaticGraph(UINT64 Client, UINT64 Offset, UINT32 Index) {
  UINT64 Resource = HEAP_BASE + Offset, Rail = VCS_BASE + 0xa488 + 0x120 * Index, Def = Rail + 0x78,
         Node = Rail + 0x38;
  Put64(Resource, Def);
  Put64(Resource + 0x10, Node);
  Put64(Def, Resource + 0x400);
  Put64(Def + 0x28, Rail);
  Put64(Node + 8, VCS_BASE + 0x6a8c);
  Put64(Node + 0x18, Rail);
  UINT64 Context = VCS_BASE + 0xbb08 + 0x328 * Index;
  Put64(Rail + 0xb8, Resource);
  Put64(Rail + 0x20, VCS_BASE + 0xa2c0);
  Put32(Rail + 0x30, 0x38);
  Put64(Rail + 0x28, Context);
  Put64(Context + 0x10, Context + 0x290);
  Put32(Context + 0x290, 2);
  Put64(Context + 0x298, HEAP_BASE + 0x9040);
  (VOID) Client;
}
static VOID RailRelocate(UINT32 I) {
  for (UINTN A = mPin[I].Reloc; A < mPin[I].Bytes;) {
    UINT32 Page, N;
    memcpy(&Page, Source[I] + A, 4);
    memcpy(&N, Source[I] + A + 4, 4);
    if (!N)
      break;
    assert(N >= 8 && N <= mPin[I].Bytes - A);
    for (UINTN X = A + 8; X < A + N; X += 2) {
      UINT16 V;
      memcpy(&V, Source[I] + X, 2);
      if ((V >> 12) == 10) {
        UINT64 P;
        UINTN R = Page + (V & 4095);
        assert(R <= mPin[I].Bytes - 8);
        memcpy(&P, Code[I] + R, 8);
        P += I ? VCS_BASE : NPA_BASE;
        memcpy(Code[I] + R, &P, 8);
      }
    }
    A += N;
  }
}
