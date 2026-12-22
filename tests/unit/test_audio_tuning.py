"""Check landscape DAP matrix conversion with synthetic coefficients."""

from pathlib import Path
import sys
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from package import audio_tuning


class SpeakerMatrixTests(unittest.TestCase):
    def setUp(self):
        self.data = ET.fromstring(
            '<data><output-mode><mix_matrix>'
            '<element value="1,8,1,0,1,0,0,1,0,1"/>'
            '</mix_matrix></output-mode></data>')
        self.rows = self.data.find('output-mode/mix_matrix')

    def test_virtualizer_keeps_all_twelve_inputs_in_order(self):
        coefficients = list(range(-24, 24))
        value = ','.join(map(str, [15, 48, *coefficients]))
        ET.SubElement(self.rows, 'element', value=value)
        self.assertEqual(audio_tuning._speaker_matrix(self.data), [15, 4, *coefficients])

    def test_missing_or_malformed_matrix_cannot_fall_back_to_stereo(self):
        with self.assertRaises(ValueError):
            audio_tuning._speaker_matrix(self.data)
        row = ET.SubElement(self.rows, 'element')
        for value in ('15,48,1', '15,4' + ',0' * 48, '15,48' + ',0' * 49):
            row.set('value', value)
            with self.subTest(value=value), self.assertRaises(ValueError):
                audio_tuning._speaker_matrix(self.data)


if __name__ == '__main__':
    unittest.main()
