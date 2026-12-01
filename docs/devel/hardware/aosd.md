# Piano 的 AOSD 与整机低功耗

Piano 在 Linux 下可以完成电池供电时的挂起、RTC 与电源键唤醒。在已测内核中，CX 电源域（CXSD）和内存（DDR）的低功耗驻留可以覆盖几乎整个挂起窗口。原厂 HyperOS 在同一台平板上还会进入 AOSD。Linux 已执行常开处理器（AOP）的深等待指令，硬件 AOSD 计数仍为零。接下来要确定 AOP 发出 SoC 睡眠请求后，哪些软硬件条件仍未满足，以及它们是否共同阻止 AOSD。本文保留调查结论和支持这些结论的对照，产品的日常行为见[桌面电源管理与睡眠](sleep.md)。

## 调查与维护原则

把 AOSD 作为组合问题推进。供电、时钟、互联、外设和固件握手可能各有缺陷。逐项核对原厂量产行为和主线实现，修复每个有源码或实机证据表明应当修复的问题。每项改动按它修正的行为和相关回归来验收，单项对照的 AOSD 增量为零时也保留已验证的修复。后续试验从累计修复的基线出发。整组改动以产品配置下可重复进入 AOSD 并正常恢复为验收目标。

区分已证实的缺陷、待验证的候选和已排除的假设。一项原厂差异需要说明它在 Piano 上改变了什么，以及怎样验证改动生效。已修复的条目链接到实现，记录在哪个配置下验证了局部行为，以及同一个窗口内的 AOSD 结果。待验证或已排除的条目写清缺失的证据或重新打开调查的条件。

本页随调查实时更新。每次测试前必须回顾相关条目，先核对已有结论和复测条件。取得新证据、确认修复或排除假设后，先在对应条目更新结论、适用条件、证据和下一步，再开展下一项测试。新证据推翻旧结论时直接修订正文。正文始终按问题组织，原始日志和逐轮过程留在采集归档。

## 执行测试前

