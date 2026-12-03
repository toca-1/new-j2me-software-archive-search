#!/usr/bin/env python3
"""Compact detail shards in place while preserving manifest fields and source paths."""

import argparse
import gzip
import json
import os
from pathlib import Path
import tempfile

from build_site import deduplicate_detail_manifests, write_gzip


def compact_details(data):
    manifest = json.loads((data / 'manifest.json').read_bytes())
    if manifest['schema_version'] != 4:
        raise ValueError('Expected core index schema 4')
    size = manifest['record_chunk']
    total = manifest['unique_files']
    directory = data / 'details'
    duplicates = saved = 0

    # Stage all changed shards before installing them. Each replacement is
    # atomic, and a rerun skips any shards already installed by an earlier run.
    with tempfile.TemporaryDirectory(prefix='.details-compact-', dir=directory) as temp:
        stage = Path(temp)
        for start in range(0, total, size):
            path = directory / f'{start // size:04d}.json.gz'
            with gzip.open(path, 'rt', encoding='utf-8') as stream:
                rows = json.load(stream)
            if len(rows) != min(size, total - start):
                raise ValueError(f'Unexpected row count in {path}')
            changed = sum(deduplicate_detail_manifests(row) for row in rows)
            if changed:
                output = stage / path.name
                write_gzip(output, rows)
                saved += path.stat().st_size - output.stat().st_size
                duplicates += changed
        for path in sorted(stage.iterdir()):
            os.replace(path, directory / path.name)

    print(f'Deduplicated {duplicates:,} manifests. Saved {saved / 2**20:.2f} MiB in gzip shards.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, default=Path('data'))
    compact_details(parser.parse_args().data)
