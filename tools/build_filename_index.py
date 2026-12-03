#!/usr/bin/env python3
"""Build original filename listings and search shards from historical source paths."""

import argparse
from collections import Counter, defaultdict
import gzip
import hashlib
import json
import os
from pathlib import Path
import tempfile

if __package__:
    from .build_site import HEX, RE_CRC, RE_SHA256, name_shard_sizes, write_gzip, write_json
else:
    from build_site import HEX, RE_CRC, RE_SHA256, name_shard_sizes, write_gzip, write_json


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


def sha256_ids(data):
    ids = {}
    for prefix in HEX:
        with gzip.open(data / 'sha256' / f'{prefix}.json.gz', 'rt', encoding='utf-8') as stream:
            ids.update(json.load(stream))
    return ids


def full_locations(ids, source):
    with gzip.open(source, 'rt', encoding='utf-8') as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            paths = row.get('paths', [])
            yield ids[row['sha256'].lower()], paths, row.get('path_count', len(paths))


def lite_crc_ids(data, manifest):
    ids = defaultdict(set)
    size = manifest['record_chunk']
    for start in range(0, manifest['unique_files'], size):
        path = data / 'records' / f'{start // size:04d}.json.gz'
        with gzip.open(path, 'rt', encoding='utf-8') as stream:
            rows = json.load(stream)
        if len(rows) != min(size, manifest['unique_files'] - start):
            raise ValueError(f'Unexpected row count in {path}')
        for id_, row in enumerate(rows, start):
            for collection, _, _, crc in row[3]:
                if collection == 0 and crc:
                    ids[crc.upper()].add(id_)
    return ids


def json_object_items(path):
    """Read one value at a time from a top-level JSON object."""
    decoder = json.JSONDecoder()
    with path.open(encoding='utf-8-sig') as stream:
        buffer = ''
        position = 0
        eof = False

        def refill():
            nonlocal buffer, position, eof
            chunk = stream.read(1024 * 1024)
            eof = not chunk
            buffer = buffer[position:] + chunk
            position = 0

        def peek():
            nonlocal position
            while True:
                while position < len(buffer) and buffer[position] in ' \t\n\r':
                    position += 1
                if position < len(buffer) or eof:
                    return buffer[position:position + 1]
                refill()

        def take(expected):
            nonlocal position
            if peek() != expected:
                raise ValueError(f'{path}: expected {expected!r}')
            position += 1

        def value():
            nonlocal position
            peek()
            while True:
                try:
                    result, position = decoder.raw_decode(buffer, position)
                    return result
                except json.JSONDecodeError:
                    if eof:
                        raise
                    refill()

        take('{')
        if peek() != '}':
            while True:
                if peek() != '"':
                    raise ValueError(f'{path}: expected a JSON object key')
                key = value()
                take(':')
                if peek() != '{':
                    raise ValueError(f'{path}: expected a metadata object for {key}')
                yield key, value()
                if peek() != ',':
                    break
                take(',')
        take('}')
        if peek():
            raise ValueError(f'{path}: unexpected content after the JSON object')


def archive_locations(path, ids, *, lite=False):
    stats = Counter()
    seen = set()
    for key, row in json_object_items(path):
        key = key.upper() if lite else key.lower()
        pattern = RE_CRC if lite else RE_SHA256
        if not pattern.fullmatch(key) or key in seen:
            raise ValueError(f'{path}: invalid or repeated checksum {key!r}')
        seen.add(key)
        matched = ids.get(key)
        if matched is None:
            stats['unmatched'] += 1
            continue
        if lite and len(matched) != 1:
            stats['ambiguous'] += 1
            continue
        id_ = next(iter(matched)) if lite else matched
        paths = row.get('paths', [])
        if not isinstance(paths, list):
            raise ValueError(f'{path}: invalid paths list for {key}')
        stats['matched'] += 1
        yield id_, paths, len(paths)
    print(f'{path.name}: {stats["matched"]:,} matched, {stats["unmatched"]:,} unmatched, '
          f'{stats["ambiguous"]:,} ambiguous checksum keys skipped.')


def collect_filenames(locations, names_by_id):
    truncated = 0
    for id_, paths, total in locations:
        if not isinstance(paths, list) or type(total) is not int or total < len(paths):
            raise ValueError(f'Invalid historical locations for ID {id_}')
        truncated += total > len(paths)
        for path in paths:
            if not isinstance(path, str):
                raise ValueError(f'Invalid historical path for ID {id_}')
            name = path.replace('\\', '/').rsplit('/', 1)[-1]
            if name:
                names_by_id[id_].add(name)
    return truncated


def build(data, out, details=None, full_info=None, lite_info=None):
    if out.exists() or out.is_symlink():
        raise ValueError(f'Output already exists: {out}')
    manifest_bytes = (data / 'manifest.json').read_bytes()
    manifest = json.loads(manifest_bytes)
    if manifest['schema_version'] != 4:
        raise ValueError('Expected core index schema 4')
    names_by_id = defaultdict(set)
    truncated = collect_filenames(published_locations(data, manifest), names_by_id)
    if details or full_info:
        ids = sha256_ids(data)
    if details:
        extra_truncated = collect_filenames(full_locations(ids, details), names_by_id)
        print(f'Supplemental metadata rows with omitted locations: {extra_truncated:,}')
    if full_info:
        collect_filenames(archive_locations(full_info, ids), names_by_id)
    if lite_info:
        collect_filenames(archive_locations(lite_info, lite_crc_ids(data, manifest), lite=True), names_by_id)
    if not names_by_id:
        raise ValueError('No historical filenames are available in these data')
    rows = sorted((label, id_) for id_, names in names_by_id.items()
                  for label in {name.lower() for name in names})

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
        alias_chunk = min(1024, manifest['record_chunk'])
        for start in range(0, manifest['unique_files'], alias_chunk):
            aliases = [sorted(names_by_id.get(id_, ()), key=lambda name: (name.lower(), name))
                       for id_ in range(start, min(start + alias_chunk, manifest['unique_files']))]
            path = stage / 'aliases' / f'{start // alias_chunk:04d}.json.gz'
            write_gzip(path, aliases)
            revision.update(path.read_bytes())
        write_json(stage / 'manifest.json', {
            'schema_version': 2,
            'chunks': count,
            'alias_chunk': alias_chunk,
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
    print(f'Published {sum(map(len, names_by_id.values())):,} original filenames for {len(names_by_id):,} builds.')
    print(f'Published detail rows with omitted locations: {truncated:,}.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, default=Path('data'))
    parser.add_argument('--out', type=Path, help='New directory (default: DATA/original-filenames)')
    parser.add_argument('--details', type=Path, help='Unabridged enriched details JSONL gzip')
    parser.add_argument('--full-info', type=Path, help='Full index11_filtered_formatted.json (SHA-256 keys)')
    parser.add_argument('--lite-info', type=Path, help='Lite indexL3_filtered_formatted.json (CRC32 keys)')
    args = parser.parse_args()
    build(args.data, args.out or args.data / INDEX_NAME, args.details, args.full_info, args.lite_info)


if __name__ == '__main__':
    main()
