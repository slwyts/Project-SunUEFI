# 标准化多系统 UEFI 启动探测与 AndroidBoot

本页介绍 SimpleInit 的标准化运行期多系统 UEFI 启动探测（Windows / macOS UniXNU）以及从 UEFI 菜单直接调用原厂 Android 内核的 `AndroidBoot.efi`。

> 旧的编译期硬集成 `UNIXNU=1`（`uefi/components/unixnu/` 与 `PianoPayloadDxe` 内嵌载荷）已移除；macOS（UniXNU）与 Windows（WOA）统一通过单一通用固件在运行期探测并链式加载。

## 标准化多系统运行期探测

组件位于 `uefi/components/simple-init/piano_boot_probe.c` 与 `piano_efi_handoff.c`，保持对现有 Linux 与 Android 安装的 100% 向后兼容（仅升级 UEFI 固件、不改现有 ESP 或配置时，Linux 默认启动顺序、菜单项与设备树路径均保持不变）：

* **遍历全部可读 EFI 文件系统分区**：通过 UEFI `SimpleFileSystem` 枚举所有可读 FAT/ESP 分区，不写死分区号，同时兼容单 ESP 以及独立的 `WOA_ESP` / `MACOS_ESP` 分区布局。
* **固定路径契约（严格增量，未安装则隐藏）**：
  * **Linux**：沿用内置 `boot.configs.linux`（`order = 10`，默认启动项）与既有 EFI/DT 启动路径。
  * **Windows（WOA）**：检测到 `\EFI\Microsoft\Boot\bootmgfw.efi` 时显示「启动 Windows」（`order = 20`）。
  * **macOS（UniXNU）**：检测到 `\EFI\UniXNU\DarwinBoot.efi`，或同一分区同时存在 `unixnu.toml` 与 `\DarwinBoot.efi`（或 `\EFI\BOOT\DarwinBoot.efi`，兼容社区 `MACOS_ESP` 布局）时显示「启动 macOS」（`order = 25`）。
  * **Android**：沿用内置 `boot.configs.android`（`order = 45`）与 `AndroidBoot.efi`。
* **按分区 PARTUUID + EFI 路径去重**：规范化分区标识（优先 GPT `UniquePartitionGUID`，依次回退文件系统 UUID 与卷 ID）和大小写无关路径，确保同一分区的同一目标或多种 macOS 路径布局不会产生重复菜单项。
* **统一外置 OS 交接清理**：仅在实际链式加载 Windows（`bootmgfw.efi`）或 macOS（`DarwinBoot.efi`）等标记了 `handoff_cleanup = true` 的目标前执行 `piano_efi_handoff_prepare()`——重置输入设备协议、按 ABL 基线快照清理 UEFI 触屏 SMMU 流（SID `0xB6` / `0xA3`，不动 Hypervisor 槽位）并刷写 GOP 帧缓冲缓存到 PoC。Linux、Android 与普通 UEFI 工具不走此路径。
* **配置开关**：支持在 SimpleInit 配置中通过 `boot.uefi_probe`（总开关）、`boot.probe.windows` 与 `boot.probe.macos`（分系统开关，均默认 `true`）关闭或覆盖自动探测，并通过 `boot.default` 指定默认项。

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
