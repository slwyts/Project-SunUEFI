# 麦克风时钟与立体声录音

小米平板 8 Pro 的两只侧边麦克风在桌面上共用一个输入。ALSA 的
`hw:Pro,2` 提供 48 kHz、S16_LE 立体声。应用需要单声道时，PipeWire
可以混合左右声道。

## 通道与时钟

同机 HyperOS OS4.0.1.0.XPYMIXM 的普通录音和标准录像都选中 DMIC0 和
DMIC2。原厂 `mixer_paths_overlay_static.xml` 通过 TX DEC0、DEC2 采集。
Linux 使用 VA 后端，[UCM](../../../linux/bsp/common/usr/share/alsa/ucm2/Qualcomm/sm8750/Xiaomi-Pad-8-Pro/HiFi.conf)
把 DMIC0 接到 VA DEC0（左），DMIC2 接到 VA DEC1（右）。两路数字增益
均为 +6 dB。后端以 24 位采集，经过 DSP 后在录音前端转换为 16 位。

[设备树](../../../patches/linux/7.3/0675-LOCAL-arm64-dts-qcom-sm8750-piano-route-audioreach-to-four-fs19xx-amplifiers.patch)
给 `lpass_vamacro` 设置 `qcom,dmic-sample-rate = <2400000>`，驱动选择 4 分频。
依据是同机 Android 最终 DTB（2026-10-05，SHA256 `8056ae623549f4dbefbf3c2615c134fa670cafa83387235575ab573896636fcc`）及 [MiCode piano-w-oss 音频源码](https://github.com/MiCode/vendor_qcom_opensource_audio-kernel/tree/baeb7389997a6f6074dae31ec26565d6c286986e)。原厂 TX 四组 DMIC 配置均为 divider 4；VA 的 DT 配置为 divider 16，但 [VA hw_params](https://github.com/MiCode/vendor_qcom_opensource_audio-kernel/blob/baeb7389997a6f6074dae31ec26565d6c286986e/asoc/codecs/lpass-cdc/lpass-cdc-va-macro.c#L1414) 在采样率超过 16 kHz 时设置切换标志，[分频 getter](https://github.com/MiCode/vendor_qcom_opensource_audio-kernel/blob/baeb7389997a6f6074dae31ec26565d6c286986e/asoc/codecs/lpass-cdc/lpass-cdc-va-macro.c#L233) 返回 divider 4。

原厂最终 DTB 的 TX/VA core clock provider 都声明 19.2 MHz；[原厂时钟驱动](https://github.com/MiCode/vendor_qcom_opensource_audio-kernel/blob/baeb7389997a6f6074dae31ec26565d6c286986e/asoc/codecs/audio-ext-clk-up.c#L679) 将该频率传给 PRM。当前主线也请求 19.2 MHz，旧配置却选择 divider 2。这里对齐的是驱动分频选择，不能将原厂 DT 中的 16 直接推算为“实测 600 kHz”。

[VA 驱动](../../../patches/linux/7.3/0428-LOCAL-asoc-lpass-va-piano.patch)
先开启 DMIC 时钟，再给抽取器上电。两路各自保存高通截止频率，启动时暂用
150 Hz 抑制上电瞬态，[300 ms 后恢复原值](../../../patches/linux/7.3/0772-LOCAL-ASoC-codecs-lpass-va-restore-cutoff.patch)。
短录音在此之前结束时，驱动在静音后取消延迟工作并恢复截止频率。

## 普通录音处理

[原厂调音拓扑](../../../linux/bsp/README.md#音频拓扑包)使用普通录音设备处理键
`0xad000200` 对应的 ACDB 子图 `0xb00001bd`。构建工具核对模块连接和参数，
把 20 项参数写入[录音拓扑](../../../linux/bsp/topology/piano-capture.m4)。
原厂关闭了额外的增益模块，Linux 省去该模块、日志和多客户端分流，
由 PipeWire 向多个应用提供录音。

| 顺序 | DSP 模块 | 配置 |
| --- | --- | --- |
| 1 | ADC Switch | 双麦处理，输入为 48 kHz、24 位立体声 |
| 2 | Multistage IIR | 按左右声道掩码加载滤波系数 |
| 3 | Multiband DRC | 加载多频段动态压缩参数 |
| 4 | Recorder NS | 开启录音降噪，场景 0、方案 4 |

ADC Switch 还通过意图号为 `0x1000a04e` 的控制连接与 Recorder NS 通信。
录音与 FourSemi 扬声器反馈各自开关，支持同时录放。这里使用普通录音处理，
不随应用切换通话或语音识别模式。直接打开 ALSA 硬件 PCM 仍会经过所加载的
DSP 拓扑。公开拓扑不包含上述四个原厂处理模块。

## 复核方法

用 `wpctl inspect @DEFAULT_AUDIO_SOURCE@` 检查麦克风的声道数和声道位置。
下面的命令通过默认输入录音，丢弃所有样本。录音期间可以在另一个终端查看
`/proc/asound/card0/pcm2c/sub0/hw_params`，核对实际硬件参数。

```sh
timeout 10 pw-record --raw --rate 48000 --channels 2 --format s16 - > /dev/null
```

验证通道独立性时，保持声源和距离不变，分别降低一路抽取器的增益，观察两路
PCM 电平。实机测试中，降低 DEC0 只使左路大幅衰减，降低 DEC1 只使右路大幅衰减。
测完将两路音量恢复到 90。

在 DSP 启动录音后，实机读回前三个模块的使能值均为 1，Recorder NS 方案为 4。
这版固件查询降噪使能和场景也会返回方案号，因此不能用它们的读回值判断开关
状态或实际降噪幅度。
