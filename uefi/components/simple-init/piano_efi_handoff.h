// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once

// Unified external-OS handoff cleanup run ONLY before chainloading external
// EFI OS loaders (Windows bootmgfw.efi / macOS DarwinBoot.efi):
//  1. Reset UEFI input protocols (ConIn, SimpleTextInputEx, Absolute/SimplePointer).
//  2. Quiesce UEFI-installed QUP1 touch SMMU stream mappings (SID 0xB6 / 0xA3)
//     against ABL's baseline snapshot without disturbing hypervisor-owned slots.
//  3. Flush GOP framebuffer to Point of Coherency.
void piano_efi_handoff_prepare(void);
