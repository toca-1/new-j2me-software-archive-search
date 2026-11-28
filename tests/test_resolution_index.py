"""Resolution sidecar validation and SHA-256 join regression tests."""
import csv
import gzip
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('resolution', Path(__file__).resolve().parents[1] / 'tools/build_resolution_index.py')
b = importlib.util.module_from_spec(spec); spec.loader.exec_module(b)


class ResolutionIndexTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name); self.data = self.root/'data'; self.core = self.data/'records'; self.core.mkdir(parents=True)
        self.hashes = [f'{i:064x}' for i in range(1,5)]
        (self.data/'manifest.json').write_text(json.dumps(dict(schema_version=4, schema=b.SCHEMA, unique_files=3, record_chunk=2)))
        self.write_core(self.hashes[:3]); self.source = self.root/'scan.csv'
        self.rows = [
            [self.hashes[1], '', '["176x208","176x220"]', '176x180', '["176x180"]', 'near_candidate', 'ambiguous', 'fixed_area_evidence', '[]'],
            [self.hashes[0], '240x320', '["240x320","128x160"]', '240x307', '["240x307"]', 'drawing_inferred_candidate', 'drawing_inferred', 'fixed_area_evidence', '[]'],
            [self.hashes[3], '128x160', '["128x160"]', '', '[]', 'exact_candidate', 'image_only', 'undetermined', '[]']]
        self.write_scan(self.rows)

    def write_core(self, hashes):
        for i in range(0,len(hashes),2):
            b.write_gz(self.core/f'{i//2:04d}.json.gz', [[h,'a'*40,100,[[0,'game.jar','game.jar','abcd1234']],['Game','','','','']] for h in hashes[i:i+2]])

    def write_scan(self, rows):
        with self.source.open('w',newline='') as f:
            w=csv.writer(f);w.writerow(b.FIELDS);w.writerows(rows)

    def test_join_and_export_rebuild(self):
        before = {p:p.read_bytes() for p in self.core.glob('*.gz')}; before[self.data/'manifest.json']=(self.data/'manifest.json').read_bytes()
        with self.assertRaisesRegex(ValueError,'catalogue-only'):
            b.build(self.root,self.source)
        overlay=self.data/'resolution'; self.assertFalse(overlay.exists())
        export=self.root/'portable.csv.gz'; report=self.root/'report'
        info=b.build(self.root,self.source,export,report,True)
        self.assertEqual((info['matched'],info['catalogue_only'],info['scan_only']),(2,1,1))
        self.assertEqual(info['preferred_counts'],{'240x320':1})
        self.assertEqual(b.read_gz(overlay/'records/0000.json.gz')[0][0],'240x320')
        self.assertIsNone(b.read_gz(overlay/'records/0001.json.gz')[0])
        self.assertEqual(b.read_gz(overlay/'filters/240x320.json.gz'),'AQ==')
        self.assertEqual((report/'catalogue-only.txt').read_text().strip(),self.hashes[2]); self.assertEqual((report/'scan-only.txt').read_text().strip(),self.hashes[3])
        self.assertTrue(all(p.read_bytes()==v for p,v in before.items()))
        b.check(self.root)
        old=self.root/'old';overlay.rename(old); b.build(self.root,export,allow_partial=True)
        for path in (old/'records').glob('*.gz'):
            self.assertEqual(path.read_bytes(),(overlay/'records'/path.name).read_bytes())
        b.write_gz(overlay/'filters/240x320.json.gz','Ag==')
        with self.assertRaisesRegex(ValueError,'bitmap'): b.check(self.root)

    def test_duplicate_and_wrong_core(self):
        self.write_scan(self.rows+[self.rows[0]])
        with self.assertRaisesRegex(ValueError,'Duplicate'): b.build(self.root,self.source,allow_partial=True)
        self.write_scan(self.rows); b.build(self.root,self.source,allow_partial=True)
        self.write_core([self.hashes[0],self.hashes[1],self.hashes[3]])
        with self.assertRaisesRegex(ValueError,'order differ'): b.check(self.root)

    def test_invalid_candidate(self):
        self.rows[0][1]='128x160';self.write_scan(self.rows)
        with self.assertRaisesRegex(ValueError,'Invalid resolution candidates'): b.build(self.root,self.source,allow_partial=True)
