// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once

#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>
#include <openssl/sha.h>
#undef NULL
#define PIANO_GUARDED_HOST_TEST 1
#include "../../uefi/components/guarded-read/PianoGuardedRead.c"
#include "../../uefi/core/display/PianoDisplayClockRead.h"
#include "../../uefi/components/display-rail/PianoDisplayNonGdscClock.h"
#include "../../uefi/core/display/PianoProductDisplayOwner.h"
#ifdef PIANO_OBSERVE_HELD_CLOCK
#include "../../uefi/core/display/PianoDisplayClockObserve.h"
#endif
EFI_GUID gEfiLoadedImageProtocolGuid = {.Data1 = 1}, gEfiCpuArchProtocolGuid = {.Data1 = 2},
         gEfiEventExitBootServicesGuid = EFI_EVENT_GROUP_EXIT_BOOT_SERVICES;
VOID *EFIAPI CopyMem(VOID *D, CONST VOID *S, UINTN N) { return memmove(D, S, N); }
VOID *EFIAPI ZeroMem(VOID *P, UINTN N) { return memset(P, 0, N); }
INTN EFIAPI CompareMem(CONST VOID *A, CONST VOID *B, UINTN N) { return memcmp(A, B, N); }
BOOLEAN EFIAPI Sha256HashAll(CONST VOID *P, UINTN N, UINT8 *H) { return SHA256(P, N, H) != NULL; }
VOID EFIAPI CpuDeadLoop(VOID) { abort(); }
#define BASE 0xd0000000ULL
#define HEAP 0xcf000000ULL
#define IMAGE_BYTES 0x44000U
#define CLIENT_REF (HEAP + 0x1000)
#define NODE (BASE + 0x33a68)
#define FIXTURE_ID 0x04010033U
static UINT8 *File, *Image, *Heap;
static EFI_BOOT_SERVICES Bs;
static EFI_DXE_SERVICES Ds;
static EFI_CPU_ARCH_PROTOCOL Cpu;
static EFI_LOADED_IMAGE_PROTOCOL Loaded;
EFI_BOOT_SERVICES *gBS = &Bs;
EFI_DXE_SERVICES *gDS = &Ds;
static struct {
  PIANO_DISPLAY_CLOCK_LEASE Lease;
  PIANO_DISPLAY_CLOCK_READ Reader;
  PIANO_NON_GDSC_CLOCK Child;
  PIANO_DISPLAY_RAIL_OBSERVER Rail;
  BOOLEAN (*Alive)(VOID);
  EFI_STATUS Status;
  BOOLEAN Attempted, Retained, ServicesLost;
} mDisplay;
static EFI_CPU_INTERRUPT_HANDLER Handlers[4];
static EFI_TPL Tpl = TPL_APPLICATION;
typedef struct {
  EFI_EVENT_NOTIFY Notify;
  VOID *Context;
  BOOLEAN Live, Guard;
  UINT32 GccSequence;
} EVENT;
static EVENT Events[ClockEventCapacity];
static UINTN EventCount, EventClosed;
static BOOLEAN Services = TRUE, InGcc;
static UINTN Case, GetCalls, EnableCalls, EnabledCalls, OnCalls, DisableCalls, NativeAllocated,
    PoolAllocations, PoolFrees, Loads, CpuLoads, GccLoads, GccCalls, BsCalls, LastLostBsCalls;
