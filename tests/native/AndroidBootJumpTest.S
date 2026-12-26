// SPDX-License-Identifier: BSD-2-Clause-Patent
// Run AndroidBootJump at EL1 with an identity map, as it runs after EBS.
.text
.global _start
_start:
  mrs   x9, CurrentEL
  cmp   x9, #4
  b.ne  fail
  msr   daifset, #15
  adr   x9, table
  msr   ttbr0_el1, x9
  mov   x9, #0xff
  msr   mair_el1, x9
  // 39-bit VA, 4 KiB granule, inner-shareable WBWA, TTBR1 disabled.
  ldr   x9, =0x00803519
  msr   tcr_el1, x9
  isb
  tlbi  vmalle1
  dsb   sy
  isb
  mrs   x9, sctlr_el1
  orr   x9, x9, #1
  orr   x9, x9, #4
  orr   x9, x9, #4096
  msr   sctlr_el1, x9
  isb
  mov   x9, #3                     // enabled, interrupt masked
  msr   cntv_ctl_el0, x9
  msr   daifclr, #15
  adr   x0, kernel
  adr   x1, device_tree
  mov   x2, #0x5555
  mov   x3, #0x5555
  b     AndroidBootJump

kernel:
  adr   x9, device_tree
  cmp   x0, x9
  b.ne  fail
  orr   x9, x1, x2
  orr   x9, x9, x3
  cbnz  x9, fail
  mrs   x9, daif
  and   x9, x9, #0x3c0
  cmp   x9, #0x3c0
  b.ne  fail
  mrs   x9, cntv_ctl_el0
  tbnz  x9, #0, fail
  mrs   x9, sctlr_el1
  tbnz  x9, #0, fail
  tbnz  x9, #2, fail
  adr   x1, passed
  mov   x0, #4                     // SYS_WRITE0
  hlt   #0xf000
  adr   x1, success
  b     finish
fail:
  adr   x1, failure
finish:
  mov   x0, #0x20                  // SYS_EXIT_EXTENDED
  hlt   #0xf000

.balign 8
device_tree: .quad 0xedfe0dd0
success: .quad 0x20026, 0
failure: .quad 0x20026, 1
passed: .asciz "PASS AndroidBootJump\n"
.ltorg
.balign 4096
// One level-1 block covers QEMU virt RAM starting at 1 GiB.
table:
  .quad 0, 0x40000701
  .space 4080
