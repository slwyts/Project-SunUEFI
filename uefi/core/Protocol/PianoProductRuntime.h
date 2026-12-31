// SPDX-License-Identifier: BSD-2-Clause-Patent
// One product supervisor publishes one instance for all EFI entry policies.
// Timer/key notify may latch action/work only; APP pump owns deferred dispatch.
#ifndef PIANO_PRODUCT_RUNTIME_PROTOCOL_H
#define PIANO_PRODUCT_RUNTIME_PROTOCOL_H
#include <Uefi.h>
#include <Protocol/DevicePath.h>

#define PIANO_PRODUCT_RUNTIME_PROTOCOL_GUID \
  {0x618c4e8d,0x29ab,0x4fdc,{0xa4,0x13,0x60,0x2b,0x46,0x39,0x72,0xa1}}
#define PIANO_PRODUCT_RUNTIME_REVISION 5ULL
#define PIANO_PRODUCT_PUMP_WAIT_EVENT BIT0
#define PIANO_PRODUCT_PUMP_GUI        BIT1
#define PIANO_PRODUCT_PUMP_APP        BIT2

#define PIANO_PRODUCT_ACTION_NONE       0U
#define PIANO_PRODUCT_ACTION_SIMPLEINIT 1U
#define PIANO_PRODUCT_ACTION_SETUP      2U
#define PIANO_PRODUCT_ACTION_SHELL      3U
// Return from a cooperative UI to the parent shared-core supervisor. Parent
// alone inspects the real USB action and retires all owners; never launch an
// image, stop controllers or call ResetSystem from a pump/key notification.
#define PIANO_PRODUCT_ACTION_RETURN_CORE 4U
// Input-only request. Provider records a trusted UI reboot reason and exposes
// RETURN_CORE (4) through GetPendingAction; consumers never observe action 5.
#define PIANO_PRODUCT_ACTION_REQUEST_REBOOT 5U
// Input-only typed Continue. Current parent policy returns to Android via
// all-owner retirement+cold reboot; a future configured OS loader can resolve
// this same action explicitly. Pending consumers still observe only 0..4.
#define PIANO_PRODUCT_ACTION_REQUEST_CONTINUE 6U
// Start the next system in BootOrder, excluding the SimpleInit menu itself.
#define PIANO_PRODUCT_ACTION_REQUEST_BOOT_STABLE 7U
#define PIANO_PRODUCT_ACTION_REQUEST_SHUTDOWN 8U
#define PIANO_PRODUCT_ACTION_REQUEST_RECOVERY 9U
#define PIANO_PRODUCT_ACTION_REQUEST_BOOTLOADER 10U
#define PIANO_PRODUCT_ACTION_REQUEST_EDL 11U
#define PIANO_PRODUCT_ACTION_BOOT_PICKER 12U
// Launch AndroidBoot.efi from the firmware volume. Not a reset and not the
// default auto-boot item. If AndroidBoot returns, the menu is shown again.
#define PIANO_PRODUCT_ACTION_ANDROID_BOOT 13U
#define PIANO_PRODUCT_RESET_NORMAL 0U
#define PIANO_PRODUCT_RESET_SHUTDOWN 1U
#define PIANO_PRODUCT_RESET_RECOVERY 2U
#define PIANO_PRODUCT_RESET_BOOTLOADER 3U
#define PIANO_PRODUCT_RESET_EDL 4U

typedef struct PIANO_PRODUCT_RUNTIME_PROTOCOL PIANO_PRODUCT_RUNTIME_PROTOCOL;
struct PIANO_PRODUCT_RUNTIME_PROTOCOL {
  UINT64 Revision;
  // Only at actual TPL_APPLICATION, while BS is live and no active pump.
  // BudgetUs is admission/work-slice budget, not preemption of a blocking HAL.
  // Exactly one provider instance performs transport/backend work.
  EFI_STATUS (EFIAPI *Pump)(PIANO_PRODUCT_RUNTIME_PROTOCOL *This,UINT32 Reason,UINTN BudgetUs);
  // CPU-only flag read; a consumer must still refuse cached calls after its
  // own EBS fence, as this boot-service provider memory may be reclaimed.
  BOOLEAN (EFIAPI *BootServicesAlive)(PIANO_PRODUCT_RUNTIME_PROTOCOL *This);
  // CPU-only bounded action latch, permitted in F12/notify context. No BS,
  // allocation, driver I/O, execution or fake keyboard events in these calls.
  EFI_STATUS (EFIAPI *RequestAction)(PIANO_PRODUCT_RUNTIME_PROTOCOL *This,UINT32 Action);
  // Exact success returns coherent pending action+sequence. No pending action
  // is represented by Action=NONE; consumers never execute from notify.
  EFI_STATUS (EFIAPI *GetPendingAction)(PIANO_PRODUCT_RUNTIME_PROTOCOL *This,UINT32 *Action,UINT64 *Sequence);
  // Parent supervisor alone consumes an action; a stale sequence must not
  // clear a newer request. GUI cooperatively exits without acknowledging.
  EFI_STATUS (EFIAPI *AckAction)(PIANO_PRODUCT_RUNTIME_PROTOCOL *This,UINT64 Sequence);
  // Only the firmware-volume entry calls this synchronously at APP TPL.
  EFI_STATUS (EFIAPI *OpenSimpleInit)(PIANO_PRODUCT_RUNTIME_PROTOCOL *This);
  // An interactive list requests a real Boot#### after its own image returns.
  EFI_STATUS (EFIAPI *SelectBootOption)(PIANO_PRODUCT_RUNTIME_PROTOCOL *This,UINT16 Number);
  BOOLEAN (EFIAPI *IsSimpleInitOption)(PIANO_PRODUCT_RUNTIME_PROTOCOL *This,
                                      CONST EFI_DEVICE_PATH_PROTOCOL *Path);
  // Request unwinding the active UI to launch an arbitrary resolved device path.
  EFI_STATUS (EFIAPI *SelectBootDevicePath)(PIANO_PRODUCT_RUNTIME_PROTOCOL *This,
                                            CONST EFI_DEVICE_PATH_PROTOCOL *Path,
                                            CONST VOID *Options,UINT32 OptionsBytes);
};
#endif