static UINT32 Ahb = 0x88000002, Hf = 0x08200001;
static UINT64 Counter = 100;
static BOOLEAN GlobalAlive(VOID) { return Services; }
// Verbatim Root ReadAlive / LeaseAlive / ReadGcc, no replacement algorithm.
#include "ActualDisplayGcc.h"
#include "PianoMuMemoryMap.h"
static VOID Put64(UINT64 A, UINT64 V) { memcpy((VOID *)(UINTN)A, &V, 8); }
static VOID Put16(UINT64 A, UINT16 V) { memcpy((VOID *)(UINTN)A, &V, 2); }
static UINT16 Get16(UINT64 A) {
  UINT16 V;
  memcpy(&V, (VOID *)(UINTN)A, 2);
  return V;
}
static VOID Boundary(VOID) {
  assert(Services);
  BsCalls++;
}
static VOID Lost(VOID) {
  assert(Services);
  mDisplay.ServicesLost = mDisplay.Retained = TRUE;
  PianoDisplayClockReadFenceExit(&mDisplay.Reader);
  for (UINTN I = 0; I < EventCount; ++I)
    if (Events[I].Live)
      Events[I].Notify(&Events[I], Events[I].Context);
  Services = FALSE;
  LastLostBsCalls = BsCalls;
}
static EFI_TPL EFIAPI Raise(EFI_TPL N) {
  Boundary();
  EFI_TPL T = Tpl;
  Tpl = N;
  return T;
}
static VOID EFIAPI Restore(EFI_TPL N) {
  Boundary();
  Tpl = N;
}
static EFI_STATUS EFIAPI Register(EFI_CPU_ARCH_PROTOCOL *P, EFI_EXCEPTION_TYPE T,
                                  EFI_CPU_INTERRUPT_HANDLER H) {
  Boundary();
  assert(P == &Cpu && (T == 0 || T == 3));
  if (H) {
    if (Handlers[T])
      return EFI_ALREADY_STARTED;
    Handlers[T] = H;
  } else {
    assert(Handlers[T] == Exception);
    Handlers[T] = NULL;
  }
  return EFI_SUCCESS;
}
static EFI_STATUS EFIAPI Handles(EFI_LOCATE_SEARCH_TYPE T, EFI_GUID *G, VOID *Key, UINTN *Count,
                                 EFI_HANDLE **Out) {
  Boundary();
  assert(T == ByProtocol && G == &gEfiLoadedImageProtocolGuid && !Key);
  *Count = 1;
  *Out = malloc(sizeof(**Out));
  assert(*Out);
  (*Out)[0] = (VOID *)5;
  PoolAllocations++;
  return EFI_SUCCESS;
}
static EFI_STATUS EFIAPI Free(VOID *P) {
  Boundary();
  assert(P);
  if ((Case == 13 && P == mDisplay.Lease.PinnedCopy) ||
      (Case == 14 && P == mDisplay.Reader.PinnedCopy))
    return EFI_WARN_STALE_DATA;
  BOOLEAN Lose = (Case == 15 && P == mDisplay.Lease.PinnedCopy) ||
                 (Case == 16 && P == mDisplay.Reader.PinnedCopy);
  free(P);
  PoolFrees++;
  if (Lose)
    Lost();
  return EFI_SUCCESS;
}
static EFI_STATUS EFIAPI Create(UINT32 T, EFI_TPL P, EFI_EVENT_NOTIFY Fn, CONST VOID *C,
                                CONST EFI_GUID *G, EFI_EVENT *Out) {
  Boundary();
  assert(T == EVT_NOTIFY_SIGNAL && P == TPL_NOTIFY && G == &gEfiEventExitBootServicesGuid &&
         EventCount < ARRAY_SIZE(Events));
  EVENT *E = &Events[EventCount++];
  *E = (EVENT){Fn, (VOID *)C, TRUE, Fn == ExitNotify, (UINT32)GccCalls};
  *Out = E;
  return EFI_SUCCESS;
}
static int (*CloseWarning)(void *);
static EFI_STATUS EFIAPI Close(EFI_EVENT Event) {
  if (CloseWarning && CloseWarning(Event))
    return EFI_WARN_STALE_DATA;
  Boundary();
  EVENT *E = Event;
  assert(E >= Events && E < Events + EventCount && E->Live);
  if ((Case == 5 && E->Guard && InGcc && GccCalls == 2) ||
      (Case == 6 && E->Guard && !InGcc && GetCalls && !EnableCalls) ||
      (Case == 8 && !E->Guard && DisableCalls) || (Case == 18 && E->Guard && !GetCalls))
    return EFI_WARN_STALE_DATA;
  E->Live = FALSE;
  EventClosed++;
  return EFI_SUCCESS;
}
UINT64 EFIAPI GetPerformanceCounterProperties(UINT64 *First, UINT64 *End) {
  *First = 0;
  *End = MAX_UINT64;
  return 1000000;
}
UINT64 EFIAPI GetPerformanceCounter(VOID) { return ++Counter; }
EFI_STATUS PianoGuardedHostCpuState(VOID *P) {
  *(CPU_STATE *)P = (CPU_STATE){4, 1, 0x480803514ULL, 0xd7fff000, 0, 0xff44};
  return EFI_SUCCESS;
}
UINT64 PianoGuardedHostCurrentEl(VOID) { return 4; }
// The joint test supplies the extra VCS and NPA images and their mappings.
#ifndef PIANO_DISPLAY_JOINT_TEST
static BOOLEAN IsClockMmio(UINTN Address) {
#ifdef PIANO_OBSERVE_HELD_CLOCK
  if (Address == 0xaf08000 || Address == 0xaf09000)
    return TRUE;
#endif
  return Address == 0x127000;
}
static EFI_STATUS EFIAPI Locate(EFI_GUID *G, VOID *Registration, VOID **Out) {
  Boundary();
  assert(!Registration);
  if (G == &gEfiCpuArchProtocolGuid)
    *Out = &Cpu;
  else
    *Out = (VOID *)(UINTN)(BASE + 0x28148);
  return EFI_SUCCESS;
}
static EFI_STATUS EFIAPI Handle(EFI_HANDLE H, EFI_GUID *G, VOID **Out) {
  Boundary();
  assert(H == (VOID *)5 && G == &gEfiLoadedImageProtocolGuid);
  *Out = &Loaded;
  return EFI_SUCCESS;
}
EFI_STATUS EFIAPI GetSectionFromAnyFv(CONST EFI_GUID *G, UINT8 T, UINTN I, VOID **Out, UINTN *N) {
  Boundary();
  (VOID) G;
  assert(T == EFI_SECTION_PE32 && !I);
  *N = IMAGE_BYTES;
  *Out = malloc(*N);
  assert(*Out);
  memcpy(*Out, File, *N);
  PoolAllocations++;
  return EFI_SUCCESS;
}
static EFI_STATUS EFIAPI Map(UINTN *N, EFI_MEMORY_DESCRIPTOR *M, UINTN *Key, UINTN *Stride,
                             UINT32 *Version) {
  Boundary();
  assert(*N >= 2 * sizeof(*M));
  *N = 2 * sizeof(*M);
  *Key = BsCalls;
  *Stride = sizeof(*M);
  *Version = EFI_MEMORY_DESCRIPTOR_VERSION;
  UINT64 Cap = CoreConvertResourceDescriptorHobAttributesToCapabilities(
      EfiGcdMemoryTypeSystemMemory, 0x703c07);
  assert((Cap & (EFI_MEMORY_UC | EFI_MEMORY_WC | EFI_MEMORY_WT | EFI_MEMORY_WB)) == 15);
  ActualMuEfiDescriptor(&M[0], BASE, IMAGE_BYTES / 4096, EfiBootServicesCode, Cap);
  ActualMuEfiDescriptor(&M[1], HEAP, 4, EfiBootServicesData, Cap);
  if (Case >= 12 && Case <= 16)
    M[0].Attribute &= ~EFI_MEMORY_WB;
  if (Case == 19)
    M[0].Type = EfiConventionalMemory;
  return EFI_SUCCESS;
}
static EFI_STATUS EFIAPI Gcd(EFI_PHYSICAL_ADDRESS A, EFI_GCD_MEMORY_SPACE_DESCRIPTOR *D) {
  Boundary();
  BOOLEAN Gcc = IsClockMmio(A);
  *D = (EFI_GCD_MEMORY_SPACE_DESCRIPTOR){.BaseAddress = A,
                                         .Length = 4096,
                                         .GcdMemoryType = Gcc ? EfiGcdMemoryTypeMemoryMappedIo
                                                              : EfiGcdMemoryTypeSystemMemory,
                                         .Attributes = Gcc ? EFI_MEMORY_UC : EFI_MEMORY_WB};
  if (Case == 17 && !Gcc)
    D->Attributes = EFI_MEMORY_WC;
  return EFI_SUCCESS;
}
EFI_STATUS PianoGuardedHostAt(UINTN A, UINT64 *Par) {
  *Par = A | (IsClockMmio(A) ? 0 : 0xffULL << 56);
  return EFI_SUCCESS;
}
UINT32 PianoGuardedHostLoad(UINTN A) {
  assert(Services && m.Armed);
  Loads++;
  if (A == 0x127004 || A == 0x127008) {
#ifdef PIANO_OBSERVE_HELD_CLOCK
    assert(InGcc || m.Config.Context == PianoDisplayClockGetReport());
#else
    assert(InGcc);
#endif
    GccLoads++;
    return A == 0x127004 ? Ahb : Hf;
  }
  assert(!InGcc && ((A >= BASE && A < BASE + IMAGE_BYTES) || (A >= HEAP && A < HEAP + 0x4000)));
  CpuLoads++;
  if (Case == 4 && GetCalls && !EnableCalls && A == CLIENT_REF) {
    Lost();
    return 0;
  }
  UINT32 V;
  memcpy(&V, (VOID *)A, 4);
  return V;
}
#endif
static EFI_STATUS Gcc(VOID *Context, PIANO_DISPLAY_CLOCK_LEASE_GCC *R) {
  assert(Context == &mDisplay.Reader && !m.Report.Active && !Handlers[0] && !Handlers[3]);
  InGcc = TRUE;
  GccCalls++;
  EFI_STATUS E = ReadGcc(Context, R);
  InGcc = FALSE;
  return E;
}
static VOID NativeBoundary(EFI_CLOCK_PROTOCOL *P) {
  assert(Services && P == (EFI_CLOCK_PROTOCOL *)(UINTN)(BASE + 0x28148) && Tpl == TPL_APPLICATION);
  assert(mDisplay.Reader.Report.TextVerified && mDisplay.Lease.Report.Identity == EFI_SUCCESS &&
         mDisplay.Reader.NextText == 0x28000);
  assert(!m.Report.Active && !m.Report.SyncOwned && !m.Report.SErrorOwned && !m.Report.Retained &&
         !Handlers[0] && !Handlers[3]);
  for (UINTN I = 0; I < EventCount; ++I)
    assert(!Events[I].Live || !Events[I].Guard);
}
EFI_STATUS PianoDisplayClockHostGet(EFI_CLOCK_PROTOCOL *P, CONST CHAR8 *Name, UINTN *Id) {
  NativeBoundary(P);
  assert(!strcmp(Name, "gcc_disp_ahb_clk") && *Id == MAX_UINTN);
  GetCalls++;
  // ARM native boundary fixture: GetID's first allocation is exactly24B. The
  // actual Reader discovers and validates that new graph, not a preaccepted span.
  if (!Get16(NODE + 0x50) && Case != 1) {
    assert(*(UINT64 *)(UINTN)(NODE + 0x58) == 0);
    memset((VOID *)(UINTN)CLIENT_REF, 0, 24);
    Put64(CLIENT_REF + 8, HEAP);
    Put64(NODE + 0x58, CLIENT_REF);
    NativeAllocated = 24;
  }
  if (Case == 2)
    Put64(HEAP + 0x10, HEAP + 0x2100);
  *Id = FIXTURE_ID;
  return EFI_SUCCESS;
}
EFI_STATUS PianoDisplayClockHostEnable(EFI_CLOCK_PROTOCOL *P, UINTN Id) {
  NativeBoundary(P);
  assert(Id == FIXTURE_ID && GetCalls == 1 &&
         mDisplay.Lease.Report.Baseline.MatchingSnapshots == 2);
  EnableCalls++;
  Put16(NODE + 0x50, Get16(NODE + 0x50) + 1);
  Put16(CLIENT_REF + 0x10, Get16(CLIENT_REF + 0x10) + 1);
  Ahb = Case == 1 ? 0x08000003 : 0x88000003;
  if (Case == 3)
    Lost();
  return EFI_SUCCESS;
}
EFI_STATUS PianoDisplayClockHostIsEnabled(EFI_CLOCK_PROTOCOL *P, UINTN Id, BOOLEAN *Enabled) {
  NativeBoundary(P);
  assert(Id == FIXTURE_ID && EnableCalls == 1 && *Enabled == 0xa5);
  EnabledCalls++;
  *Enabled = Case == 10 ? FALSE : (Ahb & BIT0) != 0;
  return EFI_SUCCESS;
}
EFI_STATUS PianoDisplayClockHostIsOn(EFI_CLOCK_PROTOCOL *P, UINTN Id, BOOLEAN *On) {
  NativeBoundary(P);
  assert(Id == FIXTURE_ID && EnableCalls == 1 && *On == 0xa5);
  OnCalls++;
  if (Case != 11)
    *On = (Ahb >> 28) == 0 || (Ahb >> 28) == 2;
  return EFI_SUCCESS;
}
EFI_STATUS PianoDisplayClockHostDisable(EFI_CLOCK_PROTOCOL *P, UINTN Id) {
  NativeBoundary(P);
  assert(Id == FIXTURE_ID && EnableCalls == 1 && !DisableCalls &&
         mDisplay.Lease.Report.ReleaseBefore.MatchingSnapshots == 2);
  DisableCalls++;
  if (Case != 7) {
    Put16(NODE + 0x50, Get16(NODE + 0x50) - 1);
    Put16(CLIENT_REF + 0x10, Get16(CLIENT_REF + 0x10) - 1);
  }
  if (!Get16(CLIENT_REF + 0x10))
    Ahb = 0x88000002;
  return EFI_SUCCESS;
}
static VOID Relocate(VOID) {
  for (UINTN A = 0x41000; A < IMAGE_BYTES;) {
    UINT32 Page, N;
    memcpy(&Page, File + A, 4);
    memcpy(&N, File + A + 4, 4);
    if (!N)
      break;
    assert(N >= 8 && N <= IMAGE_BYTES - A);
    for (UINTN X = A + 8; X < A + N; X += 2) {
      UINT16 V;
      memcpy(&V, File + X, 2);
      if ((V >> 12) == 10) {
        UINT64 Ptr;
        UINTN R = Page + (V & 4095);
        assert(R <= IMAGE_BYTES - 8);
        memcpy(&Ptr, Image + R, 8);
        Ptr += BASE;
        memcpy(Image + R, &Ptr, 8);
      }
    }
    A += N;
  }
}
