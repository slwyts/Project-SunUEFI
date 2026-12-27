#!/usr/bin/env python3
"""Verify failed/stale builds are rejected without contacting any device."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import json
from pathlib import Path
import tempfile
import unittest
from build_integrity import start,finish,validate


class IntegrityTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.platform=self.root/'upstream/Mu-Silicium/Platforms/Xiaomi/pianoProbePkg'
        self.platform.mkdir(parents=True);self.source=self.platform/'App.c';self.source.write_text('v1')
        out=self.root/'artifacts/probe';out.mkdir(parents=True)
        (out/'piano-stage0.fd').write_bytes(b'FD');(out/'BootShim.bin').write_bytes(b'SHIM')
    def tearDown(self):self.tmp.cleanup()
    def test_failed_build_rejects_old_artifacts(self):
        old=start(self.root,'probe');finish(self.root,'probe')
        start(self.root,'probe') # Represents a later build that fails before finish.
        with self.assertRaises(ValueError):validate(self.root,'probe',{'build_id':old['build_id']})
    def test_success_and_old_package(self):
        record=start(self.root,'probe');finish(self.root,'probe')
        self.assertEqual(validate(self.root,'probe',record)['build_id'],record['build_id'])
        with self.assertRaises(ValueError):validate(self.root,'probe',{'build_id':'older'})
    def test_changed_inputs(self):
        start(self.root,'probe');finish(self.root,'probe');self.source.write_text('v2')
        with self.assertRaises(ValueError):validate(self.root,'probe')
    def test_changed_during_build(self):
        start(self.root,'probe');self.source.write_text('v2')
        with self.assertRaises(ValueError):finish(self.root,'probe')
        with self.assertRaises(ValueError):validate(self.root,'probe')
    def test_output_tamper(self):
        start(self.root,'probe');finish(self.root,'probe')
        (self.root/'artifacts/probe/piano-stage0.fd').write_bytes(b'other')
        with self.assertRaises(ValueError):validate(self.root,'probe')


if __name__=='__main__':unittest.main()
