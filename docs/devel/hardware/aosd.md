# Piano 的 AOSD 与整机低功耗

Piano 在 Linux 下可以完成电池供电时的挂起、RTC 与电源键唤醒。在已测内核中，CX 电源域（CXSD）和内存（DDR）的低功耗驻留可以覆盖几乎整个挂起窗口。原厂 HyperOS 在同一台平板上还会进入 AOSD。Linux 已执行常开处理器（AOP）的深等待指令，硬件 AOSD 计数仍为零。接下来要确定 AOP 发出 SoC 睡眠请求后，哪些软硬件条件仍未满足，以及它们是否共同阻止 AOSD。本文保留调查结论和支持这些结论的对照，产品的日常行为见[桌面电源管理与睡眠](sleep.md)。

## 调查与维护原则

把 AOSD 作为组合问题推进。供电、时钟、互联、外设和固件握手可能各有缺陷。逐项核对原厂量产行为和主线实现，修复每个有源码或实机证据表明应当修复的问题。每项改动按它修正的行为和相关回归来验收，单项对照的 AOSD 增量为零时也保留已验证的修复。后续试验从累计修复的基线出发。整组改动以产品配置下可重复进入 AOSD 并正常恢复为验收目标。

区分已证实的缺陷、待验证的候选和已排除的假设。一项原厂差异需要说明它在 Piano 上改变了什么，以及怎样验证改动生效。已修复的条目链接到实现，记录在哪个配置下验证了局部行为，以及同一个窗口内的 AOSD 结果。待验证或已排除的条目写清缺失的证据或重新打开调查的条件。

本页随调查实时更新。每次测试前必须回顾相关条目，先核对已有结论和复测条件。取得新证据、确认修复或排除假设后，先在对应条目更新结论、适用条件、证据和下一步，再开展下一项测试。新证据推翻旧结论时直接修订正文。正文始终按问题组织，原始日志和逐轮过程留在采集归档。

## 执行测试前

