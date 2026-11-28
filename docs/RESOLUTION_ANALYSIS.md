# J2ME screen-resolution analysis (V5.1)

`scan_resolutions.py` generates static screen-size hypotheses for extracted J2ME JARs. It is self-contained, requires Python 3.9+ on Linux/POSIX and uses only the standard library. It never executes Java.

## Reproduce

Extract the original source archives into a common directory, preserving the same relative paths used in the original scan. The script recursively finds `.jar` files, deduplicates by SHA-256 and uses the first sorted path as the canonical path for each unique JAR. Paths can contribute resolution evidence, so use the same extraction procedure and layout when reproducing results.

```sh
python3 scan_resolutions.py /path/to/jars \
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
