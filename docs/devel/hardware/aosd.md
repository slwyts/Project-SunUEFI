# Piano 的 AOSD 与整机低功耗

Piano 在 Linux 下可以在电池供电时挂起到内存，使用 RTC 闹钟或电源键唤醒。2026-12-06 使用 Linux 7.3.3 和[本项目内核补丁系列](../../../patches/linux/7.3/series.json)（源码树 `f33ceee5a188a6a87be7ecb6d929ebdb1cc325da`）复测：20 分钟 RTC 窗口内实际 deep 休眠 1198.492 秒，CXSD、DDR 均驻留约 1198.47 秒，整窗平均功耗约 **0.080 W**，唤醒后 Wi-Fi 恢复。另一次联合验收还验证了蓝牙、显示和存储在同一启动下恢复。原厂 HyperOS 可进入更深一级的 AOSD；Linux 已执行常开处理器（AOP）的深等待指令，但这些实测中尚未观察到硬件 AOSD 计数增长。

普通挂起可用不等于 AOSD 已经实现，AOSD 为零也不意味着整机始终清醒。电源管理的默认行为见[桌面电源管理与睡眠](sleep.md)，清醒期及挂起的电池功耗见[同机功耗对照](power-measurements.md#linux-与原厂的功耗差来自哪里)。PCIe 保链时的资源关断、UFS 上游 S7I 的低功耗模式仍未解决，实测内核仍保留 PCIe 根端口的普通高带宽请求，DDR／LLCC 采用 userspace governor，UFS 供电保持已验证可恢复的 PWM 模式。

## 调查与维护原则

AOSD 的进入条件涉及供电、时钟、互联、外设和固件握手。按原厂量产行为及主线实现核对具体缺陷；保留经过功能验证的独立修复，不以单项 AOSD 计数是否增长决定取舍。区分软件投票、实际硬件状态和硬件驻留，避免用配置中的开关或历史缓存值推断入睡条件。

## 执行测试前

1. 对照本页的[实机基线](#实机基线)、相关子系统和[取证能力](#取证能力)，明确要区分的问题。已有有效对照时不重复；需要确认因果关系时用同一镜像进行开／关／再开对照。
2. 记录实际启动的内核、设备树（DTB）、固件、启动 ID、供电、挂起方式及外设状态，保留已知正常的启动项。拔线后才进行电池挂起对照。临时启动实验必须保留可用的正常启动路径；无法保证早期启动自动回退时，须保持正常默认项。
3. 比较挂起前后的 APSS、CXSD、DDR、AOSD 次数、进入和退出 tick、累计驻留，同时记录 RTC、首个唤醒 IRQ、PM 成功／失败计数、软件请求及应答。同一启动正常返回、CXSD 与 DDR 覆盖预定窗口的样本才可用于判断 AOSD；提前唤醒、黑屏、重启和旧转储分别处理。
4. 完成后清理临时模块与启动项，按[调查与维护原则](#调查与维护原则)记录功能与低功耗结果，原始日志留在采集归档。

## 实机基线

原厂对照为全球版 `OS3.0.304.0.WPYMIXM`，GKI 内核 `6.6.118-android15-8-ge56cf6b09cca-ab15511674-4k`。驱动机制使用[小米公开内核](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/tree/45fb9bd6ae5ba2942fc1d53e4b6b46ef76992f71)和[小米公开设备树](https://github.com/MiCode/kernel_devicetree/tree/7333e86a6e64060ba1c9e93678fc75b5f591c3aa)核对；量产模块与最终设备树来自[对应官方 OTA](https://bn.d.miui.com/OS3.0.304.0.WPYMIXM/piano_global-ota_full-OS3.0.304.0.WPYMIXM-user-16.0-105ba11d98.zip)及运行系统。

下表秒数是累计驻留的前后差值，不是设定的 RTC 时长。原厂允许／阻止对照均在各自同一次启动、电池供电、Wi-Fi 与蓝牙关闭的条件下完成。Linux 使用 7.3.3；历史样本按实际修复或试验条件区分正常内核与独立诊断镜像。

| 对照 | APSS | CXSD／DDR | AOSD | 说明 |
| --- | ---: | ---: | ---: | --- |
| 原厂允许／阻止／再允许 AOSS 睡眠 | — | 三窗约 12.64／12.64／12.54 s | 190／0／189 次，12.267／0／12.169 s | 只改变软件许可，SS3 各增一次。 |
| 原厂 MX／S7I 调用栈对照，同样三窗 | — | 三窗约 12.88／12.72／12.76 s | 198／0／255 次，12.491／0／12.185 s | 允许与阻止窗的 MX、S7I 请求一致。 |
| 原厂 45 s 允许／阻止 | — | 两窗均超过 45.75 s | 687／0 次，44.431／0 s | 延长窗口可复现。 |
| 原厂自然待机，约 136 s | — | 73.722／73.889 s | 3598 次，69.799 s | 107 次挂起成功、14 次失败，WLAN WAKE MSI 增 108 次。 |
| PCIe、USB HS PHY L2 告警修复前，180 s RTC | 179.421 s | 0／0 s | 0 | Wi-Fi、蓝牙关闭，可唤醒，PCIe 和 USB HS PHY 有 L2 告警。 |
| 功耗补丁 `fa0e653e`，45 s RTC／电源键／180 s RTC | 有驻留 | 两项各约 39.12／11.78／179.25 s | 0 | 同次启动，Wi-Fi 与 IPCR 恢复，两类 L2 告警消失，180 s 窗口的 4501 个 PM 回调均返回 0。 |
| 加 UFS lane clock 修复，180 s RTC | 180.233 s | 180.223／180.226 s | 0 | 已发送原厂有效的 AOSS 允许请求。 |
| SMMU 内建、MDSS 软件关断，约 60 s RTC | 58.310 s | 58.303／58.305 s | 0 | 显示关断读到 `DOWN_COMPLETE`，Wi-Fi 恢复。 |
| 合批诊断，`s2idle`／`deep`，CDSP 运行 | 59.479／59.395723 s | 59.217／59.221 s；59.382737／59.386680 s | 0 | 两种入口都能取得深度驻留。 |
| 同一合批只停 CDSP，`deep` | 59.429145 s | 0／0 s | 0 | CDSP 隔离反而失去 CXSD／DDR，恢复后 CDSP 重启。 |
| VideoCC、CN0 修正后的 RTC | 60.025889／59.190389 s | 60.013023／60.016965 s；59.177485／59.181427 s | 0 | 无线重连，UFS 直接读取校验通过。 |
| 合批 S7I 只读对照，约 60 s RTC | 59.435461 s | 58.661164／58.664374 s | 0 | S7I 在入口与恢复边界均为 PWM，UFS 校验通过。 |
| RAM 根，补齐供应者与无线传输前／后 | 55.021758／55.791979 s | 0／0 s；55.790618／55.791516 s | 0 | S7I 均保持 PWM，后者 UFS 直接读取校验通过，但有 I²C 传输 WARN。 |
| 合批 MX 保留档索引 1，约 60 s RTC | 59.366046 s | 58.558278／58.561459 s | 0 | 实际收到 MX ACTIVE 1 应答，恢复首票 2；S7I 保持 PWM。 |
| UFS PHY 供电与显示关断修复后，35 s RTC | 30.061 s | 29.500／29.502 s | 0 | Wi-Fi、GPU 绘制和 UFS 读回恢复。 |
| 同一修复阶段，35 s RTC（RSC 同窗跟踪） | — | 33.797／33.800 s | 0 | 同一启动 Wi-Fi 正常，普通 RSC 睡眠／唤醒命令已提交。 |
| 2026-12-06，内核修复联合验收，35 s RTC | 29.160 s | 28.851／28.852 s | 0 | 内核实际 deep，成功次数增加一次，同次启动无线、GPU、蓝牙与 UFS 恢复。 |
| 2026-12-06，20 分钟 RTC 功耗复测 | 1198.461 s | 1198.474／1198.476 s | 0 | 实际深睡 1198.492 s，同次启动 Wi-Fi 恢复，电池估算 0.080 W。见[全场景功耗复测](power-measurements.md)。 |

诊断镜像的基础 DTB SHA-256 为 `126c02733f402ffb22e03bca9ad3d9f9183dd13a199e68c7716038a188605a63`。它停用 GPU/GMU、采用无扫描输出的显示配置，并启用独立 SoCCP 诊断，不等于正常桌面配置。两轮 CDSP 对照均有 CESTA mode 2 应答、同样的显示读值和 CX/XO/RF ACTIVE 零票应答；恢复后 SoCCP 首次读取分别为 `0x1`、`0x8`。这一次对照尚不能区分 CDSP 自身与 SoCCP 联动，但继续隔离 CDSP 不能作为有效的 AOSD 基线。

## 已确定的故障范围

### 挂起入口和统计口径

Linux 的 `mem/deep` 调用 PSCI `SYSTEM_SUSPEND`。原厂用 `s2idle` 经分层 CPU 空闲域调用 `CPU_SUSPEND`，双方 DT 的 C4、CL5、SS3 参数一致（SS3 为 `0x0200c354`）。Linux 两种入口都取得了 CXSD、DDR 驻留；限制到 6 个 CPU 的 45 s s2idle 窗口内，两项仍各约 44.16 s，AOSD 为零。挂起入口、CPU 数量、SS3 时长不是已经证实的单一原因。[Linux PSCI 空闲驱动](https://github.com/torvalds/linux/blob/master/drivers/cpuidle/cpuidle-psci.c)

双方的 AOSD、CXSD、DDR 公开统计来自 AOP 消息 RAM `0x0c3f0000`，对应偏移 `0x48/0x68/0x88`；APSS 另从共享内存读取。原厂阳性转储中，AOP 硬件计数与公开 AOSD 的最后进出 tick 一致；Linux 有效阴性中双方也均为零。一条 AOP 深等待返回可覆盖多次硬件 AOSD；原厂也有约 3.8 ms DDR 窗口完成深等待却未增加 AOSD。[主线统计驱动](https://github.com/torvalds/linux/blob/master/drivers/soc/qcom/qcom_stats.c) · [项目发布 DTB 的统计节点处理](../../../tools/package_release.py)

### 从 AOSS 软件许可到硬件睡眠

同板原厂使用 QMP（AOP 消息协议）阻止常开子系统（AOSS）睡眠时，AOSD 归零而 SS3、CXSD、DDR 保留。项目的 [AOSS debugfs 修复](../../../patches/linux/7.3/0594-LOCAL-soc-qcom-aoss-fix-prevent-sleep-debugfs.patch) 使 `prevent_aoss_sleep` 正确发送 `{class: aoss_slp, res: sleep, val: disable}` 或 `val: enable`。Linux 在有效 RTC 窗口恢复后两条报文均得到成功应答，允许请求没有使 AOSD 增长；正常挂起不需要额外强制请求。

Android 与 Linux 使用的量产 `aop`、`aop_config` 哈希相同。固件在深等待前检查 AOSS 许可、CX 的目标／过程／聚合／求解档位、策略位、自己的 RPMh 主动命令槽和最早定时器。CX 四档须低于最低工作档索引 2，定时器至少距当前 28,800 个 19.2 MHz tick（1.5 ms）。Linux 两份有效的约 59–60 s DDR 驻留转储中分别有 4、5 次同窗深等待返回，截止时间均为 `UINT64_MAX`，AOSD 仍是零。这把问题缩小到后续硬件握手，不能继续只调整软件许可或 CPU 睡眠时间。

| 取样 | 原厂阳性 | Linux 有效阴性 | 结论 |
| --- | --- | --- | --- |
| 资源状态协调器（RSC）单元 1，相对 DDR 进入 | +524.531 µs | +524.583 µs | 早期锁存仅差 1 tick。旧同类 IP 表明位置在最初 PDC shutdown ACK 之后，Sun 的接线尚未确认。 |
| 电源域控制器（PDC）单元 0、2 | +585.573 µs | +585.625 µs | 早期阶段对齐。 |
| PDC 单元 5–8 | 随当窗更新 | 零 | 原厂最早的后段标记在硬件 AOSD 进入后 30.521–61.667 µs；两边在该阶段前已分流。 |
| PDC 返回掩码 | 13 个阳性、1 个自然阴性均 `0x5212` | 9 个阴性均 `0x5212` | PCIe 位在部分原厂阳性中仍低，返回掩码不能判断入睡条件。 |
| PDC 恢复位置 | `PC=0x112`、`BUSY=0` | 相同 | 恢复后地址不能区分正常返回与显式分支。 |

同窗 AOP/PDC 的 SoC sleep 请求、进入确认、等待向量和硬件聚合票尚无有效读数。量产固件在深 WFI 前置位 AOP `0x00080004` bit 2，返回后清除；旧资料将其命名为 `CHIP_SLEEP_UPON_WFI`。PDC 还有独立的睡眠请求与确认路径，Sun 的固定接线和信号极性未确认。[旧 Qualcomm PDC 微码](https://github.com/Rivko/android-firmware-qti-sdm670/blob/20bb8ae36c93fc16bbadda0e0a83f930c0c8a271/aop_proc/core/power/pdc/seq/cfg/670/aop/pdc_seq_cfg.c#L96-L118)

九份转储中的 `PDC_GLOB` 累计值，原厂三份为 65／84／66，Linux 六份均零；原厂主动阻止样本也有历史累计，未保留该次 DDR 窗的处理事件。固件在 `DBG_UNLK` 与 `PDC_GLOB` 事件中相反地切换 GPO4、GPO5。两系统恢复后掩码与启动值均为 `0x7fff`，原厂待恢复标志为 1、Linux 为 0。全局掩码启动值来自 `0x005d2340`，WLAN PDC 另用 `0x005d2300`；九份转储的 QDSS 时钟请求与聚合标志均零。固件对 AOP `0x03c1114c` bit 0 的条件操作属于 CoreSight 跟踪控制（SWAO CSR 的 MSR 区），不能解释成 AOSD 许可。只有实际入睡阶段的同相位状态能区分这些分支。[Qualcomm CoreSight CSR](https://android.googlesource.com/kernel/msm.git/+/faa225852f6b36e9ae0a3d04ff6af5f27216e7f4/drivers/hwtracing/coresight/coresight-csr.c) · [主线 CoreSight replicator](https://github.com/torvalds/linux/blob/master/drivers/hwtracing/coresight/coresight-replicator.c) · [主线 QDSS 时钟驱动](https://github.com/torvalds/linux/blob/v6.12/drivers/soc/qcom/qcom_aoss.c#L264-L290)

## 子系统对照

### 电源域、互联与时钟

双方的 APPS RSC 均使用 DRV2，命令序列槽（TCS）基址偏移 `0xd00`、间隔 `0x2a0`，普通 ACTIVE/SLEEP/WAKE/CONTROL 槽数为 3/2/2/0，并挂到 SS3 域。原厂另有 FAST PATH 槽、次级 channel 及不同的 solver／缓存下发入口。[原厂 RPMh RSC](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/45fb9bd6ae5ba2942fc1d53e4b6b46ef76992f71/drivers/soc/qcom/rpmh-rsc.c) · [主线 RPMh RSC](https://github.com/torvalds/linux/blob/master/drivers/soc/qcom/rpmh-rsc.c)

上述 RSC 同窗跟踪的有效 35 s RTC 窗口中，硬件 solver 位为 0，PRE_OFF 通过 syscore 路径完成一次缓存提交，dirty 清零，快速通道无待提交请求。SLEEP 槽 3、WAKE 槽 5 各八条命令，软硬件位图均为 0xff；另两个槽为空，16 条命令与跟踪一致。它们全为普通 BCM（带宽时钟管理）命令，无 ARC 电源域或 VRM 稳压器命令。该窗口排除常规缓存未提交或遗留槽的假设，不证明全芯片聚合请求与原厂一致。两组 CMD_WAIT_FOR_CMPL 均零、WAKE 有应答标志；主线 [fef419c463d0](https://github.com/torvalds/linux/commit/fef419c463d0dd95488a9750dc501ae43825e5d2) 有意取消同一 TCS 的串行等待，不能仅为匹配原厂恢复旧行为。

| 调查项 | 已证实的行为及边界 |
| --- | --- |
| RPMh 电源域同步 | 早期设备树的占位节点会延迟电源域同步，板级 DTS 已省去这些节点。单独促使同步能将 AP CX ACTIVE 请求降至 0，但没有 CXSD／DDR；隔离 GPU/GMU 后仍缺 AOSD。给整个 GCC 加 CX 父域反而使 CXSD 归零。 |
| QUP、XO/RF、LPASS | QUP2 常驻票修复使最后 ACTIVE 命令从 `0x60004001` 降至原厂 `0x40000000`，有效 RTC 中 AOSD 仍零。入口 XO/RF ACTIVE 0 ACK，休眠／唤醒缓存零。撤 VA 保底票使 600 s 窗口从没有 CXSD/DDR 变为约 599 s，扬声器和麦克风可恢复；AOSD 无增长。[VA 资源释放](../../../patches/linux/7.3/0433-LOCAL-asoc-va-release-managed-resources.patch) |
| DDR/LLCC | 对齐 MC4、SH5、SH1 的静态 sleep/wake 命令后仍无 AOSD；SH0 与 SH1 的 COMMIT 组合、动态 FAST PATH 与处理器间聚合未完全对齐。原厂三窗的 64 个 LLC SCID 字段不变，MC/SHUB 的两条历史可在恢复后 57–83 ms 即被覆盖。 |
| CN0/SN0 | CN0 44 个节点与 mask=1 均匹配原厂，旧 Linux keepalive 同时置 X/Y，原厂只置 Y。Piano 修复已在 RTC 读到 WAKE `0x60000001`（原为 `0x60004001`），SLEEP `0x40000000`；SN0 同窗编码相同，Wi-Fi、UFS 恢复且无 AOSD。[主线 BCM voter](https://raw.githubusercontent.com/torvalds/linux/master/drivers/interconnect/qcom/bcm-voter.c) · [Piano CN0 修复](../../../patches/linux/7.3/0595-LOCAL-interconnect-qcom-sm8750-match-piano-cn0-keepalive.patch) |
| ALC/ACV | 早期清醒期观测中 ALC 为零；合批 AP 未见写票。固件 DDRPC 采样 MC0、SN0、MM0、CN0、CN1、IP0、CO0、MC4，不覆盖 ALC/ACV（索引 22/26）。不能用该日志断定它们的聚合。 |
| VideoCC、Iris | Iris 配置互联、处理时带宽及停止后撤票已有实现。修正 VideoCC 输入后，在有效 RTC 前后读回 32 kHz sleep、19.2 MHz active-only XO 的父级与速率，UFS 校验通过，AOSD 仍零。[Iris 配置互联](../../../patches/linux/7.3/0565-LOCAL-media-iris-restore-configuration-interconnect-vote.patch) |

[早期 VideoCC 对照](https://github.com/slwyts/Project-SunUEFI/commit/f07b6264d70a3a95597ef55f9bd9ddef72123230)只修改时钟输入。内核采用 Qualcomm 的[共享绑定](../../../patches/linux/7.3/0246-MAILLIST-dt-bindings-clock-qcom-videocc-describe-three-oscillators.patch)、[Glymur DTS](../../../patches/linux/7.3/0247-MAILLIST-arm64-dts-qcom-glymur-add-videocc-sleep-clock.patch)和[SM8750 DTS](../../../patches/linux/7.3/0248-MAILLIST-arm64-dts-qcom-sm8750-fix-videocc-clock-inputs.patch)。单属性对照 DTB SHA-256 为 `aa395b2e0ba953f8ba5b8f5464d63bb2f664390391b7538e0b0424e816818274`。驱动探测时会开启内部睡眠分支，因此父时钟正确只确认拓扑，不是节电测量。[Qualcomm SM8750 DTS 修正](https://lists.openwall.net/linux-kernel/2026/10/17/283) · [配套时钟绑定](https://lists.openwall.net/linux-kernel/2026/10/17/281)

GDSC 折叠位写入错误被旧驱动忽略、通用 genpd 恢复失败仍标记 ON，都是独立的 PM 错误处理缺陷。两项修复分别通过源级错误路径及 ARM64 对象检查，但并非已证实的 AOSD 根因；PM core 的 noirq 恢复错误仍可能只记录后继续其他阶段。最近的 PCIe 冷关断失败发生在 GDSC 操作之前。[GDSC 折叠位检查 RFC](https://lore.kernel.org/r/20261014-topic-qc_clk_dvfs-v1-12-3041b788e9f7@oss.qualcomm.com) · [genpd 恢复错误处理邮件](https://lore.kernel.org/all/20261203-fix-genpd-resume-power-on-v1-1-0ef791a73783@qq.com/)

#### MX 电源域

原厂两次启动的 42 个有效跟踪窗中，APPS RSC 最后一个 MX ACTIVE 请求总为索引 1、恢复首票为 2；三份 Linux 合批窗口最后为索引 0（入口前 2.70–3.31 s 已应答）、恢复首票亦为 2。原厂调用栈显示由两路电量计所用 GENI I²C 在入口前 2.806–3.075 ms 撤销工作时钟票触发下降，恢复读取电量时重新申请索引 2。其普通 MX 子稳压器最低逻辑档为 16（索引 1）。

八份原厂清醒期快照中，PCIe PHY GDSC 均持一个普通 MX 使能引用；GCC 在三份中另持一个，UFS／USB PHY GDSC 和 MX active-only 引用均为零。原厂最后一个时钟撤票时先将电压请求归零再释放引用，稳压器框架将其夹至最低保留档；若 PHY 仍有父级引用，聚合后就保留索引 1。量产 PCIe 保链挂起保留 PHY GDSC，冷关断才释放。Linux 的一次清醒期快照中，根端口及 PHY GDSC 为 on，却没有普通 MX 或 MX_AO 的性能引用，说明父供电软件关系不同；尚无同一个 PSCI 入口时刻的 PHY 引用及硬件聚合证据。[原厂时钟投票](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/45fb9bd6ae5ba2942fc1d53e4b6b46ef76992f71/drivers/clk/qcom/vdd-class.c) · [原厂 GDSC 父供电](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/45fb9bd6ae5ba2942fc1d53e4b6b46ef76992f71/drivers/clk/qcom/gdsc-regulator.c) · [原厂 MX 设备树](https://github.com/MiCode/kernel_devicetree/blob/7333e86a6e64060ba1c9e93678fc75b5f591c3aa/qcom/sun-regulators.dtsi) · [原厂 PCIe 保链](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/45fb9bd6ae5ba2942fc1d53e4b6b46ef76992f71/drivers/pci/controller/pci-msm.c#L10024-L10111) · [原厂冷关断](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/45fb9bd6ae5ba2942fc1d53e4b6b46ef76992f71/drivers/pci/controller/pci-msm.c#L6278-L6329)

Linux 电量计读取跟踪已验证两路 I²C（`a94000.i2c`、`88c000.i2c`）在读取电量后约 250 ms 释放时钟，跟踪期间无 AP MX/CX 请求。两节点没有工作 OPP；GENI 绑定支持在设备层建立工作电源域和 `required-opps`，但只增加两路工作票不能解决保留档生命周期。主线 RPMh 正常开启 GDSC 需要最低工作档索引 2，不能在索引 1 下启动子 GDSC；将整个 GCC 附加到 MX/CX 会影响其他设备。已有子域绑定支持描述细粒度依赖，但 Qualcomm GCC 还需处理对应子域的父供电顺序。[主线 RPMh 电源域](https://github.com/torvalds/linux/blob/master/drivers/pmdomain/qcom/rpmhpd.c) · [最低工作档修复](https://kernel.googlesource.com/pub/scm/linux/kernel/git/torvalds/linux/+/7178817f190496f2bfdec181fb4aa72832448468) · [主线子域绑定](https://kernel.googlesource.com/pub/scm/linux/kernel/git/torvalds/linux/+/29e34a882b09e9f01d0fff5e312ea0cf9499137d) · [GENI I²C 绑定](https://github.com/torvalds/linux/blob/master/Documentation/devicetree/bindings/i2c/qcom,i2c-geni-qcom.yaml) · [SC7180 DTS](https://github.com/torvalds/linux/blob/master/arch/arm64/boot/dts/qcom/sc7180.dtsi) · [RPMh 请求缓存](https://github.com/torvalds/linux/blob/master/drivers/soc/qcom/rpmh.c)

MX 单变量保留档实验在入口前约 3.961 s 得到 ACTIVE 索引 1 应答、恢复首票 2，约 58.56 s 的 CXSD、DDR 仍无 AOSD。该实验缺睡眠／唤醒硬件聚合读回，不能据此增加普通 MX 常驻票，也不能把这条差异直接定为根因。

### UFS 与 PMIC 供电

内部闪存 UFS 的普通挂起顺序已经在设备上确认：WLUN 设备先进入 SLEEP，链路进入 Hibern8，然后主控挂起；主控恢复返回时两者仍为 SLEEP/Hibern8，约 2.97 ms 后 WLUN 恢复完成。正常内核的复核包括项目 ESP 的 4 MiB 直接读取哈希，恢复前后的错误计数不增。已收录的 [UFS lane clock 修复](../../../patches/linux/7.3/0050-UPSTREAM-scsi-ufs-qcom-enable-only-lane-clocks.patch) 使 AP 最后晶振请求归零，CXSD 进出重新对齐原厂的 586 tick 周期；仍未进入 AOSD。[上游 UFS lane clock 修复](https://kernel.googlesource.com/pub/scm/linux/kernel/git/next/linux-next/+/f07317a8d57f382ec505597816271dd72ffa20c7)

S7I 同时给 UFS 和无线电供电。两边都能让 UFS 进入 SLEEP，但对 S7I 的请求不同。

| 条件 | 原厂 | Linux |
| --- | --- | --- |
| UFS 上游负载 | UFS 请求 210 mA，S7I 的模式切换阈值为 200 mA | [板级供电](power-measurements.md#ufs-供电与时钟)中 L1D、L2I 和 L3G 的上游都是 S7I。L1D 的负载不会自动计入 S7I 的直接负载。 |
| 挂起入口 | MODE 3（retention），由 `ufs_qcom_suspend`、`regulator_disable`、`drms_uA_update` 在 PSCI 前约 7.3–8.6 ms 触发 | 合批只读探针在 suspend_late 读回 `0x80000007`，低三位为 7（PWM）。 |
| 恢复边界 | 退出后约 27.8–29.1 ms，UFS 重新申请负载时 MODE 7 得到应答 | resume_early 同样读回 `0x80000007`，检测时 UFS 仍为 SLEEP/Hibern8。 |
| AOSD | 允许与阻止对照均有 MODE 3/7 转换，恢复 standby 的快照既有前窗 197 次，也有零次 AOSD 的结果 | RTC 有效阴性。正常内核一次 35 s RTC 窗口的跟踪共 625 条 ACTIVE、23 条 SLEEP、23 条 WAKE 命令，8 核无丢失，未见 S7I 电压／使能／模式地址 `0x40600/0x40604/0x40608` 的 AP 请求和应答；实际 TCS 也无该资源。 |

原厂 UFS 在低功耗且 BKOPS（自动后台操作）关闭时释放 210 mA 请求，软件稳压器框架报告 `standby`；持有该引用和负载时报告 `fast`。两种情况下 WLAN 和蓝牙各有一个供电引用、负载均为零。主控恢复先返回成功，随后 WLUN 恢复才发出 MODE 7。该证据是 AP 请求与框架状态，不是整个低功耗窗口的 PMIC 聚合读回。[原厂 DT 和 OTA](#实机基线) · [Android 稳压器负载汇总](https://android.googlesource.com/kernel/common/+/e1d491fcbf3f88f312aa1fe6c982bcae8b356265/drivers/regulator/core.c)

量产 AOP 还为 WLAN RF PDC 配置独立的硬件槽：0/1 为 1244 mV／MODE 3，7/8 为 MODE 7／1312 mV；启动时 RF 启用这四条命令，BB 对应位为零。三份 Linux 有效 DDR 转储在退出后 1.272–1.321 s 保留电压地址 `0x40600` 槽 8 的选择事件，AP 也收到 `s7i.v` 的电压请求应答。RF 自主模式切换及驻留时的实际 VRM 聚合仍没有读数。LDOF1/LDOG3 的原厂睡眠／唤醒 MODE 4/7 票和 LDOG3 ACTIVE 0 已分别试验，仍无 AOSD。

主线 FTSMPS525 支持 MODE 3/7 映射，但现有负载调节选择 NORMAL/IDLE；只增加 DT 负载属性不足以重现原厂。已回移[稳压器初始模式保存修复](../../../patches/linux/7.3/0051-UPSTREAM-regulator-qcom-rpmh-preserve-initial-mode.patch)。在独立 UFS 供电实现中，用标准 regulator 接口实现可选 FAST/STANDBY 映射、同步请求与读回，UFS 持有自己的 210 mA 负载；三项 ARM64 对象编译通过，但试验配置始终只允许 PWM，没有真实降档或节电验收。

RAM 根安全基线使用无挂载、无交换空间、只读 UFS。补齐 UFS、显示、WLAN 与 RPMh/GCC/GPUCC 供应者依赖后，取得 55.79 s CXSD/DDR，S7I 保持 PWM、UFS 读回一致。最初缺依赖的 RAM 根只有 APSS 驻留，不能作为切档基线。RTC 的固件 NVMEM 偏移、ADSP 固件、共享 GPIO、DisplayPort 热插拔桥、背光、LPG 以及 `qrtr_mhi` 是成功启动和同步所需依赖；详见[RTC 时间偏移注入](../../../uefi/components/rtc/PianoRtcOffset.c)和[共享 GPIO 代理](https://github.com/torvalds/linux/blob/master/drivers/gpio/gpiolib-shared.c)。另一次 USB 在线的挂起对照因 [Piano MCA 挂起策略](../../../patches/linux/7.3/0484-LOCAL-power-mca-direct-charge-session-pm.patch) 返回 `-EBUSY`，未执行 UFS PM。

Piano 保留 S7I 的 PWM 模式。无线电的 RFA1P2 直接由 S7I 供电，
Wi-Fi 工作时也可以报告零负载。UFS 唤钟失败会阻止新的 I/O 和管理命令，
但这不能约束无线电自主唤醒。

接入实际 UFS 供电后，35 秒 RTC 测试中 CXSD 和 DDR 各驻留 26.93 秒。
Wi-Fi 的 PCIe 设备开始 `resume_noirq` 时，距 UFS 主机恢复完成还有约 585 ms。
主机返回时链路仍处于 Hibern8，约 2.7 ms 后 WLUN 恢复到 ACTIVE。
这次跟踪没有记录到 AP 对 S7I 的电压、使能或模式请求。若只在 UFS 恢复时
切回 PWM，就无法保证无线电在更早的唤醒阶段已经获得所需供电。

切到低档前还需满足两个条件。

- UFS 设备、链路确为 SLEEP/Hibern8，BKOPS 和待刷写关闭，且共享无线供电允许低档。
- 在主控恢复开启 lane clocks、UFS 错误恢复和任何无线唤醒之前，必须先收到 PWM 的同步应答并读回实际模式；仅使用缓存不够。PM core 的父级恢复失败仍可能继续调用子设备，必须保证后续 I/O 不能越过恢复失败。

相关实现：[主线稳压器框架](https://github.com/torvalds/linux/blob/master/drivers/regulator/core.c) · [RPMh regulator](https://github.com/torvalds/linux/blob/master/drivers/regulator/qcom-rpmh-regulator.c) · [UFS PM](https://github.com/torvalds/linux/blob/master/drivers/ufs/core/ufshcd.c) · [Qualcomm UFS 时钟](https://github.com/torvalds/linux/blob/master/drivers/ufs/host/ufs-qcom.c) · [Piano PCIe 电源时序](../../../patches/linux/7.3/0350-EXTERNAL-pcie-qcom-piano-reset-and-clock-order.patch) · [挂起阶段测试](https://docs.kernel.org/power/basic-pm-debugging.html) · [设备链接](https://docs.kernel.org/driver-api/device_link.html) · [挂起中断](https://docs.kernel.org/power/suspend-and-interrupts.html)

### 显示、SoCCP 与 DSP

| 项目 | 已证实的行为及边界 |
| --- | --- |
| 显示电源域（GDSC） | 正常软件关断与恢复可用。诊断镜像成功软件关断 MDSS 后，约 58.3 s CXSD/DDR 仍无 AOSD。 |
| 显示 CESTA、RSCC、SCC | 原厂撤时钟和互联票后进入 mode 2。Linux 有扫描输出时熄屏可复现 RSCC `0x02000001`、MDP 恢复 `-110`，延后互联撤票和保留 AHB RCG 控制位未修复；`pm_test=devices` 亦能黑屏。无扫描输出可读到 `0x20001001` 和 MDSS 掉电，DISPLAY 返回位从 0/5 到 5/5，但 AOSD 不增长。实验不能代替正常 KMS 关屏与唤醒。 |
| SoCCP、ADSP／CDSP | 原厂阳性时三者均运行。实验使用相同 SoCCP 镜像与 PAS ID、SMP2P 握手并读到 D3，两种挂起入口均无 AOSD。停止 ADSP 会失去 PMIC GLINK/UCSI，被充电保护拒绝挂起；仅停 CDSP 则失去 CXSD/DDR。因此保留两路 DSP。 |
| LPASS 与多媒体 | 降低保底 LPASS 时钟请求、运行时停流后的撤票及恢复已有功能实测；是否降低清醒功耗要看对应的用例，不能从单项 AOSD 计数推断。 |

### WLAN、PCIe、USB 和启动链

普通 Linux 无线挂起与恢复已可用。端点等待固件应答，停止 DMA，MHI 进入 M3，再由 PCI 核心进入 D3hot、根端口发送 PME_Turn_Off。端点挂起顺序修复前，PCIe L2 超时即使等待从 10 ms 延至 100 ms 也未改善；修正端点与根端口的顺序后，45 s RTC、电源键和 180 s RTC 均成功返回。保持无线在线和禁 Wi-Fi/蓝牙的两个 180 s 窗口均约 179.8 s CXSD/DDR、AOSD 为零。禁用设备树端点、屏蔽供电时序驱动会影响供应者同步或导致 noirq 黑屏，不是同条件的无线对照。[项目端点挂起修复](../../../patches/linux/7.3/0592-LOCAL-wifi-ath12k-suspend-piano-wlan-with-mhi-m3-before-pme.patch) · [原厂 PCIe 驱动](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/45fb9bd6ae5ba2942fc1d53e4b6b46ef76992f71/drivers/pci/controller/pci-msm.c)

原厂 WLAN 保链使用 MHI 快速挂起 M3_FAST，已在整机挂起计数为零的运行时窗口内观察到。低功耗 CESTA 在 Gen2 下使用 PERF1／PERF3 表，恢复先补管理带宽、切回活动 PERF3／PERF3，再停 L1.2 定时器与 CLKREQ 唤醒。原厂 74.7 s 的熄屏窗口含 10 次整机挂起，Wi-Fi 保持连接，CXSD／DDR 分别累计 45.60／45.63 s；控制器唤醒 PERF3 应答在 326–426 µs 内返回。这是资源状态的证据，不是标准 PCI L1.2 电气退出时延。

普通 Linux 两端 L1.1/L1.2 及 LTR 已启用，但根端口仍保留正常高带宽票。实验 CESTA 能在清醒保链时降低根票、完成各 8 MiB 的双向传输；真正进入主控关断的试验不能可靠返回：

- `pm_test=devices` 可恢复，`platform` 未能返回并重启；尚不能确定主控 noirq 中的具体失败位置。清醒状态下使用标准根桥复位，在端点解绑、DMA 停止及普通高带宽恢复后仍返回 ETIMEDOUT。LTSSM 禁用读回 0x5、有效 Link Status 为 0x3011（DLLLA 仍为 1），尚未进入 PHY/CRM 冷关断；没有用放宽 DMA 或链路停止检查来继续。
- 根桥 noirq 完成后、主控 noirq 前有意中止的分阶段实验已通过：MHI、DMA 停止、两端 PMCSR `0x8→0xb`、普通高带宽提交均成功；逆序恢复后 Wi-Fi 和各 8 MiB 双向传输正常、AER 无增长。未执行主控 PME、真实 PHY/CRM 关断或整机睡眠。
- 主控后处理与普通冷恢复的独立正确性修复可以保留，真正的 CESTA 低档挂起和恢复仍未实现为产品功能。常规 L1.2 的计数和物理 PIPE 时钟驻留也未建立对应关系，不能仅凭 CCF 时钟频率或 enable 位推断节电。更完整的带宽、恢复实证见[同机功耗与 PCIe 对照](power-measurements.md)。

GPIO104 是板载 WLAN 低有效 WAKE#，经 TLMM/PDC132 上报；原厂保链观察到 WAKE MSI 与 `BPF_ALLOW (39)`，GPIO104 计数未变。Linux 开 WoWLAN 时曾在 GPIO104 于 PERST# 拉低约 105 µs 后触发，并见固件 `PAGE_FAULT (58)`；另一次没有该 GPIO 触发也见 58。产品将 GPIO104 交给无线端点并默认关闭 WoWLAN。自主降宽、深睡重启的早期对照亦指出单独补高票不足以解决恢复。[WLAN GPIO](../../../patches/linux/7.3/0568-LOCAL-arm64-dts-qcom-piano-assign-wake-gpio-to-wlan.patch) · [WoWLAN 配置](../../../patches/linux/7.3/0583-LOCAL-wifi-ath12k-configure-wowlan-capability-registration.patch)

原厂 GPIO18／19 为 `wcn_sw_ctrl`／`wcn_sw`。引脚复用修正前两脚均为 func0、无所有者；现场切换两脚至 func1 后 Wi-Fi 双向可达、蓝牙保持存在，三轮 45 s RTC 按原配置／原厂配置／恢复原配置均可回连，不过当时仍有旧 PCIe L2 告警、CXSD/DDR/AOSD 都零。[WCN7861 板级配置](../../../patches/linux/7.3/0668-LOCAL-arm64-dts-qcom-sm8750-piano-describe-wcn7861-power-and-bluetooth.patch) 在 PMU 默认状态使用这两组引脚复用。[当时的对照](https://github.com/slwyts/Project-SunUEFI/commit/f07b6264d70a3a95597ef55f9bd9ddef72123230)使用折叠设备树（DTB SHA-256 `58c1b60c8522e770b2769164d2b2c43ac7c22e07224581c598b67c4ae91799cd`）。该对照只确认引脚与恢复，未确认 AOSS 决定入睡时的 RF PDC 参与位。[主线 SM8750 pinctrl](https://github.com/torvalds/linux/blob/master/drivers/pinctrl/qcom/pinctrl-sm8750.c) · [Linux pinctrl 调试接口](https://docs.kernel.org/driver-api/pin-control.html#debugfs-files)

应用处理器中断 PDC 与 AOP 睡眠序列使用不同寄存器窗口。Linux 实测 PDC 版本 0x30800，六段映射仅 PDC1/SPI746（PMIC 仲裁器上游中断）启用，电平触发配置和 SPI 位与原厂一致。双方沿用固件直通模式，主线 X1E 的模式切换不适用于 Piano。[小米 PDC 驱动](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/45fb9bd6ae5ba2942fc1d53e4b6b46ef76992f71/drivers/irqchip/qcom-pdc.c) · [主线 PDC 驱动](https://github.com/torvalds/linux/blob/master/drivers/irqchip/qcom-pdc.c) · [PDC 模式说明](https://lists.openwall.net/linux-kernel/2026/07/07/1037)

USB 拔线时不再执行仅用于主机唤醒的 HS PHY L2 检查，普通挂起没有该告警；USB 设备角色插拔已有验证，但 OTG 主机、扩展坞与外接 DP 恢复仍缺外设实测，不能为降低清醒带宽强制全局自动挂起。蓝牙禁用且 RF 零票的有效 AOSD 阴性已经取得。[USB PHY L2 检查](../../../patches/linux/7.3/0035-UPSTREAM-usb-dwc3-qcom-check-l2-host-wakeup.patch) · [蓝牙](bluetooth.md)

SMMU 内建的两次冷启动中，IOMMU 和 GENI QUP、UFS、DWC3 的分组均早于 `/init`，有效 RTC 无 IOMMU fault。Android ABL 与 SunUEFI 分别准备外设后进入内核，相同 AOP/配置有哈希证据；TZ/HYP 及启动交接对硬件睡眠票的影响未确定。[UEFI 设备交接源码](../../../uefi/components/product-handoff/PianoLateHandoff.c)

### 正常使用功耗

AOSD 主要解释挂起状态，不应拿来解释清醒时每个场景的功耗差异。早期 Linux 功耗补丁前后在 3200×2136、120 Hz、背光 2047/2047 的约 151 s 电池窗口，亮屏空闲由 9.02 W 到 9.01 W；1080p60 H.264 全屏硬解由 13.93 W 到 11.48 W，CPU 活动由 14.72% 到 10.43%，但输出掉帧由 52 到 151。无显示输出的 1080p60、2160p60 硬解均无掉帧，因此不能忽略输出质量比较播放功耗。Linux 与原厂的灰阶、桌面、Chrome 网页 AV1 对照见[功耗测量](power-measurements.md#linux-与原厂的功耗差来自哪里)。原厂同条件播放上述本地 H.264 片源仍缺数据。

## 取证能力

| 手段 | 已有结果及限制 |
| --- | --- |
| tracefs 与公开统计 | 可对齐 RTC、PM 阶段、SS3、RSC 命令、APSS/CXSD/DDR/AOSD。软件最后一次应答、AOP 深等待返回和硬件聚合是不同的量。 |
| 试验入口 | Project Silicium 1.00 对一次性 EFI 启动变量返回 EFI_UNSUPPORTED（Linux EINVAL），两次启动计数试验未减少。不能依赖未验证的自动回退。一次 S7I 试验通过 kexec 装载后卸载内核、未执行跳转，不能将它视为实际启动入口验证。 |
| RAM 根 | UEFI 日志可由 ramoops 取回，RAM 根结果可经项目 ESP 保存。项目 ESP 应通过 UFS LUN、实际 GPT 分区及标识核对，不依赖固定分区号；不同 LUN 可能有同号分区。挂起前必须卸载 ESP，UFS 块设备只读，任何不明确的恢复都不得继续写盘。 |
| AOP WLOG、返回环、MiniDump | 九份转储的 44 条有效深等待返回中 `0x0027103c` 均为 1；Linux 通用快照可在深等待后 3.68–4.24 s 被浅等待覆盖、原厂阳性约 2.41 s 后覆盖。应以当窗 tick 判定，不能使用恢复后旧快照代替入睡握手。 |
| DDRPC/RBSC | DDRPC 在原厂阳性和 Linux 阴性均可见全零；RBSC 可按 AOP 时钟对齐入口、恢复。监视器的独立活动轮次会跳过深 WFI，并与深等待共用定时器队列；`dur=1 ms` 小于所需 1.5 ms 空闲，必须保留关闭监视器的对照。原厂 CoreSight ETF 跟踪开关也曾改变 DDR 驻留且无有效挂起帧。 |
| DCC 片上采集 | 原厂已绑定 `dcc_v2`、Build ID 与 OTA 一致；但空闲 AP 链表启用后仍读回 4096 个零字，未读到驱动的 0xde 填充值或描述符。第 6 链表还遇硬件锁，Linux SRAM 哨兵读回也失败，均未得到有效触发。驱动内存的 enable 读数不能证明 SRAM 写入成功；不强行访问未知锁或触发器。 |
| SCM/QMP/SMEM | 用 SCM 读取 AOSD 类型对照字和 MSGRAM7 的 DBG_UNLK 槽均返回 EINVAL。九份转储实际 QMP 注册的 12 类回调相同，已识别公开统计通过 MSGRAM2/15；没有 MSGRAM7 服务计数读取接口。XBL 转储地址不是 AP 正常运行访问权限证明。 |

DCC 量产 DT 的 AP SRAM 为 `0x10084000`、16 KiB。量产 XBL 完整转储登记 `DCC_SRAM.BIN`（`0x10080000`，32 KiB）与 `DCC_CFG.BIN`（`0x100ff000`，4 KiB）；现有 17 份本地完整归档缺这对区段。MiniDump 的 `md_DCC_SRAM.BIN` 只覆盖前 16 KiB，AP 后半区由 `md_KDCCDATA.BIN` 提供，三份原厂均为零。原厂模块直接映射 DT 的配置及 SRAM，旧平台独立 XPU 或时钟申请不适用。[小米 DCC v2 源码](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/45fb9bd6ae5ba2942fc1d53e4b6b46ef76992f71/drivers/soc/qcom/dcc_v2.c) · [旧 Qualcomm DCC 驱动](https://android.googlesource.com/kernel/msm.git/+/53d803404aba83289b0d9f2c88460bf146a86d97/drivers/soc/qcom/dcc.c) · [Qualcomm DCC 绑定](https://android.googlesource.com/kernel/msm/+/cc4f613cfcde9e379c409d43ffd7fc9e64427363/Documentation/devicetree/bindings/soc/qcom/dcc.txt) · [主线 SCM 转储模式](https://github.com/torvalds/linux/blob/master/drivers/firmware/qcom/qcom_scm.c)

原厂 IPCB 和两个 SPMI TGU 触发器的 APB 时钟均来自 AOSS QDSS，量产模块的启用与停用各增加一次运行时 PM 引用，停用只归还一次，可能干扰 AOP 的掩码。Linux 的历史样本中三者都未绑定，QDSS 引用为零。Sun 的触发输入输出接线尚无资料，不能以强制开关 TGU 代替硬件握手观察。[小米 CoreSight 设备树](https://github.com/MiCode/kernel_devicetree/blob/7333e86a6e64060ba1c9e93678fc75b5f591c3aa/qcom/sun-coresight.dtsi) · [Qualcomm TGU 提案](https://lore.jethome.com/lkml/b66bd620-e0a2-4869-9cfc-94364f772f64%40oss.qualcomm.com/T/) · [Linux 6.6 运行时 PM](https://github.com/torvalds/linux/blob/v6.6/include/linux/pm_runtime.h)

## 尚未解决的条件

- AOSD：已证明软件许可、深等待和 CXSD/DDR 可成立，欠缺硬件决定入睡时的 SoC sleep 请求、确认、PDC 等待状态及聚合电源票。只用恢复后的掩码无法定位分流点。
- PCIe：标准系统 PM 中主控挂起前的阶段已验证，完整 CESTA 关断和恢复仍不可靠。不能以失败的清醒根桥复位、ASPM 使能或低带宽实测代替安全挂起。普通根端口高带宽保持不变。
- S7I：原厂 UFS 负载驱动的 MODE 3/7 转换已证实，但共享无线自主唤醒、UFS 所有可访问路径的同步 PWM 恢复与错误传播未满足。保留 PWM，不在活动根文件系统尝试降档。

## 原始记录的复核

原始 trace、转储及 OTA 解包文件未提交到仓库。下列 SHA-256 为当时用于复核本页核心结论的统计摘录内容标识；取得对应采集归档后，可按完整摘要核对文件身份，不依赖本地目录或启动项名称。

| 统计摘录 | SHA-256 |
| --- | --- |
| 原厂允许／阻止／再允许的 RTC 窗口表 | `5a9b0185fbe98f0e7468cd993a314eed34687a7f02995fcf0541e323d8bce676` |
| 五份原厂与 Linux 转储配对的 23 个 PDC 返回窗 | `28fe7c56829554e1add2efeb36cf169bc0627f17a2980d16caf33fe6844df59a` |
| 九份转储中 AOP 服务计数与公开睡眠统计 | `8b3076e2b3441afbec4d159994e26543380739e62208aabfa9c797da317cbb35` |
| 九份转储中的 PDC 掩码、跟踪分支状态及握手记录 | `a17e87c82745ead96406d1e768761f7083ac1c1ad4cd421adb7e9952f8a18f1e` |
| 九份转储中的 QDSS 请求及全局掩码 | `089cd9dfb417cd02e61bab20f3043cba5f4bc5ca99448e13b8194bbd2e5b2466` |
| 量产固件中 RF／BB 对 S7I 命令的启动使能 | `3aa8e4659d2c0e821d7968e1e36b23c35df2bceb3d7f77bce402bb5535817c51` |
| 量产 AOP External Log 中 WLAN PDC 槽选择 | `23b03681b1eabbc6d7120399954890fb8cbeb5c3a45a8542d269e1c8d5437656` |
| WLAN SW_CTRL 三轮电池 RTC 对照 | `ea043bb5e47ac26abe2d30e2a22a4aff9016186975a9664d772dbacb71a6d6d3` |
| 一次性启动变量的 EFI 返回码 | `8fbea23ea06d7c0ee9f5c54d020cb917cbc3f664b165c32ce36a702435490d9c` |
| 等长启动计数探针 | `f6f5eef07cec27a9f2825c404139c5411af0f548a786270697778a674c473285` |
| RAM 根实际 RTC、驻留、UFS 恢复和 I²C WARN | `96596e3d9d3a37a82b91e18733238cb143ede3dbe845240af661e4be79e43f8d` |
| RAM 根的 S7I 电压请求与 noirq 边界 | `e74e77eb77e5ad3b0270dca31afe72d3bd4b90c4dda651ab5057b88d621436d1` |
| 原厂与 Linux 九份完整转储的深等待返回和 IRQ 快照 | `caf2eb6e8d3646a07c223923b89bd840f331ade27cf929414158dc4d4c719555` |
| PDC 九路时间戳对照 | `276a620aad74ce81090f485e2cb5d9a730efd0d35d85e1a96892dc036c94d7c4` |
| CN0 修正后的 RTC 驻留统计 | `5fc1a28e72b7b17f17772a13db221703a85fc8e751d57558ca5a9b4c8c8b9a97` |
| Linux AOSS debugfs 的禁止和允许应答 | `587034daff833edb005684f1b27a051360be5ce4289478f9378bc89feb7ad09b` |
| 量产 DCC 模块身份、SRAM 访问和两边硬件资源 | `507a1bc2506c2b65c84f8c1ce031fa89568d0d241f07081f5587f6fa7325ad88` |
| 三份原厂转储的 DCC SRAM 完整性 | `fc546bbd3c835b2ac12816517c74a02cdedcd09d2590620c34dedfa85f37968f` |
| 现有 DCC 转储区段的目录核对 | `75c5db0bb858f89ae14557bceaee5686b5e2041cc14d7bf5172814dca3f7ad66` |
| 42 个原厂窗口及三个 Linux 窗口的 AP MX 写票 | `60ac8019d7b2efa7a2c39cffc1b8a2c1b0719869a538303198ea107798ec0bda` |
| 合批 S7I 只读对照的 RTC 计数 | `44078ff1dadc6467ae2dde0a32903567e70465ac57526c7f5125ba6b45acb13b` |
| MX 保留档生效后的 RTC 计数 | `7b22e85afd002f70621a026815db47551c4975c62b32d29a4411b236cf1fad62` |
| MX 保留档的 ACTIVE 请求和应答 | `75fe4678b5ab647f892325953f6b792e035de667d6663175b73e2c2d1c3da3fa` |
| S7I 入口与恢复早期的 RPMh 原始响应和 UFS 状态 | `30ef109e7001ac7062e0027a25a3019b08c62578088e60a951c59e61f9a8de72` |
| 八份原厂稳压器使能引用与 AOSD 增量 | `473e9b0aa13b30f89453e3350a4327a92ced6d8af014fa8d9075e0b9a4da0c78` |
| 原厂 MX／S7I 入口和恢复调用栈 | `6efa2a07c72f404ff2143d9fdf6d5f2dcc3dd039fa88a86719141798f535041e` |
| 同启动 MX／S7I 三轮 RTC 统计 | `e9ccaf26514a25eac3d21b2765efe477b5a9fd94fa5cf8ed8e85e27df8fd4bef` |
| 原厂三次 S7I MODE 写入时间 | `404f9f6a3c38203cbe4a97abf9595a41c7398feddc478c256e5a2d3739b9ac24` |
| 原厂恢复期 S7I 模式、UFS 负载和 AOSD 同启动对照 | `1d878b070a1daa61295c5d90cd2329475116bde0146f31a105622f454c42d7dd` |