1. 每次发起 AOSD 测试，先回顾本页的[实机基线](#实机基线)、相关子系统和[取证能力](#取证能力)。写清要区分的两种结果、沿用哪个有效基线、这次改变什么、哪个读数能确认改动确实生效。相同条件下已有答案时，复用已有证据。需要确认可重复性时使用开／关／再开或等价对照。
2. 测试输入记录内核和补丁来源、实际引导的设备树（DTB）、固件、启用的外设、供电、挂起入口与启动 ID。拔线、设定同一 RTC 窗口、留出已知可用的回退入口。跨系统对照分别保存亮屏状态、无线配置、RTC 唤醒和真实驻留，避免把入口或负载差异归给某一驱动。
3. 保存挂起前后 APSS、CXSD、DDR、AOSD 的次数、进入／退出 tick 和累计驻留。同步记录预定闹钟、首个唤醒 IRQ、挂起成功／失败计数、PM 阶段、软件票和应答。RTC 正常返回且 CXSD 和 DDR 覆盖预定窗口的样本，可以用于比较 AOSD。提前返回、黑屏、重启或只有旧转储时，先用启动 ID 和阶段标记确认发生了什么。
4. 取回数据后，按[调查与维护原则](#调查与维护原则)更新对应条目。补充能复核的数值、来源和重测条件，随后清理临时实验模块与启动项。

## 实机基线

原厂对照为全球版 `OS3.0.304.0.WPYMIXM`，GKI 内核 `6.6.118-android15-8-ge56cf6b09cca-ab15511674-4k`。原厂运行设备树、官方 OTA 合并设备树和公开源码各有用途。比较驱动机制时使用[小米公开内核](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/tree/45fb9bd6ae5ba2942fc1d53e4b6b46ef76992f71)与[小米公开设备树](https://github.com/MiCode/kernel_devicetree/tree/7333e86a6e64060ba1c9e93678fc75b5f591c3aa)。量产模块和配置来自[对应官方 OTA](https://bn.d.miui.com/OS3.0.304.0.WPYMIXM/piano_global-ota_full-OS3.0.304.0.WPYMIXM-user-16.0-105ba11d98.zip)。

下表中的秒数是计数器累计时间的前后差值。原厂允许／阻止对照在同一次启动、电池供电、关闭 Wi-Fi 和蓝牙的条件下按 RTC 唤醒，三个窗口的 SS3 次数均增加一。Linux 测试使用 Linux 7.3.3，表中区分旧 55／56 代、发布补丁和另加诊断改动的实验镜像。

| 对照 | APSS | CXSD／DDR | AOSD | 说明 |
| --- | ---: | ---: | ---: | --- |
| 原厂允许／阻止／再允许 | — | 三窗接近 12.64／12.64／12.54 s | 190／0／189 次，12.267／0／12.169 s | 实际挂起 12.648／12.641／12.545 s。仅改变 AOSS 软件许可。 |
| 原厂 45 秒正反对照 | — | 两窗均超过 45.75 s | 687／0 次，44.431／0 s | 延长窗口后仍能复现 AOSS 许可差异。 |
| 原厂自然待机，约 136 s | — | 73.722／73.889 s | 3598 次，69.799 s | 107 次挂起成功、14 次失败，WLAN WAKE MSI 增加 108 次，GPIO104 与 RTC 计数未变。 |
| 第 55 代，RTC | 有驻留 | 0／0 s | 0 | `deep` 和 `s2idle` 均可唤醒。PCIe 和 USB HS PHY 有 L2 告警。 |
| 功耗补丁 `fa0e653e`，45 s RTC／电源键／180 s RTC | 有驻留 | 两项各约 39.12／11.78／179.25 s | 均为 0 | 三轮同一启动，Wi-Fi 和 IPCR 恢复，无两类 L2 告警。180 秒窗口的 4501 个 PM 回调均返回 0。 |
| 保留功耗补丁，加入 UFS lane clock 修复 | 180.233 s | 180.223／180.226 s | 0 | 无线关闭的电池 RTC 窗口，已发出原厂验证有效的 AOSS 允许请求。 |
| SMMU 内建及 MDSS 软件关断 | 58.310 s | 58.303／58.305 s | 0 | 第二次 RTC 约 60 s，IRQ 239。软件关闭显示电源域后读到 `DOWN_COMPLETE`，Wi-Fi 恢复。 |
| 合批诊断镜像，`s2idle` RTC | 59.479 s | 59.217／59.221 s | 0 | CPU 低功耗跟踪中的 SS3 调用覆盖约 59.24 s。 |
| 合批诊断镜像，`deep` RTC，CDSP 运行 | 59.395723 s | 59.382737／59.386680 s | 0 | RTC IRQ 234。无扫描输出、Wi-Fi 开启、蓝牙禁用，SoCCP 为 D3，UFS 为 SLEEP/Hibern8 目标。 |
| 同一合批内核，只修正 VideoCC 三路时钟，`deep` RTC | 60.025889 s | 60.013023／60.016965 s | 0 | RTC IRQ 228。保留 CDSP 与 WLAN，挂起前后父时钟及速率正确。恢复后 UFS 直读校验通过。 |
| 同一镜像和 DTB，停 CDSP | 59.429145 s | 0／0 s | 0 | RTC IRQ 228。QMP 返回成功，CDSP 确认离线。自动检查因缺 CXSD／DDR 返回 1，清理时 CDSP 恢复运行。 |
| 第 56 代，只令 RPMh 电源域同步 | 有驻留 | 0／0 s | 0 | 45 s RTC IRQ 233。入口前 22.317 ms，AP 的 CX 票降至 0 并得到应答，旧 L2 告警仍出现。 |

合批实验对照使用的 DTB SHA-256 为 `126c02733f402ffb22e03bca9ad3d9f9183dd13a199e68c7716038a188605a63`。它停用了 GPU/GMU，使用无扫描输出的显示配置，并启用独立 SoCCP 诊断。两轮 CDSP 对照均有 CESTA mode 2 应答，显示电源域读值一致，应用处理器（AP）的 CX、XO 和 RF ACTIVE 零票得到应答。恢复后 SoCCP 的首次读数分别为 `0x1` 与 `0x8`。只停 CDSP 的一次对照尚未区分 CDSP、SoCCP 联动和启动间差异，此后以 CDSP 运行的镜像作为 AOSD 对照基线。

## 已确定的故障范围

### 挂起入口和统计口径

Linux 的 `mem/deep` 调用 PSCI `SYSTEM_SUSPEND`。原厂使用 `s2idle`，经分层 CPU 空闲域进入 `CPU_SUSPEND`，两边设备树中的 C4、CL5、SS3 参数一致，SS3 为 `0x0200c354`。Linux 已在两种入口下取得同一 RTC 窗口内的 CXSD 和 DDR 驻留。早期将 CPU 数量限制到 6、让另一 CPU 簇保持关闭时，APPS RSC 仍绑定，45 秒 `s2idle` 的 CXSD 和 DDR 均约 44.16 s，AOSD 仍零。CPU 数量、挂起入口或单独增加 SS3 时长的对照已覆盖。量产 governor、BSP 钩子、QoS 与可信固件策略有后续比对价值，需要先找到影响同一窗口的具体行为。 [原厂内核](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/tree/45fb9bd6ae5ba2942fc1d53e4b6b46ef76992f71) · [Linux PSCI 空闲驱动](https://github.com/torvalds/linux/blob/master/drivers/cpuidle/cpuidle-psci.c)

两边的 AOSD、CXSD、DDR 公开统计来自同一块 AOP 消息 RAM `0x0c3f0000`，表项偏移 `0x48/0x68/0x88`。APSS 处理器统计另从共享内存读取。原厂阳性转储中 AOP 读回的硬件计数和最后进入、退出 tick 与公开 AOSD 字段相同。Linux 有效阴性中两者也均为零。每个 AOP 深等待返回可覆盖多次硬件 AOSD。原厂还保留一个约 3.8 ms 的 DDR 窗，AOP 进入深等待又返回，硬件计数没有增加。 [主线统计驱动](https://github.com/torvalds/linux/blob/master/drivers/soc/qcom/qcom_stats.c) · [项目发布 DTB 的统计节点处理](../../../tools/package_release.py)

### 从 AOSS 软件许可到硬件睡眠

在原厂，向常开子系统（AOSS）发出的 QMP 软件阻止请求能使 AOSD 为零，同时保留 SS3、CXSD 与 DDR。阻止对照的当前 DDR 窗没有深等待返回，环里最后一条来自旧窗。Linux 发过有效允许报文 `{class: aoss_slp, res: sleep, val: enable}`，仍为零。项目已收录 `prevent_aoss_sleep` 调试接口修复。真值发送 `val: disable`，假值发送 `val: enable`，并保留独立的 `res: sleep` 字段。原厂正反窗口已验证这两个报文的作用，修复后的 ARM64 驱动已编译。Linux 下一批实机单独核对 debugfs 发出的报文和应答。普通挂起流程不经过此接口。 [AOSS debugfs 修复](../../../patches/linux/7.3/0494-LOCAL-soc-qcom-aoss-fix-prevent-sleep-debugfs.patch)

同一台平板从 Android 和 Linux 读取的量产 `aop` 与 `aop_config` 哈希分别相同。固件在选择深等待前检查 `/sleep/aoss`、CX 的目标、过程、聚合和求解档位、策略位、AOP 自己的 RPMh 主动命令槽，以及最早定时器截止时间。CX 的四个档位必须低于最低工作档索引 2，截止时间须至少距当前 28,800 个 19.2 MHz tick（1.5 ms）。在已进入 CXSD 的 Linux 窗口里，固件已执行撤销 CX 过渡票的回调。Linux 累计配置的新转储在 59.149748 s DDR 驻留中保留 4 次同窗深等待返回，截止时间均为 `UINT64_MAX`。另一套 IOMMU 内建镜像关闭 Wi-Fi 与蓝牙后，新转储也保留了 59.825158 s DDR 内的 5 次深等待，截止时间同样为 `UINT64_MAX`。两个镜像的硬件 AOSD 计数均未增加。到达这一阶段后，优先检查硬件握手。

| 取样 | 原厂阳性 | Linux 累计配置 | 能判断的内容 |
| --- | --- | --- | --- |
| 资源状态协调器（RSC）单元 1，相对 DDR 进入 | +524.531 µs | +524.583 µs | 同一早期阶段，只差 1 tick。按旧 Qualcomm 同类 IP 的事件含义，已走到最初的 PDC shutdown ACK 之后。Sun 的具体信号连线需要单独确认。 |
| 电源域控制器（PDC）单元 0 和 2 | +585.573 µs | +585.625 µs | 两侧早期锁存时间对齐。 |
| PDC 单元 5–8 | 随当窗更新 | 零 | 原厂最早的后段标记在硬件 AOSD 进入之后 30.521–61.667 µs。用于判断两边何时已经分流。 |
| PDC 返回时的掩码 | 13 个阳性与 1 个自然阴性均为 `0x5212` | 9 个阴性均为 `0x5212` | 返回掩码相同。PCIe 位在 2 个原厂阳性和 9 个 Linux 阴性中仍低，显示位也可随 CESTA 变化。 |
| 恢复后的 PDC 执行位置 | `PC=0x112`、`BUSY=0` | 相同 | 固件可从正常返回或显式分支达到该地址。需要在硬件决定进入 AOSD 时记录 PC、等待向量或应答。 |

原厂固件镜像还包含独立的 PDC 置位和等待动作、硬件定时配置以及多组隐藏命令槽。现有转储已看到深等待前后的边界，尚缺与原厂阳性同相位的 SoC sleep 请求、确认和有效硬件票。旧诊断转储中原厂 `PDC_GLOB` 累计为 65／84／66，Linux 为零。原厂主动阻止样本也有非零历史累积，已对齐的当前 DDR 窗均未保留该软件处理事件。它提供了进一步检查启动或平台状态的线索。量产 Sun 固件在深 WFI 前置位 AOP `0x00080004` 的 bit 2，并在返回后清除。旧 Qualcomm 寄存器资料将该位命名为 `CHIP_SLEEP_UPON_WFI`。PDC 是另一条信号路径。旧 Qualcomm 微码中名为 `soc_sleep_req` 和 `soc_sleep_unlock` 的序列发出并确认退出 SoC 睡眠，清除请求才允许再进入。Sun 的固定连线和信号极性仍需用原厂正反对照校准。采集时应分别记录 AOP 的睡眠入口、PDC 的状态和硬件的进入确认。 [旧 Qualcomm PDC 微码](https://github.com/Rivko/android-firmware-qti-sdm670/blob/20bb8ae36c93fc16bbadda0e0a83f930c0c8a271/aop_proc/core/power/pdc/seq/cfg/670/aop/pdc_seq_cfg.c#L96-L118)

## 子系统对照

### 电源域、互联与时钟

应用处理器的资源控制器（APPS RSC）在两系统都使用 DRV2。命令序列槽（TCS）基址偏移为 `0xd00`，间距 `0x2a0`，普通 ACTIVE／SLEEP／WAKE／CONTROL 槽数为 3／2／2／0，并挂到 SS3 域。原厂还有 FAST PATH 槽、次级 channel 和不同的 solver／缓存下发入口。对比实际命令时，应保留 PRE_OFF、槽和命令索引、应答、同一虚拟时钟域（VCD）的最后 COMMIT 以及其他处理器的聚合。 [原厂 RPMh RSC](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/45fb9bd6ae5ba2942fc1d53e4b6b46ef76992f71/drivers/soc/qcom/rpmh-rsc.c) · [主线 RPMh RSC](https://github.com/torvalds/linux/blob/master/drivers/soc/qcom/rpmh-rsc.c)

| 调查项 | 已测结论 | 值得再测的条件 |
| --- | --- | --- |
| `rpmhpd-hold-ml`、GPU/GMU | 旧第 56 代中，占位消费者延迟整个 RPMh 电源域供应者的同步。单独同步能降低 AP CX ACTIVE 请求，CXSD/DDR 仍零。产品 DT 已停用占位节点。隔离 GPU/GMU 可使 GCC/GPUCC 同步，在有效 DDR 窗内 AOSD 仍零。 | 结合实际引导 DT 和设备链接，沿仍保持开启的具体电源域查到请求的驱动。 |
| GCC 的 CX 父域与启动资源回收 | 给 GCC 加 CX 父域后，实验镜像 DDR 仍约 59 s，CXSD 降为零。同时撤 `clk_ignore_unused` 和 `pd_ignore_unused` 的启动试验出现 MDSS／CAMSS 依赖超时，未到 RTC。 | 从单个未释放资源和对应驱动的运行时 PM 顺序入手。 |
| QUP2、XO/RF 和 LPASS | Piano 的 QUP2 常驻票修复已收录。RTC 对照中，最后的 ACTIVE 命令由 `0x60004001` 降至原厂 `0x40000000`，60 和 120 秒均完成唤醒，AOSD 仍为零。合批入口 XO/RF 均报 ACTIVE 0 ACK，睡眠／唤醒缓存为零。600 秒同内核和 DT 的 VA 实验撤掉保底时钟票后，CXSD/DDR 由零升至约 599 s，AOSD 仍为零。项目音频挂起后 VA/LPI 和三个 LPASS 时钟准备引用均可释放，扬声器和麦克风可恢复。 | 核对其他入口和共享时钟的剩余投票，从未回到零的准备引用定位。 |
| DDR/LLCC 的静态票和动态调节 | 已写入原厂同值的 MC4、SH5、SH1 sleep/wake 票并确认在实际 TCS 槽中，AOSD 仍为零。SH0 与 SH1 的 COMMIT 组合、FAST PATH 及动态 DCVS 未对齐。原厂三个许可对照的 64 个 LLC SCID 字段按量产 SMEM 布局读取均不变。MC 与 SHUB 的两条历史在恢复约 57–83 ms 即可能被覆盖。 | 取得窗口内的实际动态命令、COMMIT、聚合和请求方。 |
| CN0、SN0、MX、ALC | 原厂和 Linux 的 CN0 节点相同，已测 WAKE `0x60000001` 对 `0x60004001`，SLEEP 一致。SN0 同窗编码相同。原厂五窗入口最后见 CX=0、MX=1、XO=0，Linux 有效窗 AP CX/XO 已可退零，MX 证据不足。Command DB 有 ALC，已有 AP 跟踪未见同窗写入。 | Piano 的 CN0 实验补丁已用目标 ARM64 配置编译。需在下一批整体构建中核对 WAKE 的 X=0、Y=1，保留随真实请求变化的 SLEEP 投票，检查配置总线及外设恢复。MX、ALC 需要同窗有效档位及发起者，避免照搬其他 SoC 的值。 |
| VideoCC、Iris | 已合入 Iris 三路互联和运行时撤票。合批驱动的睡眠时钟源需要 32 kHz 输入，AHB 和 XO 时钟源需要仅 ACTIVE 的 XO。旧 DTB 只列板载 XO 与 GCC AHB。单属性 DTB 修正已在同一内核上验证。三路时钟的父时钟和速率在 RTC 挂起前后均正确，CXSD 与 DDR 约 60 s，AOSD 为零。 | 用 GPU 启用的产品配置检查 Iris 硬解、停流、挂起恢复和二次开流。 |

音频、视频和 UFS 的产品实现分别见 [VA 资源释放](../../../patches/linux/7.3/0333-LOCAL-asoc-va-release-managed-resources.patch) · [Iris 配置互联](../../../patches/linux/7.3/0465-LOCAL-media-iris-restore-configuration-interconnect-vote.patch) · [UFS lane clock 修复](../../../patches/linux/7.3/0050-UPSTREAM-scsi-ufs-qcom-enable-only-lane-clocks.patch)。

CN0 在原厂和 Linux 都由相同的 44 个节点汇总，keepalive 掩码均为 1。差异来自 Linux 的 masked keepalive 同时置 X 和 Y，原厂只置 Y。实机合批基线的系统挂起 WAKE 为 `0x60004001`，SLEEP 为 `0x40000000`。候选仅在 `xiaomi,piano` 注册 SM8750 互联驱动前，为 CN0 启用原厂的 Y 位策略。目标配置的 33 个相关 ARM64 对象已编译，使用原函数比较了 24576 种负载与掩码组合。AOSD 驻留和配置总线恢复仍需实机对照。 [主线 BCM voter](https://raw.githubusercontent.com/torvalds/linux/master/drivers/interconnect/qcom/bcm-voter.c) · [Piano QUP2 修复](../../../patches/linux/7.3/0493-LOCAL-interconnect-qcom-sm8750-drop-piano-qup2-keepalive.patch)

Qualcomm 的 VideoCC 修正将三个时钟输入按现有驱动的索引描述。项目的发行版和 NixOS 复用折叠板 DTB，独立内核 DTS 使用 SM8750 SoC DTSI。折叠 DTB 的对照只改 `/soc/clock-controller-ml@aaf0000:clocks`，实际 RTC 基线的试验 DTB SHA-256 为 `aa395b2e0ba953f8ba5b8f5464d63bb2f664390391b7538e0b0424e816818274`。睡眠时钟源要接到 32000 Hz 的 `sleep_clk`，AHB 和 XO 时钟源要接到 19.2 MHz 的 active-only XO。现有驱动在探测时会开启 VideoCC 内部睡眠时钟分支，因此父时钟读回只能确认设备树修正生效，挂起功耗仍要用板上驻留对照。 [Qualcomm 的 SM8750 DTS 修正](https://lists.openwall.net/linux-kernel/2026/10/17/283) · [配套时钟绑定](https://lists.openwall.net/linux-kernel/2026/10/17/281)

### UFS 与 PMIC 供电

早期 Linux 诊断的 AOP WLOG 时间分布与原厂不同。加入 UFS lane clock 修复后，AP 对晶振的最后一票降到零，CXSD 进出时刻重新对齐到原厂 586 tick 的周期。累计新转储中四段深等待的早期锁存也落在这组时序上，AOSD 仍为零。时钟修复已解释这项早期时序差异。 [上游 UFS lane clock 修复](https://kernel.googlesource.com/pub/scm/linux/kernel/git/next/linux-next/+/f07317a8d57f382ec505597816271dd72ffa20c7)

UFS（内部闪存）在合批镜像成功挂起并恢复。入口目标为设备 SLEEP、链路 Hibern8，恢复后使用 `O_DIRECT` 从 UFS 文件系统读取 4 MiB 并校验哈希。试行加入 LDOF1 和 LDOG3 的原厂 MODE 4/7 睡眠／唤醒票，唤醒模式回读改变、AOSD 仍零。另有实验在入口前收到 LDOG3 ACTIVE 0 应答，驻留期间 VRM 电源聚合仍缺数据。原厂 UFS 驱动在恢复时先申请上游负载，再使能相关供电，随后开启 lane clocks。

S7I 是已测到的量产差异。原厂在 PSCI 入口前 7.325–7.736 ms 写 MODE 3，退出后 28.123–28.759 ms 写回 MODE 7 并得到应答。允许与阻止对照都有这次切换。合批实验在入口前和恢复后均读回 1312 mV、MODE 7，MODE SLEEP 缓存为空。对 `0x40608` 的 `msgid=0x108` 记录是读取命令。PMIC 运行中的聚合模式仍需独立观测。

官方 OTA 的合并设备树配置 S7I retention／PWM 两档，切换阈值为 200 mA，UFS 的 VCCQ 上游负载为 210 mA。量产 UFS 模块在链路低功耗且自动后台操作（BKOPS）关闭的分支释放这个负载，恢复时重新申请。同一量产启动的三份恢复期快照还显示，UFS 对 S7I 的使能引用为 1、负载为 210 mA 时，稳压器框架报告 `fast`。这项引用和负载都为零时，它报告 `standby`。两组中 WLAN 和蓝牙各持一个使能引用，负载票均为零。RPMh trace 在进程解冻之后也出现 MODE 3／7 切换。恢复期 `standby` 在前一个挂起窗有 197 次和 0 次 AOSD 的两组都出现。这些快照补证 UFS 的负载与 S7I 软件模式相随。旧运行 DT 归档只列 PWM，仍需取得同次运行的 OF 属性，以及挂起入口的 MODE 写入调用栈。 [原厂 DT 和 OTA](#实机基线) · [Android 稳压器负载汇总](https://android.googlesource.com/kernel/common/+/e1d491fcbf3f88f312aa1fe6c982bcae8b356265/drivers/regulator/core.c)

Linux 的 FTSMPS525 驱动映射这两个模式，当前 UFS 没有对 S7I 发出上游负载请求。稳压器框架汇总已启用的直接引用，下游 LDO 负载不会自动计入 S7I。首次对照需要保留共享电源，核对无线与下游 LDO 的需求。UFS 主控恢复会先开主控时钟，再运行设备侧的厂商恢复回调。该回调前恢复 PWM 只足以覆盖 lane clocks。还需要检查绕过正常恢复的错误处理，因为部分恢复调用失败后仍会尝试访问设备。先用 RAM 根系统、UFS 无挂载与交换空间，在开时钟前确认 MODE 7 的应答和实际回读，再试 I/O。RPMh 超时后的软件模式缓存只能用来确认上次成功请求。 [主线稳压器框架](https://github.com/torvalds/linux/blob/master/drivers/regulator/core.c) · [主线 RPMh regulator](https://github.com/torvalds/linux/blob/master/drivers/regulator/qcom-rpmh-regulator.c) · [主线 UFS PM](https://github.com/torvalds/linux/blob/master/drivers/ufs/core/ufshcd.c)

### 显示、SoCCP 与 DSP

| 调查项 | 已测结论 | 值得再测的条件 |
| --- | --- | --- |
| 显示电源域（GDSC）软件关断 | 第 55 代与改进镜像都可完成软件关断。改进镜像在约 58.3 s CXSD/DDR 后 AOSD 为零。 | 对照带扫描输出的原厂 CESTA 时序。 |
| 显示 CESTA、RSCC、SCC | 原厂先撤硬件时钟及互联票，再进入 mode 2。Linux 启用显示扫描后，即使仅熄屏也可复现 RSCC `0x02000001` 和 MDP 恢复 `-110`。延后 MDP 互联撤票和保留 AHB RCG 硬件控制位均未恢复此路径。用 `pm_test=devices` 也能重现黑屏。无扫描输出时可得到 `0x20001001` 和 MDSS 掉电，DISPLAY 返回位从 0/5 变为 5/5，AOSD 仍零。 | 先在正常桌面确认关屏和亮屏均成功，再验证 RTC。AOSD 方向继续寻找在硬件决定时有效的 DISPLAY 状态。 |
| SoCCP 和 ADSP／CDSP | 原厂 AOSD 阳性时三者均运行。诊断环境中 SoCCP 通过相同镜像与 PAS ID 启动，SMP2P 握手成功，挂起前读到 D3，Linux 的 `deep` 和 `s2idle` 都仍为 AOSD 0。早期 deep 对照曾在挂起准备时见 `soccp.mbn -ENOENT`，后续 s2idle 与合批正常建立 D3。停 ADSP 使 PMIC GLINK/UCSI 不可用，充电保护拒绝挂起。仅停 CDSP 的有效 AP 挂起失去 CXSD/DDR。 | 若入口读数指向 SoCCP、CDSP 或硬件 fence 联动，在保留 ADSP 的条件下做开／关／再开，并同时记录 PDC 位。 |
| LPASS 与多媒体 | 保底时钟撤销和驱动 PM 修正已用长窗、停流、重开、卸载和恢复验过。原厂相机和图形驱动还有独立的互联与电源投票。 | 有挂起期间仍持有的明确请求时再按驱动核对。 |

### WLAN、PCIe、USB 和启动链

普通 WLAN 挂起按固件应答、DMA、MHI M3、PCI 和 PME_Turn_Off 的阶段进行。旧第 55 代关 L0s 后仍在 L0 超时。同一启动把 10 ms 改为 100 ms 再改回时，三轮都未达到主线 LTSSM 或原厂 PARF L23 Ready 判据。修正端点与根端口顺序后，正常断链的 RTC 和电源键测试通过。早期同镜像电池供电的 180 s 对照中，保持 WLAN 在线和关闭 Wi-Fi／蓝牙都有约 179.8 s CXSD/DDR，AOSD 均为零。关闭无线的有效对照与禁用 DT 端点属于不同操作。屏蔽 PCIe 端点供电时序驱动的试验导致主控延迟探测，GCC 和互联供应者不能同步。禁用 DT 端点后根端口可以绑定，但 noirq 阶段 `pcieport` 回调缺返回；关闭端口 D3 的试验更早黑屏，两组均缺有效 RTC 窗。 [项目端点挂起修复](../../../patches/linux/7.3/0492-LOCAL-wifi-ath12k-suspend-piano-wlan-with-mhi-m3-before-pme.patch) · [原厂 PCIe 驱动](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/45fb9bd6ae5ba2942fc1d53e4b6b46ef76992f71/drivers/pci/controller/pci-msm.c)

GPIO104 经 TLMM/PDC132 上报 WLAN 的低有效 WAKE#，带内 PME 共用根端口的另一条中断。启用 WoWLAN 的试验中，一次 GPIO104 在 PERST# 拉低约 105 µs 后触发。固件随后报告 `PAGE_FAULT (58)`，另一次没有 GPIO104 触发也报告 58。原厂 CESTA 保链组观察到专用 WAKE MSI 与 `BPF_ALLOW (39)`，GPIO104 计数未变。项目通过 WLAN 端点管理 GPIO104 并默认关闭 WoWLAN。自主链路宽度切换曾与 deep 重启同时出现；关闭自主切换后，链路仍可降到 ×1，带宽票维持 ×2，普通 deep 可以恢复。只补齐 ×2 票的对照仍重启，且无恢复回调执行证明。两种现象保留为单独的 PCIe 调查项。Wi-Fi 的 RF/BB PDC 开关与电压票是不同的 QMP 资源，`s5f.v` 等的应答已在启动和恢复观察到。PDC 参与位在睡眠入口及驻留期间的状态仍缺读数。 [WLAN GPIO](../../../patches/linux/7.3/0468-LOCAL-arm64-dts-qcom-piano-assign-wake-gpio-to-wlan.patch) · [WoWLAN 配置](../../../patches/linux/7.3/0483-LOCAL-wifi-ath12k-configure-wowlan-capability-registration.patch)

USB 在拔线设备角色下跳过主机唤醒专用的 HS PHY L2 检查，正常挂起组已不再报该告警。原厂主机 eUSB2 的极性、互联、PIPE 时钟、Type-C 和蓝牙的 UART、IBS、PDC 配置仍有差异。禁蓝牙并得到 RF 零票已有有效 AOSD 阴性；USB3 主机、扩展坞和 DP 恢复需要接入外设验证。 [USB PHY L2 检查](../../../patches/linux/7.3/0035-UPSTREAM-usb-dwc3-qcom-check-l2-host-wakeup.patch) · [蓝牙](bluetooth.md)

SMMU（系统内存管理单元）内建的两次冷启动中，IOMMU 与 GENI QUP、UFS、DWC3 的分组均早于 `/init`，没有再出现 late IOMMU probe。合批 RTC 无 IOMMU fault。标准 initramfs 能启动同一合批内核，早期最小 initramfs 缺模块化 QRTR 及其传输，QMI 初始化失败的现场记录不足以确定是它导致。Android ABL 与 SunUEFI 分别准备外设后进入内核。两边使用相同的 AOP 和配置有哈希依据，TZ/HYP 和启动交接对入睡时有效硬件票的影响仍要从同相位测量确定。 [UEFI 设备交接源码](../../../uefi/components/product-handoff/PianoLateHandoff.c)

### 正常使用功耗

Linux 功耗补丁前后分别用约 151 s 电池窗口采样，KMS 实际模式为 3200×2136、120 Hz，背光 2047/2047。亮屏空闲由 9.02 W 到 9.01 W；同一 1080p60 H.264 全屏硬解视频由 13.93 W 到 11.48 W，CPU 活动由 14.72% 到 10.43%，输出掉帧由 52 到 151。无显示输出的 1080p60 与 2160p60 硬解无掉帧。配对结果应与掉帧一起解读。原厂在同亮度、模式和片源下的功耗，以及长时间视频续航，仍需独立采样。标准桌面测试也应同时记录恢复后 Wi-Fi 关联、音频、显示和存储的状态。

## 取证能力

| 手段 | 已经取得的观测 | 限制 |
| --- | --- | --- |
| Linux／Android tracefs 与公开统计 | RTC、PM 阶段、SS3、RSC 命令和 APPS／CXSD／DDR／AOSD 前后值可对齐。恢复后 Wi-Fi 失联有时可从本地日志证实为关联阶段。 | 软件投票的最后一次应答、QMP 返回成功及当前 IRQ 配置均需与硬件聚合分开。 |
| AOP WLOG、返回环和 MiniDump | 原厂阳性、主动阻止和 Linux 有效阴性的 DDR 边界已与早期 RSC/PDC 时间戳对齐。九份完整转储的 44 条有效深等待返回记录中，`0x0027103c` 都为 `1`。 | 三份有深等待的 Linux 转储中，通用 IRQ/CSR 快照在深等待后 3.68–4.24 秒被特殊浅等待覆盖。原厂阳性在 2.41 秒后也被覆盖。用窗口锚点确认新转储，准入判据需要在入睡阶段触发采样。 |
| RPMh 读回与 DDRPC／RBSC | DDRPC 在原厂阳性和 Linux 有效阴性中都可见入口后全零。RBSC 有 CXSD 稳定前以及恢复期的记录，按 AOP 时钟对齐。 | 量产固件在单独的活动轮次采样 RBSC，该轮跳过深 WFI。监视器和深等待共用软件定时器队列。将 `dur` 降到 1 ms 会压缩深等待所需的 1.5 ms 空闲窗口，原厂对照应保留监视器关闭的样本。 |
| 原厂 CoreSight ETF | 已测试 SWAO DSB、CMB、边沿和 DDR LPI。一次 DDR LPI 试验首窗原厂 AOSD 130 次，开启和后来关停后的窗口 DDR 持续缩到毫秒量级。 | ETF 无挂起阶段有效帧。开关追踪后的差异也包含同次启动的状态变化。 |
| 片上数据采集（DCC）及 SCM | Linux 清醒时可直接读 AOSD 类型字，DCC SRAM 哨兵读回失败。SCM 读取已有统计字与 AOP 服务窗口的实验返回 `-EINVAL`。 | Linux 的 SMEM 转储目录只有 ADSP 与 CDSP 有表地址。下一步需要原厂驱动的清醒采样校准、Sun 触发连线及普通运行时的读取权限。已归档的 DCC 和 SCM 试验尚不能获取睡眠阶段数据。 |

## 优先调查项

1. 找到能在 AOSD 进入前保留 SoC sleep 请求、确认、PDC 等待向量或硬件定时状态的方法。用原厂允许、主动阻止、再允许校准同一时钟和窗口，并复查观察本身是否改变驻留，再对照 CDSP 在役的合批 Linux。
2. 在量产 Android 把实际 OF 属性、`0x40608` 的写入调用栈和 UFS PM 事件放在同一 RTC 对照里。保留约 5 秒恢复追踪，区分系统挂起与恢复后 UFS 运行时 PM 的两次 MODE 3 写入。确认挂起入口的调用者及 Hibern8、BKOPS 和共享供电条件后，在合批 Linux 基线上验证按负载切档。将已验证的 VideoCC 时钟输入带入产品配置的 Iris 对照。CN0 的 NoC 与 BCM voter 均为内建驱动，需用含候选的内核检查 WAKE 票和恢复。
3. Linux 出现 AOSD 阳性时，要求硬件计数、进入／退出 tick 和公开字段对应同一次 RTC。随后在同镜像做基线、累计变更与逐项撤销，确认必要的改动。用正式产品 DT 复测 RTC、电源键、重复挂起、Wi-Fi、UFS 和桌面恢复，并检查超时、Oops、IOMMU fault、非预期重启和数据错误。

## 原始记录的复核

公开源码、项目补丁与同板实测对应上述结论。原始 trace、转储及 OTA 解包文件留在采集归档。重新审查结论时，可按下表的相对路径和 SHA-256 定位对应的统计摘录，同时核对同一启动的 RTC、计数快照及事件时序。

| 统计摘录 | 归档中的相对路径 | SHA-256 |
| --- | --- | --- |
| 原厂允许／阻止／再允许的 RTC 窗口表 | `android/compare/matched/windows.tsv` | `5a9b0185fbe98f0e7468cd993a314eed34687a7f02995fcf0541e323d8bce676` |
| 五份原厂与 Linux 转储配对的 23 个 PDC 返回窗 | `code-audit/pdc-sequence/lock-return-windows.tsv` | `28fe7c56829554e1add2efeb36cf169bc0627f17a2980d16caf33fe6844df59a` |
| 原厂与 Linux 九份完整转储的深等待返回和 IRQ 快照 | `code-audit/pdc-sequence/aop-return-snapshot.tsv` | `caf2eb6e8d3646a07c223923b89bd840f331ade27cf929414158dc4d4c719555` |
| PDC 九路时间戳对照 | `code-audit/pdc-sequence/timestamp-windows.tsv` | `276a620aad74ce81090f485e2cb5d9a730efd0d35d85e1a96892dc036c94d7c4` |
| 合批内核只修正 VideoCC 后的 RTC 驻留统计 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/mode2-headless-ufs-no-bt-soccp.0Yn1nh/videocc-rtc.tsv` | `8f54fc13a4dde2aadeecb51987e7f8feff21008e05a88b8fe5b4dadbfd5b8214` |
| 原厂三次 S7I MODE 写入时间 | `code-audit/pdc-sequence/smpi7-stock-timing.tsv` | `404f9f6a3c38203cbe4a97abf9595a41c7398feddc478c256e5a2d3739b9ac24` |
| 原厂恢复期 S7I 模式、UFS 负载和 AOSD 同启动对照 | `code-audit/pdc-sequence/smpi7-stock-runtime.tsv` | `1d878b070a1daa61295c5d90cd2329475116bde0146f31a105622f454c42d7dd` |
| 第 56 代 RPMh 电源域同步后的 RTC 窗口表 | `sync2/windows.tsv`（第 56 代 DSP 采集） | `bf3b67b11e21f076d97e69281af60f7199850849e44279c6d61e6ebcb651e9a8` |
