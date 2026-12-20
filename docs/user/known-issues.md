# 已知问题

按使用中遇到的现象排列，每项写明影响和绕过办法。功能范围见[项目状态](../status.md)。

## 首次分区

引导助手提供 **创建独立分区**，但新平板上的首次分区还没有在设备上验证过。平板上已经有 `sunuefi_esp` 和 `sunuefi_root` 时，直接选择镜像安装即可，不需要重新分区。分区过程中遇到问题，先回到 Android，再按[故障恢复](recovery.md)处理。

**删除并归还 Android 空间** 需要支持早期 init 配置的 SukiSU；其他管理器下按钮会禁用并显示原因。确认删除后，点 **重启完成空间归还**，早期维护会扩大文件系统并继续启动 Android。旧模块已删除分区但容量未增加时，更新模块后使用同一个按钮继续，不要格式化或重复删除。

## UEFI 菜单与 USB

SimpleInit 菜单和 TianoCore 设置页可以显示，用音量键移动、电源键确认。
官方磁吸键盘与触屏已能在 UEFI 菜单和固件设置页中操作；UEFI 触控板及 USB Host 还不能作为
日常输入和外设连接方式使用。UEFI Fastboot 在菜单、固件设置和 Shell 里保持连接。

电脑能识别 UEFI 设备时，可以查询固件：

```sh
fastboot -s SunUEFI-piano getvar product
```

返回 `piano-sunuefi` 说明固件在运行。之后可以用 `oem boot-stable` 启动 Linux，或用 `reboot` 回 Android，见 [UEFI Fastboot](fastboot.md)。电脑看不到设备时，见[故障恢复](recovery.md)。

## 电源和睡眠

* 日常使用挂起，不启用磁盘休眠、混合睡眠和先挂起后休眠。
* 关机偶尔会回到 Android，原因还没查明。
* 原装小米充电器直连时会自动完成快充认证，实际功率随电量和温度调整。高电量时使用 9 V、最高 2.5 A 的降压充电通路，不会持续输入铭牌上的 67 W。游戏耗电超过输入功率时仍会掉电，退出游戏、等待降温可减轻这种情况。

## 显示和图形

* 默认 3200×2136、120 Hz；可切换刷新率和低分辨率源模式。面板传输仍为原生尺寸、10 位，没有其他传输位深选项。
* KDE 桌面可以切换 HDR 和广色域，默认关闭。EDR 是另一项亮度策略，不是 HDR 模式；12 位 FRC 和 8／10／12 位选择尚未提供。
* 部分 GTK 窗口连续缩放时帧率偏低，约每秒提交 30 帧。
* 夜灯使用通用 sRGB 配置，不是原厂校准的颜色。

## 触控笔

Focus Pen Pro 在 120 Hz 下支持定位和压感书写。笔由内核直接上报，GNOME 的原生数位板页提供显示映射与校准，KDE 提供显示映射、两个笔身按钮和压力曲线设置，不需要另装配置程序。使用触控笔时请选择 120 Hz；144 Hz 下仍可能没有笔输入。

如果落笔打出小键盘 `+`，请更新 BlueZ。Debian 运行 `sudo apt update` 后照常升级；Nyarch 和 Arch Denial 的旧系统需要运行一次 `sudo pacman -Syu sunuefi/bluez-sunuefi`，并确认替换 `bluez`。配对数据保留；如果改过 `/etc/bluetooth/` 下的配置，把 pacman 留下的 `.pacsave` 合并回去。新镜像预装修复包，之后照常更新。SteamOS 继续使用 Valve 的 BlueZ。

短按轻捏、长按、双击和笔身滑动的事件映射已保留，但新内核下还没有逐项完成物理操作检查。完整掌压、弱悬停、四边和倾角精度也没有完成对照；绘画时仍可能受到手掌触碰或边缘定位的影响。普通 Focus Pen 的旧版镜像支持悬停、定位、压感和侧键，新内核还缺少普通笔的实机覆盖。KDE 设置已在 SteamOS 完整镜像上检查，按钮动作与压力曲线对书写的影响还没有逐项实测。

## 相机和其他硬件

* 两路手电筒和 V4L2 短闪都已实测出光。普通相机应用还不能自动使用闪光，桌面没有预装常亮开关。
* Linux 不沿用 Android 的指纹。Debian KDE 可以在系统设置录入指纹，并用它解锁 Plasma 锁屏；SDDM 登录仍使用密码。
* 常见 Windows 游戏（如《原神》）若需特定参数，属于游戏和运行库自身的机制，与固件或系统无关。
* Windows / WinPE 是目标，还不能启动。

## 外接存储

* U 盘、移动硬盘和读卡器在 Linux 里可用，FAT32、exFAT 和 NTFS 都支持读写。
* 早期镜像只带 FAT32 支持。插上 exFAT 或 NTFS 介质时设备能识别、分区能看到，但打开会提示 `Filesystem type ... not configured in kernel`，换成包含该支持的镜像即可。不是介质或接口的问题。

## 其他

* 新装系统需要自己通过 NetworkManager 保存 Wi-Fi。
* Recovery 里的独立 SunUEFI 镜像已放弃，见[故障恢复](recovery.md#原厂-recovery)。
* 桌面和硬件功能主要在 CSOT 面板的 `25091RP04C` 上验证。
* `debian-kde` 由 CI 构建，实机上的桌面和硬件功能没有像 GNOME 那样逐项验证。
* SteamOS 是实验版，游戏兼容性因游戏而异，见 [SteamOS](steamos.md)。
