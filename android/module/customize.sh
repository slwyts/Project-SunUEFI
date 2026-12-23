#!/system/bin/sh
SKIPMOUNT=true
PROPFILE=false
POSTFSDATA=false
LATESTARTSERVICE=true
unset PIANO_CONFIRMED_UNVERIFIED_BOOTLOADER
if [ -f "$MODPATH/installed-core.json" ]; then
  [ "$BOOTMODE" = true ] || abort "请在正常启动的 Android 模块管理器中安装。"
  [ "${ARCH:-}" = arm64 ] || abort "此模块需要 ARM64 Android。"
  set_perm "$MODPATH/bin/piano-boot-repack" 0 0 0755
  set_perm "$MODPATH/bin/piano-boot-request" 0 0 0755
  . "$MODPATH/common.sh"
  piano_current_identity install || abort "安装已退出，尚未写入 BOOT。"
  repack="$MODPATH/bin/piano-boot-repack"
  mkdir -p "$MODPATH/.work"
  # BOOT is slot-specific after an OTA. Keep every generated metadata file in
  # a fresh directory because the native writer intentionally uses O_EXCL.
  work=$(mktemp -d "$MODPATH/.work/install.XXXXXX")
  state_output="$work/install-state.json"
  ui_print "正在识别当前 Android 引导。"
  if grep -Eq '"generic_core"[[:space:]]*:[[:space:]]*true' "$MODPATH/installed-core.json"; then
    "$repack" status --boot-device "$bootdev" --active-slot "$slot" --policy "$MODPATH/policy.json" > "$work/status.json" ||
      abort "无法识别当前 BOOT，尚未写入。"
    if grep -q '"wrapped":true' "$work/status.json"; then
      if "$repack" adopt --boot-device "$bootdev" --active-slot "$slot" --policy "$MODPATH/policy.json"         --state-output "$state_output" > /dev/null 2> "$work/adopt.log"; then
        ui_print "当前引导已是相同核心，保留现有启动选择。"
      elif piano_choose_boot_install; then
        ui_print "正在更新 SunUEFI，保留当前 Android 内核和启动选择。"
        # Manual BOOT installations may not have an old module record. The
        # upgrade command validates and reconstructs the actual current carrier
        # and rechecks its full source and device identity before writing.
        "$repack" upgrade --boot-device "$bootdev" --active-slot "$slot" --policy "$MODPATH/policy.json"           --payload-dir "$MODPATH/payload" --state-output "$state_output" --execute > /dev/null ||
          abort "引导更新未完成，请查看上面的原因。"
      fi
    elif piano_choose_boot_install; then
      ui_print "正在安装开机选择器，保留当前 Android 内核，默认进入 Android。"
      "$repack" probe --boot-device "$bootdev" --active-slot "$slot"         --rom-fingerprint "$rom_fingerprint" --boot-fingerprint "$boot_fingerprint"         --policy "$MODPATH/policy.json" --output "$work/current.json" --reject-wrapped > /dev/null ||
        abort "当前 BOOT 格式不受支持，尚未写入。"
      piano_check_bootloader || abort "已取消安装，尚未写入 BOOT。"
      piano_boot_source_warning "$work/current.json"
      "$repack" repack --boot-device "$bootdev" --active-slot "$slot"         --source-metadata "$work/current.json" --payload-dir "$MODPATH/payload"         --policy "$MODPATH/policy.json" --state-output "$state_output" --confirm-modified-boot --execute > /dev/null ||
        abort "引导安装未完成，请查看上面的原因。"
    fi
  else
    "$repack" adopt --boot-device "$bootdev" --active-slot "$slot"       --policy "$MODPATH/policy.json" --state-output "$state_output" > /dev/null ||
      abort "没有找到与模块匹配的 SunUEFI 引导。"
  fi
  if [ -f "$state_output" ]; then
    mv -f "$state_output" "$MODPATH/install-state.json" ||
      abort "无法保存安装记录，请查看本次安装日志。"
  fi
  # Preserve the actual boot preference across module upgrades and later OTA
  # stock-BOOT replacement; the installer never infers it from a stale UI.
  if choice=$("$MODPATH/bin/piano-boot-request" status --device "$bootdev" 2>/dev/null); then
    selected=$(printf '%s' "$choice" | sed -n 's/.*"target":\([0-3]\).*/\1/p')
    case "$selected" in 0) preferred=android ;; 1) preferred=uefi ;; 2) preferred=linux ;; 3) preferred=setup ;; *) abort "启动选择格式无效。" ;; esac
    printf '%s\n' "$preferred" > "$MODPATH/.preferred-target"
  fi
  rm -f "$work/current.json" "$work/status.json" "$work/adopt.log"
  rmdir "$work"
  set_perm_recursive "$MODPATH" 0 0 0755 0644
  set_perm "$MODPATH/bin/piano-boot-repack" 0 0 0755
  set_perm "$MODPATH/bin/piano-boot-request" 0 0 0755
  for binary in "$MODPATH"/bin/*; do set_perm "$binary" 0 0 0755; done
  set_perm "$MODPATH/service.sh" 0 0 0755
  set_perm "$MODPATH/action.sh" 0 0 0755
  set_perm "$MODPATH/manager.sh" 0 0 0755
  if [ -x /data/adb/ksud ] && /data/adb/ksud initrc --help >/dev/null 2>&1; then
    if "$MODPATH/bin/piano-resize-f2fs" install-early --execute > /dev/null &&
       /data/adb/ksud initrc refresh; then
      ui_print "早期存储维护已安装，空间归还会在重启时完成。"
    else
      ui_print "早期存储维护未能安装；其他引导功能可继续使用，空间归还暂不可用。"
    fi
  fi
  piano_save_language || ui_print "未能保存固件界面语言，可在固件设置首页的“显示语言”中更改。"
  ui_print "引导助手已安装。打开模块页面即可选择启动目标。"
  return 0
fi
ui_print "SunUEFI: current-ROM BOOT installation"
[ "$BOOTMODE" = true ] || abort "Install from the module manager in a normally booted Android ROM."
[ "${ARCH:-}" = arm64 ] || abort "This module requires ARM64 Android."
. "$MODPATH/common.sh"
[ -f "$MODPATH/module-policy.sh" ] || abort "Source scaffold: no validated module policy."
. "$MODPATH/module-policy.sh"
[ -f "$MODPATH/bin/piano-boot-repack" ] || abort "The validated repacker is missing."
set_perm "$MODPATH/bin/piano-boot-repack" 0 0 0755
piano_check_payload || abort "Module is not ready; no partition was written."
piano_current_identity install || abort "安装已退出，尚未写入 BOOT。"
state=$(piano_partition_state /dev/block/by-name) || abort "Only one SunUEFI partition exists; review the layout manually."
if [ "$state" = existing ]; then
  ui_print "sunuefi_esp and sunuefi_root exist; skipping all resize/partition operations."
else
  ui_print "No existing Linux ESP/root pair. Android and the UEFI menu remain available."
fi
ui_print "Partitions and userdata are left unchanged. Linux requires an existing installation."
work="$MODPATH/.work"
mkdir -p "$work" || abort "Cannot create temporary metadata directory."
repack="$MODPATH/bin/piano-boot-repack"
# probe stores bounded reconstruction metadata, never a full stock partition copy.
"$repack" probe --boot-device "$bootdev" --active-slot "$slot" \
  --rom-fingerprint "$rom_fingerprint" --boot-fingerprint "$boot_fingerprint" \
  --policy "$MODPATH/policy.json" --output "$work/current.json" --reject-wrapped ||
  abort "Current BOOT is unsupported or already wrapped. No write occurred."
ui_print "Install on the currently running slot $slot? Volume Up confirms; Volume Down cancels."
key=$(piano_read_key) || abort "No confirmation; no write occurred."
[ "$key" = up ] || abort "Cancelled; no write occurred."
piano_check_bootloader || abort "已取消安装，尚未写入 BOOT。"
piano_boot_source_warning "$work/current.json"
# The native tool must re-read slot/fingerprints/source hash immediately before its guarded write.
"$repack" repack --boot-device "$bootdev" --active-slot "$slot" \
  --source-metadata "$work/current.json" --payload-dir "$MODPATH/payload" \
  --policy "$MODPATH/policy.json" --state-output "$MODPATH/install-state.json" --require-ready --confirm-modified-boot --execute ||
  abort "Repack/write failed. Read the native tool's result before rebooting."
rm -rf "$work"
set_perm_recursive "$MODPATH" 0 0 0755 0644
set_perm "$MODPATH/bin/piano-boot-repack" 0 0 0755
set_perm "$MODPATH/action.sh" 0 0 0755
set_perm "$MODPATH/uninstall.sh" 0 0 0755
ui_print "Active BOOT was read back by the native tool. Reboot to test the early selector."
ui_print "Normal reboot and reboot recovery retain Android and stock Recovery. UEFI needs a separate verified request."
ui_print "After an OTA, boot the new Android ROM normally and reinstall; this module does not patch inactive slots."
