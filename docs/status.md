# 项目状态

本页按功能列出当前状态，包含维护者与贡献者完成的适配。首页的表格是它的简化版；各项的技术细节在 `docs/devel/` 的对应页面中。

## 测试设备

维护者使用小米平板 8 Pro（`piano`，型号 `25091RP04C`，SM8750P，16 GB 内存），原厂系统为 Android 17／HyperOS 4（`OS4.0.6.0.XPYCNXM`），Bootloader 已解锁。Linux 按原厂引导程序传来的标识选择 BOE／CSOT 面板，见[面板选择](devel/hardware/panel-selection.md)。合体 BOOT 支持国行和国际版 Piano。

Linux 使用独立的 `sunuefi_esp`（FAT32 启动分区）和 `sunuefi_root`（ext4 系统分区）。镜像共用 Linux 7.3.11、设备支持包和固件；系统分区首次启动会自动扩展到分区容量。系统和桌面选项见[快速上手](user/getting-started.md#选一个系统)。

## 启动与安装

| 项目 | 状态 |
| --- | --- |
| 合体 BOOT：Android 直通 | 可用。普通开机进入原厂 Android |
| 合体 BOOT：保存 Linux 路线并重启 | 可用。路线在 Android 侧保存，重启后经 UEFI 进入内部磁盘 Linux |
| 标准 EFI 启动 | 默认通过 systemd-boot 启动分离的内核、initramfs 和设备树，也支持标准 UKI。固件处理 EFI 启动项和一次性启动请求，详见[标准 UEFI 启动与存储](devel/release.md#标准-uefi-启动与存储) |
| Linux 返回 Android | 可用。`sunuefi-next-boot android --reboot`，见[Linux 下次启动入口](devel/boot/linux-next-boot.md) |
| 原厂 Recovery | 保留。`reboot recovery` 进入 Mi Recovery。持久 Linux 偏好与 Recovery 同时存在时的行为还没有在设备上试过 |
| 独立 Recovery 安装 | 不可用。ABL 对“Recovery 自带内核”的分支不加载 vendor_boot 和 pvmfw，启动停在 Fastboot；合体 BOOT 走普通启动路径，绕开了这个问题。安装器拒绝 `--recovery` |
| 启动路线管理 | 模块保存 Android／UEFI 路线，普通开机沿用；前置选择页显示约三秒，音量键可临时改选，电源键确认。临时选择不改保存的路线 |
| 合体 BOOT 在线安装 | 模块从当前 BOOT 提取 Android 内核并安装或更新同一份 UEFI 核心；HyperOS 更新后可点击“重新安装引导”。已有核心升级已在设备上完成，所有 OTA 场景尚未覆盖。见[原生 BOOT 重打包](devel/boot/combined-boot.md) |
| 镜像安装 | Android 引导助手可创建独立分区并安装镜像；电脑安装器可更新已有分区。使用方法见[安装指南](user/install-from-artifact.md) |
| Android Root 模块 | 提供可安装 ZIP，包含启动选择、引导检查、重新安装和独立存储管理。SukiSU 安装和 WebUI 可用；删除后的空间归还已通过早期离线 F2FS 扩容完成。新设备首次分区、root 容量调整仍需实机验证，见[引导助手](devel/boot/android-module.md) |

## UEFI

| 项目 | 状态 |
| --- | --- |
| UEFI 存储 | 提供标准 BlockIO 读写和 ESP 文件访问。扫描只读取 GPT，不自动写盘；明确的刷写请求只操作指定目标 |
| 交接与退出 | 启动 Linux 前清理 USB、UFS、时钟与 SMMU，无法确认安全时拒绝交接 |
| 显示 | 合体 BOOT 进入 UEFI 后可显示菜单；延后原厂 ClockDxe 的 CESTA/media 和 DCD 启动初始化，保留继承的显示状态。见[显示定位](devel/boot/uefi-display.md) |
| 菜单 / Setup / Shell | SimpleInit 菜单、TianoCore 设置页面与四倍字号可用，默认中文，安装引导助手后跟随 Android 显示中文或英文，也可在固件设置中更改；音量键移动、电源键确认、双音量键返回可用，见[设置页面](devel/boot/uefi-console.md)；Shell 尚未完成实机验证 |
| Piano 触屏、键盘、USB Host | UEFI 触屏与官方磁吸键盘在菜单和固件设置页中可用；触控板及 USB 主机还需设备操作确认，菜单保留音量键与电源键 |
| [启动 Android](devel/boot/unixnu-and-android-boot.md#从-uefi-菜单启动原厂-android) | 从 UEFI 菜单启动 Android 可能在显示内核日志后自动重启。请在开机最早的选择页按音量上键进入 Android，默认启动路线保留。 |
| 关机充电 | 小米平板 8 Pro 在 USB 供电时从菜单选择关机，会进入原厂充电界面。 |
| [标准化多系统探测](devel/boot/unixnu-and-android-boot.md#标准化多系统运行期探测) | SimpleInit 运行期自动遍历全部可读 ESP 分区，按路径契约识别 Windows（`bootmgfw.efi`）与 macOS（`DarwinBoot.efi`），按 PARTUUID 去重并在链式加载前执行输入/触屏 SMMU/GOP 交接清理；未安装时隐藏，不影响既有 Linux/Android 启动 |
| UEFI Fastboot | 在菜单、固件设置和 Shell 中运行，提供日志、截图、读取、暂存、刷写和重启。已在启动分区验证 raw／sparse 写入与读回。命令见 [UEFI Fastboot](user/fastboot.md) |
| EFI 变量 | 普通非易失变量保存在 `persist/sunuefi/` 的双副本文件中；退出 Boot Services 后不再写 UFS，见[变量保存](devel/boot/uefi-console.md#persist-中的-uefi-变量) |
| 标准 EFI 启动 | 按 UEFI 启动顺序选择系统。已通过 systemd-boot 启动 SteamOS 的独立内核、initramfs 和设备树，也能启动旧 UKI |

## Linux 与硬件

| 项目 | 状态 | 已知问题 |
| --- | --- | --- |
| 显示 | 3200×2136，默认 120 Hz，低分辨率缩放、144 Hz、KDE HDR／广色域切换、十位输出、夜灯、标准 Gamma／Degamma及熄屏恢复 | 12-bit／FRC 和色深选择尚未提供，见[显示位深](devel/hardware/display-depth.md) |
| GPU | Adreno 加速的 GNOME | 已合入 `MSM_PARAM_TIMESTAMP` 唤醒初始化（消除休眠后 1 秒 GMU 卡顿）与 `VM_BIND` 异常退出显存/页固定泄漏修复；部分 GTK 窗口连续缩放约 30 次/秒画面提交，见[窗口缩放](devel/hardware/window-resize.md) |
| 触屏 | 内核直接上报标准多点触控，点按、拖动、长按与手势可用，约 144 Hz | 360 Hz 未实现 |
| 键盘 / 触控板 | 打字、触控板、背光和睡眠恢复可用，背光走 UPower / GNOME | — |
| 触控笔 | Focus Pen Pro 在 120 Hz 下通过内核 evdev 完成定位与压感绘画，GNOME 原生数位板页识别物理 SPI 设备；保留磁吸、笔电量、充满停电和自动重新配对 | 两种笔、手势和掌压的覆盖范围见[笔协议](devel/hardware/pen-protocol.md)与[已知问题](user/known-issues.md#触控笔) |
| Wi-Fi | 可用 | 已合入校准/恢复真断电重启（`WLAN_EN` 100 ms 最小关断时间）、Peach 禁用异步 SBS，并提供国际版 `piano-wlan-region` 板文件选择服务（需在 `/usr/lib/firmware/piano-region-gl/ath12k/PEACH/hw2.0/board.bin` 放置原厂 `bd_p81gl.elf`）；新系统需自行保存网络连接 |
| 蓝牙 | 可用，使用 p81 板级 NVM，已修复连接距离过短；启动时自动读取本机原厂地址 | 原厂地址缺失时提供稳定硬件标识派生方案，见[蓝牙配置](devel/hardware/bluetooth.md) |
| Linux USB 3 | 标准 Type-C 方向和角色切换、5 Gbit/s USB 调试网络 | 首次连接时序继续核对，见[USB Type-C](devel/linux/kernel.md#usb-type-c) |
| 外接存储 | U 盘、移动硬盘、读卡器可用，FAT32／exFAT／NTFS 读写 | — |
| 扬声器 | 四路播放、音量调节和睡眠恢复 | — |
| 麦克风 | 两只侧边麦克风提供 48 kHz 立体声录音 | 普通录音的滤波、压缩和降噪需要[原厂调音拓扑](../linux/bsp/README.md#音频拓扑包) |
| 相机 | 前后预览、录像、自动曝光／对焦／白平衡及首帧恢复，CAMSS/TFE 硬件 ISP | 实现见[相机与闪光灯](devel/hardware/camera-flash.md)，手动接口见[相机控制](devel/hardware/camera-controls.md) |
| 相机隐私灯 | 摄像头工作时实体绿色指示灯亮起，随视频流和前后摄像头切换启停 | — |
| 闪光灯 | 两路灯已实测可通过标准 LED 接口常亮、通过 V4L2 控件短闪 | 普通相机应用还不支持自动闪光，见[实现说明](devel/hardware/camera-flash.md) |
| 传感器 | 自动旋转、光线、距离、罗盘及标准 SensorProxy 接口 | 实现见[传感器](devel/hardware/sensors.md) |
| 自动亮度 | 桌面联动可用，GNOME 策略沿用原厂 lux 阈值与延迟，传感器数据不做修改 | 见[自动亮度](devel/hardware/auto-brightness.md) |
| 夜灯 / 色温 | GNOME 夜灯可用，自动生成内置屏幕的颜色配置 | 通用 sRGB 配置，不是原厂校准 |
| 电源 | 双电池、PD 与小米快充、拓展坞充电和 OTG、UPower、合盖恢复及 RTC／电源键唤醒。用电池时可以挂起；插电时熄屏并继续充电 | 不启用磁盘休眠。见[桌面电源管理与睡眠](devel/hardware/sleep.md)。内核在汇总电池 `battery` 上提供标准 `charge_control_*_threshold` 充电阈值接口（默认上限 100%／关闭），由 UPower／GNOME／KDE 原生接管，尚未实机验证 |
| GNOME 电源模式 | 节能／平衡／性能三档可用，默认平衡，由 TuneD 与 tuned-ppd 提供 | 档位调整 CPU／GPU 上限，不改变待机功耗，见[电源模式](devel/hardware/power-profiles.md) |
| 视频编解码 | ✅ | Iris 硬件加速与 V4L2 编解码可用，提供适配的 FFmpeg 软件包 |
| SteamOS / Proton / FEX | ✅ | 游戏模式和桌面模式正常运行，ARM64 Proton 与 FEX 支持良好（个别游戏需自身参数，与项目本身无关） |
| 指纹 | 旧传输路径完成 Linux 独立录入、保存与认证；自包含 Linux TEE 路径完成初始化及 fprintd 枚举 | 新路径还缺录入、重开模板及匹配／不匹配复测，不沿用旧路径结果；见[指纹实现](devel/hardware/led-ir-fingerprint.md#侧指纹) |
| 红外 / RGB 灯 | 红外通过标准 LIRC 发射可用；RGB 提供标准 LED 接口 | RGB 发光位置未确认 |
| 默认桌面 | 中文界面、拼音输入法、Chromium 浏览器，GNOME 动画开启。GNOME 安装 Fcitx 5 后自动改用 Fcitx 5，kimpanel 候选框支持触摸选词 | — |
| Gunyah 虚拟机 | 内核内置 Gunyah，保留固件 `hypervisor` 设备树节点；`/dev/gunyah` 归 `gunyah` 组（0660），BSP 提供 `gunyah` 组与 `@gunyah` 无上限 `memlock` 权限 | 虚拟机管理程序（如 crosvm）未随本项目打包，尚未实机验证 |
| Waydroid 内核前置 | 内核启用 fscrypt（含内联加密）、旧版 iptables 和 BTF，构建镜像安装 pahole | Waydroid 用户态和 Adreno 830 渲染包未集成，尚未实机验证 |
| Windows / WinPE | 进行中（ACPI 表已就绪） | 已提供 SM8750/piano 完整 ACPI 6.3 表（DSDT/FADT/GTDT/MADT/PPTT/MCFG/IORT/SPCR/DBG2/BGRT）与 WinPE 驱动集成文档，尚待实机启动验证，见[WOA / WinPE 与 ACPI](devel/boot/woa-acpi.md) |

### 系统镜像

CI 提供 Debian GNOME、Debian KDE、Nyarch GNOME、SteamOS、Debian Denial 和 Arch Denial。引导助手模块、启动镜像和临时启动 UEFI 各只有一份；安装时只选一套系统镜像。见[安装指南](user/install-from-artifact.md)。

120 Hz 的默认选择由内核面板驱动提供，不需要登录后切换。BOE／CSOT 按设备标识选择，仍保留面板支持的其他刷新率。
