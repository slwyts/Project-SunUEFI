"""P81C body gestures in the pen owner, offline tool and BLE profile, no device"""
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
NATIVE = ROOT / 'tests/native/input'
PEN = ROOT / 'linux/userspace/pen'
PROFILE = ROOT / 'linux/bsp/common/usr/share/piano/pen/p81c-radio.json'
CALIBRATION = ROOT / 'linux/bsp/common/usr/share/piano/pen/calibration/piano-boe.ini'

EV_SYN, EV_KEY = 0, 1
BTN_TOUCH, BTN_STYLUS, BTN_STYLUS2, BTN_TOOL_PEN = 0x14a, 0x14b, 0x14c, 0x140
SYN = (EV_SYN, 0, 0)


def unavailable():
    compiler = shutil.which('cc')
    if not compiler:
        return 'Host C compiler unavailable'
    probe = subprocess.run([compiler, '-fsyntax-only', '-x', 'c', '-include', 'linux/uinput.h',
                            '-include', 'linux/hidraw.h', '/dev/null'], capture_output=True)
    if probe.returncode:
        return 'Linux UAPI headers unavailable'
    if not shutil.which('c++') or not shutil.which('make'):
        return 'Host C++ toolchain unavailable'
    return None


def load_bluetooth():
    script = ROOT / 'linux/bsp/common/usr/lib/piano/pen-control.py'
    spec = importlib.util.spec_from_file_location('piano_pen_control', script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PianoPenOwnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Skip each native test, not the class, so the runner counts them
        cls.reason = unavailable()
        if cls.reason:
            return
        cls.workspace = tempfile.TemporaryDirectory(prefix='pen-owner-')
        folder = Path(cls.workspace.name)
        subprocess.run(['make', '-s', '-C', str(PEN), 'OUT=' + str(folder / 'core')],
                       check=True, capture_output=True)
        cls.offline = folder / 'core/piano-pen-offline'
        binary = folder / 'owner-test'
        subprocess.run(['make', '-s', '-f', NATIVE / 'Makefile', binary.name],
                       cwd=folder, check=True)
        result = subprocess.run([str(binary)], check=True, text=True,
                                capture_output=True, timeout=5)
        cls.cases = {row['case']: [tuple(event) for event in row['events']]
                     for row in map(json.loads, result.stdout.splitlines())}

    @classmethod
    def tearDownClass(cls):
        if not cls.reason:
            cls.workspace.cleanup()

    def native(self):
        if self.reason:
            self.skipTest(self.reason)

    def test_bluetooth_profile_uses_administrator_file_before_package_defaults(self):
        module = load_bluetooth()
        with tempfile.TemporaryDirectory() as temporary:
            local = Path(temporary) / 'pen-radio.json'
            with patch.object(module, 'Path', side_effect=lambda p: (
                    local if p == '/etc/piano/pen-radio.json' else Path(p))):
                self.assertEqual(module.profile_path(PROFILE), PROFILE)
                self.assertEqual(module.profile_path(), Path('/usr/share/piano/pen/p81c-radio.json'))
                local.touch()
                self.assertEqual(module.profile_path(), local)

    def test_double_tap_is_the_second_tool_button_in_range(self):
        self.native()
        self.assertEqual(self.cases['tap_down'], [(EV_KEY, BTN_STYLUS2, 1), SYN])
        self.assertEqual(self.cases['tap_up'], [(EV_KEY, BTN_STYLUS2, 0), SYN])

    def test_double_tap_needs_the_pen_in_range(self):
        self.native()
        leave = self.cases['tap_leaves_range']
        self.assertEqual(leave[:2], [(EV_KEY, BTN_STYLUS2, 1), SYN])
        self.assertIn((EV_KEY, BTN_STYLUS2, 0), leave[2:])
        self.assertIn((EV_KEY, BTN_TOOL_PEN, 0), leave[2:])
        self.assertEqual(self.cases['tap_out_of_range'], [])

    def test_slides_produce_no_tool_input(self):
        self.native()
        self.assertEqual(self.cases['slides'], [])

    def test_squeeze_click_and_hold_stay_unchanged(self):
        self.native()
        self.assertEqual(self.cases['squeeze_click'],
                         [(EV_KEY, BTN_TOUCH, 1), SYN, (EV_KEY, BTN_TOUCH, 0), SYN])
        self.assertEqual(self.cases['squeeze_hold'], [(EV_KEY, BTN_STYLUS, 1), SYN])

    def test_a_new_gesture_ends_the_squeeze_without_a_click(self):
        self.native()
        self.assertEqual(self.cases['squeeze_replaced'], [])
        self.assertEqual(self.cases['hold_replaced'], [(EV_KEY, BTN_STYLUS, 0), SYN])

    def test_m80p_physical_buttons_are_not_pro_gestures(self):
        self.native()
        self.assertEqual(self.cases['m80_button1'],
                         [(EV_KEY, BTN_STYLUS, 1), (EV_KEY, BTN_STYLUS2, 0), SYN])
        self.assertEqual(self.cases['m80_button2'],
                         [(EV_KEY, BTN_STYLUS, 0), (EV_KEY, BTN_STYLUS2, 1), SYN])
        self.assertIn((EV_KEY, BTN_STYLUS2, 1), self.cases['m80_button2_frame'])
        self.assertFalse(any(e == (EV_KEY, BTN_TOUCH, 1) for e in self.cases['m80_ignores_pro']))
        self.assertEqual(self.cases['m80_out_of_range'], [])

    def test_m80p_does_not_receive_pro_radio_or_haptic_commands(self):
        module = load_bluetooth()
        pen = module.Pen.__new__(module.Pen)
        pen.is_pro = False
        events = []
        pen.log = lambda *args, **kwargs: events.append(args[0])
        # These methods must return before touching a GATT bus or Pro profile.
        pen.open()
        pen.initialize({})
        pen.follow_dock()
        pen.follow_screen()
        self.assertTrue(pen.initialized)
        self.assertEqual(events, ['m80p_connected'])

    def test_m80p_uses_piano_calibration_and_13_bit_pressure(self):
        self.native()
        for panel in ('boe', 'csot'):
            calibration = CALIBRATION.with_name('piano-' + panel + '.ini')
            result = subprocess.run([str(self.offline), '--ini', str(calibration),
                                     '--vendor', '1', '--config'], check=True,
                                    capture_output=True, text=True)
            config = json.loads(result.stdout)
            self.assertEqual(config['pressure_max'], 8191)
            self.assertEqual(config['calibration_threshold'], 37)
            self.assertEqual(config['calibration_rate'], 8)
        folder = Path(self.workspace.name) / 'm80-pressure'
        folder.mkdir(exist_ok=True)
        report = folder / 'pressure.bin'
        events = folder / 'events.tsv'
        events.write_text('1 report5 pressure.bin\n')
        for value in (0, 8191, 8192):
            report.write_bytes(bytes([5, value & 255, value >> 8]) + bytes(12))
            result = subprocess.run([str(self.offline), '--ini', str(CALIBRATION),
                '--vendor', '1', '--pressure-max-age-ns', '100000000',
                '--events', str(events)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0 if value <= 8191 else 1)

    def test_offline_tool_names_report2_values(self):
        self.native()
        folder = Path(self.workspace.name) / 'offline'
        folder.mkdir(exist_ok=True)
        rows = []
        for stamp, value in enumerate((0x61, 0x00, 0x5b, 0x00, 0x58, 0x00, 0x6e, 0x00, 0x4b), 1):
            (folder / f'{stamp}.bin').write_bytes(bytes((2, value)))
            rows.append(f'{stamp} report2 {stamp}.bin')
        (folder / 'events.tsv').write_text('\n'.join(rows) + '\n')
        result = subprocess.run([str(self.offline), '--ini', str(CALIBRATION),
                                 '--pressure-max-age-ns', '100000000',
                                 '--events', str(folder / 'events.tsv')],
                                check=True, text=True, capture_output=True)
        names = [row['gesture'] for row in map(json.loads, result.stdout.splitlines())
                 if row['kind'] == 'report2']
        self.assertEqual(names, ['slide_up', 'release', 'slide_down', 'release', 'double_tap',
                                 'release', 'squeeze', 'release', None])
        (folder / 'bad.bin').write_bytes(bytes((5, 0x61)))
        (folder / 'bad.tsv').write_text('1 report2 bad.bin\n')
        bad = subprocess.run([str(self.offline), '--ini', str(CALIBRATION),
                              '--pressure-max-age-ns', '100000000',
                              '--events', str(folder / 'bad.tsv')], text=True, capture_output=True)
        self.assertEqual(bad.returncode, 1)

    def test_profile_enables_body_slide(self):
        module = load_bluetooth()
        self.assertIs(module.profile(PROFILE)['slide'], True)
        broken = json.loads(PROFILE.read_text())
        broken['slide'] = 1
        with tempfile.NamedTemporaryFile('w', suffix='.json') as handle:
            json.dump(broken, handle)
            handle.flush()
            with self.assertRaises(ValueError):
                module.profile(Path(handle.name))


if __name__ == '__main__':
    unittest.main()
