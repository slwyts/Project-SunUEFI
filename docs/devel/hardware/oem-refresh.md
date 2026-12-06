# 原厂 Piano 刷新率切换

本记录对照 MiCode 显示驱动提交
`aa06fd1757c28dce96fbe4e04d4530ec21b52aac` 和同机 Android 最终 DT，
不将通用驱动中存在的分支直接当作本机运行结果。

## 最终 DT 的配置

原厂启动参数选择 `qcom,mdss_dsi_p81_35_02_0b_dualdsi_dsc_vid`。
该节点启用 `mi,video-mode-multi-timing` 和
`qcom,mdss-dsi-pan-enable-dynamic-fps`，更新方式为
`dfps_immediate_porch_mode_vfp`。

三个基础时序组为 120、144、90 Hz。120 Hz 组允许 120 和 60 Hz；
90 Hz 组还允许 50、48、30 Hz。低刷新率通过增加垂直前沿间隔
生成，不是所有刷新率各自重新初始化一次面板。
三个组的 DSI bit clock 均配置为 1,197,500,000 Hz。

CSOT 时序切换命令选择 page 0x10、解锁，然后按 B2、B3 顺序写入：

| 时序组 | B2 | B3 |
| --- | --- | --- |
| 120 Hz（含 60 Hz） | 0x91 | 0x40 |
| 144 Hz | 0x00 | 0x00 |
| 90 Hz | 0x00 | 0x80 |

`qcom,mdss-dsi-timing-switch-video-command-state` 为 `dsi_hs_mode`。
BOE 的命令顺序相反，不能将 CSOT 顺序用于所有面板。

## 代码路径

