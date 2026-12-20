# Windows 11 ARM64 / WinPE 与 ACPI 表说明

本文档说明 `uefi/components/acpi/` 为小米平板 8 Pro（代号 `piano`，SM8750 / Pakala）提供的 ACPI 6.3 表集合、所有硬件地址与中断来源，以及结合 [`xiaomi-pad-8-pro-development/WOA-Driver-Piano`](https://github.com/xiaomi-pad-8-pro-development/WOA-Driver-Piano) 进行 WinPE 启动与驱动集成的步骤和已知限制。

Linux 主线继续通过 UEFI `EFI_DT_FIXUP_PROTOCOL` 装载设备树启动；ACPI 表仅通过 `AcpiPlatformDxe` 按 UEFI 规范安装至配置表，不影响现有 Linux DT/EFI 启动路径。

## 1. 已实现的 ACPI 表清单

所有表位于 `uefi/components/acpi/`，由 `AcpiTables.inf`（`FILE_GUID = 7E374E25-8E01-4FEE-87F2-390C23C606CD`）统一打包，在 `tools/prepare_product.py` 中通过 `RuleOverride = ACPITABLE` 写入固件卷。

| 表 | 源文件 | 说明 |
| --- | --- | --- |
| `FADT` | `Fadt.aslc` | 声明 Hardware-Reduced ACPI、Tablet 电源配置与 PSCI SMC 通道 |
| `GTDT` | `Gtdt.aslc` | ARMv8 通用定时器（始终在线、低电平触发 PPI 29/30/27/26） |
| `MADT` | `Madt.aslc` | 8 核 Oryon GICv3（GICD `0x16000000`、GICR `0x16080000` 步长 256 KiB、ITS `0x16040000`） |
| `PPTT` | `Pptt.aslc` | 6+2 双簇拓扑（Cluster 0: UID 0–5 共享 L2；Cluster 1: UID 6–7 共享 L2） |
| `MCFG` | `Mcfg.aslc` | PCIe0 ECAM 基址 `0x40000000`（Segment 0，Bus 0–1；Bus 1 挂载 WCN7860） |
| `IORT` | `Iort.aslc` | GIC ITS（ID 0）、`apps-smmu@15000000`（MMU-500）及 PCIe0 / UFS0 / USB0 / QUP1 Stream ID 映射 |
| `SPCR` | `Spcr.aslc` | 串口控制台重定向（GENI UART `0x00A9C000`，GSI 611，115200n8） |
| `DBG2` | `Dbg2.aslc` | Windows 内核调试串口（`\_SB.UAR0`，子类型 `0x0011` Qualcomm GENI UART） |
| `BGRT` | `Bgrt.aslc` | ACPI 6.3 静态占位表（`Status = 0`，待后续接入 `BootGraphicsResourceTableDxe` 动态移交启动画面） |
| `DSDT` | `Dsdt.asl` | `C000`–`C007` 处理器与核心片上外设命名空间（PCIe0、UFS0、USB0、UAR0、QUP1/SPI2、GIO0、SPMI、DISP、GPU0、RSC0、QMP0、PWRB、ADP1、BAT0） |

## 2. 硬件资源核对表（来源：`vendor/piano/dtb/piano.dtb` 与 `WOA-Driver-Piano`）

GIC SPI 转 ACPI GSI 规则：`GSI = SPI + 32`。

| 设备（DSDT） | 设备树节点 | MMIO 基址与长度 | 中断（SPI -> GSI） | SMMU SID |
| --- | --- | --- | --- | --- |
| `\_SB.PCI0` | `/soc/pcie@1c00000` | ECAM `0x40000000` (Bus 0–1)；IO `0x40200000` (`0x100000`)；MMIO32 `0x40300000` (`0x3D00000`) | INT A–D: SPI 149–152 -> GSI 181–184 | RID `0x0` -> `0x1400`，`0x100` -> `0x1401` |
| `\_SB.UFS0` | `/soc/ufshc@1d84000` | `0x01D84000` (`0x3000`)；ICE `0x01D88000` (`0x18000`) | SPI 265 -> GSI 297 | `0x0060` |
| `\_SB.USB0` | `/soc/ssusb@a600000/dwc3@a600000` | `0x0A600000` (`0x100000`) | SPI 133 -> GSI 165 | `0x0040` |
| `\_SB.UAR0` | `/aliases/serial0` (`qcom,qup_uart@a9c000`) | `0x00A9C000` (`0x4000`) | SPI 579 -> GSI 611 | — |
| `\_SB.QUP1` / `SPI2` | `/soc/qcom,qupv3_1_geni_se@ac0000` / `spi@a88000` | Wrapper `0x00AC0000` (`0x2000`)；SPI2 `0x00A88000` (`0x4000`) | SPI 355 -> GSI 387 | `0x00A3` |
| `\_SB.GIO0` | `/soc/pinctrl@f000000` | `0x0F000000` (`0x202000`) | SPI 208 -> GSI 240 | — |
| `\_SB.SPMI` | `/soc/qcom,spmi@c42d000` | Core `0x0C400000`；Cnfg `0x0C42D000`；Obsrvr `0x0C440000`；Intr `0x0C4C0000`；Chnls `0x0C500000` | — | — |
| `\_SB.DISP` | `/soc/qcom,mdss_mdp@ae00000` + DSI0/1 | MDP `0x0AE00000` (`0x93800`)；DSI0 `0x0AE94000`；DSI1 `0x0AE96000` | SPI 83 -> GSI 115 | — |
| `\_SB.GPU0` | `/soc/qcom,kgsl-3d0@3d00000` | GPU `0x03D00000` (`0x40000`)；RSCC `0x03D50000` (`0x10000`) | SPI 300 -> GSI 332；SPI 80 -> GSI 112 | — |
| `\_SB.RSC0` | `/soc/rsc@16500000` | `0x16500000` (`0x30000`) | SPI 3/4/5 -> GSI 35/36/37 | — |
| `\_SB.QMP0` | `/soc/power-controller@c300000` | `0x0C300000` (`0x400`) | SPI 0 -> GSI 32 | — |
| `apps-smmu` (IORT) | `/soc/apps-smmu@15000000` | `0x15000000` (`0x100000`) | Global SPI 65 -> GSI 97；CB0 SPI 97 -> GSI 129 | MMU-500 |

## 3. WinPE ARM64 启动与 `WOA-Driver-Piano` 集成步骤

1. **准备 UEFI 与 ESP 启动项**
   - 使用包含本批 ACPI 表的 SunUEFI 产物启动进入 UEFI Shell 或引导菜单。
   - 在 ESP（FAT32）放入标准 Windows 11 ARM64 `\EFI\Microsoft\Boot\bootmgfw.efi` 与 BCD，将 WinPE（`boot.wim`）或离线展开的 Windows 11 ARM64 系统分区设为目标。
2. **开启测试签名与调试（必需）**
   - `WOA-Driver-Piano` 中的社区驱动未经过微软 WHQL/Attestation 签名，必须在目标 BCD 中开启测试签名并关闭完整性强制检查（或签入自建测试证书）：
     ```powershell
     bcdedit /store <ESP>\EFI\Microsoft\Boot\BCD /set {default} testsigning on
     bcdedit /store <ESP>\EFI\Microsoft\Boot\BCD /set {default} nointegritychecks on
     ```
3. **集成 `WOA-Driver-Piano` 驱动组件**
   - 克隆 `xiaomi-pad-8-pro-development/WOA-Driver-Piano` 并按其说明使用 LLVM/Clang（`aarch64-pc-windows-msvc`）构建对应驱动：
     - **触控（`PianoTouch`）**：`PianoTouch.sys` + `PianoTouchSvc.exe` + `PianoTouchAgent.exe`。直接访问 QUP1 SE2 GENI SPI2（`0x00A88000`）与 Novatek NT36532 THP（通过 GPIO 100 自动识别 CSOT/BOE 面板），并在驱动内对 `apps-smmu` SID `0xA3` 执行旁路。
     - **Wi-Fi 与电源/频率（`PianoWcn7860`）**：`PianoWcn7860.sys` + `PianoWcn7860.inf` / `.cat`。负责 SM8750 `pcie0`（`0x01C00000`）、QMP v7 PHY（`0x01C06000`）、WCN7860（`17cb:110e`）MHI/ath12k 上电与 SCMI PERF 调频。
     - **GPU（`PianoA830`）**：基于 `ArmSmmu4K` 管理 Adreno 830（`0x03D00000`）与 `kgsl-smmu`（`0x03DA0000`）页表，属于实验性带起组件。
   - 可使用仓库附带的离线注册脚本 `tools/woa/prepare_winpe_drivers.ps1`（封装了 `WOA-Driver-Piano/scripts/register_touch_drv.ps1` 与 `register_wcn7860_drv.ps1` 的离线 SYSTEM hive 注册逻辑）将驱动预置进已挂载的 WinPE/Windows 系统目录。

## 4. 已知限制与注意事项

- **尚未完成实机 WinPE/Windows 启动验证**：本批改动完成 ACPI 表的静态与单测核对，但尚未在真机上完成 `bootmgfw.efi` -> `winload.efi` -> WinPE 全链路实测。
- **驱动签名限制**：`PianoTouch.sys` / `PianoWcn7860.sys` / `PianoA830` 均需 `testsigning on` 或自签测试证书，无法在开启 Secure Boot 的环境中直接加载。
- **SMMU 旁路与安全边界**：`IORT` 按真实硬件声明了 `apps-smmu@15000000` 及各设备 Stream ID，但 `WOA-Driver-Piano` 的 `PianoTouch` 等驱动在 Windows 侧目前仍通过直接编程 SMMUv2 旁路（如 SID `0xA3`）完成 DMA；后续若 Windows IOMMU 驱动接管 `apps-smmu`，需协调旁路策略避免冲突。
- **静态占位项**：`BGRT` 当前为 `Status = 0` 静态占位；`DSDT` 中的 `BAT0`（`_BIF`/`_BST`）与 `ADP1` 为 bring-up 占位，实时电量与充电状态需待 SPMI PMIC 驱动就绪后由驱动接管。
- **验证命令**：在主机上可运行 `python3 -m unittest tests/unit/test_acpi_tables.py -v` 校验全部 9 张 `.aslc` 二进制表与 `vendor/piano/dtb/piano.dtb` 的一致性，以及 `iasl` 对 `Dsdt.asl` 的零错误编译。