1. 每次发起 AOSD 测试，先回顾本页的[实机基线](#实机基线)、相关子系统和[取证能力](#取证能力)。写清要区分的两种结果、沿用哪个有效基线、这次改变什么、哪个读数能确认改动确实生效。相同条件下已有答案时，复用已有证据。需要确认可重复性时使用开／关／再开或等价对照。
2. 测试输入记录内核和补丁来源、实际引导的设备树（DTB）、固件、启用的外设、供电、挂起入口与启动 ID。拔线、设定同一 RTC 窗口、留出已知可用的回退入口。当前平板的 Project Silicium 1.00 在 Linux 运行时拒绝写入一次性启动变量。systemd-boot 262 的启动计数也未能回退，见[取证能力](#取证能力)。实验入口在菜单中手动选一次，日常第 56 代保持默认。跨系统对照分别保存亮屏状态、无线配置、RTC 唤醒和真实驻留，避免把入口或负载差异归给某一驱动。
3. 保存挂起前后 APSS、CXSD、DDR、AOSD 的次数、进入／退出 tick 和累计驻留。同步记录预定闹钟、首个唤醒 IRQ、挂起成功／失败计数、PM 阶段、软件票和应答。RTC 正常返回且 CXSD 和 DDR 覆盖预定窗口的样本，可以用于比较 AOSD。提前返回、黑屏、重启或只有旧转储时，先用启动 ID 和阶段标记确认发生了什么。
4. 取回数据后，按[调查与维护原则](#调查与维护原则)更新对应条目。补充能复核的数值、来源和重测条件，随后清理临时实验模块与启动项。

## 实机基线

原厂对照为全球版 `OS3.0.304.0.WPYMIXM`，GKI 内核 `6.6.118-android15-8-ge56cf6b09cca-ab15511674-4k`。原厂运行设备树、官方 OTA 合并设备树和公开源码各有用途。比较驱动机制时使用[小米公开内核](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/tree/45fb9bd6ae5ba2942fc1d53e4b6b46ef76992f71)与[小米公开设备树](https://github.com/MiCode/kernel_devicetree/tree/7333e86a6e64060ba1c9e93678fc75b5f591c3aa)。量产模块和配置来自[对应官方 OTA](https://bn.d.miui.com/OS3.0.304.0.WPYMIXM/piano_global-ota_full-OS3.0.304.0.WPYMIXM-user-16.0-105ba11d98.zip)。

下表中的秒数是计数器累计时间的前后差值。原厂允许／阻止对照在同一次启动、电池供电、关闭 Wi-Fi 和蓝牙的条件下按 RTC 唤醒，三个窗口的 SS3 次数均增加一。Linux 测试使用 Linux 7.3.3，表中区分旧 55／56 代、发布补丁和另加诊断改动的实验镜像。

| 对照 | APSS | CXSD／DDR | AOSD | 说明 |
| --- | ---: | ---: | ---: | --- |
| 原厂允许／阻止／再允许 | — | 三窗接近 12.64／12.64／12.54 s | 190／0／189 次，12.267／0／12.169 s | 实际挂起 12.648／12.641／12.545 s。仅改变 AOSS 软件许可。 |
| 原厂带 MX／S7I 条件栈的允许／阻止／再允许 | — | 三窗各约 12.88／12.72／12.76 s | 198／0／255 次，12.491／0／12.185 s | 三次均用电池，RTC 到期，成功返回。两条电源请求在允许和阻止窗中一致。 |
| 原厂 45 秒正反对照 | — | 两窗均超过 45.75 s | 687／0 次，44.431／0 s | 延长窗口后仍能复现 AOSS 许可差异。 |
| 原厂自然待机，约 136 s | — | 73.722／73.889 s | 3598 次，69.799 s | 107 次挂起成功、14 次失败，WLAN WAKE MSI 增加 108 次，GPIO104 与 RTC 计数未变。 |
| 第 55 代，RTC | 有驻留 | 0／0 s | 0 | `deep` 和 `s2idle` 均可唤醒。PCIe 和 USB HS PHY 有 L2 告警。 |
| 功耗补丁 `fa0e653e`，45 s RTC／电源键／180 s RTC | 有驻留 | 两项各约 39.12／11.78／179.25 s | 均为 0 | 三轮同一启动，Wi-Fi 和 IPCR 恢复，无两类 L2 告警。180 秒窗口的 4501 个 PM 回调均返回 0。 |
| 保留功耗补丁，加入 UFS lane clock 修复 | 180.233 s | 180.223／180.226 s | 0 | 无线关闭的电池 RTC 窗口，已发出原厂验证有效的 AOSS 允许请求。 |
| SMMU 内建及 MDSS 软件关断 | 58.310 s | 58.303／58.305 s | 0 | 第二次 RTC 约 60 s，IRQ 239。软件关闭显示电源域后读到 `DOWN_COMPLETE`，Wi-Fi 恢复。 |
| 合批诊断镜像，`s2idle` RTC | 59.479 s | 59.217／59.221 s | 0 | CPU 低功耗跟踪中的 SS3 调用覆盖约 59.24 s。 |
| 合批诊断镜像，`deep` RTC，CDSP 运行 | 59.395723 s | 59.382737／59.386680 s | 0 | RTC IRQ 234。无扫描输出、Wi-Fi 开启、蓝牙禁用，SoCCP 为 D3，UFS 为 SLEEP/Hibern8 目标。 |
| 同一合批内核，只修正 VideoCC 三路时钟，`deep` RTC | 60.025889 s | 60.013023／60.016965 s | 0 | RTC IRQ 228。保留 CDSP 与 WLAN，挂起前后父时钟及速率正确。恢复后 UFS 直读校验通过。 |
| 保留 VideoCC 修正，加 CN0 修正，`deep` RTC | 59.190389 s | 59.177485／59.181427 s | 0 | RTC IRQ 239。CN0 WAKE 为 `0x60000001`，SLEEP 为 `0x40000000`。Wi-Fi 重新关联，UFS 直读通过，无 L2 超时、Oops 或 IOMMU fault。 |
| 同一镜像和 DTB，停 CDSP | 59.429145 s | 0／0 s | 0 | RTC IRQ 228。QMP 返回成功，CDSP 确认离线。自动检查因缺 CXSD／DDR 返回 1，清理时 CDSP 恢复运行。 |
| 第 56 代，只令 RPMh 电源域同步 | 有驻留 | 0／0 s | 0 | 45 s RTC IRQ 233。入口前 22.317 ms，AP 的 CX 票降至 0 并得到应答，旧 L2 告警仍出现。 |
| CN0 合批，S7I 只读观测，`deep` RTC | 59.435461 s | 58.661164／58.664374 s | 0 | RTC IRQ 241。S7I 入口与恢复早期均为 PWM。UFS 的 4 MiB 直读哈希匹配，回到第 56 代。 |
| RAM 根，S7I 保持 PWM，60 s RTC | 55.021758 s | 0／0 s | 0 | RTC IRQ 201。UFS 处于 SLEEP／Hibern8、恢复后直读哈希匹配。基线未取得 CXSD／DDR，测试在切档前中止。 |
| RAM 根，补齐供应者和 WLAN 传输，S7I 保持 PWM，60 s RTC | 55.791979 s | 55.790618／55.791516 s | 0 | RTC IRQ 201，UFS 直读哈希匹配。CESTA mode 2 与 MDSS noirq 读回符合预期。挂起中出现 I²C 传输 WARN。 |
| 保留 CN0 合批，MX 保留档索引 1，`deep` RTC | 59.366046 s | 58.558278／58.561459 s | 0 | RTC IRQ 229。入口前 MX ACTIVE 1 得到应答，恢复首票为 2。S7I 两端仍为 PWM，UFS 直读哈希匹配。 |

合批实验对照使用的 DTB SHA-256 为 `126c02733f402ffb22e03bca9ad3d9f9183dd13a199e68c7716038a188605a63`。它停用了 GPU/GMU，使用无扫描输出的显示配置，并启用独立 SoCCP 诊断。两轮 CDSP 对照均有 CESTA mode 2 应答，显示电源域读值一致，应用处理器（AP）的 CX、XO 和 RF ACTIVE 零票得到应答。恢复后 SoCCP 的首次读数分别为 `0x1` 与 `0x8`。只停 CDSP 的一次对照尚未区分 CDSP、SoCCP 联动和启动间差异，此后以 CDSP 运行的镜像作为 AOSD 对照基线。

## 已确定的故障范围

### 挂起入口和统计口径

Linux 的 `mem/deep` 调用 PSCI `SYSTEM_SUSPEND`。原厂使用 `s2idle`，经分层 CPU 空闲域进入 `CPU_SUSPEND`，两边设备树中的 C4、CL5、SS3 参数一致，SS3 为 `0x0200c354`。Linux 已在两种入口下取得同一 RTC 窗口内的 CXSD 和 DDR 驻留。早期将 CPU 数量限制到 6、让另一 CPU 簇保持关闭时，APPS RSC 仍绑定，45 秒 `s2idle` 的 CXSD 和 DDR 均约 44.16 s，AOSD 仍零。CPU 数量、挂起入口或单独增加 SS3 时长的对照已覆盖。量产 governor、BSP 钩子、QoS 与可信固件策略有后续比对价值，需要先找到影响同一窗口的具体行为。 [原厂内核](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/tree/45fb9bd6ae5ba2942fc1d53e4b6b46ef76992f71) · [Linux PSCI 空闲驱动](https://github.com/torvalds/linux/blob/master/drivers/cpuidle/cpuidle-psci.c)

两边的 AOSD、CXSD、DDR 公开统计来自同一块 AOP 消息 RAM `0x0c3f0000`，表项偏移 `0x48/0x68/0x88`。APSS 处理器统计另从共享内存读取。原厂阳性转储中 AOP 读回的硬件计数和最后进入、退出 tick 与公开 AOSD 字段相同。Linux 有效阴性中两者也均为零。每个 AOP 深等待返回可覆盖多次硬件 AOSD。原厂还保留一个约 3.8 ms 的 DDR 窗，AOP 进入深等待又返回，硬件计数没有增加。 [主线统计驱动](https://github.com/torvalds/linux/blob/master/drivers/soc/qcom/qcom_stats.c) · [项目发布 DTB 的统计节点处理](../../../tools/package_release.py)

### 从 AOSS 软件许可到硬件睡眠

在原厂，向常开子系统（AOSS）发出的 QMP 软件阻止请求能使 AOSD 为零，同时保留 SS3、CXSD 与 DDR。阻止对照的当前 DDR 窗没有深等待返回，环里最后一条来自旧窗。Linux 发过有效允许报文 `{class: aoss_slp, res: sleep, val: enable}`，仍为零。项目已收录 `prevent_aoss_sleep` 调试接口修复。真值发送 `val: disable`，假值发送 `val: enable`，并保留独立的 `res: sleep` 字段。原厂正反窗口已验证这两个报文的作用。Linux 在有效 RTC 窗口恢复后用 debugfs 依次发送禁止和允许，AOP 对两条报文均返回成功。正常挂起使用原有的软件许可。 [AOSS debugfs 修复](../../../patches/linux/7.3/0494-LOCAL-soc-qcom-aoss-fix-prevent-sleep-debugfs.patch)

同一台平板从 Android 和 Linux 读取的量产 `aop` 与 `aop_config` 哈希分别相同。固件在选择深等待前检查 `/sleep/aoss`、CX 的目标、过程、聚合和求解档位、策略位、AOP 自己的 RPMh 主动命令槽，以及最早定时器截止时间。CX 的四个档位必须低于最低工作档索引 2，截止时间须至少距当前 28,800 个 19.2 MHz tick（1.5 ms）。在已进入 CXSD 的 Linux 窗口里，固件已执行撤销 CX 过渡票的回调。Linux 累计配置的新转储在 59.149748 s DDR 驻留中保留 4 次同窗深等待返回，截止时间均为 `UINT64_MAX`。另一套 IOMMU 内建镜像关闭 Wi-Fi 与蓝牙后，新转储也保留了 59.825158 s DDR 内的 5 次深等待，截止时间同样为 `UINT64_MAX`。两个镜像的硬件 AOSD 计数均未增加。到达这一阶段后，优先检查硬件握手。

| 取样 | 原厂阳性 | Linux 累计配置 | 能判断的内容 |
| --- | --- | --- | --- |
| 资源状态协调器（RSC）单元 1，相对 DDR 进入 | +524.531 µs | +524.583 µs | 同一早期阶段，只差 1 tick。按旧 Qualcomm 同类 IP 的事件含义，已走到最初的 PDC shutdown ACK 之后。Sun 的具体信号连线需要单独确认。 |
| 电源域控制器（PDC）单元 0 和 2 | +585.573 µs | +585.625 µs | 两侧早期锁存时间对齐。 |
| PDC 单元 5–8 | 随当窗更新 | 零 | 原厂最早的后段标记在硬件 AOSD 进入之后 30.521–61.667 µs。用于判断两边何时已经分流。 |
| PDC 返回时的掩码 | 13 个阳性与 1 个自然阴性均为 `0x5212` | 9 个阴性均为 `0x5212` | 返回掩码相同。PCIe 位在 2 个原厂阳性和 9 个 Linux 阴性中仍低，显示位也可随 CESTA 变化。 |
| 恢复后的 PDC 执行位置 | `PC=0x112`、`BUSY=0` | 相同 | 固件可从正常返回或显式分支达到该地址。需要在硬件决定进入 AOSD 时记录 PC、等待向量或应答。 |

原厂固件镜像还包含独立的 PDC 置位和等待动作、硬件定时配置以及多组隐藏命令槽。现有转储已看到深等待前后的边界，尚缺与原厂阳性同相位的 SoC sleep 请求、确认和有效硬件票。九份可复核的转储中，三份原厂的 `PDC_GLOB` 累计为 65／84／66，六份 Linux 均为零，其中三份已取得约 59–60 秒的 DDR 累计驻留。原厂主动阻止样本也有非零历史累积，已对齐的当前 DDR 窗均未保留该软件处理事件。它提供了进一步检查启动或平台状态的线索。量产 Sun 固件在深 WFI 前置位 AOP `0x00080004` 的 bit 2，并在返回后清除。旧 Qualcomm 寄存器资料将该位命名为 `CHIP_SLEEP_UPON_WFI`。PDC 是另一条信号路径。旧 Qualcomm 微码中名为 `soc_sleep_req` 和 `soc_sleep_unlock` 的序列发出并确认退出 SoC 睡眠，清除请求才允许再进入。Sun 的固定连线和信号极性仍需用原厂正反对照校准。采集时应分别记录 AOP 的睡眠入口、PDC 的状态和硬件的进入确认。 [旧 Qualcomm PDC 微码](https://github.com/Rivko/android-firmware-qti-sdm670/blob/20bb8ae36c93fc16bbadda0e0a83f930c0c8a271/aop_proc/core/power/pdc/seq/cfg/670/aop/pdc_seq_cfg.c#L96-L118)

量产固件的两个事件还会切换 AOP 输出。固件对 `DBG_UNLK` 先清 GPO5 再置 GPO4，对 `PDC_GLOB` 先清 GPO4 再置 GPO5。两次切换都早于全局掩码分支。九份恢复后的转储中，掩码及其启动值都为 `0x7fff`。原厂三份的待恢复标志为 1，Linux 六份为 0。快照只代表转储时刻。要验证这两路输出与 AOSD 进入的关系，还需要识别它们的接线，并取得实际睡眠窗口内的状态。

`PDC_GLOB` 在掩码发生变化且跟踪条件满足时还会清除 AOP `0x03c1114c` 的 bit 0。量产固件对该 CSR 的电源应答和时间戳访问与 Qualcomm CoreSight CSR 的寄存器定义相符。原厂 DT 的 SWAO CSR、ETF、动态 replicator 和 AOSS TPDA 均能通过同一个地址差与 AOP 侧对应，`+0x14c` 位于 SWAO CSR 的 MSR 区。该分支同时检查动态 replicator 的输出过滤值，应按跟踪控制解读。其具体 MSR 字段名仍未知。 [Qualcomm CoreSight CSR](https://android.googlesource.com/kernel/msm.git/+/faa225852f6b36e9ae0a3d04ff6af5f27216e7f4/drivers/hwtracing/coresight/coresight-csr.c) · [主线 CoreSight replicator](https://github.com/torvalds/linux/blob/master/drivers/hwtracing/coresight/coresight-replicator.c)

全局掩码的启动值来自 AOP `0x005d2340`。量产 QMP 的 QDSS 时钟回调能按请求方更新该掩码和 DATARAM 影子。WLAN PDC 使用独立的 `0x005d2300` 参与掩码。九份转储的六组 QDSS 客户端请求及聚合标志都为零。原厂的待恢复标志置位曾要求全局掩码与启动值不同，转储时两值已相同。第 56 代清醒时 `qdss` 的时钟引用也为零。因此要比较它与睡眠窗口的关系，需要同时记录自然发生的时钟请求和当窗的硬件驻留。Linux 可记录现有 AOSS 消息事件，原厂可从时钟框架记录 AP 的 `qdss` 请求。 [主线 QDSS 时钟驱动](https://github.com/torvalds/linux/blob/v6.12/drivers/soc/qcom/qcom_aoss.c#L264-L290)

## 子系统对照

### 电源域、互联与时钟

应用处理器的资源控制器（APPS RSC）在两系统都使用 DRV2。命令序列槽（TCS）基址偏移为 `0xd00`，间距 `0x2a0`，普通 ACTIVE／SLEEP／WAKE／CONTROL 槽数为 3／2／2／0，并挂到 SS3 域。原厂还有 FAST PATH 槽、次级 channel 和不同的 solver／缓存下发入口。对比实际命令时，应保留 PRE_OFF、槽和命令索引、应答、同一虚拟时钟域（VCD）的最后 COMMIT 以及其他处理器的聚合。 [原厂 RPMh RSC](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/45fb9bd6ae5ba2942fc1d53e4b6b46ef76992f71/drivers/soc/qcom/rpmh-rsc.c) · [主线 RPMh RSC](https://github.com/torvalds/linux/blob/master/drivers/soc/qcom/rpmh-rsc.c)

| 调查项 | 已测结论 | 值得再测的条件 |
| --- | --- | --- |
| `rpmhpd-hold-ml`、GPU/GMU | 旧第 56 代中，占位消费者延迟整个 RPMh 电源域供应者的同步。单独同步能降低 AP CX ACTIVE 请求，CXSD/DDR 仍零。产品 DT 已停用占位节点。隔离 GPU/GMU 可使 GCC/GPUCC 同步，在有效 DDR 窗内 AOSD 仍零。 | 结合实际引导 DT 和设备链接，沿仍保持开启的具体电源域查到请求的驱动。 |
| GCC 的 CX 父域与启动资源回收 | 给 GCC 加 CX 父域后，实验镜像 DDR 仍约 59 s，CXSD 降为零。同时撤 `clk_ignore_unused` 和 `pd_ignore_unused` 的启动试验出现 MDSS／CAMSS 依赖超时，未到 RTC。 | 从单个未释放资源和对应驱动的运行时 PM 顺序入手。 |
| QUP2、XO/RF 和 LPASS | Piano 的 QUP2 常驻票修复已收录。RTC 对照中，最后的 ACTIVE 命令由 `0x60004001` 降至原厂 `0x40000000`，60 和 120 秒均完成唤醒，AOSD 仍为零。合批入口 XO/RF 均报 ACTIVE 0 ACK，睡眠／唤醒缓存为零。600 秒同内核和 DT 的 VA 实验撤掉保底时钟票后，CXSD/DDR 由零升至约 599 s，AOSD 仍为零。项目音频挂起后 VA/LPI 和三个 LPASS 时钟准备引用均可释放，扬声器和麦克风可恢复。 | 核对其他入口和共享时钟的剩余投票，从未回到零的准备引用定位。 |
| DDR/LLCC 的静态票和动态调节 | 已写入原厂同值的 MC4、SH5、SH1 sleep/wake 票并确认在实际 TCS 槽中，AOSD 仍为零。SH0 与 SH1 的 COMMIT 组合、FAST PATH 及动态 DCVS 未对齐。原厂三个许可对照的 64 个 LLC SCID 字段按量产 SMEM 布局读取均不变。MC 与 SHUB 的两条历史在恢复约 57–83 ms 即可能被覆盖。 | 取得窗口内的实际动态命令、COMMIT、聚合和请求方。 |
| CN0、SN0 | 原厂和 Linux 的 CN0 节点相同。已收录的 CN0 修正使合批实测 WAKE 由 `0x60004001` 变为原厂的 `0x60000001`，SLEEP 保持 `0x40000000`。SN0 同窗编码相同。 | 用产品配置复核配置总线和已启用外设的恢复。 |
| MX | 两次原厂启动共 42 个有效跟踪窗，APPS RSC 最后一个 ACTIVE 请求均为档位索引 1，出 suspend 后首票均为 2。三份 Linux 合批跟踪中，AP 的最后一票为 0，入口前 2.70–3.31 秒已收到应答，恢复后首票为 2。 | 已定位降票由 GENI I²C 触发。PCIe PHY GDSC 是清醒期快照中普通 MX 档位引用的主要持有者，需复核到达 PSCI 时的引用及硬件聚合。 |
| ALC | 第 55 代清醒时通过 RPMh 读回为零。合批 AP 跟踪未见写票。原厂阳性与 Linux 阴性在 DDR 驻留内保留的 DDRPC 记录均为全零，采集覆盖 ALC 所属 VCD 12。Linux 的 VCD 12 非零记录在 DDR 窗外。 | 取得同一驻留窗口内的有效请求或响应后再评估。 |
| VideoCC、Iris | 已合入 Iris 三路互联和运行时撤票。合批驱动的睡眠时钟源需要 32 kHz 输入，AHB 和 XO 时钟源需要仅 ACTIVE 的 XO。旧 DTB 只列板载 XO 与 GCC AHB。单属性 DTB 修正已在同一内核上验证。三路时钟的父时钟和速率在 RTC 挂起前后均正确，CXSD 与 DDR 约 60 s，AOSD 为零。 | 用 GPU 启用的产品配置检查 Iris 硬解、停流、挂起恢复和二次开流。 |

音频、视频和 UFS 的产品实现分别见 [VA 资源释放](../../../patches/linux/7.3/0333-LOCAL-asoc-va-release-managed-resources.patch) · [Iris 配置互联](../../../patches/linux/7.3/0465-LOCAL-media-iris-restore-configuration-interconnect-vote.patch) · [UFS lane clock 修复](../../../patches/linux/7.3/0050-UPSTREAM-scsi-ufs-qcom-enable-only-lane-clocks.patch)。

CN0 在原厂和 Linux 都由相同的 44 个节点汇总，keepalive 掩码均为 1。差异来自 Linux 的 masked keepalive 同时置 X 和 Y，原厂只置 Y。实机合批基线的系统挂起 WAKE 为 `0x60004001`，SLEEP 为 `0x40000000`。修复仅在 `xiaomi,piano` 注册 SM8750 互联驱动前为 CN0 启用原厂的 Y 位策略。目标配置的 33 个相关 ARM64 对象已编译，使用原函数比较了 24576 种负载与掩码组合。电池 RTC 对照核对了入口的 WAKE 和 SLEEP 命令，唤醒及 UFS 直读通过。 [主线 BCM voter](https://raw.githubusercontent.com/torvalds/linux/master/drivers/interconnect/qcom/bcm-voter.c) · [Piano CN0 修复](../../../patches/linux/7.3/0495-LOCAL-interconnect-qcom-sm8750-match-piano-cn0-keepalive.patch)

原厂 DTS 的 PCIe PHY、UFS PHY 和 USB3 PHY GDSC 通过 `parent-supply` 引用 MX。该属性在量产驱动中持有软件稳压器引用。硬件电源域的门控关系还需要证据。Linux 的 GCC 可将整组 GDSC 连到同一个通用电源域，之前在 Piano 给 GCC 整体附加 CX 时已失去 CXSD。主线 RPMh 在启用电源域时选择最低工作档，跳过 retention。给 GCC 整体附加 MX 也无法重现原厂观察到的档位。原厂条件栈在三个 RTC 窗口中均显示，入口前 2.806–3.075 ms 的索引 1 请求由 `geni_i2c_suspend_late` 经 `clk_unvote_vdd_level` 触发。恢复首票由电量计的 I²C 读取触发，时钟恢复后申请索引 2。量产 GCC 的对应串行引擎时钟同时使用 CX 和 MX 投票类。该栈证明哪个驱动触发聚合下降，仍需定位维持索引 1 的请求。 [主线 RPMh 电源域](https://github.com/torvalds/linux/blob/master/drivers/pmdomain/qcom/rpmhpd.c) · [原厂 DT 和 OTA](#实机基线)

原厂 OTA 中，`mx.lvl` 的普通子稳压器覆盖 ACTIVE 和 SLEEP，最低逻辑档为 16（索引 1）。八份原厂清醒期稳压器快照里，PCIe PHY GDSC 各持一个普通 MX 引用，GCC 有三份另持一个。UFS、USB PHY GDSC 和 active-only 的 MX 子稳压器引用均为零。这些快照覆盖不同 AOSD 结果。量产 GCC 的 `clk_aggregate_vdd()` 在最后一个时钟撤票时先调用 `regulator_set_voltage()`，再撤自己的使能引用。原厂稳压器框架将零档请求夹到设备树的最低档。如果 PCIe PHY GDSC 仍持有父稳压器，ARC 聚合继续使能并保留索引 1。这条机制与同窗最后一票一致。需用同一窗口的 GDSC 引用数据确认该引用到达 PSCI 时仍在。 [原厂时钟投票](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/45fb9bd6ae5ba2942fc1d53e4b6b46ef76992f71/drivers/clk/qcom/vdd-class.c) · [原厂 GDSC 父供电](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/45fb9bd6ae5ba2942fc1d53e4b6b46ef76992f71/drivers/clk/qcom/gdsc-regulator.c) · [原厂 MX 设备树](https://github.com/MiCode/kernel_devicetree/blob/7333e86a6e64060ba1c9e93678fc75b5f591c3aa/qcom/sun-regulators.dtsi)

两路电量计分别位于 `a94000.i2c` 和 `88c000.i2c`。主线 GENI I²C 绑定支持在控制器节点上用 `power-domains` 和 `required-opps` 建立运行时工作票，SC7180 已采用这一机制。Piano 的两节点对照已编译，合并 DTB 只给这两路指定 MX LOW_SVS（逻辑级别 64，硬件索引 2）。第 56 代实机已确认两个控制器与电量计均绑定，两路控制器运行时挂起，时钟树报告 19.2 MHz，RPMh 供应者尚未同步。工作档对照要用已移除同步占位节点的合批树。验收需复核双方绑定、供应者已同步、电量读数正常，再对照实际 MX/CX 命令及 CXSD/DDR。该对照覆盖工作档和撤票时机。原厂 RCG 还按时钟频率同时汇总 CX 与 MX，维持索引 1 的持有者仍待查明。主线 RPMh 会跳过保留档并将工作请求限制在索引 2 或以上，关闭或仅用 `MX_AO` 时睡眠票为 0。直接写索引 1 会与同一 RSC 的电源域聚合共用缓存。 [GENI I²C 绑定](https://github.com/torvalds/linux/blob/master/Documentation/devicetree/bindings/i2c/qcom,i2c-geni-qcom.yaml) · [SC7180 DTS](https://github.com/torvalds/linux/blob/master/arch/arm64/boot/dts/qcom/sc7180.dtsi) · [RPMh 请求缓存](https://github.com/torvalds/linux/blob/master/drivers/soc/qcom/rpmh.c)

保留档对照从命令数据库读取 MX 的保留档索引。在 Piano 实验内核明确开启时，RPMh 电源域只将 MX 资源已经聚合的低票提高到这个档位，保留所有更高的工作票和 CX 行为。ACTIVE、WAKE、SLEEP 沿用 RPMh 电源域已有的请求路径。60 秒电池 RTC 对照中，应用处理器的 RSC 在 PSCI 入口前发出索引 1 的 ACTIVE 请求，同一 TCS 槽返回应答。恢复首票为索引 2，S7I 两端均为 PWM。CXSD 与 DDR 各约 58.56 秒，AOSD 仍为零。该结果表明单独补上 MX 入口票不足以进入 AOSD。Linux 最后一票距 PSCI 入口约 3.961 秒，原厂最后一票则在入口前 2.806–3.075 毫秒。SLEEP／WAKE 命令和硬件聚合在 Linux 窗口没有读值。若组合对照出现 AOSD，再逐项撤销以确认 MX 的作用。

Qualcomm 的 VideoCC 修正将三个时钟输入按现有驱动的索引描述。项目的发行版和 NixOS 共用[折叠板的时钟修正](../../../linux/dts/piano-videocc-clocks.dtso)。正式打包前后只改变这一路属性。独立内核收录 Qualcomm 的[共享绑定](../../../patches/linux/7.3/0147-MAILLIST-dt-bindings-clock-qcom-videocc-describe-three-oscillators.patch)、[Glymur DTS](../../../patches/linux/7.3/0148-MAILLIST-arm64-dts-qcom-glymur-add-videocc-sleep-clock.patch)和 [SM8750 DTS](../../../patches/linux/7.3/0149-MAILLIST-arm64-dts-qcom-sm8750-fix-videocc-clock-inputs.patch)。Piano 与 Glymur CRD 的设备树均已编译并核对时钟引用。折叠 DTB 的对照只改 `/soc/clock-controller-ml@aaf0000:clocks`，实际 RTC 基线的试验 DTB SHA-256 为 `aa395b2e0ba953f8ba5b8f5464d63bb2f664390391b7538e0b0424e816818274`。睡眠时钟源要接到 32000 Hz 的 `sleep_clk`，AHB 和 XO 时钟源要接到 19.2 MHz 的 active-only XO。现有驱动在探测时会开启 VideoCC 内部睡眠时钟分支，因此父时钟读回只能确认设备树修正生效，挂起功耗仍要用板上驻留对照。 [Qualcomm 的 SM8750 DTS 修正](https://lists.openwall.net/linux-kernel/2026/10/17/283) · [配套时钟绑定](https://lists.openwall.net/linux-kernel/2026/10/17/281)

### UFS 与 PMIC 供电

早期 Linux 诊断的 AOP WLOG 时间分布与原厂不同。加入 UFS lane clock 修复后，AP 对晶振的最后一票降到零，CXSD 进出时刻重新对齐到原厂 586 tick 的周期。累计新转储中四段深等待的早期锁存也落在这组时序上，AOSD 仍为零。时钟修复已解释这项早期时序差异。 [上游 UFS lane clock 修复](https://kernel.googlesource.com/pub/scm/linux/kernel/git/next/linux-next/+/f07317a8d57f382ec505597816271dd72ffa20c7)

UFS（内部闪存）在合批镜像成功挂起并恢复。入口目标为设备 SLEEP、链路 Hibern8，恢复后使用 `O_DIRECT` 从 UFS 文件系统读取 4 MiB 并校验哈希。试行加入 LDOF1 和 LDOG3 的原厂 MODE 4/7 睡眠／唤醒票，唤醒模式回读改变、AOSD 仍零。另有实验在入口前收到 LDOG3 ACTIVE 0 应答，驻留期间 VRM 电源聚合仍缺数据。原厂 UFS 驱动在恢复时先申请上游负载，再使能相关供电，随后开启 lane clocks。

S7I 是已测到的量产差异。原厂在 PSCI 入口前 7.325–7.736 ms 写 MODE 3，退出后 28.123–28.759 ms 写回 MODE 7 并得到应答。允许与阻止对照都有这次切换。合批实验在入口前和恢复后均读回 1312 mV、MODE 7，MODE SLEEP 缓存为空。对 `0x40608` 的 `msgid=0x108` 记录是读取命令。PMIC 运行中的聚合模式仍需独立观测。

官方 OTA 的合并设备树配置 S7I retention／PWM 两档，切换阈值为 200 mA，UFS 的 VCCQ 上游负载为 210 mA。量产 UFS 模块在链路低功耗且自动后台操作（BKOPS）关闭的分支释放这个负载，恢复时重新申请。同一量产启动的三份恢复期快照还显示，UFS 对 S7I 的使能引用为 1、负载为 210 mA 时，稳压器框架报告 `fast`。这项引用和负载都为零时，它报告 `standby`。两组中 WLAN 和蓝牙各持一个使能引用，负载票均为零。RPMh trace 在进程解冻之后也出现 MODE 3／7 切换。恢复期 `standby` 在前一个挂起窗有 197 次和 0 次 AOSD 的两组都出现。这些快照补证 UFS 的负载与 S7I 软件模式相随。新一组同启动对照读取了实际 OF 属性，确认是这两个模式和上述阈值及上游负载。三个窗口的 MODE 3 调用栈均经 `ufs_qcom_suspend`、`regulator_disable`、`drms_uA_update`，发生在 PSCI 入口前 7.910–8.591 ms。MODE 7 来自 `ufs_qcom_resume` 重新启用稳压器，退出后 27.821–29.109 ms 发出，三窗均得到应答。原厂 HBA 系统恢复先返回成功，此时设备仍为 SLEEP、链路仍为 Hibern8，随后 WLUN 恢复才发出 MODE 7。AP 的写票顺序已核实，主控恢复时的实际 PMIC 聚合模式还没有读数。 [原厂 DT 和 OTA](#实机基线) · [Android 稳压器负载汇总](https://android.googlesource.com/kernel/common/+/e1d491fcbf3f88f312aa1fe6c982bcae8b356265/drivers/regulator/core.c)

量产 AOP 还为 WLAN RF PDC 初始化了 S7I 的四条硬件命令。槽 0／1 设 1244 mV 和 MODE 3，槽 7／8 设 MODE 7 和 1312 mV。启动使能表为 RF 打开了这四条命令，BB 的对应位为零。三份取得 DDR 驻留的 Linux 转储在 DDR 退出后 1.272–1.321 s 保留了 AOP 的槽选择事件，均为电压地址 `0x40600` 的槽 8、命令 1。该事件在固件即将更新命令时写入。第 56 代 AP 也收到 `s7i.v` 恢复电压消息的应答。该更新与 UFS 的 MODE 写入分别经过 RF PDC 与 APPS RSC。RF 触发时刻和入睡期间的 VRM 聚合仍须单独观测。

RPMh 驱动在注册时应用设备树初始模式，旧代码随后会用上电读回覆盖模式缓存。已回移[稳压器子系统的修复](../../../patches/linux/7.3/0051-UPSTREAM-regulator-qcom-rpmh-preserve-initial-mode.patch)并编译 ARM64 驱动。S7I 在挂起期间的负载切换仍需测量。

Linux 的 FTSMPS525 驱动已有 MODE 3／7 的映射，现有负载调节逻辑选择的却是 NORMAL／IDLE，只加设备树的负载调节属性无法复现原厂切档。对照的稳压器只对 S7I 使用原厂的 200 mA 阈值，UFS 在运行时持有自己的 210 mA 请求。稳压器框架只汇总已启用的直接引用。下游 LDO 的负载不自动计入 S7I，所以试验保留共享电源的使能和电压，核对无线和下游负载。

用 RAM 根系统验证挂起切档，UFS 无挂载、无交换空间，块设备只读。主控普通挂起返回并确认设备为 SLEEP、链路为 Hibern8、BKOPS 和待刷写均关闭后才撤票。主控恢复的 `setup_clocks(PRE_CHANGE)` 已经可能打开 lane clocks。PWM 的同步应答和实际 MODE 回读要早于主控恢复，安排在 IRQ 仍可用的设备 PM 阶段。UFS 错误恢复和时钟解门控也可以绕过常规恢复序列。PM 核心报告父设备恢复失败后仍会调用子设备回调，因此单纯返回错误不足以阻止存储访问。RPMh 写入超时后软件缓存可能仍为上一次值，恢复必须能实际重发 PWM 并读回。先用 `pm_test=platform` 校准阶段与回退，再进入 RTC 窗口。 [主线稳压器框架](https://github.com/torvalds/linux/blob/master/drivers/regulator/core.c) · [主线 RPMh regulator](https://github.com/torvalds/linux/blob/master/drivers/regulator/qcom-rpmh-regulator.c) · [主线 UFS PM](https://github.com/torvalds/linux/blob/master/drivers/ufs/core/ufshcd.c) · [主线 Qualcomm UFS 时钟](https://github.com/torvalds/linux/blob/master/drivers/ufs/host/ufs-qcom.c) · [内核挂起分阶段测试](https://docs.kernel.org/power/basic-pm-debugging.html)

RAM 根切档对照使用同一合批 Image 和 DTB。基线与切档组共用 UFS 的 210 mA 负载请求。先保留 PWM 做 60 秒 RTC，随后启用切档，用 `pm_test=platform` 确认 MODE 3 写入、PWM 恢复及 UFS 状态，再做同长度 RTC。设备 PM 的 late／early 回调记录 S7I MODE、UFS IRQ、链路及后台操作状态。每个窗口后比较同一块 UFS 只读设备的 4 MiB 直接读取哈希，分别保存四个驻留计数。第 56 代实机已确认 USB 在线时 `piano_mca_suspend()` 返回 `-EBUSY`，连分阶段测试也会在到达 UFS 之前中止。暖重启日志校准可接线，设备 PM 和 RTC 对照都要拔线。无实际 RTC 驻留的结果不能用于判定 AOSD。 [Piano MCA 的挂起策略](../../../patches/linux/7.3/0384-LOCAL-power-mca-direct-charge-session-pm.patch)

第 56 代在电池供电下完成 `pm_test=platform`，同一启动中的成功计数增一、失败计数不变，未进入 PSCI 睡眠。实际 UFS 轨迹先是 WLUN 进入 SLEEP／Hibern8，再到主控挂起。主控恢复返回时仍在 SLEEP／Hibern8，约 2.97 ms 后 WLUN 恢复完成，设备与链路为 ACTIVE。这个顺序为 S7I 的恢复位置提供实机依据。RAM 根已确认 UFS 和电池容量节点就绪。固件在运行设备树为 RTC 注入 `offset` NVMEM 单元。加入 `nvmem_rmem` 后，RTC 成功注册并使用该偏移。把随 initrd 打包的固件加入搜索路径后，ADSP 启动，UCSI 电源节点可读。MCA 仍在注册 USB 接口保护时延迟探测。折叠 DTB 的两处属性引用同一条 PM8550 GPIO，正常第 56 代经 `gpio_shared_proxy` 提供 `connector-isolation`，隔离的诊断 initrd 加入此模块后，MCA 完成绑定，`online` 和 UCSI `present` 均确认拔线，RTC 和 UFS 验证通过。 [RTC 时间偏移注入](../../../uefi/components/rtc/PianoRtcOffset.c) · [共享 GPIO 代理](https://github.com/torvalds/linux/blob/master/drivers/gpio/gpiolib-shared.c)

RAM 根复现 CXSD／DDR 需要完整的驱动依赖。缺少 PCIe 上电和 MSM 显示模块时，60 秒窗口只得到 APSS 驻留。加入这些驱动后，GCC／GPUCC 已同步，RPMh 电源域供应者仍等待 DisplayPort。补入 KTZ8866 背光、PMIC GLINK Alt Mode 的 DP 热插拔桥、Qualcomm LPG 等生产模块后，DisplayPort 已绑定，三个供应者均为 `state_synced=1`，两路 DSI 进入运行时挂起，MDSS 已断电。WLAN 还需显式加载 `qrtr_mhi`，实测其绑定 `mhi0_IPCR` 后出现 `wlan0`。

补齐这些依赖后，RAM 根首次取得约 55.79 秒 CXSD／DDR，AOSD 仍为零。窗口内有 CESTA mode 2 应答 `0x20001001`，MDSS 的 noirq 读回为 `0x0222f802/0x04088000`。XO／RF 最后一个 ACTIVE 零票均收到应答，MC4／SH5 的 SLEEP／WAKE 票与完整系统一致。UFS 挂起和恢复早期均为 SLEEP／Hibern8，S7I MODE 保持 7。入睡前有一次 I²C 适配器挂起后的传输 WARN。采集脚本把 1132 字节的模块清单转写到只接受至多 1024 字节的 `/dev/kmsg`，因此提前退出，缺少 WARN 调用栈和 RPMh SLEEP／WAKE 缓存读数。已修正采集器，后续由 ESP 直接保存完整内核段落并复核这条 WARN。

这一基线沿用默认 PWM。WCN7861 的 RFA1P2 直接取电于 S7I，当前驱动对这路供电声明的负载为零，因此框架的负载汇总还不足以确认无线在役时可以切到 retention。Linux 在 PCIe 根端口的 `suspend_noirq` 中停链并按端点策略撤无线电源，在 `resume_noirq` 中重新上电。UFS 试验的 `suspend_late` 提早于撤电，`resume_early` 晚于上电。RAM 基线的 APPS RSC 在挂起 noirq 开始后 30.273 ms 已应答 1256 mV，恢复 noirq 开始后 6.756 ms 已应答 1312 mV。这组数据给出 AP 的电压请求。切档还需核对 GPIO16 的 WLAN_EN、PMIC 的 BT_EN 及电源时序器的实际停用，并保持 PCIe 及其时钟供应者已同步。原厂 GPIO18／19 复用可在 PWM 基线上独立验证。 [Piano 的 PCIe 电源时序补丁](../../../patches/linux/7.3/0251-EXTERNAL-pcie-qcom-piano-reset-and-clock-order.patch)

S7I 的只读校准用无状态设备链接把诊断设备放在 PCIe 根端口和 UFS 主控之前恢复。`pm_test=platform` 覆盖两端 noirq 回调。RPMh 完成中断使用 `IRQF_NO_SUSPEND`，同一 RTC 的 noirq 阶段已看到 ACTIVE 命令应答。校准需证明在 PCIe 停链之后、恢复回调之前都能读回 MODE 7，且这时 UFS 仍为 SLEEP／Hibern8。恢复回调失败后 PM 核心仍会继续调用消费者。真正切档需要把消费者的恢复与 PWM 应答和读回绑定。SLEEP／WAKE TCS 是另一条待验证路径，AP 编程 TCS 的记录只证明了写入槽位，原厂已测到的是 ACTIVE 模式切换。 [Linux 设备链接](https://docs.kernel.org/driver-api/device_link.html) · [Linux 挂起中断](https://docs.kernel.org/power/suspend-and-interrupts.html)

在相同 CN0 合批 Image 和 DTB 的完整 NixOS RTC 窗口，S7I 只读探针在 `suspend_late` 和 `resume_early` 都读到原始 `0x80000007`，RPMh 返回 0。两端的 UFS 设备均为 SLEEP，链路为 Hibern8，主控 IRQ、BKOPS 和待刷写均关闭。现有 RPMh 稳压器驱动用 `GENMASK(2, 0)` 解码 MODE，因此两次都是 PWM。后续验收保留原始响应并仅用低三位判档。此次有效窗口仍无 AOSD，显示此前缺失的是可验证的实际切档对照。两个回调的读数只覆盖入口和恢复边界，挂起驻留期间的实际模式还需单独取证。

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

原厂设备树指定 GPIO18 为 `wcn_sw_ctrl`、GPIO19 为 `wcn_sw`。量产 CNSS 在探测时分别选择这两个状态。第 56 代实际管脚均读到 `func0`，无内核所有者。合批折叠 DTB 的 WCN7861 PMU 默认状态只引用 WLAN 和蓝牙的使能管脚。已生成同一 Image 的对照 DTB，在 PMU 默认状态追加原厂两路复用，保留原供电和使能。

第 56 代清醒时通过 pinctrl debugfs 分别切换两路，再同时切换。硬件读回为 `func0/func1`、`func1/func0`、`func1/func1`。三组各收到对工作机的 3 个 ICMP 回复，蓝牙 `hci0` 持续存在。恢复后两脚都回到 `func0`，原 pinctrl 所有权和启动 ID 不变。 [主线 SM8750 pinctrl](https://github.com/torvalds/linux/blob/master/drivers/pinctrl/qcom/pinctrl-sm8750.c) · [Linux pinctrl 调试接口](https://docs.kernel.org/driver-api/pin-control.html#debugfs-files)

第 56 代在同一启动依次用原配置、两路原厂复用、恢复原配置完成三轮 45 秒 RTC。三轮均由 IRQ 244 唤醒，Wi-Fi 回连，`hci0` 在挂起前后均存在。第二轮进入和恢复均读到 `func1/func1`。APSS 分别增加 43.523、39.097、43.667 秒，CXSD、DDR 和 AOSD 在三轮均为零。三轮均出现旧内核 PCIe L2 超时。第三轮另有 `a98000.i2c` 取消命令超时，同阶段 Nanosic WN8030 磁吸键盘控制器 IRQ 读返回 `-ENXIO`。这次对照验证了引脚保持和无线恢复。RF PDC 的同窗记录与有 CXSD／DDR 的 AOSD 对照仍待补齐。

发布版与 NixOS 共用[WLAN PDC 引脚覆盖层](../../../linux/dts/piano-wlan-pdc-pins.dtso)。打包前后对比只增加两个复用组和它们的符号，并在 PMU 默认状态末尾追加引用。打包后的 DTB SHA-256 为 `58c1b60c8522e770b2769164d2b2c43ac7c22e07224581c598b67c4ae91799cd`。RTC 的引脚验证采用现场切换，正式打包结果需要再做冷启动和挂起验收。

应用处理器侧的中断 PDC 与 AOP 的睡眠序列使用不同的寄存器窗口。原厂 PDC 驱动在设置触发类型时也更新 SPI 配置，主线驱动更新 PDC 和父 GIC。第 56 代清醒时读到 PDC 版本 `0x30800`，原厂和主线都按 v3.2 以上的布局解释。六段映射中仅 PDC1／SPI746 启用，对应 PMIC 仲裁器上游中断。PDC 的电平触发配置与 SPI 配置位一致，符合原厂驱动的写法。Piano 两边的驱动都沿用固件设定的直通模式，主线 X1E 模式切换对本机不生效。挂起最后阶段的配置仍须独立采样。 [小米 PDC 驱动](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/45fb9bd6ae5ba2942fc1d53e4b6b46ef76992f71/drivers/irqchip/qcom-pdc.c) · [主线 PDC 驱动](https://github.com/torvalds/linux/blob/master/drivers/irqchip/qcom-pdc.c) · [Qualcomm 的 PDC 模式说明](https://lists.openwall.net/linux-kernel/2026/07/07/1037)

USB 在拔线设备角色下跳过主机唤醒专用的 HS PHY L2 检查，正常挂起组已不再报该告警。原厂主机 eUSB2 的极性、互联、PIPE 时钟、Type-C 和蓝牙的 UART、IBS、PDC 配置仍有差异。禁蓝牙并得到 RF 零票已有有效 AOSD 阴性；USB3 主机、扩展坞和 DP 恢复需要接入外设验证。 [USB PHY L2 检查](../../../patches/linux/7.3/0035-UPSTREAM-usb-dwc3-qcom-check-l2-host-wakeup.patch) · [蓝牙](bluetooth.md)

SMMU（系统内存管理单元）内建的两次冷启动中，IOMMU 与 GENI QUP、UFS、DWC3 的分组均早于 `/init`，没有再出现 late IOMMU probe。合批 RTC 无 IOMMU fault。标准 initramfs 能启动同一合批内核，早期最小 initramfs 缺模块化 QRTR 及其传输，QMI 初始化失败的现场记录不足以确定是它导致。Android ABL 与 SunUEFI 分别准备外设后进入内核。两边使用相同的 AOP 和配置有哈希依据，TZ/HYP 和启动交接对入睡时有效硬件票的影响仍要从同相位测量确定。 [UEFI 设备交接源码](../../../uefi/components/product-handoff/PianoLateHandoff.c)

### 正常使用功耗

Linux 功耗补丁前后分别用约 151 s 电池窗口采样，KMS 实际模式为 3200×2136、120 Hz，背光 2047/2047。亮屏空闲由 9.02 W 到 9.01 W；同一 1080p60 H.264 全屏硬解视频由 13.93 W 到 11.48 W，CPU 活动由 14.72% 到 10.43%，输出掉帧由 52 到 151。无显示输出的 1080p60 与 2160p60 硬解无掉帧。配对结果应与掉帧一起解读。原厂在同亮度、模式和片源下的功耗，以及长时间视频续航，仍需独立采样。标准桌面测试也应同时记录恢复后 Wi-Fi 关联、音频、显示和存储的状态。

## 取证能力

| 手段 | 已经取得的观测 | 限制 |
| --- | --- | --- |
| Linux／Android tracefs 与公开统计 | RTC、PM 阶段、SS3、RSC 命令和 APPS／CXSD／DDR／AOSD 前后值可对齐。恢复后 Wi-Fi 失联有时可从本地日志证实为关联阶段。 | 软件投票的最后一次应答、QMP 返回成功及当前 IRQ 配置均需与硬件聚合分开。 |
| 实验入口的选择和回退 | 以日常第 56 代为目标重试 `bootctl set-oneshot`，`SetVariable` 返回 `EFI_UNSUPPORTED`，Linux 将其映射成 `EINVAL`。短名实验项和日常项均写入失败。同板用 `+1` 和等长改名的 `+1-0` 探针启动正常第 56 代，屏蔽成功确认后两次计数均未减少。另试由 systemd-boot 加载 EFI 驱动，先消耗启动分区请求，再写易失的一次性变量。校准仍进第 56 代原入口，请求仍在，临时文件已清理。 | 变量写入和文件计数是两条路径。当前证据还不能区分 EFI 驱动未运行与文件打开或删除失败。其他固件上的 `BootNext` 验收须用该固件的实机另行证明。 |
| 从运行系统装载测试镜像 | 第 56 代的 kexec-tools 2.0.32 校验并在内存中装载了已暂存的 S7I Image、initrd 和 DTB，随后成功卸载。启动 ID 与引导配置哈希均一致。 | 装载器因无法打开 `/proc/kcore` 给出 VA_BITS 警告。实际交接未执行。kexec 跳过固件启动，拿到这种入口的驻留数据时应保留同入口基线。 |
| RAM 根启动日志 | ramoops 回收了 UEFI 日志。RAM 根的 Linux 日志已通过 Linux 启动分区（ESP）取回，含启动 ID、模块装载和就绪失败原因。ESP 用 UFS LUN 与分区号定位，运行系统的第 35 分区位于 LUN 0，LUN 4 也有同号分区。 | 准备阶段和 PWM RTC 基线的记录均可从 ESP 取回。切档后的记录在核对 PWM 恢复和 UFS 直读后保存。进入挂起前卸载 ESP，并将 UFS 块设备设为只读。 |
| AOP WLOG、返回环和 MiniDump | 原厂阳性、主动阻止和 Linux 有效阴性的 DDR 边界已与早期 RSC/PDC 时间戳对齐。九份完整转储的 44 条有效深等待返回记录中，`0x0027103c` 都为 `1`。 | 三份有深等待的 Linux 转储中，通用 IRQ/CSR 快照在深等待后 3.68–4.24 秒被特殊浅等待覆盖。原厂阳性在 2.41 秒后也被覆盖。用窗口锚点确认新转储，准入判据需要在入睡阶段触发采样。 |
| RPMh 读回与 DDRPC／RBSC | DDRPC 在原厂阳性和 Linux 有效阴性中都可见入口后全零。RBSC 有 CXSD 稳定前以及恢复期的记录，按 AOP 时钟对齐。 | 量产固件在单独的活动轮次采样 RBSC，该轮跳过深 WFI。监视器和深等待共用软件定时器队列。将 `dur` 降到 1 ms 会压缩深等待所需的 1.5 ms 空闲窗口，原厂对照应保留监视器关闭的样本。 |
| 原厂 CoreSight ETF | 已测试 SWAO DSB、CMB、边沿和 DDR LPI。一次 DDR LPI 试验首窗原厂 AOSD 130 次，开启和后来关停后的窗口 DDR 持续缩到毫秒量级。 | ETF 无挂起阶段有效帧。开关追踪后的差异也包含同次启动的状态变化。 |
| 片上数据采集（DCC） | 原厂 Android 已绑定 `dcc_v2`，Build ID 与归档 OTA 一致。清醒时从 `/dev/dcc_sram` 完整读回 4096 字，全为零，原厂驱动尚未选择链表。三份原厂转储中的 16 KiB `KDCCDATA` 也是全零。Linux 的 DCC SRAM 哨兵读回失败。 | 全链表预检遇到第 6 号硬件锁。此时驱动未启用、配置为空，SRAM 仍全零。原厂运行 DT 的 `dcc-ram-base` 为 `0x10084000`、长 16 KiB，绑定定义为主系统拥有的 SRAM。原生驱动跳过未由本驱动配置或启用的链表。第 0 号空闲链表通过原生接口启用后，触发前读回的 4096 字仍全零，描述符及填充值都未出现在 SRAM 中。两次均在触发前停止，确认停用、清配置及 SRAM 全零，并恢复诊断开始前的选择器 5。原厂最初的未选状态待设备重启恢复。下一步在首次启动且链表仍归 AP 的条件下，同一时刻核对链表基址、锁位、配置字和 SRAM。拿到可重复的描述符回读后再评估硬件触发。 |
| SCM、QMP 和 SMEM | 第 56 代可以通过标准 `qcom_stats` 读取 AOSD。用 SCM 分别读取 AOSD 类型对照字和 `MSGRAM7` 的 `DBG_UNLK` 槽，两次均返回 `-EINVAL`。九份转储中的实际 QMP 回调表一致，共 12 个已注册类别。 | 已识别的 QMP 统计结果使用 `MSGRAM2` 或 `MSGRAM15`，缺少 `MSGRAM7` 服务计数的读取接口。XBL 导出的物理地址只证明转储范围，AP 正常运行时的直接访问权限仍缺资料。现有 SMEM 转储目录也未提供对应表。 |

从对应全球版 OTA 的 `vendor_boot` 取出的 `dcc_v2.ko` 与原厂实机的 Build ID 相同。量产模块直接映射设备树的两个区间。首条链表启用时先用 `0xde` 填 SRAM，再写描述符。`/dev/dcc_sram` 对同一映射做 32 位读取，`enable` 的读值则来自驱动内存。有效的 16 KiB 回读全零发生在触发前。OTA DT 和第 56 代运行 DT 的配置窗口、SRAM 地址与 `dcc-ram-offset` 均一致。量产驱动没有旧 `qcom,dcc` 驱动的时钟申请和独立 XPU 操作，旧平台的初始化方法不能直接套用。 [小米 DCC v2 源码](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/45fb9bd6ae5ba2942fc1d53e4b6b46ef76992f71/drivers/soc/qcom/dcc_v2.c) · [旧 Qualcomm DCC 驱动](https://android.googlesource.com/kernel/msm.git/+/53d803404aba83289b0d9f2c88460bf146a86d97/drivers/soc/qcom/dcc.c)

原厂设备树另有 IPCB 和两个 SPMI 触发生成单元（TGU），三者的 APB 时钟都来自 AOSS 的 `qdss`。量产 `coresight-tgu.ko` 的七个 sysfs 属性均只可写。启用和停用各增加一次运行时 PM 引用，只有停用路径归还一次。按该版本的代码，一次开关会留下额外引用，可能在停用后仍保持 QDSS 时钟请求，从而改变 AOP 的 PDC 全局掩码。第 56 代的三个设备都未绑定驱动，运行时引用和 `qdss` 计数均为零。目前缺少 Sun 对应的输入位和输出接线。取得接线资料后，先在原厂清醒时用已知事件验证输入与输出，再比较只持 QDSS 时钟和启用触发器时的驻留。停用后核对 PM 与时钟引用回到基线。 [小米设备树](https://github.com/MiCode/kernel_devicetree/blob/7333e86a6e64060ba1c9e93678fc75b5f591c3aa/qcom/sun-coresight.dtsi) · [Qualcomm TGU 提案](https://lore.jethome.com/lkml/b66bd620-e0a2-4869-9cfc-94364f772f64%40oss.qualcomm.com/T/) · [Linux 6.6 运行时 PM](https://github.com/torvalds/linux/blob/v6.6/include/linux/pm_runtime.h)

量产 XBL 在完整转储模式下会登记 `DCC_SRAM.BIN`（`0x10080000`，32 KiB）和 `DCC_CFG.BIN`（`0x100ff000`，4 KiB）。前者完整覆盖 AP 使用的后 16 KiB，后者可独立核对控制器配置。检查过的 17 份本地归档均缺这对完整区段。mini 转储中的 `md_DCC_SRAM.BIN` 只覆盖前 16 KiB，AP 区另由 `md_KDCCDATA.BIN` 提供。原厂驱动的不同触发与输出方式都先在同一 AP SRAM 中写描述符。完整转储只有在已知描述符和锁状态能跨重启保留时，才能帮助区分写入失败和复位清除。 [Qualcomm DCC 绑定](https://android.googlesource.com/kernel/msm/+/cc4f613cfcde9e379c409d43ffd7fc9e64427363/Documentation/devicetree/bindings/soc/qcom/dcc.txt) · [主线 SCM 转储模式](https://github.com/torvalds/linux/blob/master/drivers/firmware/qcom/qcom_scm.c)

## 优先调查项

1. 寻找能在 AOSD 进入前保留 SoC sleep 请求、确认、PDC 等待向量或硬件定时状态的观测路径。DCC 在原厂和 Linux 都卡在触发前的描述符读回。需要取得 SRAM 访问条件的新证据后再复测。用原厂允许、主动阻止、再允许校准同一时钟和窗口，并复查采样本身是否改变驻留，再对照 CDSP 在役的合批 Linux。
2. 针对原厂已定位的 UFS 上游负载路径，在 RAM 根环境验证 Linux S7I 切档。保持无线和下游供电的安全约束，在退出 Hibern8 和主控 I/O 前确认 PWM 应答和读回。另按 GENI I²C 控制器核对 MX 的时钟投票以及剩余的 retention 请求，保留未开栈追踪的相邻对照。用产品配置复核 CN0 恢复，并检查 Iris 硬解、停流和二次开流。
3. Linux 出现 AOSD 阳性时，要求硬件计数、进入／退出 tick 和公开字段对应同一次 RTC。随后在同镜像做基线、累计变更与逐项撤销，确认必要的改动。用正式产品 DT 复测 RTC、电源键、重复挂起、Wi-Fi、UFS 和桌面恢复，并检查超时、Oops、IOMMU fault、非预期重启和数据错误。

## 原始记录的复核

公开源码、项目补丁与同板实测对应上述结论。原始 trace、转储及 OTA 解包文件留在采集归档。重新审查结论时，可按下表的相对路径和 SHA-256 定位对应的统计摘录，同时核对同一启动的 RTC、计数快照及事件时序。

| 统计摘录 | 归档中的相对路径 | SHA-256 |
| --- | --- | --- |
| 原厂允许／阻止／再允许的 RTC 窗口表 | `android/compare/matched/windows.tsv` | `5a9b0185fbe98f0e7468cd993a314eed34687a7f02995fcf0541e323d8bce676` |
| 五份原厂与 Linux 转储配对的 23 个 PDC 返回窗 | `code-audit/pdc-sequence/lock-return-windows.tsv` | `28fe7c56829554e1add2efeb36cf169bc0627f17a2980d16caf33fe6844df59a` |
| 九份转储中 AOP 服务计数与公开睡眠统计 | `code-audit/pdc-sequence/service-counter-crosscheck.tsv` | `8b3076e2b3441afbec4d159994e26543380739e62208aabfa9c797da317cbb35` |
| 九份转储中的 PDC 掩码、跟踪分支状态及握手记录 | `code-audit/pdc-sequence/pdc-handshake-guards.tsv` | `a17e87c82745ead96406d1e768761f7083ac1c1ad4cd421adb7e9952f8a18f1e` |
| 九份转储中的 QDSS 请求及全局掩码 | `code-audit/pdc-sequence/qdss-pdc-mask-state.tsv` | `089cd9dfb417cd02e61bab20f3043cba5f4bc5ca99448e13b8194bbd2e5b2466` |
| 第 56 代清醒时的 QDSS 时钟和 AOSS 事件 | `code-audit/pdc-sequence/gen56-qdss-readback.txt` | `a0574dd88015a7b1ed433b172e5d8ea426603b91cfdd74c0ecf8aa13fe74af5a` |
| 量产固件中 RF／BB 对 S7I 命令的启动使能 | `code-audit/pdc-sequence/wlan-pdc-s7i.tsv` | `3aa8e4659d2c0e821d7968e1e36b23c35df2bceb3d7f77bce402bb5535817c51` |
| 量产 AOP External Log 中 WLAN PDC 槽选择 | `code-audit/pdc-sequence/wlan-pdc-log.tsv` | `23b03681b1eabbc6d7120399954890fb8cbeb5c3a45a8542d269e1c8d5437656` |
| 第 56 代的 WLAN SW_CTRL 引脚读数 | `code-audit/pdc-sequence/gen56-wlan-pins.txt` | `3bb08dd2ab6f7bded5f7cb1a10123b4a75e442026fa9fdb359d05622a686c721` |
| 第 56 代清醒时切换并恢复 WLAN SW_CTRL | `code-audit/pdc-sequence/gen56-wlan-pinmux-probe.txt` | `f9007868140e0c3ad9733951582d15c48eefbb8121821345b61c0a3fa354b606` |
| 第 56 代 WLAN SW_CTRL 三轮电池 RTC 对照 | `linux/gen56-wlan-pinmux-rtc.wauubd/rtc.tsv` | `ea043bb5e47ac26abe2d30e2a22a4aff9016186975a9664d772dbacb71a6d6d3` |
| 对照 DTB 的 WLAN SW_CTRL 修改 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/cumulative-build/wlan-pdc-pinmux/dt-diff.txt` | `7016a59b37dac7380bedb490e284786c5e5a951319b669e1fb64396b3cb646db` |
| 第 56 代一次性启动变量的 EFI 返回码 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/oneshot-runtime.WrOU1b/efi-runtime-status.txt` | `8fbea23ea06d7c0ee9f5c54d020cb917cbc3f664b165c32ce36a702435490d9c` |
| systemd-boot EFI 驱动的一次性选择校准 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/sd-boot-oneshot-driver.cyR5HL/calibration-first-boot.log` | `2433daf21c1824dcc928c48fc7494453dfac609ed4bfa572a0129da112be5683` |
| 第 56 代等长启动计数探针 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/boot-count-width.w8Jv1y/first.txt` | `f6f5eef07cec27a9f2825c404139c5411af0f548a786270697778a674c473285` |
| 量产 TGU 接口、运行时 PM 与 QDSS 时钟链 | `code-audit/pdc-sequence/tgu-control-path.txt` | `b600e1041915ee701ecf8a02511f569f16d4f3e9386e3832b8960a1692f259a3` |
| 第 56 代 TGU 绑定与 QDSS 时钟读数 | `code-audit/pdc-sequence/gen56-tgu-inventory.txt` | `8bbddcee9691b11008d1043f88191ec11107ca2357b64f0b3b4115942c1b1f08` |
| RAM 根 ESP 的 UFS LUN 与分区定位 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/cumulative-build/ram-rtc-startup-checkpoint.bF136i/esp-selector-device.txt` | `959bdbfcae6d0918aa404611c5fb4488f39c21dfdd56853b6377874964faf883` |
| RAM 根启动检查点与就绪失败 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/cumulative-build/ram-rtc-startup-checkpoint.bF136i/trial.e0c612a6a7243e0d/console.log` | `5f325f4a6638bb9b6ede90de337f610474406f9efecebed2a14cf90feb987c89` |
| 运行 DT 的 RTC 单元与诊断 initrd 依赖 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/cumulative-build/ram-rtc-startup-checkpoint.bF136i/ram-readiness-dependencies.txt` | `0dbed2da6c85be28c567c4504962034dad49782475c8468f99c32e3626284c45` |
| RAM 根的 RTC、ADSP 与 USB 接口保护探测 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/cumulative-build/ram-rtc-readiness.mYWyH2/trial.ba207379becf1d05/console.log` | `8d842453d3e4a5cbaa915460851d0e0ac8e05d84c1d6d78a7bd57e12ab753117` |
| 第 56 代 USB 接口保护 GPIO 的实际绑定 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/cumulative-build/ram-rtc-readiness.mYWyH2/gen56-shared-gpio.txt` | `cea71854e3adc317e184d23d0e6fa23377baa727c2f85a0cece9302356b74bc4` |
| RAM 根 PWM 基线的 RTC、UFS 和电源状态 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/cumulative-build/ram-rtc-shared-gpio.OtuPYk/trial.7e78cda5a3e178e5/console.log` | `7db8a930750804793d4962d191fd76249297867d69070debfc09b31c9ddefa69` |
| RAM 根与有效完整 NixOS 窗口的初始化差异 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/cumulative-build/ram-rtc-shared-gpio.OtuPYk/analysis/reference-prerequisites.txt` | `645af574ce7ff92df3626b9080baec7678235fe8a53f80dbb07d5064f7f4ab75` |
| RAM 根启动参数与完整 NixOS 的 PCIe／显示绑定、S7I 供电读数 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/cumulative-build/ram-rtc-pwm.rKsvop/reference-pci-binding.txt` | `e4279df184adb5f604983d59670976945b1a550f47523dfb3674081992483480` |
| PCIe 上下电与 UFS S7I 切档回调的顺序 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/cumulative-build/ram-rtc-pwm.rKsvop/s7i-pm-order.txt` | `9a0fc1cdcbfd279cc7e73f8db4b9a72f74bb0b8532a6d3f04a7939eaabd92570` |
| RAM 根的 RPMh、DisplayPort 和背光依赖 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/cumulative-build/ram-rtc-pwm.rKsvop/trial.c2f4737dc837271d/console.log` | `eec699978bee1afeb452a30ede45ebb107dab4ba0356bbd79be289ac73f6c8e5` |
| 第 56 代背光、USB-C DP 桥和相机 LED 的驱动 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/cumulative-build/ram-rtc-pwm.rKsvop/gen56-missing-suppliers.txt` | `6cec97783e45c2e61c838d9945e64a9213ddc21f46369849b79506c6dc6eb391` |
| RAM 根的三个供应者同步、显示关断与 RTC 前检查 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/cumulative-build/ram-rtc-pwm.rKsvop/trial.f9833421d02f5cb2/console.log` | `716bec07881538b713f47f0f50faafe28a7a041c5d9bf2e159c1f5d6f6d374fc` |
| 第 56 代 WLAN 的 MHI IPCR 与 QRTR 绑定 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/cumulative-build/ram-rtc-pwm.rKsvop/gen56-wlan-transport.txt` | `ade031566175f2c404e3d73b0e77e6eefb9d88aea59e62a2aefd7aa2c279b877` |
| RAM 根实际 RTC、驻留、UFS 恢复和 I²C WARN | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/cumulative-build/ram-rtc-pwm.rKsvop/trial.68c5ff6019904f86/console.log` | `96596e3d9d3a37a82b91e18733238cb143ede3dbe845240af661e4be79e43f8d` |
| RAM 根的 S7I 电压请求与 noirq 边界 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/cumulative-build/ram-rtc-pwm.rKsvop/s7i-wlan-noirq.tsv` | `e74e77eb77e5ad3b0270dca31afe72d3bd4b90c4dda651ab5057b88d621436d1` |
| S7I 测试镜像 kexec 装载和卸载 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/cumulative-build/ram-rtc/trial.14a3039e1b924924/kexec-load-preflight.log` | `65845f98af092fac7f99d4bbb5ad771a7ca2082bc65a38dbf5fae3acf3942ed7` |
| AOP 固件运行时 QMP 回调表 | `code-audit/pdc-sequence/qmp-runtime-handlers.tsv` | `28d893f746c4d55adbe863e197cfcc45169ff713ed4f15506de1a6a532bf8867` |
| 第 56 代 SCM 对照与服务计数的独立读取 | `code-audit/pdc-sequence/live-scm/gen56-scm.txt` | `c2ac5c58f0cc98b476dd4e277f4652fcfef870fa4da99699c109ec3ae3944cc9` |
| 原厂与 Linux 九份完整转储的深等待返回和 IRQ 快照 | `code-audit/pdc-sequence/aop-return-snapshot.tsv` | `caf2eb6e8d3646a07c223923b89bd840f331ade27cf929414158dc4d4c719555` |
| PDC 九路时间戳对照 | `code-audit/pdc-sequence/timestamp-windows.tsv` | `276a620aad74ce81090f485e2cb5d9a730efd0d35d85e1a96892dc036c94d7c4` |
| 合批内核只修正 VideoCC 后的 RTC 驻留统计 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/mode2-headless-ufs-no-bt-soccp.0Yn1nh/videocc-rtc.tsv` | `8f54fc13a4dde2aadeecb51987e7f8feff21008e05a88b8fe5b4dadbfd5b8214` |
| CN0 修正后的 RTC 驻留统计 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/mode2-headless-ufs-no-bt-soccp.9Pux4e/cn0-aoss-rtc.tsv` | `5fc1a28e72b7b17f17772a13db221703a85fc8e751d57558ca5a9b4c8c8b9a97` |
| Linux AOSS debugfs 的禁止和允许应答 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/mode2-headless-ufs-no-bt-soccp.9Pux4e/evidence/deep/aoss-debugfs.trace` | `587034daff833edb005684f1b27a051360be5ce4289478f9378bc89feb7ad09b` |
| 量产 DCC 模块身份、SRAM 访问和两边硬件资源 | `code-audit/pdc-sequence/dcc-stock-access.txt` | `507a1bc2506c2b65c84f8c1ce031fa89568d0d241f07081f5587f6fa7325ad88` |
| 原厂 DCC 驱动身份、链表状态及 SRAM 清醒读回 | `android/compare/rail-owners.pjl9qy/dcc-preflight.log` | `238f2f0e87fd675916b2fbadfb254bbd7d4fa7c68ecb17c72608fcb92dda6a59` |
| 三份原厂转储的 DCC SRAM 完整性 | `code-audit/pdc-sequence/stock-dcc-minidump.tsv` | `fc546bbd3c835b2ac12816517c74a02cdedcd09d2590620c34dedfa85f37968f` |
| 量产 XBL 完整转储中的 DCC 区段 | `code-audit/pdc-sequence/stock-dcc-full-table.tsv` | `c3e96adf0556d75592723ab11d534b9c4b2027951cacb9c64f987f58fb5bc931` |
| 现有 DCC 转储区段的目录核对 | `code-audit/pdc-sequence/dcc-dump-inventory.tsv` | `75c5db0bb858f89ae14557bceaee5686b5e2041cc14d7bf5172814dca3f7ad66` |
| 第 56 代 PDC 与 SPI 触发配置读回 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/pdc-spi-readback/gen56-readback.txt` | `4c19d22607427da034ad678fd97f84cc5e74479b5a5022b345d61f0bf85e1cc3` |
| 42 个原厂窗口及三个 Linux 窗口的 AP MX 写票 | `code-audit/pdc-sequence/mx-active-windows.tsv` | `60ac8019d7b2efa7a2c39cffc1b8a2c1b0719869a538303198ea107798ec0bda` |
| 第 56 代电量计绑定、GENI 时钟与 RPMh 同步状态 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/cumulative-build/mx-i2c-test/gen56-live.txt` | `ef110f5bf6062d96ad8b42e95c3f63921c9668d2c261319c7b1ee5a4c0c0e101` |
| 两路电量计 I²C 的 MX 工作票对照，合并 DTB 差异 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/cumulative-build/mx-i2c-test/dts.diff` | `5ad9482fc087799d46cb813d346da92ef1463f05a6f32337291b21626626676c` |
| RAM 根合并对照返回后的原始 ramoops | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/cumulative-build/ram-rtc/trial.34ebc05f755477c5/returned-console.raw` | `6ad81e60ded7671a8d904029f266b96703273182aa7836ca495283a17b8990d9` |
| RAM 根第二次对照返回后的 ESP 票据与 pstore 状态 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/cumulative-build/ram-rtc/trial.4ff25d8f26790593/return-evidence.txt` | `5e62e2d90e2bc305c6375980f981b4d63a1c94512e6f643b2e70537e8a429712` |
| 完整 NixOS 合批 S7I 只读对照的 RTC 计数 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/mode2-headless-ufs-no-bt-soccp.9cNJ14/s7i-observer-rtc.tsv` | `44078ff1dadc6467ae2dde0a32903567e70465ac57526c7f5125ba6b45acb13b` |
| MX 保留档生效后的 RTC 计数 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/mode2-headless-ufs-no-bt-soccp.OyHbH0/mx-rtc.tsv` | `7b22e85afd002f70621a026815db47551c4975c62b32d29a4411b236cf1fad62` |
| MX 保留档的 ACTIVE 请求和应答 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/mode2-headless-ufs-no-bt-soccp.OyHbH0/evidence/deep/mx-votes` | `75fe4678b5ab647f892325953f6b792e035de667d6663175b73e2c2d1c3da3fa` |
| MX 最后一次 ACTIVE 请求与 Linux PSCI 入口 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/mode2-headless-ufs-no-bt-soccp.OyHbH0/mx-entry-timing.txt` | `ba279d0a276982a9556613864c4096e9cb38c959e5e8f01514b54eee5846e56d` |
| RAM 根校准的启动屏幕摘录 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/cumulative-build/ram-rtc/trial.0a24bd8140aa4618/screen-observation.txt` | `3ebc47ef708f3b25a8b0611ab04c03e47134a3f564a64355ec8fc1ac4472b195` |
| RAM 根校准返回后的原始控制台 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/cumulative-build/ram-rtc/trial.0a24bd8140aa4618/returned-console.raw` | `8a1cb76c8f012eccf0106eca6e1e0d6fb7564f33de39362128db24bd67999b55` |
| 早期暖重启校准返回后的原始控制台 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/cumulative-build/ram-rtc/trial.389900d6a732033c/returned-console.raw` | `5799bd192cbf6009da5c09cd190ab8dbbb57850956eb0ca39a44964ca7bc44c4` |
| S7I 入口与恢复早期的 RPMh 原始响应和 UFS 状态 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/mode2-headless-ufs-no-bt-soccp.9cNJ14/evidence/deep/s7i-pm-observer` | `30ef109e7001ac7062e0027a25a3019b08c62578088e60a951c59e61f9a8de72` |
| 第 56 代电池供电设备阶段的 UFS 挂起和恢复轨迹 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/cumulative-build/s7i-drms/platform-gen56-battery.Cg4sW6/trace.txt` | `182bfd3a0930e440d944d86143a9e7419cde804b612d4747fcf2580ee09fcbf8` |
| 第 56 代 USB 在线时 MCA 中止分阶段挂起 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/cumulative-build/s7i-drms/platform-gen56.AwsXdV/kernel.log` | `9f46c3250f0d4f2bde55ecae3a78e3ec57d925a28b190f173fdfe77d1b9cd477` |
| 八份原厂稳压器使能引用与 AOSD 增量 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/cumulative-build/mx-i2c-test/stock-mx-holders.tsv` | `473e9b0aa13b30f89453e3350a4327a92ced6d8af014fa8d9075e0b9a4da0c78` |
| MX 保留档独立对照，ARM64 对象已编译 | `linux/diagnostic-dump/cesta-source.PK93iI/rtc-ab/cumulative-build/mx-i2c-test/rpmhpd-retention/mx-retention-test.patch` | `5432fc9e19c24c906b05fcb930c63d843e51a6da827f0bc3f0ac36777f1d66c1` |
| 原厂 MX／S7I 入口和恢复调用栈 | `android/compare/rail-owners.pjl9qy/rail-owners.tsv` | `6efa2a07c72f404ff2143d9fdf6d5f2dcc3dd039fa88a86719141798f535041e` |
| 同启动 MX／S7I 三轮 RTC 统计 | `android/compare/rail-owners.pjl9qy/windows.tsv` | `e9ccaf26514a25eac3d21b2765efe477b5a9fd94fa5cf8ed8e85e27df8fd4bef` |
| 原厂运行中的 S7I 和 UFS 设备树属性 | `android/compare/rail-owners.pjl9qy/evidence/telemetry/s7i-live-of` | `64abab8fa43b65caa0a4471c5b16d1fdac32bb8105dad1d5af875ea3fe55c79b` |
| 原厂 DCC 第 6 号链表的锁与 SRAM 核对 | `android/compare/rail-owners.pjl9qy/dcc-after-attempt.log` | `bf41a4d3d111d76621a498288d5270f913adcde39ea4f2db6664ad5d932d1dd1` |
| 原厂空闲 DCC 链表启用后的 SRAM 回读及清理 | `android/compare/rail-owners.pjl9qy/dcc-armed-readback.log` | `e852e8ffd31b6a0b9b05d4bce8a1f397c9de32c375a45b37c59a3a505ed31f7d` |
| 原厂三次 S7I MODE 写入时间 | `code-audit/pdc-sequence/smpi7-stock-timing.tsv` | `404f9f6a3c38203cbe4a97abf9595a41c7398feddc478c256e5a2d3739b9ac24` |
| 原厂恢复期 S7I 模式、UFS 负载和 AOSD 同启动对照 | `code-audit/pdc-sequence/smpi7-stock-runtime.tsv` | `1d878b070a1daa61295c5d90cd2329475116bde0146f31a105622f454c42d7dd` |
| 第 56 代 RPMh 电源域同步后的 RTC 窗口表 | `sync2/windows.tsv`（第 56 代 DSP 采集） | `bf3b67b11e21f076d97e69281af60f7199850849e44279c6d61e6ebcb651e9a8` |
