"""Regression tests for the renamed Lite archive on IA and custom bases."""
import importlib.util
from pathlib import Path
import time
import unittest
from unittest import mock

spec = importlib.util.spec_from_file_location('jarchive_download',
    Path(__file__).resolve().parents[1] / 'jarchive_download.py')
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)


class LiteArchiveTests(unittest.TestCase):
    def test_range_url(self):
        metadata = {'dir': '/12/items/96x65pixels_j2me', 'd1': 'ia123456.us.archive.org'}
        cases = [
            (cli.DEFAULT_BASE_URL, None, False, 0, cli.DEFAULT_BASE_URL + '/old_backup/JARchiveLite_v3.7z'),
            (cli.DEFAULT_BASE_URL, metadata, True, 0,
             'https://ia123456.us.archive.org/12/items/96x65pixels_j2me/old_backup/JARchiveLite_v3.7z'),
            (cli.DEFAULT_BASE_URL, None, False, 1, cli.DEFAULT_BASE_URL + '/JARchive_v11.7z'),
            ('https://example.org/files', None, False, 0,
             'https://example.org/files/JARchiveLite_v11.7z'),
        ]
        for base, meta, direct, collection, expected in cases:
            with self.subTest(expected=expected):
                routes = [dict(r, archive_name=cli.ARCHIVE_NAMES[collection])
                          for r in cli.discover_routes(base, meta, direct)]
                with mock.patch.object(cli, 'curl_range', return_value=b'x') as fetch:
                    self.assertEqual(cli.fetch_range(routes, start=0, count=1,
                        archive_bytes=100, deadline=time.monotonic() + 10,
                        request_timeout=5, connect_timeout=2, route_passes=1), b'x')
                    self.assertEqual(fetch.call_args.args[0], expected)
