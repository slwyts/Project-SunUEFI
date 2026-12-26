// SPDX-License-Identifier: BSD-2-Clause-Patent
.section .harness,"ax"
.global harness_start
harness_start:
  ldr x8, =0x40100000
  mov sp, x8
  mrs x8, sctlr_el1
  orr x8, x8, #2
  msr sctlr_el1, x8
  isb
  mov x8, #0x240
  msr daif, x8
  ldr x0, =0xB5000000
  mov x1, #0x1111
  mov x2, #0x2222
  mov x3, #0x3333
  ldr x9, =0xA7FFF100
  ldr x10, =0x1122334455667788
  mov x11, #4
1: stp x10,x10,[x9],#16
  subs x11,x11,#1
  b.ne 1b
  .if DRAW
  // Paired stores must stop at the visible framebuffer boundaries.
  ldr x9, =0xfc800000 - 8
  str x10, [x9]
  ldr x9, =0xfc800000 + 3200 * 2136 * 4
  str x10, [x9]
  .endif
  ldr x4, =kernel_base
  br x4
verify_common:
  ldr x8, =0xB5000000
  cmp x0,x8
  b.ne fail
  mov x8,#0x1111
  cmp x1,x8
  b.ne fail
  mov x8,#0x2222
  cmp x2,x8
  b.ne fail
  mov x8,sp
  ldr x9,=0x40100000
  cmp x8,x9
  b.ne fail
  mrs x8,daif
  cmp x8,#0x240
  b.ne fail
  .if DRAW
  ldr x9, =0xfc800000 - 8
  ldr x10, =0x1122334455667788
  ldr x8, [x9]
  cmp x8,x10
  b.ne fail
  ldr x9, =0xfc800000 + 3200 * 2136 * 4
  ldr x8, [x9]
  cmp x8,x10
  b.ne fail
  .endif
  ret
normal_marker:
  bl verify_common
  mov x8,#0x3333
  cmp x3,x8
  b.ne fail
  ldr x9,=kernel_base
  ldr x8,[x9,#16]
  ldr x10,=container_end-kernel_base
  cmp x8,x10
  b.ne fail
  ldr w8,[x9]
  ldr w10,=KERNEL_CODE0
  cmp w8,w10
  b.ne fail
  ldr w8,[x9,#4]
  ldr w10,=0x140007ff
  cmp w8,w10
  b.ne fail
  ldr x9,=0xA7FFF100
  ldr x10,=0x1122334455667788
  mov x11,#8
2: ldr x8,[x9],#8
  cmp x8,x10
  b.ne fail
  subs x11,x11,#1
  b.ne 2b
  .if DRAW
  // Android keeps the selected button. Check its interior and both edges.
  ldr x9, =0xfc800000 + (1174 * 3200 + 700) * 4
  ldr w10, =0x004273e2
  ldr w8, [x9]
  cmp w8,w10
  b.ne fail
  ldr w8, [x9, #(1800 - 1) * 4]
  cmp w8,w10
  b.ne fail
  ldr w8, [x9, #16]
  ldr w10, =0x00eef4ff
  cmp w8,w10
  b.ne fail
  .endif
  adr x1,normal_message
  b passed
rec_marker:
  bl verify_common
  ldr x9,=0xA7FFF100
  cmp x3,x9
  b.ne fail
  adr x10,record_magic
  ldp x8,x11,[x9]
  ldp x12,x13,[x10]
  cmp x8,x12
  b.ne fail
  cmp x11,x13
  b.ne fail
  ldp w8,w10,[x9,#16]
  cmp w8,#2
  b.ne fail
  cmp w10,#64
  b.ne fail
  ldr x8,[x9,#24]
  ldr x10,=app_payload
  cmp x8,x10
  b.ne fail
  ldr x8,[x9,#32]
  cmp x8,#64
  b.ne fail
  ldr x8,[x9,#40]
  ldr x10,=kernel_base
  cmp x8,x10
  b.ne fail
  ldr x8,[x9,#48]
  ldr x10,=container_end-kernel_base
  cmp x8,x10
  b.ne fail
  ldr x8,[x9,#56]
  cmp x8,#1
  b.ne fail
  .if DRAW
  // No button, label or countdown pixels may remain at UEFI handoff.
  ldr x9, =0xfc800000 + 1050 * 3200 * 4
  ldr x11, =(1813 - 1050) * 3200
  ldr w10, =0x00ffffff
3: ldr w8, [x9], #4
  cmp w8, w10
  b.ne fail
  subs x11,x11,#1
  b.ne 3b
  .endif
  adr x1,rec_message
passed:
  mov x0,#4
  hlt #0xf000
  adr x1,exit_ok
  mov x0,#0x20
  hlt #0xf000
fail:
  adr x1,fail_message
  mov x0,#4
  hlt #0xf000
  adr x1,exit_fail
  mov x0,#0x20
  hlt #0xf000
normal_message: .asciz "PASS normal\n"
rec_message: .asciz "PASS recovery\n"
fail_message: .asciz "FAIL bootselect\n"
.balign 8
exit_ok: .quad 0x20026,0
exit_fail: .quad 0x20026,1
record_magic: .ascii "SUNUEFI-EMBEDv1\0"
.ltorg
.section .kernel,"ax"
kernel_base:
  .word KERNEL_CODE0
  b frontend
  .quad 0
  .quad container_end-kernel_base
  .quad 0xa,0,0,0
  .ascii "ARM\x64"
  .word 0x40
  .org 0x100
  ldr x4,=normal_marker
  br x4
  .ltorg
  .org 0x2000
frontend: .incbin "frontend.bin"
bootshim:
  ldr x4,=rec_marker
  br x4
  .ltorg
  .org bootshim-kernel_base+0x100
  .space 0x300000
app_payload: .space 64
container_end:
.section .dtb,"a"
  .incbin "tree.bin"
