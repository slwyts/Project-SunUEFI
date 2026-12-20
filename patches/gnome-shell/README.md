# GNOME Shell 锁屏与睡眠适配

`0002-screenshield-lock-before-sleep.patch` 让锁屏界面在准备睡眠时不播放动画直接完成，并补完已经开始或被打断的锁屏，避免挂起等待 logind 的抑制超时。`51.0/0001-shell-dbus-lock-reply-when-shown.patch` 回移上游 51.2 的修复，锁屏界面已经显示时立即回复 `Lock`。

- Debian sid 的 GNOME Shell 51.0：`51.0/series.json`，由 `./build.sh gnome-shell --sysroot <sid ARM64 sysroot>` 构建。
- Arch 的 GNOME Shell 51.2 已包含 `Lock` 回复修复，只应用睡眠锁屏补丁：`51.2/series.json`，由 Nyarch 构建流程使用。

两项补丁已对 Debian 51.0-4（含 Debian 补丁）和上游 51.2 源码做 `patch --dry-run` 和应用检查，修改后的 JS 通过 `node --check`。尚未构建软件包，也未在设备上验证。
