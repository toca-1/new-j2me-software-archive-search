#!/usr/bin/env python3
"""Build the @filename index from published original locations and optional full details."""

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import tempfile

from build_site import HEX, name_shard_sizes, write_gzip, write_json


INDEX_NAME = 'original-filenames'


def published_locations(data, manifest):
    chunk_size = manifest['record_chunk']
    for start in range(0, manifest['unique_files'], chunk_size):
        path = data / 'details' / f'{start // chunk_size:04d}.json.gz'
        with gzip.open(path, 'rt', encoding='utf-8') as stream:
            rows = json.load(stream)
        if len(rows) != min(chunk_size, manifest['unique_files'] - start):
            raise ValueError(f'Unexpected row count in {path}')
        for id_, details in enumerate(rows, start):
            for _, _, paths, total in details:
                yield id_, paths, total


def full_locations(data, source):
    ids = {}
    for prefix in HEX:
        with gzip.open(data / 'sha256' / f'{prefix}.json.gz', 'rt', encoding='utf-8') as stream:
            ids.update(json.load(stream))
    with gzip.open(source, 'rt', encoding='utf-8') as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            paths = row.get('paths', [])
            yield ids[row['sha256'].lower()], paths, row.get('path_count', len(paths))


def collect_filenames(locations, labels):
    truncated = 0
    for id_, paths, total in locations:
        if not isinstance(paths, list) or type(total) is not int or total < len(paths):
            raise ValueError(f'Invalid historical locations for ID {id_}')
        truncated += total > len(paths)
        for path in paths:
            name = path.replace('\\', '/').rsplit('/', 1)[-1].lower()
            if name:
                labels.add((name, id_))
    return truncated


def build(data, out, details=None):
    if out.exists() or out.is_symlink():
        raise ValueError(f'Output already exists: {out}')
    manifest_bytes = (data / 'manifest.json').read_bytes()
    manifest = json.loads(manifest_bytes)
    if manifest['schema_version'] != 4:
        raise ValueError('Expected core index schema 4')
    labels = set()
    truncated = collect_filenames(published_locations(data, manifest), labels)
    if details:
        extra_truncated = collect_filenames(full_locations(data, details), labels)
        print(f'Supplemental metadata rows with omitted locations: {extra_truncated:,}')
    if not labels:
        raise ValueError('No historical filenames are available in these data')
    rows = sorted(labels)

    fnv = 2166136261
    utf16 = manifest_bytes.decode('utf-8').encode('utf-16le')
    for i in range(0, len(utf16), 2):
        fnv = ((fnv ^ int.from_bytes(utf16[i:i + 2], 'little')) * 16777619) & 0xFFFFFFFF

    with tempfile.TemporaryDirectory(prefix='.filename-index-', dir=out.parent) as temp:
        stage = Path(temp)
        masks = {1: {}, 2: {}, 3: {}}
        revision = hashlib.sha256()
        start = count = 0
        for size in name_shard_sizes(len(rows), 128):
            shard = rows[start:start + size]
            path = stage / f'{count:03d}.json.gz'
            write_gzip(path, shard)
            revision.update(path.read_bytes())
            for n, bitmap in masks.items():
                grams = {name[i:i + n] for name, _ in shard for i in range(len(name) - n + 1)}
                for gram in sorted(grams):
                    bitmap[gram] = bitmap.get(gram, 0) | (1 << count)
            start += size
            count += 1
        path = stage / 'grams.json.gz'
        write_gzip(path, {str(n): {gram: format(bits, 'x') for gram, bits in bitmap.items()}
                          for n, bitmap in masks.items()})
        revision.update(path.read_bytes())
        write_json(stage / 'manifest.json', {
            'schema_version': 1,
            'chunks': count,
            'unique_files': manifest['unique_files'],
            'labels': len(rows),
            'core_sha256': hashlib.sha256(manifest_bytes).hexdigest(),
            'core_fnv1a': f'{fnv:08x}',
            'revision': revision.hexdigest(),
        })
        if out.exists() or out.is_symlink():
            raise ValueError(f'Output appeared during build: {out}')
        os.rename(stage, out)
    print(f'Indexed {len(rows):,} basename/ID pairs in {count} shards.')
    print(f'Published detail rows with omitted locations: {truncated:,}.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, default=Path('data'))
    parser.add_argument('--out', type=Path, help='New directory (default: DATA/original-filenames)')
    parser.add_argument('--details', type=Path, help='Unabridged enriched details JSONL gzip')
    args = parser.parse_args()
    build(args.data, args.out or args.data / INDEX_NAME, args.details)


if __name__ == '__main__':
    main()
