# J2ME screen-resolution analysis (V5.1)

`scan_resolutions.py` generates static screen-size hypotheses for extracted J2ME JARs. It is self-contained, requires Python 3.9+ on Linux/POSIX and uses only the standard library. It never executes Java.

## Reproduce

Extract the original source archives into a common directory, preserving the same relative paths used in the original scan. The script recursively finds `.jar` files, deduplicates by SHA-256 and uses the first sorted path as the canonical path for each unique JAR. Paths can contribute resolution evidence, so use the same extraction procedure and layout when reproducing results.

```sh
python3 tools/scan_resolutions.py /path/to/jars \
  --workers 8 --output resolution_results
```

The output directory must be new and separate from the JAR directory. Defaults: full deep bytecode analysis (`--deep all`), advanced analysis of unresolved records (`--advanced unresolved`), 250 JARs per batch and a 64 MiB outer JAR limit. The default worker count is four if unspecified. For a run originally using the 128 MiB limit, add `--max-jar-mib 128`. Internal resource/class budgets are unchanged. Missing, unreadable or oversized inventory files stop the run unless `--skip-inventory-errors` is explicitly supplied; discovered exclusions are logged. For all options, use `--help`.

Resume with the original command plus `--resume`. The worker count may change; inputs, code and other settings must not. Completed batches are checked against their recorded hashes. A run created by the older multi-file launcher must be resumed with that launcher, not this consolidated script.

## Results and method

- `results/combined_v5.csv`: final metadata, one row per SHA-256. Join to the existing catalogue by SHA-256; keep unmatched catalogue records as not analysed.
- `results/summary.json`: counts, coverage and output hashes.
- `run.json`, `inventory_paths.csv`, `inventory_exclusions.csv`: configuration, aliases and documented exclusions.
- Other CSVs, `completed/` and `logs/`: raw evidence and resumable checkpoints; keep offline, not in the public repository.

Evidence comes from manifest/path metadata, ordinary and packed image headers, Java class/bytecode analysis, near-resolution inference and targeted advanced analysis. The final fields distinguish preferred and alternative display hypotheses (`v5_preferred_display_candidate`, `v5_display_candidates`) from drawing dimensions (`v5_preferred_drawing_area`, `v5_drawing_candidates`), rendering type, status and evidence tier. Drawing areas are not necessarily physical screens. Runtime calls/references do not establish adaptive compatibility. Coverage is not independently measured accuracy.

## Production provenance

For each published catalogue release retain the source archive identifiers and checksums, extraction procedure/path mapping, scanner version and SHA-256, exact run options (including any model map or exclusions), Python version, `run.json`, final summary and catalogue revision. Record the catalogue/scan SHA-256 set differences before publishing. Retain the catalogue export/index generator separately. Do not commit JARs, raw evidence or batch checkpoints.

Consolidation verification: all seven result CSVs, summary and inventory files matched V5.1 byte-for-byte on 20 distinct real JARs plus a duplicate; the final V5 interpretation of 10,000 previously scanned JARs also matched byte-for-byte. Tested resume, corrupted checkpoint rejection and the optional 128 MiB outer limit. These tests do not establish full-archive equivalence or physical display accuracy.

## Website and compact release metadata

From the repository root, with the complete generated core index in `data/`:

```sh
python3 tools/build_resolution_index.py --repo . \
  --input /path/to/resolution_results/results/combined_v5.csv \
  --export /path/to/output/jarchive-resolution-v5.csv.gz \
  --report-dir /path/to/output/resolution-join-report \
  --allow-partial
```

Use `--allow-partial` only after deciding to retain unmatched catalogue entries as not analysed. The two report files list the exact catalogue-only and scan-only hashes. The command fails on duplicate scan hashes, invalid dimensions, no overlap, or existing output paths. Without `--allow-partial`, both SHA-256 sets must be identical. Use a new output directory when repeating; the existing overlay is never overwritten.

`data/resolution/` is an optional site overlay with compact metadata shards aligned to existing record IDs and a compressed bitmap for each preferred display hypothesis. It does not change the core manifest, records, hash lookup, name search, folder index or download links. Validate before publishing:

```sh
python3 tools/build_resolution_index.py --repo . --check
```

The `--export` file is an optional separate SHA-256-keyed release asset, not a replacement for the verified v2 file index. It contains only the eight public V5 fields and SHA-256 (all scanned hashes, including any scan-only hashes). Preserve its checksum and the join report with the run provenance. Do not commit the CSV or the reports to the Pages data tree. Rebuild the overlay from the compact release asset by passing it as `--input`; no JAR scan needed. To attach resolution to an independently rebuilt website, use the same command with `--repo /path/to/website-preview` and the compact asset as input. The independent core rebuild remains usable without resolution data.

The optional overlay requires HTTPS or localhost (WebCrypto is used to verify its core-manifest fingerprint). Text-mode `@resolution=240x320`, `@width=240` and `@height=320` operators match preferred inferred resolutions only. Width and height support `=`, `>`, `<`, `>=`, `<=`; dimensions may be combined and used without a text term, also in Search within results. `@resolution=?` matches all files without a preferred size, including unanalysed files; unknown dimensions never satisfy numeric comparisons. Other metadata operators still require a text anchor when no resolution operator is present. The result-card Screen resolution label links to this document. Alternative display hypotheses and drawing dimensions are displayed separately and are not treated as verified physical sizes. Runtime references alone do not prove adaptive compatibility. Hash lookup is unaffected. Existing CSV search export remains unchanged in format (it exports the filtered set of records, not the separate V5 metadata columns).
