import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests/fixtures"))
from fdt import read_fdt
from fdt_builder import write_fdt


def cell(value):
    return struct.pack(">I", value)


class FdtTests(unittest.TestCase):
    def base(self):
        return {
            "tree": {
                "/": {"#address-cells": cell(1), "#size-cells": cell(0)},
                "/gpio@0": {
                    "reg": cell(0),
                    "phandle": cell(1),
                    "#gpio-cells": cell(2),
                    "gpio-controller": b"",
                },
            },
            "reservations": [(0x12340000, 4096)],
            "boot_cpu": 1,
        }

    def test_header_bounds_reserve_map_and_duplicate_phandles(self):
        original = self.base()
        blob = write_fdt(original)
        parsed = read_fdt(blob)
        for key in original:
            self.assertEqual(parsed[key], original[key])
        self.assertEqual(parsed["phandles"], {1: "/gpio@0"})
        for offset, value in ((0, 0), (4, len(blob) - 1), (8, 0xfffffff0),
                              (12, len(blob)), (16, 41), (32, 0xffffffff), (36, 0xffffffff)):
            corrupt = bytearray(blob)
            struct.pack_into(">I", corrupt, offset, value)
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                read_fdt(corrupt)
        duplicate = self.base()
        duplicate["tree"]["/other"] = {"phandle": cell(1)}
        with self.assertRaisesRegex(ValueError, "duplicate phandle"):
            read_fdt(write_fdt(duplicate))


if __name__ == "__main__":
    unittest.main()
