# Piano 蓝牙配置

UEFI 启动时从原厂 `persist` 只读获取蓝牙地址，通过设备树的标准 `local-bd-address` 属性交给 Linux。HCI 核心与 QCA 驱动完成控制器配置，原版 BlueZ 可以直接使用，不需要项目的地址初始化程序。公共镜像和 ESP 不保存某台平板的 MAC，安装器不改写设备专属地址。

## 板级 NVM 与连接距离

WCN7861 使用 p81 板级 `brhbtnv20.b2e`，蓝牙键鼠等外设的连接距离正常。
[板级 DTS](../../../patches/linux/7.3/0668-LOCAL-arm64-dts-qcom-sm8750-piano-describe-wcn7861-power-and-bluetooth.patch) 通过 `firmware-name` 指定这份 NVM 和 `brhbtfw20.tlv`。

控制器初始化时报告的 board ID 为 `0x0000`，驱动无法自动选出板级文件。
通用 `brhbtnv20.bin` 缺少 p81 射频前端校准，会导致外设只能在约 20 cm 内连接。
板级文件随共用固件提供，与原厂 `bluetooth_a` 中的同名文件一致；此修复不改变本机蓝牙地址的来源。

## 串口省电与 PERI 配置

芯片里的外设子系统（PERI）负责和平板相连的串口，它有单独的固件 `brhperifw20.tlv`
和配置 `brhperinv20.bin`。加载这份配置后，芯片空闲约 40 ms 就发出休眠通知
（`0xfe`），再次发送数据前先发唤醒通知（`0xfd`）。平板据此在空闲时关闭串口，
芯片发来的数据也不会丢。

缺少 `brhperinv20.bin` 时，蓝牙设备仍能连接，但芯片不发这两种通知。
[驱动](../../../patches/linux/7.3/0629-LOCAL-Bluetooth-hci_qca-negotiate-UART-idle.patch)
没有收到过休眠通知就让串口保持开启，数据完整，但串口的时钟和互联请求不会释放。
每次重新初始化芯片后，驱动都重新等待这个通知。

手写笔的位置来自触屏，压感由笔通过蓝牙主动上报。如果串口关闭后丢掉芯片发来的数据，
光标仍会跟着笔移动，线条却会中断。

检查这份配置是否生效：

* 内核日志出现 `PERI: qca/brhperinv20.bin sent`，说明配置已发给芯片；出现 `not loaded`，说明缺少文件。
* 连接蓝牙设备后，`/sys/kernel/debug/bluetooth/hci0/ibs/ibs_recv_sleeps` 大于 0，说明芯片在发休眠通知。

## 地址来源与内核接口

同机原厂 Android 的 `BluetoothAddress::GetLocalAddress` 从
`/mnt/vendor/persist/bluetooth/.bt_nv.bin` 读取六字节地址，再反转字节顺序。
已核对的原厂文件是 raw6 格式，没有额外记录头；Android 的 AIDL 实现依赖这份
QTI HIDL 库。分析依据是原厂 `OS3.0.309.0.WPYCNXM` 的二进制与 persist 文件，
没有假定芯片提供可直接读取的 OTP 地址。

