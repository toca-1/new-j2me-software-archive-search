#!/usr/bin/env python3
"""Build/check optional V5 resolution metadata for an existing schema-4 site.

Inputs: combined_v5.csv (or the compact CSV.gz exported by this tool).
The original manifest, records, and other indexes are never modified.
"""
from __future__ import annotations

import argparse
import base64
import csv
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import tempfile
from collections import Counter

FIELDS = ('sha256', 'v5_preferred_display_candidate', 'v5_display_candidates',
          'v5_preferred_drawing_area', 'v5_drawing_candidates', 'v5_status',
          'v5_evidence_tier', 'v5_rendering_type', 'v5_flags')
HEX = re.compile(r'[0-9a-f]{64}\Z')
DIM = re.compile(r'[1-9][0-9]{0,4}x[1-9][0-9]{0,4}\Z')
SCHEMA = ['sha256', 'sha1', 'size', 'sources', 'primary_midlet_metadata']


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def write_gz(path, value):
    with path.open('wb') as raw, gzip.GzipFile(fileobj=raw, filename='', mode='wb', mtime=0) as f:
        f.write(encoded(value).encode('utf-8'))


def read_gz(path):
    with gzip.open(path, 'rt', encoding='utf-8') as f:
        return json.load(f)


def dimensions(value):
    return isinstance(value, str) and bool(DIM.fullmatch(value))


def valid_row(row):
    if row is None:
        return
    if not isinstance(row, list) or len(row) != 8:
        raise ValueError('Invalid resolution row')
    for preferred, candidates in ((row[0], row[1]), (row[2], row[3])):
        if (not isinstance(candidates, list) or not all(map(dimensions, candidates)) or
                len(set(candidates)) != len(candidates) or
                (preferred != '' and (not dimensions(preferred) or preferred not in candidates))):
            raise ValueError(f'Invalid resolution candidates: {preferred!r}, {candidates!r}')
    if not all(isinstance(x, str) and x for x in row[4:7]):
        raise ValueError('Missing classification')
    if not isinstance(row[7], list) or not all(isinstance(x, str) for x in row[7]):
        raise ValueError('Invalid flags')


def from_csv(row):
    value = [row[FIELDS[i]] if i not in (2, 4, 8) else json.loads(row[FIELDS[i]])
             for i in range(1, len(FIELDS))]
    valid_row(value)
    return value


def core_info(data):
    raw = (data / 'manifest.json').read_bytes()
    m = json.loads(raw)
    if m.get('schema_version') != 4 or m.get('schema') != SCHEMA:
        raise ValueError('Expected schema-4 core records')
    count, chunk = m['unique_files'], m['record_chunk']
    if type(count) is not int or type(chunk) is not int or min(count, chunk) < 1:
        raise ValueError('Invalid core counts')
    return hashlib.sha256(raw).hexdigest(), count, chunk


