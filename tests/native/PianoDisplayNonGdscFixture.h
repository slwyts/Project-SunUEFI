// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once

#define CHILD_NODE (BASE + 0x2e520)
#define CHILD_PARENT (BASE + 0x30478)
#define CHILD_REF (HEAP + 0x1800)
static unsigned ChildCase, ChildGet, ChildEnable, ChildDisable, ChildQueries;
static VOID ChildBoundary(EFI_CLOCK_PROTOCOL *P) {
  assert(Services && P == (VOID *)(UINTN)(BASE + 0x28148) && Tpl == TPL_APPLICATION &&
         mDisplay.Lease.Report.Held &&
         mDisplay.Lease.BorrowToken == Child.Report.TransactionToken &&
         Child.Report.TransactionToken && !m.Report.Active && !m.Report.SyncOwned &&
         !m.Report.SErrorOwned && !Handlers[0] && !Handlers[3]);
}
EFI_STATUS PianoNonGdscHostGet(EFI_CLOCK_PROTOCOL *P, CONST CHAR8 *Name, UINTN *Id) {
  ChildBoundary(P);
  assert(!strcmp(Name, "disp_cc_mdss_non_gdsc_ahb_clk") && *Id == MAX_UINTN);
  ChildGet++;
#ifndef PIANO_DISPLAY_JOINT_TEST
  if (ChildCase == 2)
    return EFI_SUCCESS;
#endif
  if (!*(UINT64 *)(UINTN)(CHILD_NODE + 0x58)) {
    Put64(CHILD_NODE + 0x58, CHILD_REF);
    Put64(CHILD_REF + 8, HEAP);
  }
  *Id = ChildCase == 21 ? 0x04010033 : 0x02010006;
  return EFI_SUCCESS;
}
EFI_STATUS PianoNonGdscHostChange(EFI_CLOCK_PROTOCOL *P, UINTN Id, BOOLEAN Enable) {
  ChildBoundary(P);
  assert(Id == 0x02010006);
  UINT16 Before = Get16(CHILD_NODE + 0x50);
  if (Enable) {
    assert(!ChildEnable && !ChildDisable);
    ChildEnable++;
    if (ChildCase != 5)
      Put16(CHILD_NODE + 0x50, Before + 1);
    if (ChildCase != 6)
      Put16(CHILD_REF + 0x10, Get16(CHILD_REF + 0x10) + 1);
    if (!Before && ChildCase != 7)
      Put16(CHILD_PARENT + 0x48, Get16(CHILD_PARENT + 0x48) + 1);
    Put64(CHILD_PARENT + 0x40, BASE + 0x31220);
    Put64(CHILD_PARENT + 0x4c, 0x38);

#ifdef PIANO_DISPLAY_JOINT_TEST
    JointMmState();
#else
    if (ChildCase == 3)
      return EFI_WARN_STALE_DATA;
    if (ChildCase == 4)
      return EFI_DEVICE_ERROR;
#endif
    if (ChildCase == 16)
      Lost();
    return EFI_SUCCESS;
  }
  assert(ChildEnable && !ChildDisable);
  ChildDisable++;
  if (ChildCase != 13) {
    Put16(CHILD_NODE + 0x50, Before - 1);
    Put16(CHILD_REF + 0x10, Get16(CHILD_REF + 0x10) - 1);
  }
  if (Before == 1 && ChildCase != 14) {
    Put16(CHILD_PARENT + 0x48, Get16(CHILD_PARENT + 0x48) - 1);
    Put64(CHILD_PARENT + 0x4c, 0);
  }
#ifdef PIANO_DISPLAY_JOINT_TEST
  JointMmState();
#endif
  return ChildCase == 12 ? EFI_WARN_STALE_DATA : ChildCase == 22 ? EFI_DEVICE_ERROR : EFI_SUCCESS;
}
EFI_STATUS PianoNonGdscHostQuery(EFI_CLOCK_PROTOCOL *P, UINTN Id, BOOLEAN *Value, BOOLEAN On) {
  ChildBoundary(P);
  assert(Id == 0x02010006 && *Value == 0xa5);
  ChildQueries++;
  if ((!On && ChildCase == 9) || (On && ChildCase == 10))
    return EFI_SUCCESS;
  *Value = On ? FALSE : ChildCase == 8 ? FALSE : TRUE;
  return EFI_SUCCESS;
}
