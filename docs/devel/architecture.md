# 启动架构与系统交接

本页说明从按下电源键到进入 Linux 桌面的整个启动链条，涵盖合体 BOOT、EDK2 UEFI 固件、存储分区与系统交接。

## 开机启动链

```
按下电源
  │
  ▼
原厂引导程序 (XBL / ABL)
  │  按 BOOT 分区的 kernel_size 整段加载内核与 SunUEFI
  ▼
合体 BOOT 选择器 (3 秒倒计时)
  ├── 选 Android ──► 跳到原厂内核入口 ──► HyperOS
  └── 选 UEFI ─────► 进入 EDK2 UEFI 核心 (PianoUEFI-product.img)
                       │
                       ├─► 进入固件菜单时连接 USB Fastboot (SunUEFI-piano)
                       │      │ 在 SimpleInit 选“启动 Linux”或等待五秒
             直启 Linux │◄─────┘
                       ▼ 查找系统引导程序
                     systemd-boot 自动发现版本化 UKI
                       │ systemd-stub → Linux EFI stub
                       │
                       ▼ ExitBootServices 安全退出
                     释放 USB 控制器、UFS、时钟与 SMMU
                       │
                       ▼
                     Linux 内核 (Image) + 设备树 (board.dtb) + initramfs
                       │
                       ▼
                     挂载根文件系统 (sunuefi_root, ext4)
                       │
                       ▼
                     进入 Linux 桌面 (GNOME / KDE / SteamOS)
```

## 核心机制

### 合体 BOOT

原厂 ABL 在 Recovery 自带内核时不会加载 `pvmfw`，直接替换内核会导致 Recovery 无法启动。SunUEFI 把原厂 Android 内核留在原位，只把入口跳转改向一个小选择器，选择器和 UEFI 核心接在内核之后由 ABL 一同载入内存。选择 Android 时跳回原厂内核，选择 UEFI 时进入 EDK2。原理见[合体 BOOT 详细说明](boot/combined-boot.md)。

### 启动路线记忆

在 Android 引导助手中选择的系统会被保存为默认启动路线，开机时临时用音量键改选不会改变默认值。Android 槽位（A/B）直接读取高通 GPT 的活动槽位属性。在 Linux 下运行 `sunuefi-next-boot android --reboot` 即可切回 Android。

### 两个 Fastboot

SunUEFI 提供与原厂 Bootloader 不同的 Fastboot 服务：

| 服务 | 设备序列号 | 阶段 | 能力 |
| --- | --- | --- | --- |
| 原厂 Bootloader Fastboot | 平板真实序列号 | ABL 阶段 | 允许刷写与擦除分区 |
| UEFI Fastboot | `SunUEFI-piano` | 固件菜单、启动选项、设置或 Shell | 读日志、截图、读取分区，仅允许刷写和擦除独立存储分区 |

详细命令见 [UEFI Fastboot](../user/fastboot.md)。

## 存储布局

内部存储划分两个专用分区，不破坏 Android 原有分区：

* `sunuefi_esp`（512 MiB，FAT32，4 KiB 逻辑扇区）：存放 Linux 启动文件；
* `sunuefi_root`（可自选大小，ext4）：存放 Linux 根文件系统。

```
sunuefi_esp/
├── EFI/
│   ├── BOOT/BOOTAA64.EFI
│   ├── systemd/systemd-bootaa64.efi
│   └── Linux/linux-<release>.efi   # 内核、initramfs、DTB、启动参数
└── loader/loader.conf
```

四个产品发行版共用上面的初装 ESP。systemd-boot 识别 `EFI/Linux/` 中
UKI 的系统信息和内核版本；发行版更新通过标准钩子生成自己的 UKI，
不要求使用固定文件名或产品 rootfs。

旧的 Linux `boot.img` 和分文件 BLS 配置不再是产品入口，更新固件时需同步
更新启动镜像（ESP），不必覆盖已有 root。UEFI 自动适配本次启动的内存布局，
不按 12/16 GB 制作 UKI。内存与退出身份的处理见
[UEFI 核心](uefi-core.md#esp-启动文件与系统交接)。
