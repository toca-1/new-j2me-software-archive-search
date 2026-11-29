# J2ME screen-resolution analysis (V5.3)

`tools/scan_resolutions.py` (version `5.3-standalone.2`) generates static screen-size hypotheses for J2ME JARs. It requires Python 3.9+ on Linux/POSIX, uses only the standard library and does not execute Java. The resolution dataset supplements [Verified J2ME File Index v2](https://github.com/toca-1/new-j2me-software-archive-search/releases/tag/index-v2); it does not modify the verified file catalogue.

## Rebuild the website resolution index

With the generated core catalogue in `data/`, download `jarchive-resolution-v5.3.csv.gz` and its checksum from the supplementary `resolution-v1` release. From the repository root, verify the downloaded file with `sha256sum -c` from its download directory, then run:

```sh
python3 tools/build_resolution_index.py --repo . \
  --input /PATH/TO/jarchive-resolution-v5.3.csv.gz \
  --report-dir /PATH/TO/resolution-join-report
python3 tools/build_resolution_index.py --repo . --check
```

Move any existing `data/resolution/` outside the repository first and retain it until validation succeeds. The report directory must not already exist. The builder joins by SHA-256, checks the catalogue's record order and generates compact metadata shards and preferred-resolution bitmaps. The two hash-difference lists must be empty for the complete v2 catalogue. `--allow-partial` is available for deliberately incomplete datasets. The core catalogue remains unchanged. The overlay's `analysis_version` and CSV field names remain `V5` for schema compatibility; the actual interpretation revision is V5.3.

## Reproduce the analysis from JARs

Obtain and extract `JARchive_v11.7z`, `JARchiveLite_v11.7z` and `96x65pixels_j2me_mini.zip` from the collections listed in [SOURCES.md](SOURCES.md). Preserve original filenames where possible. Verify the SHA-256 inventory against the v2 catalogue; recover missing or unextractable members using the verified archive maps or `jarchive_download.py`. The production inputs comprised 620,286 distinct Full/Lite JARs, 1,428 Mini-exclusive JARs and one separately recovered Full JAR (`09774765c6fe9a0a6c50c2a5c4e7e64131e89f81d9e8adf82b8fd6cc67970ddf`).

For a new scan:

```sh
python3 tools/scan_resolutions.py /PATH/TO/JARS \
  --workers 8 --deep all --advanced unresolved --output /PATH/TO/run
```

The output directory must be new and separate from the input tree. Defaults: 4 independent workers, 250 JARs per batch and a 64 MiB outer JAR limit; `--max-jar-mib 128` raises that limit. Missing, unreadable or oversized inventory entries stop the run unless `--skip-inventory-errors` is explicitly supplied. Resume with the same script and options plus `--resume` (worker count may change). See `--help` for other options. Keep `run.json`, inventory files and all stage CSVs in `results/` for provenance and reassessment. `results/combined_v5.csv` is the initial static interpretation, not the final path-weighted dataset.

### Production V5.3 reassessment

The published result was derived from the original three V5 runs. To reconstruct their original filename interpretation with the standalone scanner, use `--legacy-path-parser` and reproduce their input inventories, filenames, original size limits and settings (recorded in the respective run configurations). For fresh scans the corrected path parser is enabled by default. Exact byte-for-byte reproduction requires the same evidence, input order, retained catalogue details and compression environment; downloading the compact release is the simplest way to reproduce the published website data.

From the repository root, with the original schema-4 catalogue and its retained historical paths:

```sh
python3 tools/scan_resolutions.py reassess --repo . \
  --runs /PATH/TO/full_analysis_v5/results \
         /PATH/TO/mini_analysis_v5/results \
         /PATH/TO/last_missing_analysis_v5/results \
  --path-policy weighted --output /PATH/TO/reassessment_initial
```

If `advanced_followup.csv` lists outstanding records, resolve their paths using the original inventory or verified alternate copies, preserving their SHA-256 values. Use a baseline CSV with `path,sha256` columns (paths relative to the JAR root) to force advanced analysis for those JARs:

```sh
python3 tools/scan_resolutions.py /PATH/TO/JARS \
  --baseline /PATH/TO/advanced_followup_resolved.csv \
  --workers 1 --deep all --advanced all --output /PATH/TO/followup
```

The production follow-up contained 30 JARs. Rerun the reassessment command with the same original `--runs`, adding `--advanced-followup /PATH/TO/followup/results` and choosing a new `--output` directory. If no follow-up is needed, the first reassessment is sufficient. The final outputs are `resolution-v5.3.csv.gz` (compact metadata), `summary.json` (statistics and checksums), `changes.csv` (audit) and `advanced_followup.csv` (outstanding scans). The completed production run had zero outstanding advanced scans. Build the overlay using the final compact CSV as described above. Keep raw evidence and audits outside the website repository.

## Method and limitations

Evidence includes manifest and path metadata, ordinary and packed image headers, Java bytecode, drawing-area inference and targeted advanced analysis. V5.2 fixed false dimensions in encoded filenames and incorporated verified archive-member names and retained historical paths. V5.3 retains a conflicting preferred display only when supported by a unique manifest declaration or corroborating image and unique direct bytecode evidence without competing strong evidence. Alternatives are retained; width and height are not interchangeable. New path-only candidates are restricted to recognized display sizes. A trusted additional `--paths-csv` (`sha256,path`) may be supplied for future investigations; none was used for this release.

Preferred and alternative display hypotheses are distinct from drawing areas. Images can represent sprites or viewports, paths can be mislabeled, and runtime screen-size calls or references do not establish adaptive compatibility. Device-managed UI is also an inference. The methodology has been exercised through manual forensic investigations and practical use; no independent statistically measured accuracy rate is claimed.

## Published results

| Classification | JARs |
| --- | ---: |
| Preferred display hypothesis | 419,480 |
| Ambiguous display hypotheses | 74,456 |
| Runtime dimension calls only | 106,961 |
| Runtime dimension references only | 5,306 |
| Likely device-managed UI | 6,147 |
| Drawing area only | 5,291 |
| No qualifying candidate | 4,074 |
| **Total** | **621,715** |

All catalogue hashes were analysed. Numerical display hypotheses cover 493,936 JARs (79.45%); 419,480 (67.47%) have a preferred size. These are coverage figures, not accuracy rates. The reassessment corrected encoded path evidence in 188 rows, considered 166,185 JARs with recognized path labels, retained 2,149 strongly supported preferences over the conservative policy and merged all 30 follow-up scans. It used 1,288,944 historical path entries retained in the catalogue; 2,339,793 omitted historical entries were not recovered. The full historical path data is not required to rebuild the published overlay from the compact release.

Production fingerprints (SHA-256):

- Final compact CSV.gz: `e966ee3d51d615d286e3e7278fd242666346730cf3c519ca60aa86b8a0149508`
- Core catalogue manifest: `a0c44d24f04692d316c47933f32c76725cd2c69796dd626b13bb39be7cf19290`
- Standalone scanner source: `0c203369041437bcea40a47c3b7cb3edb9bd9965572d0ea44fb885eba669158a`

## Search syntax

The Resolution label links here to explain the methodology. Text-mode `@resolution=240x320`, `@width=240` and `@height=320` match preferred inferred sizes only, including in Search within results. Width and height support `=`, `>`, `<`, `>=`, `<=`. Resolution operators can be used without a text term. `@resolution=?` matches all entries without a preferred size (including ambiguous and unanalysed entries); unknown sizes never satisfy numerical comparisons. Exact hash search is unaffected. A match is not a guarantee of compatibility. The overlay requires HTTPS or localhost for its manifest fingerprint check.
