# UniXNU 载荷启动链与 AndroidBoot

本页介绍可选的 UniXNU 载荷启动链（`UNIXNU=1`）和从 UEFI 菜单直接调用原厂 Android 内核的 `AndroidBoot.efi`。

## UniXNU 载荷启动链（`UNIXNU=1`）

组件位于 `uefi/components/unixnu/`，参考 `android_device_xiaomi_piano-uefi`（提交 `780ef6b`、`e6c156f`、`5b0ddb7`）并适配 SunUEFI 的构建与 `BootHandoff` 架构：

* **`BootShim/BootShim.S`**：ARM64 镜像头长度覆盖 `FD_SIZE + (_Payload - _Head) + EMBEDDED_PAYLOAD_SIZE`；复制 FD 后执行 `dc cvac` 数据缓存清理与 `ic iallu` 指令缓存失效；将附加在 FD 后的 UniXNU 载荷地址和大小通过 `x2`/`x3` 传递，同时写入 SunUEFI 已映射的 `BootHandoff` 页（`0xA7FFF200`，魔数 `SUNUEFI-UNIXNU1`）。
* **`Drivers/PianoPayloadDxe/`**：优先从 `gSiliciumEntryArgHobGuid`（`x0`/`x2`/`x3`）读取载荷范围，若使用未打补丁的固定产品 `Sec` 则自动回退到 `0xA7FFF200`；按页保留载荷内存后，原地更新设备树 `/chosen/linux,initrd-start` 与 `linux,initrd-end`（保持原 32/64 位属性宽度），供 `UniXNURamDiskDxe` 挂载。
* **条件构建开关**：所有 UniXNU 模块（`PianoPayloadDxe`、`UniXNUPkg`、`DarwinBootPkg`）均包裹在 `!ifdef UNIXNU` 中。默认 `./build.sh uefi` 行为完全不变，不影响现有 Linux EFI、UEFI 触屏、官方键盘、Persist NV 与 UEFI Fastboot。

构建示例（需额外提供 UniXNU 源码包路径）：

```sh
UNIXNU=1 \
UNIXNU_PACKAGES_PATH=/path/to/UniXNU \
EMBEDDED_PAYLOAD_SIZE=<payload_bytes> \
bash tools/build_stage0.sh product
```

若上游构建希望由 `SiliciumPkg/Sec` 直接生成 `gSiliciumEntryArgHobGuid`，可参考 `uefi/components/unixnu/Patches/sec-entry-arg.patch`。

## 从 UEFI 菜单启动原厂 Android

小米平板 8 Pro 可以从 UEFI 菜单直接启动原厂 Android，无需重启。若菜单无法使用，长按电源键重启，在第一个选择页按音量上键也能进入 Android。两种选择都只影响本次启动。

合体 BOOT 启动时，原厂引导器 ABL 已把 Android 内核、初始内存盘和设备树放进内存。选择 SimpleInit 的「启动 Android」后，菜单先退出并交还输入设备，常驻核心再从固件卷启动 `AndroidBoot.efi`。从固件设置回到 SimpleInit 后选择 Android 也走这条路径。菜单不会改写 BOOT 中的默认启动路线。

### 找到原厂内核入口

合体 BOOT 把内核映像偏移 `4` 处的跳转指令改为跳到 bootselect。直接跳到映像开头会再次进入选择器。因此 bootselect 从 `bootselect_metadata + 44` 取出原指令，按以下方式还原 `primary_entry`。

```asm
ldr w8, [x20, #44]
sbfx x8, x8, #0, #26
add x4, x19, #4
add x4, x4, x8, lsl #2
```

进入 UEFI 前，bootselect 把原厂内核基址、入口、设备树地址和原映像大小写入 `0xA7FFF180` 的 `SUNUEFI-ANDRv1` 记录，并将这 56 字节写回内存。`AndroidBoot.efi` 对照 `0xA7FFF100` 的 `SUNUEFI-EMBEDv1` 和 `0xA7FFF000` 的 `BootHandoff`，核对映像范围和 ABL 设备树地址。入口必须按 4 字节对齐，位于 64 字节的映像头之后、原映像末尾之前。内核的 `ARMd` 标识和设备树头也必须有效。

独立启动的 SunUEFI 没有本次合体 BOOT 记录。记录缺失或无效时，程序会在释放设备前返回菜单，避免使用上次启动留下的地址。

### 安全交接

`AndroidBoot.efi` 释放 TrustZone 的 RPMB 等监听器，通知高通 USB 设备协议停止，再调用 `ExitBootServices`。常驻核心只接受当前由它从固件卷启动的 Android 应用。它检查菜单已退出，核对应用句柄、父映像、已加载映像协议、基址和长度，并按 ABL 设备树检查内存布局。Android 不依赖为 Linux 安装的 EFI 设备树配置表。

Android 与 Linux 共用设备退出流程。核心保存变量、关闭文件系统，停止触屏和键盘，恢复触屏 DMA 的 SMMU 映射，并停止 USB 和 UFS 传输。无法确认 DMA 已停止时保留资源，禁止跳转。

原厂引导器可能已经开启 UFS 主控电源域和 PHY 辅助时钟。SunUEFI 在申请时钟前读取当前状态，沿用由软件保持开启的电源域及其正在运行的辅助时钟。退出时只释放固件自己申请的资源。如果交接时关掉这两项，原厂内核初始化 UFS 时可能报 `ref_aux_clk enable failed`，随后在清理 SCSI 主机时崩溃。

ABL 已把内核、设备树和内存盘写到内存。选择器单独写回[早期控制台](reboot-request.md#android-早期内核日志)修改的两处数据。`ExitBootServices` 成功后，`AndroidBootJump.S` 屏蔽中断、停用虚拟定时器，按地址写回关闭 MMU 后还要执行的指令。关闭 MMU 和数据缓存后不再访问栈，以 `x0` 传入 ABL 设备树，清零 `x1` 至 `x3` 并跳到原厂入口。

`uefi/components/android-boot/` 移植自 `android_device_xiaomi_piano-uefi` 的提交 `bc10ac4`。Visor 会在 `0xD7FFF000` 提供交接记录，在 `0xD7FFD000` 保存 SMMU 快照。只有通过 Visor 启动且快照有效时，应用才按快照清理触屏流并恢复寄存器。SunUEFI 把这段地址分配给 DXE 堆，合体 BOOT 不从这里恢复寄存器。

### 实机检查

`android_device_xiaomi_piano-uefi` 的提交 `79995a2` 记录了 SM8750 上触屏流（SID `0xB6` 和 `0xA3`）残留导致 Android 密钥服务和 ADSP 启动受阻的问题。验收时用触屏从固件设置回到 SimpleInit，选择「启动 Android」。进入系统后检查 `keystore` 和 ADSP 的启动日志，并实际解锁和播放音频。
