# SM8750 双路 DSI 与刷新率切换

Piano 使用两路 DSI 驱动同一块面板，默认 120 Hz。120／60 Hz 为一组，90／50／48／30 Hz 为另一组，144 Hz 单独成组；组内采用 VFP 无缝切换，跨组按不同水平时序执行完整显示重设。刷新率切换及 144 Hz 显示和笔输入可用；完整重设是一条正常切换路径，不等于切换失败。

## 无缝切换

原厂 BOE、CSOT 设备树都提供基于垂直前沿空白的动态刷新率。[Piano 面板驱动](../../../patches/linux/7.3/0416-LOCAL-nt36532-piano-driver.patch)提供 30、48、50 Hz，各档沿用原厂 90 Hz 基础时序；60 Hz 则沿用 120 Hz。两组均通过延长每帧的垂直空白时间降频。[原厂低档时序族修复](../../../patches/linux/7.3/0649-LOCAL-drm-panel-nt36532-use-piano-90hz-family-for-low-refresh.patch)

[无缝刷新率切换补丁](../../../patches/linux/7.3/0422-LOCAL-drm-msm-piano-seamless-vfp.patch)在标准 atomic modeset 中识别同一时序族，更新 DSI 双缓冲时序和 DPU 接口的帧周期，并在帧边界提交。面板电源、DSC 和触控固件保持运行，正常 Gamma 更新可以同时提交。改变水平时序、链路时钟或 CTM 路由时仍执行完整重设。

旧时序族曾在 30／48／50／60／120 Hz 之间反复无缝切换，触控固件 epoch 保持不变。现在按原厂分组，低速族 90／50／48／30 Hz 的实际帧间隔和双路图像 CRC 已在独立测试中核实，跨族的关断顺序另有实机验证。按视频帧率或内容空闲自动选择档位仍需桌面和驱动配合。

## 关闭和恢复显示

以下修正共同处理之前的黑屏、灰屏和关闭时彩色残影：

| 补丁 | 作用 |
| --- | --- |
| PLL 初始化 | 避免注册时钟提供者时提前启动未配置的 PLL |
| [双路 DSI PHY](../../../patches/linux/7.3/0324-EXTERNAL-drm-msm-dsi-bonded-piano.patch) | 保存并恢复主、从两路 PHY 的分频状态 |
| [DPU 停止顺序](../../../patches/linux/7.3/0079-UPSTREAM-drm-msm-dpu-disable-slave-encoder-before-master.patch) | 先停止从路，再停止主路；最后一次共享 CTL 清理时两路视频时序均已停止 |
| PHY 接口时钟 | 通过 runtime PM 管理 PHY 接口时钟 |
| [背光渐灭](../../../patches/linux/7.3/0417-LOCAL-backlight-ktz8866-disable-ramp.patch) | 等待两颗背光芯片渐灭完成，再关闭面板和视频链路 |
| 面板命令顺序 | 保留 CSOT 的 B2→B3 和 BOE 的 B3→B2 原厂命令顺序 |

PLL 注册、DPU 停止顺序和 PHY 接口时钟补丁分别参考 Junhao Xie 的 [67b3cbd4bab](https://github.com/BigfootACA/linux/commit/67b3cbd4bab5687c3aa3c9fe5a14c37433e28bbf)、[8f353c130fee](https://github.com/BigfootACA/linux/commit/8f353c130fee0fcf09afbe10e7fc58f901931418)、[b95037aef0a0](https://github.com/BigfootACA/linux/commit/b95037aef0a0bf5cd612e7517a67644887e9fd5d)，保留原作者署名。

正常启动、120 Hz 下关闭／恢复显示、RTC 和电源键唤醒已有实机结果。显示恢复后可以继续操作，触控和网络可恢复；这不等同于待机耗电已达到原厂水平。整机睡眠的其他驱动处理见[电源管理](power-button.md)。

关机和重启时，显示控制器不再为已关闭的输出提交色彩数据。设备链接让它先关闭面板和背光，再停止背光所用的 I²C 总线。实机已读回两颗背光芯片在息屏时关闭、亮屏时恢复；从亮屏状态正常重启后，不再出现显示原子关闭失败或背光总线已停用的报错。

GPIO117 控制面板正偏压 VSP，GPIO118 控制负偏压 VSN。BOE 和 CSOT 使用相同的原厂供电顺序。发布设备树把两路供电接给 NT36532 面板，双 KTZ8866 背光用独立的 GPIO2 使能。启动时保留固件交接的偏压。面板退出显示后按 VSN、VSP、VDDIO 的顺序释放供电，每步分别等待 2、3、2 ms。两颗背光芯片的灯串仍按原有时序渐灭。[面板供电时序](../../../patches/linux/7.3/0416-LOCAL-nt36532-piano-driver.patch) · [背光供电引用](../../../patches/linux/7.3/0597-LOCAL-backlight-ktz8866-allow-panel-managed-bias.patch)

面板独立管理两路偏压后，实机连续三次亮灭屏，两脚都随面板切换。设置 50 秒 RTC 闹钟后实际 `deep` 挂起 48.82 秒，由 RTC 唤醒。恢复后再次亮灭屏，偏压和两颗 KTZ 的背光读数均正常，48 个垂直同步间隔耗时 0.400 秒，对应 120 Hz。[偏压与电池功耗对照](power-measurements.md#熄屏时的面板偏压)

面板 I/O 由 PM8550 的 L12B 供电。Linux 接管固件设置的电压，亮屏时
请求 300 mA 负载，熄屏后释放。这个数值供稳压器选择工作模式，实际
电流要另行测量。

两路面板告警接在 GPIO88、GPIO87。显示开启期间任一路拉高，驱动就把
连接器的 `link-status` 标为 `BAD` 并通知桌面重新设置显示模式。关屏时
屏蔽两路中断，避免在面板断电后重复触发。

## 144 Hz 与时序差异

90／144 Hz 与 120 Hz 的水平时序不同，不能直接套用上述 VFP 更新。之前的花屏和笔输入问题已解决；原厂命令顺序、双路状态恢复与触控扫描协调保留。历史故障用于解释实现，不再列为当前使用限制。

原厂切换流程见[原厂刷新率分析](oem-refresh.md)；显示位深、HDR 和 FRC 的边界见[色彩处理](display-depth.md)。