Linux 的 `hci_qca.c` / `btqca.c` 在控制器仍使用固件默认地址时，要求引导端提供
`local-bd-address`。HCI 核心读取该属性，再调用已有的 `qca_set_bdaddr()`。
这是六字节、低字节在前的标准属性，见
[通用蓝牙设备树绑定](https://github.com/torvalds/linux/blob/master/Documentation/devicetree/bindings/net/bluetooth/bluetooth-controller.yaml)
和 [WCN7850 绑定](https://github.com/torvalds/linux/blob/master/Documentation/devicetree/bindings/net/bluetooth/qcom,wcn7850-bt.yaml)。
原厂文件按人类地址顺序保存，传给设备树或 MGMT 时反转一次。

QCA 驱动没有读取这个 ext4 文件的 NVMEM／OTP provider。不能只添加
`nvmem-cells`，也不应让内核解析 Android 文件系统；引导固件负责把板级身份
转换为已有的设备树属性。`qcom,local-bd-address-broken` 是字节序兼容标志，
不能代替地址来源。

## 小米互联标签里的蓝牙地址

Piano 的 FM19511 是供手机靠近读取的 [NFC Type 2 标签](https://nfc-forum.org/uploads/Certified-Products-Certificates/Shanghai-Fudan-Microelectronics-Group-Co.%2C-Ltd._FM19511%28A%29_Certificate_ID_60249.pdf)。
[小米的产品说明](https://www.mi.com/tw/support/faq/details/KA-690971/)将跨设备传输与读卡、支付分开列出。

横拿平板，屏幕朝向自己，前置摄像头在上方。打开手机 NFC Tools 的「读」页，
把手机背面的 NFC 感应区贴近平板正面右上角。原厂标签会显示一条 128 字节的
外部类型记录（External）。如果要从 Linux 改写标签，先移开手机，写完再贴近读取。

原厂 Android `OS3.0.304.0.WPYMIXM` 启动时运行一次 `/odm/bin/ntag_tool update`，
用蓝牙地址和系统地区生成小米互联的标签记录（NDEF），再与芯片里的内容比对。
同机读回的记录类型是 `com.xiaomi.mi_connect_service:externaltype`，
其中的地址与 Linux 下 BlueZ 报告的控制器地址一致。

记录中的 `MIRROR` 对应同版 MiLink 的镜像操作。MiLink 的 `MirrorService`
按设备类型和蓝牙地址查找小米互联设备。要在 Linux 上实现同样的功能，
还需要兼容小米互联的设备发现和镜像服务。

标签保存的是地址副本。Linux 初始化蓝牙无需访问或改写它。
[原厂 I²C 驱动](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/45fb9bd6ae5ba2942fc1d53e4b6b46ef76992f71/drivers/ntag/fm19511/ntag_i2c_drv.c#L82-L112)
会将完整记录写入内核日志，分享日志前应隐去标签标识和蓝牙地址。

### 从 Linux 读写 FM19511

项目内核新增了 `/dev/ndef0`，默认只有 root 能读写。读出的内容是一条完整的
NFC 数据交换格式（NDEF）消息，可直接保存成 `.ndef` 文件。用
[ndeftool](https://github.com/nfcpy/ndeftool) 可以查看里面的记录。

```sh
sudo cat /dev/ndef0 | ndeftool print
```

写入会替换手机和 Android 共用的小米互联记录。先在空目录中备份消息和原始数据区。
两份文件都含有设备标识，请妥善保存。

```sh
umask 077
sudo cat /dev/ndef0 > original.ndef
sudo cat /sys/bus/nvmem/devices/fm19511-*/nvmem > original.bin
wc -c original.ndef original.bin
```

原厂消息为 128 字节，原始数据区为 408 字节。确认备份完整后，移开手机再写入。
已有 `text.ndef` 时跳过第一行。最后一行将读回的内容与文件逐字节比较。

```sh
ndeftool text -l zh 'Piano NDEF 测试' > text.ndef
sudo dd of=/dev/ndef0 conv=nocreat,fsync status=none < text.ndef
sudo cat /dev/ndef0 | cmp text.ndef -
```

恢复原消息时，把后两行的 `text.ndef` 换成 `original.ndef`。这会恢复手机读到的内容。
标签的结束标记和填充字节可能改变，需要核对整个数据区时应使用 `original.bin`。

`/sys/class/ndef/ndef0/` 下的 `type`、`capacity`、`readonly` 分别报告标签类型、
当前可写消息的最大字节数和主机侧写保护状态。`device` 链接指向对应的 I²C 设备。
驱动只使用锁位、保留区或未知尾部数据之前的连续空间，所以容量可能小于手机显示的值。
NVMEM 的 `force_ro` 仅控制原始数据区写入，
通过 `/dev/ndef0` 更新消息无需关闭它。

在实测的原厂布局中，NVMEM 偏移 328–407（芯片地址 `0x158–0x1a7`）保存着
标签 UID 的副本、容量声明、锁控制字段和长度为零的 NDEF 消息 TLV，另有部分
字节与芯片配置区一致。这 80 字节位于小米互联消息之外。保留它们并扣除长度字段
和结束标记后，可写入的整条消息最多为 318 字节。应用应读取 `capacity` 获取实际值。

应用每次打开设备可提交一条消息。分段读取共享首次读取时的快照，重新打开可刷新。
写入可以分段，收到最后一条记录时驱动才会写入并读回校验。应用可在关闭前调用
`fsync()` 检查输入是否完整。以 root 身份执行 `cat text.ndef > /dev/ndef0`
也能写入完整消息，但输入被截断时，关闭设备会丢弃未完成的消息，`cat` 仍可能报告成功。
上面的 GNU `dd` 命令会在关闭前调用 `fsync()`。写入出错时驱动会尝试还原，
断电可能中断此过程，恢复供电后应重新读取核对。

### 监听射频事件

在 `/sys/bus/counter/devices/counter*/name` 中找到 `fm19511`。
`count0/count` 统计射频活动，`count1/count` 统计射频场消失。
按[原厂中断掩码](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/45fb9bd6ae5ba2942fc1d53e4b6b46ef76992f71/drivers/ntag/fm19511/ntag_common.h#L57-L70)，
通道 0 也包含辅助中断汇总。一次靠近可能使两路计数都增加，短时间内重复
触发也可能合并。计数不能用来判断手机是否读完了记录。

设备编号为 0 时，可用 Linux 源码 `tools/counter` 中的工具同时监听两路事件。

```sh
sudo counter_watch_events -n 0 \
    -w comp_count,scope_count,evt_change_of_state,parent=0,chan=0 \
    -w comp_count,scope_count,evt_change_of_state,parent=1,chan=1
```

驱动用 GPIO 209 的下降沿接收中断。芯片空闲 15 毫秒后自动待机，
主机无需轮询。Piano 没有将标签设为系统唤醒源，恢复时驱动会读取积存的状态。

## 固件初始化与系统交接

[`PianoBluetoothAddress.c`](../../../uefi/components/board-identity/PianoBluetoothAddress.c)
在 UFS 文件系统就绪后查找唯一的原厂 `persist` 卷，仅以读模式打开
`bluetooth/.bt_nv.bin`。文件必须恰好六字节，地址不能全零、全 `FF` 或为多播／
本地地址。文件句柄在读取后关闭，数据只保留在本次启动的固件内存中，
不修改原厂文件、NVM 或分区。蓝牙与 [RTC 偏移](sleep.md#rtc-与原厂时间)均以文件的
打开模式保证只读；标准刷写支持下，分区的块设备可以写入，不影响这两项读取。

原厂文件缺失或无效时，固件通过 Qualcomm ChipInfo 读取 SoC 型号和芯片序列号，
使用与既有实现相同的 SHA256 派生规则生成稳定地址，并标记为本地生成来源。
不使用 `machine-id`、分区 UUID 或随机数，更换 rootfs 不改变这一身份。
32 位芯片序列号不保证全球绝无重复；两个来源均不可用时记录错误，不给所有设备
一个固定地址，也不阻止其他硬件和系统启动。

标准 EFI 设备树修正、Linux EFI 启动会话和旧 BOOTv2 路径共用同一份地址。
只处理唯一的板载 WCN7850／WCN7861 节点，保留调用者已提供的有效地址，
为空或缺失时填入 `local-bd-address`。配套固件必须与移除地址初始化程序的 BSP
一起更新；旧固件不会自动获得这项交接能力。

蓝牙手写笔连接、压感绘画和轻捏反馈的实现见[触控笔协议](pen-protocol.md)。
