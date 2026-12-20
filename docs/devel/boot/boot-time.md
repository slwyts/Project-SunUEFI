# Piano Linux 启动时间

## 直启 Linux 的固件耗时

同一台平板从 Android 重启，按保存的 Linux 路线直启，到 systemd-boot
用了 **15.46 秒**。测试时连接 USB 和磁吸键盘，全程不按键、不发送 Fastboot 命令。
总耗时取自 `LoaderTimeInitUSec`，包含[合体 BOOT 选择器](reboot-request.md#当前选择器)
的 3 秒倒计时，不含 Android 关机时间和 systemd-boot 自己的菜单倒计时。

下表记录了三次从 Android 重启的耗时。第一次和第二次使用同一选择器，
第二次和第三次使用相同的 UEFI 核心和 SimpleInit，只有选择器的绘制代码有变化。
三次使用相同的 BootShim。

| 阶段 | 基线 | 优化 UEFI 核心后 | 再减少选择器重绘后 |
| --- | ---: | ---: | ---: |
| 原厂引导程序和选择器 | 11.07 秒 | 11.10 秒 | 10.23 秒 |
| 进入 BootShim 到 SEC 开始检查内存 | 1.89 秒 | 0.12 秒 | 0.12 秒 |
| SEC 读取和检查启动数据 | 2.97 秒 | 1.70 秒 | 1.71 秒 |
| 内存检查结束到 systemd-boot | 4.03 秒 | 3.40 秒 | 3.40 秒 |
| 合计 | 19.96 秒 | 16.32 秒 | 15.46 秒 |

选择器绘制首帧时避开按钮区域，倒计时结束时只擦除控件和文字。在主机上
按相同的按键时序重放，自动直启时的帧缓冲区写入量从 42.57 MiB 降到
30.72 MiB。正常直启、切换系统和按键读取失败等七种场景的画面逐像素一致。

SEC 沿用选择器的画面，省去清零 43 MiB 显示保留区的操作。解析原厂设备树时，
同一个 256 字节缓冲区内的节点名、标记和属性头可以直接读取，跨区时再调用读取
函数。SEC 独立解析两次，对比两次得到的内存布局和 Gunyah 资源。
三次启动都分 6,574 批读取了 419,770 个 32 位字。每次读取仍受异常处理程序保护。
汇编代码在每批结束时写回有效字数，遇到读取异常时丢弃未完成的批次。

固件提前给键盘上电，在等待键盘复位和唤醒时初始化存储。直启时只检查
SimpleInit 的应用头，[打开菜单时再校验完整应用](../uefi-core.md#固件启动流程)。
表中最后一段包含这些工作和等待用户按键的时间。

分段计时需要本次启动的固件日志。`PIANO_COLD_HANDOFF_FD` 和
`PIANO_COLD_OBJECT_TABLES` 分别记录进入 BootShim 和 SEC 开始检查时的计数，
用十六进制的 `counter` 除以十进制的 `frequency` 得到秒数。
`PIANO_COLD_OBJECT_READ` 的 `usecs` 是检查耗时。
`PIANO_PRODUCT_STAGE` 的 `elapsed_ms` 从驻留核心开始记录启动日志时算起，
各行是累计时间。

此前合并内存布局与 Gunyah 资源扫描、[延后连接 USB](../uefi-core.md#usb-fastboot-服务)
后，直启总耗时从 30.53 秒降到 24.32 秒。随后选择器将四次设备树遍历合为一次，
在主机上按相同的按键时序重放时，帧缓冲区写入量从 98.52 MiB 降到 42.57 MiB。
当时两次实机直启分别用了 19.96 秒和 19.89 秒。

## Linux 系统初始化

2026-10-12，修正中文默认语言影响 FAT 挂载的问题后，从 UEFI 菜单选择
Linux 成功进入 GNOME。运行内核 `7.2.9-piano-gnome-gd33a42990baf`，
`systemd-analyze time` 显示 **1.917 秒 kernel + 37.140 秒 userspace = 39.057 秒**，
`graphical.target` 在用户空间开始后的 37.137 秒达到，GDM 服务正常运行。
该数字不含开机选择器与 UEFI，也不是全新 root 首次启动的结果。
这次没有对各项历史优化分别做耗时对照，不能把全部提速归因于 FAT 修正。

2026-10-09 全新 Debian / GNOME root 的首次启动，内核
`7.2.9-piano-gnome-g60fd202096bf`，测得 **37.730 秒 kernel + 68.332 秒
userspace = 106.062 秒**。系统直接从 UFS ext4 启动，没有解压完整 root
归档。中文、Chromium 和默认动画均已在这次首次桌面中使用。

这次四组 SPMI 警告及堆栈的内核时间跨度合计约 9.18 秒，长堆栈
逐行输出到高分辨率 framebuffer 时，每行间隔约 35–55 毫秒。默认构建
已把控制台等级改为 `loglevel=4`：屏幕保留错误和更严重的信息，普通
警告与信息仍可从 dmesg / journal 读取。SPMI 失败本身并未因此修好，
这项变化的提速需要下一版启动对比确认；ramoops 的 console 镜像也会
受控制台等级影响。

首次传感器配置导入约 13.17 秒，后续启动已有配置时会跳过复制。
显示服务约 14.63 秒，并被通用系统初始化延后到内核时间约 81 秒开始；
还需要分别优化设备准备和服务依赖，不能把这些重叠时间直接相加。

2026-10-08 同机正常启动，`7.2.9-piano-gnome-g45bba6e91e6c` 到
`7.2.9-piano-gnome-ga8c9650eb320` 加 CPUCP builtin 后，
`systemd-analyze` 总时间由 **127.098 秒降至 106.091 秒**。两次均使用
UFS ext4 根分区，initramfs 不解压 root tar。

| 时间 | 45b | a8 + CPUCP builtin |
| --- | ---: | ---: |
| kernel，包含 initramfs | 52.486 s | 45.667 s |
| userspace | 74.611 s | 60.423 s |
| 总时间 | 127.098 s | 106.091 s |
| `basic.target`，PID1 之后 | 48.395 s | 35.155 s |
| `piano-display.service` 自身 | 15.796 s | 14.802 s |

CPUCP 是 SM8750 SCMI mailbox 的供应驱动。默认构建现在合入
`linux/configs/piano-cpucp-early.config` 的 `CONFIG_QCOM_CPUCP_MBOX=y`，
使其在 `core_initcall` 注册；SCMI 协议、mailbox transport 和 cpufreq 也为
builtin。磁盘 initramfs 的模块依赖处理同时接受 module 与 builtin。

a8 的原始 journal 字段确认 SCMI bus 在 **1.405523 秒**注册，协议在
**15.649120 秒**成功通信，早于 PID1 的 45.667 秒。之前文本中的
54.500442/54.521800 秒是 journal 的 `__MONOTONIC_TIMESTAMP`，即 journald
接收这些 kmsg 的时间；内核时间保存在 `_SOURCE_BOOTTIME_TIMESTAMP`
及兼容的 `_SOURCE_MONOTONIC_TIMESTAMP`。不能据 `journalctl -o short-monotonic`
的接收时间推断 builtin 驱动仍在 PID1 之后才 ready。systemd v257 的
[kmsg 输入源码](https://github.com/systemd/systemd/blob/v257.9/src/journal/journald-kmsg.c#L236-L244)
保留两个 source 字段，
[显示源码](https://github.com/systemd/systemd/blob/v257.9/src/shared/logs-show.c#L452-L485)
因 BOOTTIME 与 MONOTONIC 的区别选择 journal entry 的时间。

这次总时间缩短 21.007 秒，同时包含 a8 的其它内核改动，不是单独切换 CPUCP
的对照。没有采样早期 CPU 频率，也没有完整的 45b 首阶段日志，不能把
全部耗时或改善归给一项。45b 显示服务没有消耗 150 秒 DSI 等待；
`dev-sda36.device` 的 28.823 秒是后续 udev/systemd 就绪时间，不能当作
UFS 根分区发现耗时。后续定位应使用原始 source 时间，并保留必需的驱动初始化。

私人原始记录位于 `内部记录目录 的
`a8-cold-state.txt`、`a8-scmi-source-times.json`；45b 时间线及这次更正位于
`内部记录目录

完整SMMU/UFS路由及上下文转储默认关闭。需要定位DMA时，在内核命令行显式加入 `piano.boot-dma-log=1`，initramfs仍会在原来的加载阶段只读转储；这不是新的启动profile，也不改变DMA映射、模块加载失败处理或根分区选择。恢复a8的日志显示该转储发生在早期启动并逐行写入console/kmsg；下一份默认initramfs不再为正常启动执行这些诊断读取。尚未测量这项变化带来的耗时差，不把全部慢启动归因于它。

内核编译现改用固定的构建专用checkout，准备器仍保留每版不可变snapshot。之前每次更换带tree摘要的源码绝对路径，会改变所有对象的编译命令和依赖时间，即使只改少量文件也近乎整树重编。固定checkout在持有源/O/产物锁后按正常Git切换提交，manifest记录commit/tree及两份源码路径；runtime headers_install也使用同一compiler路径，不修改Kbuild的.cmd或依赖检查。现有已完成bde3 runtime身份仍可读取且完全一致；首次迁入新路径仍需整编，后续增量耗时尚未实测。