def core_shards(data, count, chunk):
    # The core builder orders records by SHA-256; enforce this invariant and
    # detect same-count but different-content rebuilds through the ordered digest.
    previous = ''
    expected_names = {f'{i:04d}.json.gz' for i in range((count + chunk - 1)//chunk)}
    if {p.name for p in (data / 'records').glob('*.json.gz')} != expected_names:
        raise ValueError('Incomplete/unexpected core record shards')
    for i in range((count + chunk - 1)//chunk):
        name = f'{i:04d}.json.gz'
        rows = read_gz(data / 'records' / name)
        if not isinstance(rows, list) or len(rows) != min(chunk, count - i*chunk):
            raise ValueError(f'Incorrect core shard length: {name}')
        hashes = []
        for row in rows:
            if not isinstance(row, list) or len(row) != 5:
                raise ValueError(f'Invalid core record in {name}')
            sha = row[0]
            if not isinstance(sha, str) or not HEX.fullmatch(sha) or sha <= previous:
                raise ValueError(f'Invalid or unordered SHA-256 in {name}: {sha!r}')
            previous = sha
            hashes.append(sha)
        yield i, name, hashes


def add_bitmap(bitmaps, size, id_, count):
    if size:
        if size not in bitmaps:
            bitmaps[size] = bytearray((count + 7)//8)
        bitmaps[size][id_//8] |= 1 << (id_ % 8)


def export_compact(db, path):
    if path.exists():
        raise ValueError(f'Refusing to overwrite {path}')
    # Stable SHA ordering and gzip timestamp for reproducible metadata releases.
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as raw, gzip.GzipFile(fileobj=raw, filename='', mode='wb', mtime=0) as gz:
        with io.TextIOWrapper(gz, encoding='utf-8', newline='') as f:
            w = csv.writer(f, lineterminator='\n')
            w.writerow(FIELDS)
            for sha, value in db.execute('SELECT sha,value FROM scan ORDER BY sha'):
                row = json.loads(value)
                w.writerow([sha, *[encoded(v) if isinstance(v, list) else v for v in row]])


def build(repo, source, export=None, report_dir=None, allow_partial=False):
    data = Path(repo) / 'data'
    source = Path(source)
    manifest_hash, count, chunk = core_info(data)
    target = data / 'resolution'
    if target.exists():
        raise ValueError(f'Refusing to overwrite {target}; move the old overlay out of data first')
    if export is not None and Path(export).exists():
        raise ValueError(f'Export already exists: {export}')
    if report_dir is not None and Path(report_dir).exists():
        raise ValueError(f'Report directory already exists: {report_dir}')
    source_hash = digest(source)
    csv.field_size_limit(sys.maxsize)
    # Use disk-backed SQL so full research CSVs need not fit in memory.
    with tempfile.TemporaryDirectory(prefix='resolution-build-') as temp:
        with sqlite3.connect(Path(temp)/'scan.sqlite') as db:
            db.execute('CREATE TABLE scan (sha TEXT PRIMARY KEY, value TEXT NOT NULL, matched INT NOT NULL DEFAULT 0)')
            opener = gzip.open if source.suffix == '.gz' else open
            with opener(source, 'rt', encoding='utf-8-sig', newline='') as f:
                r = csv.DictReader(f)
                if not set(FIELDS).issubset(r.fieldnames or []):
                    raise ValueError('Missing V5 fields in input CSV')
                for n, row in enumerate(r, 1):
                    sha = row['sha256']
                    if not HEX.fullmatch(sha or ''):
                        raise ValueError(f'Invalid SHA-256 at CSV row {n+1}')
                    try:
                        db.execute('INSERT INTO scan(sha,value) VALUES (?,?)', (sha, encoded(from_csv(row))))
                    except sqlite3.IntegrityError as e:
                        raise ValueError(f'Duplicate scan SHA-256: {sha}') from e
            db.commit()
            scanned = db.execute('SELECT COUNT(*) FROM scan').fetchone()[0]
            if not scanned:
                raise ValueError('Empty scan input')
            stage = Path(tempfile.mkdtemp(prefix='.resolution-staging-', dir=data))
            try:
                (stage/'records').mkdir(); (stage/'filters').mkdir()
                bitmaps, counts, statuses, missing = {}, Counter(), Counter(), []
                order = hashlib.sha256()
                matched = 0
                for i, name, hashes in core_shards(data, count, chunk):
                    rows = []
                    for offset, sha in enumerate(hashes):
                        order.update(bytes.fromhex(sha))
                        result = db.execute('SELECT value FROM scan WHERE sha=?', (sha,)).fetchone()
                        if result is None:
                            missing.append(sha); rows.append(None); continue
                        db.execute('UPDATE scan SET matched=1 WHERE sha=?', (sha,))
                        row = json.loads(result[0]); rows.append(row); matched += 1
                        statuses[row[4]] += 1
                        if row[0]:
                            counts[row[0]] += 1
                            add_bitmap(bitmaps, row[0], i*chunk+offset, count)
                    write_gz(stage/'records'/name, rows)
                db.commit()
                extras = [r[0] for r in db.execute('SELECT sha FROM scan WHERE matched=0 ORDER BY sha')]
                if not matched:
                    raise ValueError('No SHA-256 overlap with catalogue')
                if not allow_partial and (missing or extras):
                    raise ValueError(f'{len(missing):,} catalogue-only and {len(extras):,} scan-only hashes; '
                                     'inspect by rerunning with --allow-partial and --report-dir before publishing')
                for size, bits in bitmaps.items():
                    write_gz(stage/'filters'/f'{size}.json.gz', base64.b64encode(bits).decode('ascii'))
                info = {'schema_version': 1, 'analysis_version': 'V5',
                        'index_manifest_sha256': manifest_hash, 'ordered_sha256_digest': order.hexdigest(),
                        'source_sha256': source_hash, 'unique_files': count, 'record_chunk': chunk,
                        'scan_rows': scanned, 'matched': matched, 'catalogue_only': len(missing),
                        'scan_only': len(extras), 'statuses': dict(sorted(statuses.items())),
                        'preferred_counts': dict(sorted(counts.items()))}
                (stage/'manifest.json').write_text(encoded(info)+'\n', encoding='utf-8')
                check(repo, overlay=stage)
                if export is not None:
                    export_compact(db, Path(export))
                if report_dir is not None:
                    report = Path(report_dir); report.mkdir(parents=True)
                    for name, values in [('catalogue-only.txt', missing), ('scan-only.txt', extras)]:
                        (report/name).write_text(''.join(x+'\n' for x in values), encoding='ascii')
                    (report/'summary.json').write_text(json.dumps(info, indent=2)+'\n', encoding='utf-8')
                stage.rename(target)
                print(json.dumps(info, indent=2))
            finally:
                if stage.exists():
                    shutil.rmtree(stage)
    return info


def check(repo, overlay=None):
    data = Path(repo)/'data'
    overlay = Path(overlay) if overlay else data/'resolution'
    if not overlay.exists():
        print('No optional resolution overlay; skipping')
        return
    manifest_hash, count, chunk = core_info(data)
    info = json.loads((overlay/'manifest.json').read_text(encoding='utf-8'))
    if (info.get('schema_version'), info.get('analysis_version'), info.get('index_manifest_sha256'),
            info.get('unique_files'), info.get('record_chunk')) != (1, 'V5', manifest_hash, count, chunk):
        raise ValueError('Resolution overlay does not match core manifest')
    order = hashlib.sha256(); matched = 0; bitmaps = {}; counts = Counter(); statuses = Counter(); names = set()
    for i, name, hashes in core_shards(data, count, chunk):
        names.add(name)
        rows = read_gz(overlay/'records'/name)
        if not isinstance(rows, list) or len(rows) != len(hashes):
            raise ValueError(f'Bad overlay shard length: {name}')
        for offset, (sha, row) in enumerate(zip(hashes, rows)):
            order.update(bytes.fromhex(sha)); valid_row(row)
            if row is not None:
                matched += 1; statuses[row[4]] += 1
                if row[0]:
                    counts[row[0]] += 1
                    add_bitmap(bitmaps, row[0], i*chunk+offset, count)
    if {p.name for p in (overlay/'records').glob('*.json.gz')} != names:
        raise ValueError('Unexpected resolution record shards')
    if (info.get('ordered_sha256_digest') != order.hexdigest() or info.get('matched') != matched or
            info.get('catalogue_only') != count-matched or info.get('preferred_counts') != dict(counts) or
            info.get('statuses') != dict(statuses) or not HEX.fullmatch(info.get('source_sha256','')) or
            type(info.get('scan_only')) is not int or info['scan_only'] < 0 or
            info.get('scan_rows') != matched + info['scan_only']):
        raise ValueError('Resolution overlay totals or core record order differ')
    if {p.name for p in (overlay/'filters').glob('*.json.gz')} != {s+'.json.gz' for s in bitmaps}:
        raise ValueError('Missing or unexpected resolution filters')
    for size, bits in bitmaps.items():
        if base64.b64decode(read_gz(overlay/'filters'/f'{size}.json.gz'), validate=True) != bits:
            raise ValueError(f'Incorrect resolution bitmap: {size}')
    print(f'PASS: resolution overlay, {matched:,}/{count:,} matched, {len(bitmaps)} filters')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--repo', type=Path, default=Path('.'))
    p.add_argument('--input', type=Path)
    p.add_argument('--export', type=Path, help='Optional compact SHA-256 keyed CSV.gz for release/rebuild')
    p.add_argument('--report-dir', type=Path, help='Write both unmatched hash lists and summary outside site')
    p.add_argument('--allow-partial', action='store_true', help='Explicitly accept unmatched hashes')
    p.add_argument('--check', action='store_true', help='Validate optional existing overlay against core index')
    a = p.parse_args()
    if a.check:
        if a.input or a.export or a.report_dir or a.allow_partial: p.error('--check is standalone')
        check(a.repo)
    elif a.input:
        build(a.repo, a.input, a.export, a.report_dir, a.allow_partial)
    else:
        p.error('Use --input or --check')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, sqlite3.Error, csv.Error, KeyError, TypeError) as e:
        sys.exit(f'FAILED: {e}')
