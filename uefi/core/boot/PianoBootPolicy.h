// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <Uefi.h>
#include "../Protocol/PianoProductRuntime.h"
#include "PianoBootOptions.h"
#include "PianoUsbService.h"
typedef enum {PianoBootEntryUnknown,PianoBootEntryNormal,PianoBootEntryRecovery} PIANO_BOOT_ENTRY;
typedef struct {
  BOOLEAN Initialized,ProtocolInstalled,ServicesLost,Retained,Pumping,Dispatching;
  UINT32 PendingAction,ActiveAction,KeyboardProviders;
  PIANO_BOOT_ENTRY Entry;
  UINT32 StartupDefaultAction;
  UINT64 Sequence,PumpCalls,AppRuns,IdleSample;
  BOOLEAN IdleInstalled,IdleKnown,IdleBulkActive;
  EFI_STATUS LastPump,LastAction,KeyStatus,PayloadStatus;
  // CPU-only trusted UI reason; parent gives this to the unified owner manager.
  // Never a direct reset from a GUI/pump or a fabricated USB worker action.
  PIANO_USB_SERVICE_ACTION RequestedCoreAction;
  UINT32 RequestedResetTarget;
  PIANO_BOOT_SELECTION BootSelection;
  UINT16 BootOptionNumber;
  EFI_DEVICE_PATH_PROTOCOL *BootDevicePath;
  VOID *BootOptions;
  UINT32 BootOptionsBytes;
  PIANO_DWC3_SERVICE_STATUS Usb;
  PIANO_FV_APPLICATION Application;
} PIANO_BOOT_POLICY_REPORT;
// Shared core starts real USB/UFS/input first; this policy does not create a
// transport, stop it on UI return, or turn an unbound worker into USB-ready.
EFI_STATUS PianoBootPolicyInitialize(EFI_HANDLE Parent);
// Core supplies the bounded /chosen/bootargs property from its validated FDT.
// Missing, malformed or duplicate mode tokens use the normal firmware order.
EFI_STATUS PianoBootPolicySetEntryBootArgs(CONST CHAR8 *BootArgs,UINTN Bytes);
// Validated embedded request target: 0 keeps the bootargs default, 1 menu,
// 2 normal firmware order, 3 Setup. Keys still take priority.
EFI_STATUS PianoBootPolicySetStartupTarget(UINT32 Target);
// Only an actual Controller rollback proof enables CPU/input slices without
// the USB service. Every use revalidates the producer and live SMMU state.
EFI_STATUS PianoBootPolicySetUsbStartupFailure(CONST VOID *Fdt,CONST PIANO_SMMU_RETIRED_USB_PROOF *Proof);
// One APP-only startup choice window (1..3000ms). Keeps the shared service
// pump alive; F12 opens Setup, Esc requests the one-time boot list.
// A cover initializing within its own deadline gets the full key window.
// Recovery also maps the side volume keys to SimpleInit during this window.
// It only latches an action; the existing Run performs actual dispatch later.
EFI_STATUS PianoBootPolicyStartupWindow(UINTN Milliseconds);
// Auto SimpleInit from Root's actual APPv1 validated payload registry. Pending
// actions dispatch only at APP after the preceding child cooperatively exits.
EFI_STATUS PianoBootPolicyRun(VOID);
EFI_STATUS PianoBootPolicyDispatchPending(VOID);
// Only the parent can replace an active boot after the loader has exited.
EFI_STATUS PianoBootPolicyLoaderReset(UINT32 Action);
// Core may return to the existing menu after a clean failed ESP read.
EFI_STATUS PianoBootPolicyCancelStable(VOID);
// Back to the menu when an exit cannot start yet (USB host still in use)
EFI_STATUS PianoBootPolicyCancelExit(VOID);
// Parent must keep code/state alive while installed, or Stop before returning.
// This stops policy notifications only, never shared device/service owners.
EFI_STATUS PianoBootPolicyStop(VOID);
CONST PIANO_BOOT_POLICY_REPORT *PianoBootPolicyReport(VOID);
