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


class MicrophoneCalibrationTests(unittest.TestCase):
    @staticmethod
    def graph(*, adc_port=0x80000001, drc_output=7):
        def field(param, payload):
            return words(1, param, len(payload)) + payload + bytes(-len(payload) % 8)

        # Instance numbers follow the signal path, independent of container order.
        mic = audio_dap.MIC_SUBGRAPH
        modules = words(2, mic, 31, 2, 0x07001011, 8, 0x1000a600, 7,
                        mic, 32, 6, 0x07001015, 1, 0x1000a020, 2, 0x0700101a, 3,
                        0x07001002, 4, 0x07001014, 5, 0x07001017, 6)
        path = words(7) + b''.join(words(i, 1, drc_output if i == 6 else i + 1, 2)
                                   for i in range(1, 8))
        control = words(1, 2, adc_port, 7, 0x80000000,
                        2, 0x08001062, 8, 1, 0x1000a04e, 0x0800136f, 4, 1)
        graph = field(0x08001002, modules) + field(0x08001004, path) + field(0x08001061, control)
        data = words(0, len(graph)) + graph
        return {b'GKVL': words(4, 1, 0xa3000001, 1, 0xad000200, 0xb1000001, 0, 0),
                b'POOL': words(12 + len(data), 1, mic, len(data)) + data}

    def test_noise_suppressor_requires_drc_output_and_adc_control(self):
        instances = audio_dap._microphone_instances(self.graph())
        self.assertEqual(instances[0x1000a020], 2)
        self.assertEqual(instances[0x1000a600], 7)
        with self.assertRaisesRegex(ValueError, 'signal path'):
            audio_dap._microphone_instances(self.graph(drc_output=8))
        with self.assertRaisesRegex(ValueError, 'control link'):
            audio_dap._microphone_instances(self.graph(adc_port=0x80000000))


if __name__ == '__main__':
    unittest.main()
