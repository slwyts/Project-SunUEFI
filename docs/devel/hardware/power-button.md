# 电源键、合盖与睡眠

## 分工

内核上报电源键 `KEY_POWER` 和保护套开关 `SW_LID`，并负责面板恢复和系统唤醒。发行版的 udev 给按键和开关标记 `power-switch`，logind 读取这些事件。GNOME 会话开启时，电源键动作由 GNOME 设置中的「电源」选项决定；没有桌面接管时使用 logind 的配置。合盖动作也遵循发行版的策略，包括外接显示器和应用阻止挂起的情况。

GNOME 使用 `systemd-hostnamed` 报告的设备类型区分平板和虚拟机。产品保留标准 `CHASSIS=tablet` 设置，不用定制的长按关机菜单或单独的背光控制。

## 默认设置

[标准 dconf 配置](../../../linux/desktops/gnome/overlay/etc/dconf/db/local.d/00-power)设置 2 分钟空闲熄屏、使用电池时 5 分钟自动挂起；外接电源时不自动挂起。Plasma 用自己的 PowerDevil 配置实现相同的空闲行为，插电时合盖关闭显示，短按电源切换显示。键盘背光默认 80%，后续沿用用户保存的亮度。用户可在系统设置里修改这些偏好。

GSD 电源管理器启动时先读取 GNOME 已有的锁屏状态，再配置空闲计时和显示电源。会话已锁屏时保持灭屏；查询失败时保留原显示电源状态，避免重启服务把黑画面背后的背光重新点亮。正常输入仍沿用 GNOME 的唤醒与再次灭屏流程，不增加背光轮询服务。

Debian GNOME 和 KDE 镜像都允许挂起到内存（`mem/deep`）。磁盘休眠、混合睡眠及先挂起后休眠保持禁用。

## 内核适配

- 显示 PLL 保存恢复、双 DSI 关闭顺序和 PHY 运行时时钟由 `patches/linux/7.3/0324-EXTERNAL-drm-msm-dsi-bonded-piano.patch` 处理。DPU 停止顺序由 `patches/linux/7.3/0079-UPSTREAM-drm-msm-dpu-disable-slave-encoder-before-master.patch` 处理。
- [PCIe 唤醒补丁](../../../patches/linux/7.3/0452-LOCAL-pcie-qcom-keep-retained-links-awake.patch)在唤醒链路上保留 PCIe 电源域，避免恢复后 Wi-Fi 的 PCI 配置不可读。
- [SMP2P 睡眠通知](../../../patches/linux/7.3/0411-LOCAL-qcom-smp2p-sleepstate.patch)向原厂固件通知 AP 睡眠状态；它不能单独解决全部 ADSP 恢复问题。
- Q6APM 修正 ADSP 重启时的全局对象生命周期。
- FastRPC 处理睡眠时仍在等待的调用。

设备已完成 RTC 和电源键唤醒。内核在当前充电保护无法跨挂起持续监测时会拒绝挂起。核对完整链路时先拔下充电线，分别测试电源键和合盖进入挂起、开盖或按键唤醒、恢复后锁屏。调试睡眠时以同一启动 ID、恢复错误和触控／网络状态判断结果。

## 从旧镜像升级

安装或更新 `piano-device-config` 会清理旧镜像生成且未修改的助手和配置，并更新未修改的 GNOME 电源默认值，保留用户编辑过或由其他包管理的文件。升级后重启，让系统重新读取 udev、logind 和 GNOME 配置。新装镜像不再包含旧助手。

旧 Debian 镜像可能还屏蔽了普通挂起。用 `systemctl is-enabled sleep.target suspend.target` 查询；如果显示 `masked`，并确认是镜像的默认设置，不是自己禁用的，解除这两项：

```sh
sudo systemctl unmask sleep.target
sudo systemctl unmask suspend.target
```

软件包更新不会解除这两项屏蔽，因为它无法区分旧镜像的默认设置和管理员主动禁用。

## 锁屏后合盖

GNOME Shell 的锁屏界面完全显示并完成淡入后，才会释放睡眠延迟抑制。锁屏动画期间有触摸或按键打断淡入时，锁屏界面已经显示但不会再变成活动状态，之后的挂起会一直等到 logind 的抑制超时（约 5 分钟），期间屏幕保持黑屏，合盖和电源键不起作用。Debian 的 GNOME Shell 51.0 另外在锁屏界面已经显示时不回复 `Lock` 调用；`gnome-settings-daemon` 在合盖时同步调用 `Lock`，因此这时再开盖也不会马上处理。

`patches/gnome-shell/` 中的补丁让 GNOME Shell 在准备睡眠时不播放动画直接完成锁屏，并补完已经开始或被打断的锁屏；51.0 和 51.1 还带上上游 51.2 已有的 `Lock` 回复修复。Debian GNOME 通过 `./build.sh gnome-shell` 构建 `gnome-shell` 和 `gnome-shell-common`，Nyarch 通过 `linux/desktops/gnome/arch/gnome-shell/PKGBUILD` 构建。这些包尚未在设备上验证。
