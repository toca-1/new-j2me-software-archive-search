# J2ME screen-resolution analysis (V5.2)

`scan_resolutions.py` generates static screen-size hypotheses for extracted J2ME JARs. It is self-contained, requires Python 3.9+ on Linux/POSIX and uses only the standard library. It does not execute Java.

## Reproduce static evidence

Extract the original source archives into a common directory and run a command of the following form:

```sh
python3 tools/scan_resolutions.py /PATH/TO/JARS \
  --workers 8 --output resolution_results
```

The output directory must be new and separate from the JAR directory. Defaults: full deep bytecode analysis (`--deep all`), advanced analysis of unresolved records (`--advanced unresolved`), 250 JARs per batch and a 64 MiB outer JAR limit. The default parallel worker count is four if unspecified. For a run originally using the 128 MiB limit, add `--max-jar-mib 128`. Missing, unreadable or oversized inventory files stop the run unless `--skip-inventory-errors` is explicitly supplied. Resume with the original command plus `--resume` (the worker count may change). For all options, use `--help`.

## Results and method

- `results/combined_v5.csv`: final metadata, one row per SHA-256. Join to the existing catalogue by SHA-256; keep unmatched catalogue records as not analysed.
- `results/summary.json`: counts, coverage and output hashes
- `run.json`, `inventory_paths.csv`, `inventory_exclusions.csv`: configuration, aliases and documented exclusions
- Other CSVs, `completed/` and `logs/`: raw evidence and resumable checkpoints

Evidence comes from manifest/path metadata, ordinary and packed image headers, Java class/bytecode analysis, near-resolution inference and targeted advanced analysis. The final fields distinguish preferred and alternative display hypotheses (`v5_preferred_display_candidate`, `v5_display_candidates`) from drawing dimensions (`v5_preferred_drawing_area`, `v5_drawing_candidates`), rendering type, status and evidence tier.

## V5.2: filename correction and archive path evidence

The original V5 baseline covered all 621,715 unique SHA-256 hashes in Verified J2ME File Index v2 (the main scan, 1,428 Mini-exclusive JARs and one separately recovered JAR). Preserve the original stage CSVs. To reproduce that baseline using the V5.2 scanner, add `--legacy-path-parser` to the initial scan command; use the actual original size limits and analysis settings. New scans otherwise use the corrected parser, which masks consecutive `xHH` encoded-byte escapes before extracting dimensions from paths.

Reassess the original runs without opening any JARs, from the repository root with the matching complete schema-4 core index:

```sh
python3 tools/scan_resolutions.py reassess --repo . \
  --runs /PATH/TO/full_analysis_v5/results \
         /PATH/TO/mini_analysis_v5/results \
         /PATH/TO/last_missing_analysis_v5/results \
  --output /PATH/TO/reassessment_v52
```

Each run must retain `combined_v5.csv` and the raw, packed, bytecode, lightweight and advanced stage CSVs. Reassessment reproduces the original interpretation of affected rows before applying corrected path evidence. It also reads verified archive-member names and retained historical paths from the core index. An optional `--paths-csv` accepts a trusted CSV or CSV.gz with `sha256,path` columns. New path hypotheses must name recognized display sizes in filenames or exactly dimension-labelled immediate parent directories. Path labels can supply new candidates, corroborate existing preferences or make a preference ambiguous; they do not prove device compatibility. Device-managed classifications are not converted to fixed display sizes by paths alone.

Outputs: `resolution-v5.2.csv.gz` (compact metadata in the existing V5 schema), `summary.json` (counts and hashes), `changes.csv` (per-hash audit) and `advanced_followup.csv` (rows newly eligible for advanced scanning after correction). Keep the original evidence and audit reports outside the website data tree.

The completed V5.2 reassessment reported the following (before any further path or advanced-analysis review):

| Metric | V5 | V5.2 |
| --- | ---: | ---: |
| Analysed JARs | 621,715 | 621,715 |
| Numerical display hypotheses | 476,043 | 493,935 |
| Preferred display hypotheses | 422,010 | 417,333 |
| No qualifying candidate | 4,657 | 4,075 |

188 rows had encoded path evidence corrected; 166,185 had recognized catalogue path labels. The reassessment used 1,288,944 retained historical path entries; 2,339,793 historical entries were omitted from the core details. Thirty rows were flagged for possible further advanced analysis. These counts describe coverage and evidence, not measured accuracy. The reported V5.2 compact output SHA-256 is `37c66a6ee13e0efa9b0c920e7c10e3cb08fbe6fa41fba95155b89c0c3dbae5c8` (for the stated inputs and run order).

## Website and compact release metadata

From the repository root, with the complete generated core index in `data/`:

```sh
python3 tools/build_resolution_index.py --repo . \
  --input /PATH/TO/reassessment_v52/resolution-v5.2.csv.gz \
  --export /PATH/TO/output/jarchive-resolution-v5.2.csv.gz \
  --report-dir /PATH/TO/output/resolution-join-report
```

Use `--allow-partial` only after deciding to retain unmatched catalogue entries as not analysed. The two report files list the exact catalogue-only and scan-only hashes. The command fails on duplicate scan hashes, invalid dimensions, no overlap, or existing output paths. Without `--allow-partial`, both SHA-256 sets must be identical. Use a new output directory when repeating.

`data/resolution/` is an optional site overlay with compact metadata shards aligned to existing record IDs and a compressed bitmap for each preferred display hypothesis. Validate before publishing:

```sh
python3 tools/build_resolution_index.py --repo . --check
```

The `--export` file is an optional separate SHA-256-keyed release asset; it contains only the eight public V5 fields and SHA-256 (all scanned hashes, including any scan-only hashes).

The builder also accepts the original `combined_v5.csv` or a compact release CSV.gz. The overlay `analysis_version` remains `V5` for format compatibility; the reassessment report records the actual revision. Move any existing `data/resolution/` to a separate backup before rebuilding, and retain it until validation succeeds. The core catalogue is not modified. Preserve the release checksum and provenance report. Do not commit intermediate evidence or research CSVs to the site.

The Resolution label links to this document. Text-mode `@resolution=240x320`, `@width=240` and `@height=320` match preferred inferred sizes only, including in Search within results. Width and height support `=`, `>`, `<`, `>=`, `<=`; resolution queries may be used without a text term. `@resolution=?` matches all entries without a preferred size, including unanalysed files. Unknown dimensions never satisfy numerical comparisons. Exact hash search is unaffected. Alternative candidates and drawing dimensions are not verified physical display sizes. Runtime dimension calls or references alone do not prove adaptive compatibility. The overlay requires HTTPS or localhost for its manifest fingerprint check. Existing search CSV export retains its original columns.

## Limitations

All dimensions are static hypotheses, not verified phone compatibility. Images and drawing areas can differ from the physical screen, filenames can be inaccurate, and retained historical paths may be incomplete. Independent accuracy validation remains outstanding.
