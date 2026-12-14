# New J2ME Software Archive Search

[Search J2ME games, apps, and exact JAR builds](https://toca-1.github.io/new-j2me-software-archive-search/) by filename, title, vendor, or various hashes (CRC32, SHA-1, SHA-256). A current browser with JavaScript enabled is required.

This independent index covers [TwoSpacesSG's "New J2ME Software Archive"](https://archive.org/details/96x65pixels_j2me) (JARchive Full/Lite v11) and the [96x65pixels J2ME Mini collection](https://archive.org/details/96x65pixels_j2me_mini), plus separate links to matching upstream sources described in [`SOURCES.md`](SOURCES.md). For an alternative visual exploration of the "New J2ME Software Archive" refer to [this website](https://f.nnproject.cc/jarchive/).

## Search features

There are two main search modes:
1. **Text search**

Case-insensitive text search of archive member names, MIDlet names, and vendors, as well as search-within-results refinement and sorting by title or file size. This supports multiple search terms, `"exact phrases"`, `-term` exclusions, as well as metadata operators like screen-resolution filters (`@resolution=240x320`, `@width=240`, `@height=320`), version filters (`@version=x.y`), and original filename searches (`@filename="GAME-NAME.jar"`). See [Search help](https://toca-1.github.io/new-j2me-software-archive-search/html/search-help.html) and [resolution methodology](RESOLUTION_ANALYSIS.md) for details and a list of all commands.

2. **Hash search**

A single Hash search mode which automatically detects complete CRC32, SHA-1, or SHA-256 checksums

---

Moreover, the following information and features are available once a search has been conducted:
- MIDlet name, vendor, version, CLDC, and MIDP information where available
- Inferred screen resolution where available, with alternative candidates and drawing-area evidence in the expanded manifest
- Direct download links to individual JAR files on the Internet Archive and other mirror sites, together with alternative downloader instructions and copyable commands for Windows and Linux/macOS
- Export the full current search result set (up to 10,000 unique files per export)
- Expandable manifest details and original filenames
- Expandable "Other files" browser for distinct JAR contents in the same archive folder with filtering

## Obtain the verified file indexes

The current [release](https://github.com/toca-1/new-j2me-software-archive-search/releases/tag/index-v2) contains `jarchive-combined-verified-v2.csv.gz`, its `.sha256` checksum, and an acceptance report for the expanded three-collection index. It provides verified, downloadable snapshots of the archive catalogues which are intended for reference, independent verification, and use by third-party tools without requiring a full archive rebuild. The release contains file paths, sizes, and checksums (but not the complete metadata and auxiliary indexes required to reproduce the website; how this is done is described in the very next section).

The supplementary [J2ME Screen Resolution Metadata v1 release](https://github.com/toca-1/new-j2me-software-archive-search/releases/tag/resolution-v1) contains `jarchive-resolution-v5.3.csv.gz`, its `.sha256` checksum and an acceptance report. All 621,715 unique JARs in index v2 were analysed: 493,936 (79.45%) have numerical display hypotheses, including 419,480 (67.47%) with a preferred size. See [RESOLUTION_ANALYSIS.md](RESOLUTION_ANALYSIS.md) for the methodology, limitations and reproduction instructions.

### Run or rebuild locally

Prerequisites:
- download the original `JARchive_v11.7z`, `JARchiveLite_v11.7z`, and `96x65pixels_j2me_mini.zip` from the ["New" J2ME Software Archive](https://archive.org/details/96x65pixels_j2me) and the [96x65pixels J2ME Mini collection](https://archive.org/details/96x65pixels_j2me_mini), respectively and put them in `~/Downloads`
- the original Lite archive is now hosted at [`old_backup/JARchiveLite_v3.7z`](https://archive.org/download/96x65pixels_j2me/old_backup/JARchiveLite_v3.7z); save or rename it locally as `JARchiveLite_v11.7z` for the rebuild tools.
- have a recent Python build as well as 7zip installed (`sudo apt install python3 7zip`)
- have this repository cloned onto your local machine

Then open the terminal in the location where the repository is cloned and run
```sh
python3 tools/rebuild_independent.py
```
This generates `jarchive-combined-verified-v2.csv.gz` (in `~/j2me-independent-rebuild/independent-output`) and a standalone website preview (`~/j2me-independent-rebuild/independent-output/website-preview/`) containing the search index, folder browser, search summaries and Mini download maps. The independent rebuild uses the three original archives, not the repository's generated data. It does not reconstruct historical original-source paths, supplemental upstream download mappings (`data/upstream/`), or the Full/Lite range-retrieval index (`retrieval/v1/`).

### Attach the published resolution metadata

Download `jarchive-resolution-v5.3.csv.gz` and `jarchive-resolution-v5.3.csv.gz.sha256` from the [resolution-v1 release](https://github.com/toca-1/new-j2me-software-archive-search/releases/tag/resolution-v1) into `~/Downloads`. From the cloned repository root, run:

```sh
PREVIEW="$HOME/j2me-independent-rebuild/independent-output/website-preview"
(cd ~/Downloads && sha256sum -c jarchive-resolution-v5.3.csv.gz.sha256) &&
  python3 tools/build_resolution_index.py --repo "$PREVIEW" \
    --input "$HOME/Downloads/jarchive-resolution-v5.3.csv.gz" &&
  python3 tools/build_resolution_index.py --repo "$PREVIEW" --check
```

The builder matches the released hypotheses to the rebuilt catalogue by SHA-256 and creates `data/resolution/` for the preview's own core manifest and record order. To serve the rebuilt preview, run `cd "$PREVIEW" && python3 -m http.server 8001` and open <http://localhost:8001/>. To preview the checked-in website instead, run `python3 -m http.server 8000` from the repository root and open <http://localhost:8000/>.

### Rebuild the original filename index

The original filename index serves the expandable **Original filenames** list and the `@filename` operator. Both use the same basenames, with original spelling and extensions in the list and case-insensitive matching in search. Alias shards are fetched when a list opens.

The published detail shards retain up to two historical paths per collection entry. For broader coverage, pass the Full and Lite infofiles to the builder. Full entries are matched by SHA-256. Lite entries are matched by CRC32 within Lite, and ambiguous CRC32 keys are skipped. The builder also accepts unabridged enriched details via `--details`. The output contains basenames only.

```sh
python3 tools/build_filename_index.py --data data --out ./original-filenames-new \
  --full-info /path/to/index11_filtered_formatted.json \
  --lite-info /path/to/indexL3_filtered_formatted.json
```

Once the build succeeds, move the old `data/original-filenames/` aside and install the new directory in its place.

## Downloads, third-party content, and licensing

This project is independently developed and is not affiliated with or endorsed by TwoSpacesSG, the archive contributors, or the Internet Archive. An optional Python downloader retrieves portions of the original Full/Lite archives, or downloads verified individual Mini-only JARs, from the Internet Archive.

**This project does not host or bundle the archived JAR files.**

The project's software license applies only to its original code and documentation, except where otherwise noted. It does not grant rights to archived software, archive-derived datasets, or other third-party content. Archived files remain subject to their respective rights holders, and availability through the Internet Archive does not imply that they are freely licensed. Users are responsible for ensuring their downloads and use comply with applicable laws.

## Usage of AI

Parts of this project were developed with substantial ChatGPT assistance and were not all reviewed line by line. The indexing, search and downloader workflows were tested, including manual Linux/Windows tests, but this cannot guarantee correct operation for every file, browser or configuration.

