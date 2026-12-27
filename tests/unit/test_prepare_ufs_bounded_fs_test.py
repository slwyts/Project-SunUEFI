"""Verify the pinned FAT image and generated header against a captured UFS test area."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest import mock

import prepare_ufs_bounded_fs_test as fmt

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless((ROOT/'artifacts/ufs/test-window/manifest.json').is_file() and (ROOT/'private/captures/ufs-test-area-1/manifest.json').is_file(),
                     'local UFS test-window image or private real capture absent')
class ImageTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.folder=Path(self.tmp.name)/'image';shutil.copytree(ROOT/'artifacts/ufs/test-window',self.folder)
    def tearDown(self):self.tmp.cleanup()
    def test_valid_header_temp_only(self):
        blocks=fmt.verify(self.folder);self.assertEqual(len(blocks),4)
        out=Path(self.tmp.name)/fmt.HEADER;fmt.prepare(out,self.folder)
        text=out.read_text();self.assertIn('mPianoFatLbas[4]={0,1,3,5}',text);self.assertIn('PC_VERIFIED TRUE',text)
    def test_image_size_and_sha_fail(self):
        image=self.folder/'fat12.img';image.write_bytes(image.read_bytes()[:-1])
        with self.assertRaisesRegex(ValueError,'bytes/SHA'):fmt.verify(self.folder)
    def test_nonzero_other_sector_refused(self):
        image=self.folder/'fat12.img';data=bytearray(image.read_bytes());data[20*4096]=1;image.write_bytes(data)
        with self.assertRaises(ValueError):fmt.verify(self.folder)
    def test_manifest_typed_geometry_and_flag(self):
        manifest=self.folder/'manifest.json';value=json.loads(manifest.read_text());value['device_operations']=0;manifest.write_text(json.dumps(value))
        with self.assertRaises(ValueError):fmt.verify(self.folder)
    def test_manifest_wrong_extents(self):
        manifest=self.folder/'manifest.json';value=json.loads(manifest.read_text());value['geometry']['nonzero_blocks'][0]['logical_lba']=False;manifest.write_text(json.dumps(value))
        with self.assertRaises(ValueError):fmt.verify(self.folder)
    def test_source_symlink_refused(self):
        image=self.folder/'fat12.img';target=Path(self.tmp.name)/'fat.img';image.rename(target);image.symlink_to(target)
        with self.assertRaises(ValueError):fmt.verify(self.folder)
    def test_fresh_archive_is_required(self):
        archive=fmt._archive();archive.verify_capture=mock.Mock(side_effect=ValueError('archive drift'))
        with mock.patch.object(fmt,'_archive',return_value=archive),self.assertRaisesRegex(ValueError,'archive drift'):fmt.verify(self.folder)
if __name__=='__main__':unittest.main()
