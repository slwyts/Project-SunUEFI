/* UniXNU BootShim for Xiaomi Pad 8 Pro (piano / SM8750).
 *
 * Adapted from UniXNU/uefi-sheng and android_device_xiaomi_piano-uefi
 * (commits e6c156f, 5b0ddb7) with SunUEFI BootHandoff (0xA7FFF200) support.
 *
 * SPDX-License-Identifier: BSD-2-Clause-Patent
 */

#ifndef EMBEDDED_PAYLOAD_SIZE
#define EMBEDDED_PAYLOAD_SIZE 0
#endif

_Head:
  adr   x1, _Payload    /* Set _Payload address */
  b     _Start          /* Jump to the real code */

_StackBase:
  .quad FD_BASE         /* Text Offset */

_StackSize:
  .quad FD_SIZE + (_Payload - _Head) + EMBEDDED_PAYLOAD_SIZE /* Shim, firmware and payload */
  .quad 0               /* Flags */
  .quad 0               /* Reserved */
  .quad 0               /* Reserved */
  .quad 0               /* Reserved */
  .ascii "ARM\x64"    /* Magic number */
  .long 0               /* Reserved */

_Start:
  /* Preserve x0 (ABL device tree) across copy and handoff recording. */
  mov   x19, x0
  mov   x4, x1
  ldr   x5, =FD_BASE
  cmp   x4, x5
  b.eq  _Entry
  ldr   x6, =FD_SIZE

_CopyLoop:
  ldp   x2, x3, [x4], #16
  stp   x2, x3, [x5], #16
  subs  x6, x6, #16
  b.ne  _CopyLoop
  ldr   x5, =FD_BASE

_Entry:
  /* Publish the copied instructions before executing them. */
  dsb   sy
  mrs   x9, ctr_el0
  ubfx  x9, x9, #16, #4
  mov   x10, #4
  lsl   x9, x10, x9
  sub   x10, x9, #1
  bic   x8, x5, x10
  ldr   x7, =FD_SIZE
  add   x7, x5, x7

_CleanLoop:
  dc    cvac, x8
  add   x8, x8, x9
  cmp   x8, x7
  b.lo  _CleanLoop
  dsb   sy
  ic    iallu
  dsb   sy
  isb

  /* x2 and x3: the payload after the firmware volume, left in place. */
  mov   x2, xzr
  mov   x3, xzr
#if EMBEDDED_PAYLOAD_SIZE > 0
  ldr   x2, =FD_SIZE
  add   x2, x1, x2
  ldr   x3, =EMBEDDED_PAYLOAD_SIZE
#endif

  /* Record the UniXNU handoff in SunUEFI's mapped BootHandoff page (0xA7FFF200)
   * so PianoPayloadDxe works even without patching the pinned Product SEC. */
  ldr   x7, =0xA7FFF200
  adr   x8, _UnixnuMagic
  ldp   x9, x10, [x8]
  stp   x9, x10, [x7]
  mov   w9, #1
  mov   w10, #48
  stp   w9, w10, [x7, #16]
  str   x19, [x7, #24]
  stp   x2, x3, [x7, #32]
  dc    cvac, x7
  dsb   sy

  mov   x0, x19
  br    x5

_Dead:
  b     _Dead

.text
.ltorg
.align 4
_UnixnuMagic:
  .ascii "SUNUEFI-UNIXNU1\0"
.align 4

_Payload:
