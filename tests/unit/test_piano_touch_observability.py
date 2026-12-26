"""Replay the owned THP reader on the host; no device or second FIFO reader."""
from pathlib import Path
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
import build_piano_runtime_helpers as runtime

NATIVE = ROOT / 'tests/native/input'


def record(sequence, timestamp, frame_type=3, epoch=False):
    payload = bytearray(72)
    struct.pack_into('<I', payload, 8, 13)
    struct.pack_into('<I', payload, 16, 0xffffffff - 13)
    payload[24] = 1
    struct.pack_into('<HH', payload, 28, sequence & 0xffff, 7)
    payload[48:50] = bytes((2, 2))
    struct.pack_into('<H', payload, 52, 360)
    payload[54], payload[56] = 2, frame_type
    struct.pack_into('<hhhh', payload, 64, 1000, 1000, 1000, 1000)
    checksum = -sum(struct.unpack('<26H', payload[20:])) & 0xffff
    struct.pack_into('<H', payload, 4, checksum)
    struct.pack_into('<H', payload, 12, 0xffff - checksum)
    frame = bytes(257) + payload
    return struct.pack('<IHHQQHHI', 0x3150544e, 32, len(frame), sequence,
                       timestamp, checksum, 1 | (2 if epoch else 0), 13) + frame


class PianoTouchObservabilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('cc') or not shutil.which('make'):
            raise unittest.SkipTest('Host C compiler or make unavailable')
        cls.workspace = tempfile.TemporaryDirectory(prefix='touch-replay-')
        cls.folder = Path(cls.workspace.name)
        public = ROOT / 'upstream/debian-piano-current'
        cls.source, cls.provenance = runtime.derive_touch_source(public, cls.folder)
        cls.binary = cls.folder / 'piano-touch-view'
        subprocess.run(['make', '-s', '-f', NATIVE / 'Makefile', 'TOUCH_SOURCE=' + str(cls.source),
                        cls.binary.name, 'PianoTouchSynTest', 'PianoTouchLineNoiseTest', 'native-input'],
                       cwd=cls.folder, check=True)

    @classmethod
    def tearDownClass(cls):
        cls.workspace.cleanup()

    def replay(self, frames, diagnostics=True):
        capture = self.folder / 'capture.bin'
        capture.write_bytes(b''.join(frames))
        env = os.environ.copy()
        env['PIANO_THP_STREAM'] = str(capture)
        argv = [str(self.binary), 'points', '--seconds', '0', '--type', '3',
                '--reference', '1']
        if diagnostics:
            argv += ['--diagnostics', '5']
        result = subprocess.run(argv, env=env, check=True, text=True,
                                capture_output=True, timeout=5)
        reports = [json.loads(line) for line in result.stderr.splitlines()
                   if line.startswith('{')]
        return result, reports

    def test_144_completion_rate_is_distinct_from_firmware_360_scan_metadata(self):
        frames = [record(i, 1000000000 + round((i - 1) * 1000000000 / 144))
                  for i in range(1, 10)]
        _, reports = self.replay(frames)
        self.assertEqual(len(reports), 1)
        row = reports[0]
        self.assertTrue(row['final'])
        self.assertTrue(row['replay'])
        self.assertEqual(row['records'], 9)
        self.assertEqual(row['algorithm_frames'], 8)
        self.assertEqual(row['reference_frames'], 1)
        self.assertEqual(row['checksum_ok'], 9)
        self.assertEqual(row['types'], {'3': 9})
        self.assertAlmostEqual(row['source_completion_hz'], 144, places=3)
        self.assertEqual(row['firmware_scan_rate'], 360)
        self.assertEqual(row['source_timestamp_ns'], 1055555556)
        self.assertEqual(row['algorithm_sequence'], 9)
        self.assertGreater(row['algorithm_complete_ns'], 0)
        self.assertEqual(row['input_report_attempts'], 0)
        self.assertEqual(row['input_syn_success'], 0)
        self.assertEqual(row['read_age_samples'], 0)
        self.assertEqual(row['input_age_samples'], 0)
        self.assertEqual(row['sequence_gaps'], 0)
        self.assertEqual(row['firmware_drop_frame_no'], 7)

    def test_type_filter_sequence_gap_reorder_and_epoch_are_visible(self):
        _, reports = self.replay([record(1, 100), record(2, 200, 6),
                                  record(4, 400), record(3, 300),
                                  record(5, 500), record(6, 50, epoch=True)])
        row = reports[0]
        self.assertEqual(row['records'], 6)
        self.assertEqual(row['type_skips'], 1)
        # the epoch frame restarts type probing and the reference, so it is not decoded
        self.assertEqual(row['algorithm_frames'], 3)
        self.assertEqual(row['sequence_gaps'], 1)
        self.assertEqual(row['sequence_reorders'], 1)
        self.assertEqual(row['timestamp_reorders'], 1)
        self.assertEqual(row['epochs'], 1)
        self.assertEqual(row['types'], {'3': 5, '6': 1})

    def test_default_quiet_and_diagnostic_patch_preserves_pinned_checkout(self):
        frames = [record(1, 100), record(2, 200)]
        quiet, reports = self.replay(frames, diagnostics=False)
        observed, _ = self.replay(frames)
        self.assertFalse(reports)
        self.assertEqual(quiet.stdout, observed.stdout)
        original = ROOT / 'upstream/debian-piano-current' / runtime.PUBLIC_SOURCES['piano-touch-view'][0]
        self.assertEqual(runtime.sha(original), self.provenance['public_source_sha256'])
        self.assertNotEqual(self.provenance['effective_source_sha256'], runtime.sha(original))

    def test_syn_success_and_failed_write_count_without_uinput_device(self):
        binary = self.folder / 'PianoTouchSynTest'
        subprocess.run([str(binary)], check=True, timeout=5)

    def test_line_noise_filter_matches_sorted_upper_medians(self):
        binary = self.folder / 'PianoTouchLineNoiseTest'
        subprocess.run([str(binary)], check=True, timeout=5)

    def test_native_finger_input_needs_no_uinput_or_stream_reader(self):
        binary = self.folder / 'native-input'
        env = os.environ.copy()
        env.pop('PIANO_THP_STREAM', None)
        result = subprocess.run([str(binary), 'input', '--seconds', '0'], env=env,
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, '')
        self.assertEqual(result.stderr, '')


if __name__ == '__main__':
    unittest.main()
