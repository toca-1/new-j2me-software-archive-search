# J2ME screen-resolution analysis (V5.3)

`tools/scan_resolutions.py` (version `5.3-standalone.2`) generates static screen-size hypotheses for J2ME JARs. It requires Python 3.9+ on Linux/POSIX. The resolution dataset supplements [Verified J2ME File Index v2](https://github.com/toca-1/new-j2me-software-archive-search/releases/tag/index-v2).

## Rebuild the website resolution index

With the generated core catalogue in `data/`, download `jarchive-resolution-v5.3.csv.gz` and its checksum from the supplementary [resolution-v1 release](https://github.com/toca-1/new-j2me-software-archive-search/releases/tag/resolution-v1). From the repository root, verify the downloaded file with `sha256sum -c` from its download directory, then run:

```sh
python3 tools/build_resolution_index.py --repo . \
  --input /PATH/TO/jarchive-resolution-v5.3.csv.gz \
  --report-dir /PATH/TO/resolution-join-report
python3 tools/build_resolution_index.py --repo . --check
```

Move any existing `data/resolution/` outside the repository first and retain it until validation succeeds. The report directory must not already exist. The builder joins by SHA-256, checks the catalogue's record order and generates compact metadata shards and preferred-resolution bitmaps. The two hash-difference lists must be empty for the complete v2 catalogue. `--allow-partial` is available for deliberately incomplete datasets. The overlay's `analysis_version` and CSV field names remain `V5` for schema compatibility; the actual interpretation revision is V5.3.

## Reproduce the analysis from JARs

Obtain and extract `JARchive_v11.7z`, `JARchiveLite_v11.7z` and `96x65pixels_j2me_mini.zip` from the collections listed in [SOURCES.md](SOURCES.md). For a new scan:

```sh
python3 tools/scan_resolutions.py /PATH/TO/JARS \
  --workers 8 --deep all --advanced unresolved --output /PATH/TO/run
```

The output directory must be new and separate from the input tree. Defaults: 4 independent workers, 250 JARs per batch and a 64 MiB outer JAR limit; `--max-jar-mib 128` raises that limit. Missing, unreadable or oversized inventory entries stop the run unless `--skip-inventory-errors` is explicitly supplied. Resume with the same script and options plus `--resume` (worker count may change). See `--help` for other options. Keep `run.json`, inventory files and all stage CSVs in `results/` for provenance and reassessment.

## Method and limitations

Evidence includes manifest and path metadata, ordinary and packed image headers, Java bytecode, drawing-area inference and targeted advanced analysis. V5.2 fixed false dimensions in encoded filenames and incorporated verified archive-member names and retained historical paths. V5.3 retains a conflicting preferred display only when supported by a unique manifest declaration or corroborating image and unique direct bytecode evidence without competing strong evidence. A trusted additional `--paths-csv` (`sha256,path`) may be supplied for future investigations.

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


Production fingerprints (SHA-256):

- Final compact CSV.gz: `e966ee3d51d615d286e3e7278fd242666346730cf3c519ca60aa86b8a0149508`
- Core catalogue manifest: `a0c44d24f04692d316c47933f32c76725cd2c69796dd626b13bb39be7cf19290`
- Standalone scanner source: `0c203369041437bcea40a47c3b7cb3edb9bd9965572d0ea44fb885eba669158a`
