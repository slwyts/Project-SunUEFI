"""Exercise AudioReach calibration without distributing Xiaomi's coefficients."""

from pathlib import Path
import struct
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from package import audio_dap


def words(*values):
    return struct.pack(f'<{len(values)}I', *values)


class SpeakerCalibrationTests(unittest.TestCase):
    def test_both_subgraphs_must_link_the_same_feedback_ports(self):
        def graph(subgraph, source):
            # An APM control-link parameter following an empty driver section.
            link = words(1, 0x08001061, 52, 1, source, 0x80000000, 0x4046, 0x80000000,
                         2, 0x08001062, 8, 1, 0x08001231, 0x0800136f, 4, 1, 0)
            fields = words(0, len(link)) + link
            return words(12 + len(fields), 1, subgraph, len(fields)) + fields

        rx = graph(0xb0000002, 0x40ee)
        tx = graph(0xb00000d5, 0x40ee)
        lookup = words(1, 2, 1, 0, 0, 2, 0, len(rx))
        audio_dap._check_control_links({b'GKVL': lookup, b'POOL': rx + tx}, 0x4046, 0x40ee)
        for other in (rx, graph(0xb00000d5, 0x40ef)):
            with self.assertRaisesRegex(ValueError, 'FourSemi'):
                audio_dap._check_control_links({b'GKVL': lookup, b'POOL': rx + other},
                                               0x4046, 0x40ee)

    def test_config_keeps_large_parameter_whole_and_enables_processing_last(self):
        payload = bytes(range(256)) * 24 + bytes(36)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'speaker-fsm_rx-config.bin'
            audio_dap._write_config(output, 0x6053, {0x10001fb0: payload, 0x11111611: words(1)})
            data = output.read_bytes()
        self.assertEqual(data[:16], words(len(data) - 16, 0x01001006, 0, 0))
        self.assertEqual(data[16:32], words(0x6053, 0x10001fb0, len(payload), 0))
        self.assertEqual(data[32:-24], payload + bytes(4))
        self.assertEqual(data[-24:], words(0x6053, 0x11111611, 4, 0, 1, 0))


if __name__ == '__main__':
    unittest.main()
