# UniXNU 载荷启动链与免重启 AndroidBoot

本页说明 Project-SunUEFI 新增的两项 UEFI 启动扩展：条件构建的 UniXNU 载荷启动链（`UNIXNU=1`），以及从 UEFI 菜单免重启返回原厂 Android 的 `AndroidBoot.efi`。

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

## 免重启 `AndroidBoot.efi` 与触屏 SMMU 清理

组件位于 `uefi/components/android-boot/`，移植自 `android_device_xiaomi_piano-uefi`（提交 `bc10ac4`），并针对 `79995a2` 暴露的 SM8750 触屏 SMMU 约束做了显式清理：

1. **交接记录解析**：只从带有真实原厂入口的记录启动。优先使用 bootselect 写入 `0xA7FFF180` 的 `SUNUEFI-ANDRv1`，其次使用 Visor `0xD7FFF000`（`PIANOPAND`）。两条路径都核验内核魔数 `ARMd`（偏移 `0x38`）与设备树魔数 `0xEDFE0DD0`。

   合体 BOOT 会把 Android 镜像 `ImageBase + 4` 处的原厂 `B` 指令改成跳到 bootselect，并把原指令保存在 `bootselect_metadata + 44`。进入 UEFI 的 `.Lrecovery` 在写完 `0xA7FFF100` 的 `SUNUEFI-EMBEDv1` 之后，按与 `.Lnormal` 相同的算法还原原厂 `primary_entry`：

   ```asm
   ldr w8, [x20, #44]
   sbfx x8, x8, #0, #26
   add x4, x19, #4
   add x4, x4, x8, lsl #2
   ```

   然后写入 56 字节的 `SUNUEFI-ANDRv1`：`Base = ImageBase (x19)`，`Entry = 原厂 primary_entry`，`Fdt = x22`，`ImageSize` 取元数据中的原镜像大小，并对这 56 字节做 `PianoBootSelectCleanPoC`。交给 BootShim 的 `x3` 仍是 `0xA7FFF100`，因此 `SUNUEFI-EMBEDv1` 不会被 BootShim 清掉。

   `SUNUEFI-EMBEDv1` 只记录镜像基址，不记录原厂入口。若只看到它而没有 `SUNUEFI-ANDRv1`，`AndroidBoot.efi` 会报错并返回菜单，不会跳到 `ImageBase` 或 `ImageBase + 4`，否则会重新进入 bootselect。记录里的 `Entry` 若等于 `Base` 或 `Base + 4`，同样拒绝跳转。

   SimpleInit 菜单在「从文件启动」之后、「固件设置」之前提供 **启动Android**。该项不是默认自动启动项。选择后由常驻核心按固件卷文件 GUID `2F6C1A4E-8B3D-4C57-A1E9-6D0B7F3C5A21` 启动 `AndroidBoot.efi`，方式与固件设置、UEFI Shell 相同。若 `AndroidBoot.efi` 返回，核心重新进入 SimpleInit 菜单。
2. **退出 Boot Services 前的硬件停机**：通过 `PianoProductCore` 注册的 `PIANO_ANDROID_QUIESCE_PROTOCOL` 调用 `PianoTouchStop`（关闭 QUP1 SE2 GPI1 DMA 通道、释放 DMA 缓冲与自建 SMMU 域、恢复时钟和引脚）及 `PianoPogoStop`，随后通过 `QCOM_SCM_PROTOCOL->ScmExitBootServicesHandler` 释放 TrustZone RPMB 等监听器，并停止高通 USB 设备模式协议。
3. **退出 Boot Services 后的 SMMU 清理与恢复**：
   * 扫描 ARM SMMUv2（`0x15000000`）`SMR[0..NumSmrg-1]`，对 ABL 基线中原本无效但仍处于有效状态的 QUP1 触屏流（SID `0xB6` / `0xA3`）清除 `SMR.VALID`、将 `S2CR` 置为 Fault，并执行 `TLBIALLNSNH` + `TLBGSYNC`；
   * 若存在保存的 ABL SMMU 基线快照（`0xD7FFD000`），按 Context Bank → 失能 `SMR` → `S2CR` → 恢复 `SMR` → `SCR0` 的顺序恢复被改动的寄存器。
4. **缓存与 MMU 切换**：`AndroidBootJump.S` 屏蔽中断，按 set/way 清理并失效全部数据缓存层级，关闭 `SCTLR_EL1` 的 `M/C/I` 位，失效 I-Cache 与 TLB，以 `x0 = Fdt` 跳转至原厂 Android 内核入口。

### 实机验证注意事项

`piano-uefi` 提交 `79995a2` 曾发现：在 SM8750 上一旦通过 HALIOMMU 注册 QUP1 触屏流（`0xB6`/`0xA3`），EL2 Hypervisor 可能会在内部保留流状态，导致从 UEFI 免重启进 Android 时 `keystore` / ADSP 启动受阻。本实现保留了完整的 UEFI 触屏功能并在 `AndroidBoot.efi` 退出路径中同时执行驱动级释放（`PianoTouchStop`）与寄存器级 `0xB6`/`0xA3` 流失效；实机测试时请重点确认在触屏激活后执行 `AndroidBoot.efi` 能否正常拉起 Android 的 `keystore` 与 ADSP。
