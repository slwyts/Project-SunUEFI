/** @file
  Enter the ABL-loaded ARM64 kernel after ExitBootServices.

  SPDX-License-Identifier: BSD-2-Clause-Patent
**/

// VOID AndroidBootJump (UINT64 Entry, UINT64 Fdt)
.text
.global AndroidBootJump
.p2align 2
AndroidBootJump:
  msr   daifset, #0xf
  msr   cntv_ctl_el0, xzr
  mov   x4, x0
  mov   x0, x1

  // ABL already published the kernel, FDT and initrd to memory. Only the
  // relocated transition code has to be visible at its physical address.
  mrs   x5, ctr_el0
  ubfx  x5, x5, #16, #4
  mov   x6, #4
  lsl   x6, x6, x5
  sub   x5, x6, #1
  adr   x7, .Lphysical
  bic   x7, x7, x5
  adr   x8, .Lend
1:
  dc    civac, x7
  add   x7, x7, x6
  cmp   x7, x8
  b.lo  1b

  // RAM is identity mapped. Do not access the stack after dropping the MMU.
  mrs   x9, sctlr_el1
  mov   x10, #5
  bic   x9, x9, x10
  dsb   sy
  msr   sctlr_el1, x9
.Lphysical:
  isb
  ic    iallu
  dsb   sy
  isb
  mov   x1, xzr
  mov   x2, xzr
  mov   x3, xzr
  br    x4
.Lend:
