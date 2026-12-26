"""Palm classification and evdev order of the patched touch reader, no device"""
from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
import build_piano_runtime_helpers as runtime

NATIVE = ROOT / 'tests/native/input'


def unavailable():
    compiler = shutil.which('cc')
    if not compiler or not shutil.which('make'):
        return 'Host C compiler or make unavailable'
    probe = subprocess.run([compiler, '-fsyntax-only', '-x', 'c', '-include', 'linux/uinput.h',
                            '/dev/null'], capture_output=True)
    if probe.returncode:
        return 'Linux UAPI headers unavailable'
    if not (ROOT / 'upstream/debian-piano-current' /
            runtime.PUBLIC_SOURCES['piano-touch-view'][0]).exists():
        return 'Pinned source not fetched'
    return None


class PianoTouchPalmRejectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # skip per test, not per class, so the runner counts them
        cls.reason = unavailable()
        if cls.reason:
            return
        public = ROOT / 'upstream/debian-piano-current'
        cls.workspace = tempfile.TemporaryDirectory(prefix='touch-palm-')
        folder = Path(cls.workspace.name)
        cls.source, cls.provenance = runtime.derive_touch_source(public, folder)
        binary = folder / 'PianoTouchPalmRejectionTest'
        subprocess.run(['make', '-s', '-f', NATIVE / 'Makefile',
                        'TOUCH_SOURCE=' + str(cls.source), binary.name], cwd=folder, check=True)
        result = subprocess.run([str(binary)], check=True, text=True,
                                capture_output=True, timeout=5)
        cls.cases = {row['case']: row for row in map(json.loads, result.stdout.splitlines())}

    @classmethod
    def tearDownClass(cls):
        if not cls.reason:
            cls.workspace.cleanup()

    def setUp(self):
        if self.reason:
            self.skipTest(self.reason)

    def events(self, case):
        return [tuple(row) for row in self.cases[case]['events']]

    def test_patch_is_part_of_the_derived_source(self):
        files = [row['file'] for row in self.provenance['patches']]
        self.assertEqual(files[-1], 'tools/patches/piano-touch-view-palm-rejection.patch')
        self.assertIn('MT_TOOL_PALM', self.source.read_text())

    def test_fingertip_is_a_finger_and_a_palm_area_is_one_palm(self):
        finger, = self.cases['fingertip']['points']
        self.assertFalse(finger['palm'])
        self.assertLess(finger['major'], 20)
        rows = self.cases['palm_and_finger']['points']
        self.assertEqual(sorted(row['palm'] for row in rows), [0, 1])
        palm = next(row for row in rows if row['palm'])
        self.assertGreater(palm['major'], 40)

    def test_fingertips_held_together_stay_two_fingers(self):
        rows = self.cases['fingers_together']['points']
        self.assertEqual([row['palm'] for row in rows], [0, 0])
        self.assertGreater(rows[0]['major'], 30)

    def test_tool_type_precedes_tracking_id_and_palm_never_touches(self):
        EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
        BTN_TOUCH, ABS_X = 0x14a, 0x00
        SLOT, MAJOR, TOOL, TRACK = 0x2f, 0x30, 0x37, 0x39
        down = self.events('finger_down')
        self.assertEqual(down[:3], [(EV_ABS, SLOT, 0), (EV_ABS, TOOL, 0), (EV_ABS, TRACK, 0)])
        self.assertIn((EV_KEY, BTN_TOUCH, 1), down)
        self.assertTrue(any(code == MAJOR and value > 0 for _, code, value in down))
        grown = self.events('grows_to_palm')
        self.assertEqual(grown[:2], [(EV_ABS, SLOT, 0), (EV_ABS, TOOL, 2)])
        self.assertIn((EV_KEY, BTN_TOUCH, 0), grown)
        self.assertNotIn(ABS_X, [code for kind, code, _ in grown if kind == EV_ABS])
        shrunk = self.events('shrinks_still_palm')
        self.assertNotIn(TOOL, [code for _, code, _ in shrunk])
        self.assertNotIn(EV_KEY, [kind for kind, _, _ in shrunk])
        self.assertEqual(self.events('palm_lifted'), [(EV_ABS, SLOT, 0), (EV_ABS, TRACK, -1), (EV_SYN, 0, 0)])
        palm = self.events('palm_down')
        self.assertEqual(palm[:3], [(EV_ABS, SLOT, 0), (EV_ABS, TOOL, 2), (EV_ABS, TRACK, 1)])
        self.assertNotIn(EV_KEY, [kind for kind, _, _ in palm])
        finger = self.events('finger_again')
        self.assertEqual(finger[:3], [(EV_ABS, SLOT, 0), (EV_ABS, TOOL, 0), (EV_ABS, TRACK, 2)])
        self.assertIn((EV_KEY, BTN_TOUCH, 1), finger)

    def test_contacts_down_at_a_pen_frame_are_lifted_as_palms(self):
        self.assertEqual(self.events('pen_frame'),
                         [(3, 0x2f, 0), (3, 0x37, 2), (3, 0x39, -1), (1, 0x14a, 0), (0, 0, 0)])


if __name__ == '__main__':
    unittest.main()
