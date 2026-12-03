import gzip
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import tempfile
import unittest

from tools.build_filename_index import build
from tools.build_site import HEX, write_gzip, write_json


class FilenameIndexTests(unittest.TestCase):
    def test_infofile_aliases_preserve_spelling_and_skip_ambiguous_lite_keys(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            data = root / 'data'
            out = root / 'output'
            sha256 = ['a' * 64, 'b' * 64, 'c' * 64]
            write_json(data / 'manifest.json', dict(schema_version=4, unique_files=3, record_chunk=4))
            write_gzip(data / 'details/0000.json.gz', [
                [[0, {}, [r'old\Game.JAR'], 3]], [], []
            ])
            write_gzip(data / 'records/0000.json.gz', [
                [sha256[0], '', 0, [[0, 'archive.jar', 'archive/one.jar', '01234567']]],
                [sha256[1], '', 0, [[0, 'archive.jar', 'archive/two.jar', 'DEADBEEF']]],
                [sha256[2], '', 0, [[0, 'archive.jar', 'archive/three.jar', 'DEADBEEF']]],
            ])
            for prefix in HEX:
                write_gzip(data / f'sha256/{prefix}.json.gz',
                           {sha: i for i, sha in enumerate(sha256) if sha.startswith(prefix)})
            full = root / 'full.json'
            # The first metadata object crosses a streaming read boundary.
            write_json(full, {sha256[0]: {'MIDlet-Description': 'x' * 2**20,
                                         'paths': [r'C:\game\Game.JAR', 'dir/Game.jar', 'dir/Game']}})
            lite = root / 'lite.json'
            write_json(lite, {'01234567': {'paths': [r'D:\copy\Another Name.jar']},
                              'DEADBEEF': {'paths': ['dir/Wrong.jar']},
                              '00000000': {'paths': ['dir/Unmatched.jar']}})
            report = io.StringIO()
            with redirect_stdout(report):
                build(data, out, full_info=full, lite_info=lite)
            with gzip.open(out / 'aliases/0000.json.gz', 'rt', encoding='utf-8') as stream:
                aliases = json.load(stream)
            self.assertEqual(aliases, [['Another Name.jar', 'Game', 'Game.JAR', 'Game.jar'], [], []])
            labels = []
            for shard in sorted(out.glob('[0-9][0-9][0-9].json.gz')):
                with gzip.open(shard, 'rt', encoding='utf-8') as stream:
                    labels.extend(json.load(stream))
            self.assertEqual(labels, [['another name.jar', 0], ['game', 0], ['game.jar', 0]])
            self.assertIn('1 unmatched, 1 ambiguous checksum keys skipped', report.getvalue())
