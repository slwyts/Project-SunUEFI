/** @file
  Piano (SM8750 / Xiaomi Pad 8 Pro) ACPI DSDT namespace.
  All MMIO base addresses, sizes and GIC SPIs (GSI = SPI + 32) are derived from
  vendor/piano/dtb/piano.dtb and verified against WOA-Driver-Piano.

  SPDX-License-Identifier: BSD-2-Clause-Patent
**/

DefinitionBlock ("Dsdt.aml", "DSDT", 2, "SUNUEF", "PIANO", 1)
{
    Scope (\_SB)
    {
        //
        // Processors (UIDs 0..7 match MADT and PPTT)
        //
        Device (C000)
        {
            Name (_HID, "ACPI0007")
            Name (_UID, 0)
        }

        Device (C001)
        {
            Name (_HID, "ACPI0007")
            Name (_UID, 1)
        }

        Device (C002)
        {
            Name (_HID, "ACPI0007")
            Name (_UID, 2)
        }

        Device (C003)
        {
            Name (_HID, "ACPI0007")
            Name (_UID, 3)
        }

        Device (C004)
        {
            Name (_HID, "ACPI0007")
            Name (_UID, 4)
        }

        Device (C005)
        {
            Name (_HID, "ACPI0007")
            Name (_UID, 5)
        }

        Device (C006)
        {
            Name (_HID, "ACPI0007")
            Name (_UID, 6)
        }

        Device (C007)
        {
            Name (_HID, "ACPI0007")
            Name (_UID, 7)
        }

        //
        // PCIe Root Complex 0 (/soc/pcie@1c00000, WCN7860 Wi-Fi on Bus 1)
        // ECAM base 0x40000000 (Bus 0..1), I/O 0x40200000 (1 MiB),
        // 32-bit MMIO 0x40300000 (61 MiB), INT A..D = SPI 149..152 (GSI 181..184)
        //
        Device (PCI0)
        {
            Name (_HID, EisaId ("PNP0A08"))
            Name (_CID, EisaId ("PNP0A03"))
            Name (_SEG, 0)
            Name (_BBN, 0)
            Name (_CCA, 1)
            Name (_UID, 0)

            Name (_CRS, ResourceTemplate ()
            {
                WordBusNumber (
                    ResourceProducer,
                    MinFixed,
                    MaxFixed,
                    PosDecode,
                    0x0000,
                    0x0000,
                    0x0001,
                    0x0000,
                    0x0002
                )
                DWordMemory (
                    ResourceProducer,
                    PosDecode,
                    MinFixed,
                    MaxFixed,
                    NonCacheable,
                    ReadWrite,
                    0x00000000,
                    0x40300000,
                    0x43FFFFFF,
                    0x00000000,
                    0x03D00000
                )
                DWordIO (
                    ResourceProducer,
                    MinFixed,
                    MaxFixed,
                    PosDecode,
                    EntireRange,
                    0x00000000,
                    0x40200000,
                    0x402FFFFF,
                    0x00000000,
                    0x00100000
                )
            })

            Name (_PRT, Package ()
            {
                Package () { 0x0000FFFF, 0, 0, 181 },
                Package () { 0x0000FFFF, 1, 0, 182 },
                Package () { 0x0000FFFF, 2, 0, 183 },
                Package () { 0x0000FFFF, 3, 0, 184 }
            })

            Method (_OSC, 4, Serialized)
            {
                CreateDWordField (Arg3, 0, CDW1)
                If (Arg0 == ToUUID ("33db4d5b-1ff7-401c-9657-7441c03dd766"))
                {
                    CreateDWordField (Arg3, 8, CDW3)
                    If (Arg1 != 1)
                    {
                        CDW1 |= 0x08
                    }
                    // Grant native hot-plug, PME, AER and PCIe capability control
                    CDW3 &= 0x1F
                }
                Else
                {
                    CDW1 |= 0x04
                }
                Return (Arg3)
            }
        }

        //
        // UFS Host Controller (/soc/ufshc@1d84000, SMMU SID 0x60)
        // ufs_mem 0x01d84000 (0x3000), ice 0x01d88000 (0x18000), SPI 265 (GSI 297)
        //
        Device (UFS0)
        {
            Name (_HID, "QCOM24A5")
            Name (_CID, "PNP0D80")
            Name (_UID, 0)
            Name (_CCA, 1)

            Name (_CRS, ResourceTemplate ()
            {
                Memory32Fixed (ReadWrite, 0x01D84000, 0x00003000)
                Memory32Fixed (ReadWrite, 0x01D88000, 0x00018000)
                Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) { 297 }
            })
        }

        //
        // USB 3.x DWC3 Host Controller (/soc/ssusb@a600000, SMMU SID 0x40)
        // core_base 0x0a600000 (0x100000), SPI 133 (GSI 165)
        //
        Device (USB0)
        {
            Name (_HID, "QCOM0D01")
            Name (_CID, "PNP0D10")
            Name (_UID, 0)
            Name (_CCA, 1)

            Name (_CRS, ResourceTemplate ()
            {
                Memory32Fixed (ReadWrite, 0x0A600000, 0x00100000)
                Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) { 165 }
            })
        }

        //
        // QUPv3 GENI Debug UART (/aliases/serial0 -> qcom,qup_uart@a9c000)
        // se_phys 0x00a9c000 (0x4000), SPI 579 (GSI 611)
        //
        Device (UAR0)
        {
            Name (_HID, "QCOM0C11")
            Name (_UID, 0)

            Name (_CRS, ResourceTemplate ()
            {
                Memory32Fixed (ReadWrite, 0x00A9C000, 0x00004000)
                Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) { 611 }
            })
        }

        //
        // QUPv3 Wrapper 1 (/soc/qcom,qupv3_1_geni_se@ac0000, SMMU SID 0xa3)
        // Hosts Novatek NT36532 touch SPI2 (spi@a88000) used by PianoTouch.
        //
        Device (QUP1)
        {
            Name (_HID, "QCOM0C10")
            Name (_UID, 1)
            Name (_CCA, 1)

            Name (_CRS, ResourceTemplate ()
            {
                Memory32Fixed (ReadWrite, 0x00AC0000, 0x00002000)
            })

            Device (SPI2)
            {
                Name (_HID, "QCOM0C12")
                Name (_UID, 2)

                Name (_CRS, ResourceTemplate ()
                {
                    Memory32Fixed (ReadWrite, 0x00A88000, 0x00004000)
                    Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) { 387 }
                })
            }
        }

        //
        // TLMM GPIO Controller (/soc/pinctrl@f000000)
        // Base 0x0f000000 (0x202000), SPI 208 (GSI 240)
        //
        Device (GIO0)
        {
            Name (_HID, "QCOM0C0C")
            Name (_UID, 0)

            Name (_CRS, ResourceTemplate ()
            {
                Memory32Fixed (ReadWrite, 0x0F000000, 0x00202000)
                Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) { 240 }
            })
        }

        //
        // SPMI PMIC Arbiter (/soc/qcom,spmi@c42d000)
        // Core 0x0c400000, Cnfg 0x0c42d000, Obsrvr 0x0c440000, Intr 0x0c4c0000, Chnls 0x0c500000
        //
        Device (SPMI)
        {
            Name (_HID, "QCOM0C09")
            Name (_UID, 0)

            Name (_CRS, ResourceTemplate ()
            {
                Memory32Fixed (ReadWrite, 0x0C400000, 0x00003000)
                Memory32Fixed (ReadWrite, 0x0C42D000, 0x00004000)
                Memory32Fixed (ReadWrite, 0x0C440000, 0x00080000)
                Memory32Fixed (ReadWrite, 0x0C4C0000, 0x00010000)
                Memory32Fixed (ReadWrite, 0x0C500000, 0x00400000)
            })
        }

        //
        // MDSS Display Subsystem (/soc/qcom,mdss_mdp@ae00000 + DSI0/DSI1)
        // MDP 0x0ae00000 (0x93800), DSI0 0x0ae94000 (0x1000), DSI1 0x0ae96000 (0x1000), SPI 83 (GSI 115)
        //
        Device (DISP)
        {
            Name (_HID, "QCOM0C20")
            Name (_UID, 0)

            Name (_CRS, ResourceTemplate ()
            {
                Memory32Fixed (ReadWrite, 0x0AE00000, 0x00093800)
                Memory32Fixed (ReadWrite, 0x0AE94000, 0x00001000)
                Memory32Fixed (ReadWrite, 0x0AE96000, 0x00001000)
                Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) { 115 }
            })
        }

        //
        // Adreno 830 GPU (/soc/qcom,kgsl-3d0@3d00000, used by PianoA830)
        // GPU 0x03d00000 (0x40000), RSCC 0x03d50000 (0x10000), SPI 300 (GSI 332), SPI 80 (GSI 112)
        //
        Device (GPU0)
        {
            Name (_HID, "QCOM0C30")
            Name (_UID, 0)
            Name (_CCA, 1)

            Name (_CRS, ResourceTemplate ()
            {
                Memory32Fixed (ReadWrite, 0x03D00000, 0x00040000)
                Memory32Fixed (ReadWrite, 0x03D50000, 0x00010000)
                Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) { 332 }
                Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) { 112 }
            })
        }

        //
        // Apps RPMh RSC (/soc/rsc@16500000) & AOSS QMP (/soc/power-controller@c300000)
        //
        Device (RSC0)
        {
            Name (_HID, "QCOM0C40")
            Name (_UID, 0)

            Name (_CRS, ResourceTemplate ()
            {
                Memory32Fixed (ReadWrite, 0x16500000, 0x00030000)
                Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) { 35 }
                Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) { 36 }
                Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) { 37 }
            })
        }

        Device (QMP0)
        {
            Name (_HID, "QCOM0C41")
            Name (_UID, 0)

            Name (_CRS, ResourceTemplate ()
            {
                Memory32Fixed (ReadWrite, 0x0C300000, 0x00000400)
                Interrupt (ResourceConsumer, Edge, ActiveHigh, Exclusive) { 32 }
            })
        }

        //
        // Control Method Power Button & Bring-up AC/Battery Placeholders
        //
        Device (PWRB)
        {
            Name (_HID, EisaId ("PNP0C0C"))
            Name (_UID, 0)
        }

        Device (ADP1)
        {
            Name (_HID, "ACPI0003")
            Name (_UID, 0)

            Method (_PSR, 0, NotSerialized)
            {
                Return (1)
            }
        }

        Device (BAT0)
        {
            Name (_HID, EisaId ("PNP0C0A"))
            Name (_UID, 0)

            Method (_STA, 0, NotSerialized)
            {
                Return (0x1F)
            }

            Method (_BIF, 0, NotSerialized)
            {
                Return (Package ()
                {
                    0x00000001, // Power Unit: mAh
                    0xFFFFFFFF, // Design Capacity: unknown (SPMI PMIC driver supplies live data)
                    0xFFFFFFFF, // Last Full Charge Capacity
                    0x00000001, // Secondary (rechargeable)
                    0x00001DF0, // Design Voltage: 7664 mV (2S nominal)
                    0x00000000, // Design Capacity of Warning
                    0x00000000, // Design Capacity of Low
                    0x00000001, // Capacity Granularity 1
                    0x00000001, // Capacity Granularity 2
                    "PIANO-BAT",
                    "0000",
                    "LION",
                    "Xiaomi"
                })
            }

            Method (_BST, 0, NotSerialized)
            {
                Return (Package ()
                {
                    0x00000000, // State: neither charging nor discharging (placeholder)
                    0xFFFFFFFF, // Present Rate: unknown
                    0xFFFFFFFF, // Remaining Capacity: unknown
                    0x00001DF0  // Present Voltage: 7664 mV
                })
            }
        }
    }
}
