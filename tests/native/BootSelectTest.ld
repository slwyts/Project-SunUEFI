/* SPDX-License-Identifier: BSD-2-Clause-Patent */
ENTRY(harness_start)

SECTIONS {
  . = 0x40080000;
  .harness : { *(.harness) }
  . = 0xA8000000;
  .kernel : { *(.kernel) }
  . = 0xB5000000;
  .dtb : { *(.dtb) }
  /DISCARD/ : { *(.note*) *(.comment) }
}