- [dsi_display.c](https://github.com/MiCode/vendor_opensource_display-drivers/blob/aa06fd1757c28dce96fbe4e04d4530ec21b52aac/msm/dsi/dsi_display.c#L5433)
  的 `dsi_display_dfps_update()` 首先异步更新时钟主控制器的时序，
  随后更新其他控制器。DFPS/VRR 路径设置 timing double buffer，
  更新 host config；不能等同于断开所有显示资源再重新启动。
- [dsi_panel.c](https://github.com/MiCode/vendor_opensource_display-drivers/blob/aa06fd1757c28dce96fbe4e04d4530ec21b52aac/msm/dsi/dsi_panel.c#L6594)
  的 `dsi_panel_post_enable()` 对 P81 发送
  `DSI_CMD_SET_TIMING_VIDEO_SWITCH`。
- [sde_encoder.c](https://github.com/MiCode/vendor_opensource_display-drivers/blob/aa06fd1757c28dce96fbe4e04d4530ec21b52aac/msm/sde/sde_encoder.c#L7075)
  的 VRR 提交流程等待视频进入 active 区域，提交新的显示数据，
  随后对 P81 发送该命令。退出 60 Hz 到非 120 Hz 模式还有独立的
  `DSI_CMD_SET_DISP_PEN_CLEAR` 和等待下一次垂直同步步骤。

## Linux 对照

早期 Linux 对照走完整 modeset，关闭并重新准备面板和显示链路。
当时仅将 CSOT B2/B3 顺序与原厂对齐、在 panel enable 中通过 HS 补发
时序命令，120 Hz 启动正常，60 Hz 切换仍灰屏。这个旧实验没有进入产品。

当前内核已使用标准 DRM 原子提交实现同一时序族的 VFP 无缝更新，
同族保持水平时序与像素时钟，在两个 DSI 控制器和 DPU 接口于
帧边界更新垂直总计。现有 120／60 Hz、90／50／48／30 Hz、144 Hz
三组之间仍需完整 modeset。实际 60、120 Hz 和固定灰阶
功耗已在同一设备验证，见 [功耗对照](power-measurements.md)。

低档时序族修正前，在原生 120 Hz 画面上用 DRM `TEST_ONLY` 分别检查
七档模式。120／60／50／48／30 Hz 不带 `ALLOW_MODESET` 即成功；
90／144 Hz 只有带该标志才成功，单独 `TEST_ONLY` 返回 `EINVAL`。
所有原子属性保持不变，排队的垂直同步事件测得检查前后均为
120.017 Hz，登录界面正常恢复。该结果验证了 KMS 的时序族分类，
不代表已实际跨族切换画面。读取垂直同步序列两次后直接算频率可能
漏掉空闲期间被门控的中断；测量时使用排队事件保留短时中断引用。

原厂低档 50／48／30 Hz 属于 90 Hz 时序族，早期 Linux 曾放在
120 Hz 族。90 Hz 族的 DPU 时钟与带宽请求较低；如需复现原厂低档
时序，还应验证跨族面板命令、HFP/VFP、DPU 时钟和双 DSI 更新次序。
不能只更换模式表，或假定跨族更新同样无缝。

独立冷启动只替换同一内核的匹配面板模块，将 50／48／30 Hz 放回
原厂 90 Hz 族。三档保持 807067 kHz 像素时钟，两个 DSI 压缩后
像素、字节时钟分别约 159.667、149.688 MHz。120→50 Hz 完整
modeset 成功，50→90→48→30 Hz 无需 `ALLOW_MODESET` 均成功；
三档实测 50.000／48.003／30.000 Hz，MDP 为 417 MHz，DPU 平均
带宽请求约 3.193 GB/s，双接口欠载及超时均为零。原有 120 Hz
静态画面为 532 MHz、4.258 GB/s。两族的原子模式分类也逐档验证
通过。但从 30 回到 120 Hz 的完整 modeset 时，两路接口各新增
8 次欠载，该次测试没有取得有效的可见图像观察。因此这版低档时序
没有作为可用实现采用，
也不能把上述带宽变化换算成瓦数。需先解决跨族升档的首帧更新顺序。

随后在原面板时序族下，用相同画面跟踪 120→90→120
完整切换及 120→30→120 旧时序族无缝切换。四次切换后的计数均为零，
但完整切换的两段实际 trace 各有一次旧接口欠载，在共享 CTL 清理触发后、
旧接口中断关闭之前发生。新接口使能时驱动清零计数，故前后计数无法发现这类
欠载。90→120 的新带宽命令及应答在新 MDP 532 MHz 和新 timing engine
启动之前完成；旧关断欠载不属于新首帧低带宽问题。两次旧族无缝切换从 trace
也未观察到欠载。候选 30→120 的八次／接口在新使能的计数周期中仍然存在，
需同样跟踪确认具体位置，不能把它们归到旧关断现象。

Linux 7.3.6 已回移双接口从路先于主路关断的正式修复。在同一联合候选
内核、正常面板时序下，保留原有 DPU 提前清理补丁时，120↔90 和
120↔30 Hz 四次切换的 trace 均无欠载，但两次 DPMS 关断各有一次旧
接口欠载。移除与上游关断顺序冲突的提前清理后，以上四次切换和
MDSS 正常自动挂起、保持供电时的两次 DPMS 恢复共六段均无欠载、超时
或 trace 丢失。120 Hz 恢复后，两路物理接口 CRC 与切换前一致，并能
区分两幅不同测试图；这验证了 DPU 实际扫描的数据，不能代替面板出光
观察。旧关断改善并不直接等同于低档 90 Hz 时序族的首次启用修复，
后续另作实际切换对照。
[7.3.6 上游回移](https://git.kernel.org/pub/scm/linux/kernel/git/stable/linux.git/commit/?id=12d0650b48ba281be654a56585736f57637b21d3)

结合已通过的上游关断顺序与低档 90 Hz 时序族，实际 BOE 路径
120→50→90→48→30 Hz 的逐段计数和两路固定画面 CRC 均正确，
MDP 为 417 MHz、带宽 3.193 GB/s。30→120 Hz 的复现中，新 MDP
532 MHz、带宽 4.258 GB/s 及面板 PPS、两路 DSI 已在首次 DPU
时序引擎开启前完成。两接口第一组欠载出现在开启后约 0.51 ms，
随后以约 8.33 ms 间隔连续八帧，未取得完整稳定 CRC；不是旧关断
计数清零或首笔普通带宽请求过迟。这一阶段保留原时序族，另核对跨族重新启用时的实际取数、混合器和时序状态。
以独立 CSOT 输入 DTB 验证时，固件在进入内核前已按原厂选择改回 BOE，
故未执行错误供应商的模式切换。[面板选择](panel-selection.md)


进一步核对 6G DSI 的地址空间：主线已经将 `ctrl_base` 向后移 4 字节，
因此原厂物理 TIMING_FLUSH／DB_MODE 偏移 0x1e4／0x1e8 在主线
相对基址中应为 0x1e0／0x1e4。旧无缝切换将 DB_MODE 与
TPG_DMA_FIFO_RESET 当成 FLUSH、DB_MODE，导致真正 DB_MODE
在后续完整升档时仍为 1；旧故障快照也确实显示这一状态和两路
FIFO 溢出。仅纠正这两个地址后，同内核、同 BOE 面板完成实际
120→90→30→120 短路线，所有转场零新旧欠载，双接口时序、
时钟与硬件 MISR 均通过，最后 120 的固定图 MISR 与起始值一致。
两路 DB_MODE 均回到 0，FIFO 无错误。
这证明偏移修正能解决本次升档故障；完整 90/50/48/30 族及共享
CTL 的关断顺序仍需要联合验收，不据此宣称所有低档已进入产品。

随后在独立候选中对齐原厂 90／50／48／30 Hz 时序族。实际
120→90→50→48→30→120 Hz 中，低速族保持 MDP 417 MHz 和
3.193 GB/s 平均带宽请求，相比 120 Hz 族的 532 MHz、4.258 GB/s
更低；各档帧间隔、新帧及双路固定图像硬件 CRC 均通过，但两次
旧显示关断仍出现欠载。追踪确认双路 DPU timing engine 共用一个
CTL，且旧 DSI bridge 在 DPU 等待最后一帧前停止了视频。修正共享
CTL 清理顺序，并使用独立的标准 DRM bridge 延后双路视频停止，
不改变面板和主机供电命令。

包含上述修正的后续独立冷启动完成 120→90→120 Hz，以及 MDSS
自动挂起、保持供电各一次的 DPMS 关开。四个关断窗口均确认两路
DPU 停止、共享 CTL 清理和中断关闭后，才停两路 DSI 视频、发送
面板 0x28／0x10 命令并释放主机电源。无欠载、等待超时或跟踪
丢失；两路 CRC、DB_MODE、FIFO、刷新率、背光和原运行时策略
全部恢复。自动挂起时 MDSS 实际 suspended，保持供电时仍 active。
此前低速族完整路线与此次关断短路线分开覆盖，不代表本轮已验证
全部刷新率或测出整机节电瓦数。上述组合修复已纳入本项目内核，
当前时序族与原厂一致。

Piano 最终面板 DT 没有 Qsync 或连续刷新率范围配置。现有原厂采集
证明的是离散模式切换，不等同于 DRM 的逐帧 VRR，也没有面板自刷新
的证据。当前 Mutter 51.0 可按标准 KMS 的 VRR 能力选择可变模式，
但不在固定 120 Hz 下自动选择另一个固定档。自动降刷需要桌面按实际
显示帧和输入选择离散档位；保持当前 120 Hz 默认，后续应先验证
不允许 modeset 的实际原子切换及其恢复，而不是虚报 VRR 能力。

## 2026-10-13 同机运行采集

在独立 ftrace instance 中开启 `sde:sde_evtlog`，结束后关闭并移除，
没有更改 Android 原有的 tracing instance。
事件中出现 `dsi_display_dfps_update` 进入和退出，
`dsi_display_set_mode_sub` 的模式标志为 `0x10`。
这证明本机使用动态时序更新分支，不能把源码中的分支当作推测。

两轮采集请求 60 Hz，但读取 DRM 当前状态是 50 Hz，
不是 60 Hz。第一轮还误用了横屏尺寸；第二轮按显示管理器登记的
2136×3200 设置偏好后，状态仍是 50 Hz。因此尚未完成准确的
120→60→120 对照，不能按命令请求值报告实测模式。

50 Hz 时序为 807067 kHz，水平总计 3882，垂直总计 4158。
采集的 DSI byte clock 为 149687500 Hz，pixel clock 为
159666666 Hz。原厂静止画面的刷新率策略需要与硬件切换区分开。
后续采集应观察模式并覆盖稳定 60 Hz，避免仅依赖设置项。

临时 peak/min 刷新率、用户显示模式偏好及自动灭屏时间已恢复，
随后通过固件代号匹配的原生请求工具回到 Linux。

## 本地来源校验

源码缓存的 SHA-256：

| 文件 | SHA-256 |
| --- | --- |
| dsi_display.c | `100d0074dd68cdbdb205d8296fe97c2ff532d8d6e24b3598c5592e6e9b38b1ef` |
| dsi_panel.c | `b3a2c00531c42465ef377b2c2d19797cd681862e84b60461c06485cf1929c090` |
| sde_encoder.c | `97cacaf4a41455990317a4ce58e521b1c76f0b2edc1644d574a482620e80c09b` |

最终 DT 的本地文本缓存 SHA-256：
`e243e388d76d329dad88ef92d1484de9acc9c6204359fc1d9a3524a4c53362f9`。
