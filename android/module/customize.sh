#!/system/bin/sh
SKIPMOUNT=true
PROPFILE=false
POSTFSDATA=false
LATESTARTSERVICE=true
unset PIANO_CONFIRMED_UNVERIFIED_BOOTLOADER
if [ -f "$MODPATH/installed-core.json" ]; then
  . "$MODPATH/common.sh"
  [ "$BOOTMODE" = true ] || piano_abort "请在正常启动的 Android 模块管理器中安装。" "Please install from the module manager in a normally booted Android system."
  [ "${ARCH:-}" = arm64 ] || piano_abort "此模块仅支持 ARM64 Android 设备。" "This module requires an ARM64 Android device."
  set_perm "$MODPATH/bin/piano-boot-repack" 0 0 0755
  set_perm "$MODPATH/bin/piano-boot-request" 0 0 0755
  piano_current_identity install || piano_abort "安装已取消，未写入 BOOT。" "Installation cancelled; BOOT was not modified."
  repack="$MODPATH/bin/piano-boot-repack"
  mkdir -p "$MODPATH/.work"
  # BOOT is slot-specific after an OTA. Keep every generated metadata file in
  # a fresh directory because the native writer intentionally uses O_EXCL.
  work=$(mktemp -d "$MODPATH/.work/install.XXXXXX")
  state_output="$work/install-state.json"
  piano_msg "正在检测当前 Android 引导分区…" "Checking current Android BOOT partition..."
  if grep -Eq '"generic_core"[[:space:]]*:[[:space:]]*true' "$MODPATH/installed-core.json"; then
    "$repack" status --boot-device "$bootdev" --active-slot "$slot" --policy "$MODPATH/policy.json" > "$work/status.json" ||
      piano_abort "无法识别当前 BOOT 分区，未写入。" "Could not inspect current BOOT partition; nothing was written."
    if grep -q '"wrapped":true' "$work/status.json"; then
      if "$repack" adopt --boot-device "$bootdev" --active-slot "$slot" --policy "$MODPATH/policy.json"         --state-output "$state_output" > /dev/null 2> "$work/adopt.log"; then
        piano_msg "当前引导已是最新 SunUEFI 核心，已保留现有启动设置。" "Current BOOT already has the matching SunUEFI core; keeping your boot choice."
      elif piano_choose_boot_install; then
        piano_msg "正在更新 SunUEFI 引导核心（保留当前 Android 内核与启动设置）…" "Updating SunUEFI boot core (keeping current Android kernel and boot choice)..."
        # Manual BOOT installations may not have an old module record. The
        # upgrade command validates and reconstructs the actual current carrier
        # and rechecks its full source and device identity before writing.
        "$repack" upgrade --boot-device "$bootdev" --active-slot "$slot" --policy "$MODPATH/policy.json"           --payload-dir "$MODPATH/payload" --state-output "$state_output" --execute > /dev/null ||
          piano_abort "引导更新失败，请查看上方日志。" "Boot update failed; check the log above."
      fi
    elif piano_choose_boot_install; then
      piano_msg "正在写入 SunUEFI 引导（保留当前 Android 内核，默认启动 Android）…" "Installing SunUEFI boot (keeping current Android kernel, defaulting to Android)..."
      "$repack" probe --boot-device "$bootdev" --active-slot "$slot"         --rom-fingerprint "$rom_fingerprint" --boot-fingerprint "$boot_fingerprint"         --policy "$MODPATH/policy.json" --output "$work/current.json" --reject-wrapped > /dev/null ||
        piano_abort "当前 BOOT 格式不受支持，未写入。" "Current BOOT format is unsupported; nothing was written."
      piano_check_bootloader || piano_abort "已取消安装，未写入 BOOT。" "Installation cancelled; BOOT was not modified."
      piano_boot_source_warning "$work/current.json"
      "$repack" repack --boot-device "$bootdev" --active-slot "$slot"         --source-metadata "$work/current.json" --payload-dir "$MODPATH/payload"         --policy "$MODPATH/policy.json" --state-output "$state_output" --confirm-modified-boot --execute > /dev/null ||
        piano_abort "引导写入失败，请查看上方日志。" "Boot installation failed; check the log above."
    fi
  else
    "$repack" adopt --boot-device "$bootdev" --active-slot "$slot"       --policy "$MODPATH/policy.json" --state-output "$state_output" > /dev/null ||
      piano_abort "未找到与本模块匹配的 SunUEFI 引导。" "No matching SunUEFI boot image was found."
  fi
  if [ -f "$state_output" ]; then
    mv -f "$state_output" "$MODPATH/install-state.json" ||
      piano_abort "无法保存安装状态记录，请检查存储空间。" "Could not save installation state record."
  fi
  # Preserve the actual boot preference across module upgrades and later OTA
  # stock-BOOT replacement; the installer never infers it from a stale UI.
  if choice=$("$MODPATH/bin/piano-boot-request" status --device "$bootdev" 2>/dev/null); then
    selected=$(printf '%s' "$choice" | sed -n 's/.*"target":\([0-3]\).*/\1/p')
    case "$selected" in 0) preferred=android ;; 1) preferred=uefi ;; 2) preferred=linux ;; 3) preferred=setup ;; *) piano_abort "启动选择格式无效。" "Invalid boot selection format." ;; esac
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
      piano_msg "已启用重启后自动扩容服务（删除 Linux 分区时可将空间无损归还 Android）。" \
                "Early storage expansion enabled (space can be safely returned to Android on reboot)."
    else
      piano_msg "未能启用重启后自动扩容服务；引导切换与分区创建正常可用，空间归还暂不可用。" \
                "Early storage expansion could not be enabled; boot switching and partition creation still work, but space return is unavailable."
    fi
  fi
  piano_save_language || piano_msg "未能同步系统语言到 UEFI，可稍后在固件设置首页的「显示语言」中切换。" \
                                   "Could not sync system language to UEFI; you can change it later in Firmware Settings."
  ui_print "----------------------------------------"
  ui_print "SunUEFI 引导助手安装完成！"
  ui_print "请重启平板使模块生效，随后在模块管理页点击「打开 WebUI」即可切换系统、管理分区或刷写镜像。"
  ui_print ""
  ui_print "SunUEFI Boot Helper installed!"
  ui_print "Reboot your tablet to activate the module, then tap 'Open WebUI' on the module card to switch OS, manage partitions, or flash images."
  ui_print "----------------------------------------"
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
