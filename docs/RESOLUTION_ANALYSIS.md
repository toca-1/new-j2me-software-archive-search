# J2ME screen-resolution analysis (V5.1)

`scan_resolutions.py` generates static screen-size hypotheses for extracted J2ME JARs. It is self-contained, requires Python 3.9+ on Linux/POSIX and uses only the standard library.

## Reproduce

Extract the original source archives into a common directory and run a command of the following form:

```sh
python3 tools/scan_resolutions.py /PATH/TO/JARS \
  --workers 8 --output resolution_results
```

The output directory must be new and separate from the JAR directory. Defaults: full deep bytecode analysis (`--deep all`), advanced analysis of unresolved records (`--advanced unresolved`), 250 JARs per batch and a 64 MiB outer JAR limit. The default parallel worker count is four if unspecified. For a run originally using the 128 MiB limit, add `--max-jar-mib 128`. Missing, unreadable or oversized inventory files stop the run unless `--skip-inventory-errors` is explicitly supplied. Resume with the original command plus `--resume` (the worker count may change). For all options, use `--help`.

## Results and method

- `results/combined_v5.csv`: final metadata, one row per SHA-256. Join to the existing catalogue by SHA-256; keep unmatched catalogue records as not analyzed
- `results/summary.json`: counts, coverage and output hashes
- `run.json`, `inventory_paths.csv`, `inventory_exclusions.csv`: configuration, aliases and documented exclusions
- Other CSVs, `completed/` and `logs/`: raw evidence and resumable checkpoints

Evidence comes from manifest/path metadata, ordinary and packed image headers, Java class/bytecode analysis, near-resolution inference and targeted advanced analysis. The final fields distinguish preferred and alternative display hypotheses (`v5_preferred_display_candidate`, `v5_display_candidates`) from drawing dimensions (`v5_preferred_drawing_area`, `v5_drawing_candidates`), rendering type, status and evidence tier.

## Website and compact release metadata

From the repository root, with the complete generated core index in `data/`:

```sh
python3 tools/build_resolution_index.py --repo . \
  --input /PATH/TO/resolution_results/results/combined_v5.csv \
  --export /PATH/TO/output/jarchive-resolution-v5.csv.gz \
  --report-dir /PATH/TO/output/resolution-join-report \
  --allow-partial
```

Use `--allow-partial` only after deciding to retain unmatched catalogue entries as not analysed. The two report files list the exact catalogue-only and scan-only hashes. The command fails on duplicate scan hashes, invalid dimensions, no overlap, or existing output paths. Without `--allow-partial`, both SHA-256 sets must be identical. Use a new output directory when repeating.

`data/resolution/` is an optional site overlay with compact metadata shards aligned to existing record IDs and a compressed bitmap for each preferred display hypothesis. Validate before publishing:

```sh
python3 tools/build_resolution_index.py --repo . --check
```

The `--export` file is an optional separate SHA-256-keyed release asset; it contains only the eight public V5 fields and SHA-256 (all scanned hashes, including any scan-only hashes).
