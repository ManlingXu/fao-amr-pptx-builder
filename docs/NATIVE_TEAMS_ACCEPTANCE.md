# Native Teams acceptance on the verified corpus

The local Node front door and Python sidecar served 4,621 verified original slides from 179 presentations. The release admitted 413 pages from 24 editions for complete native reuse. The tests ran on Windows against the working tree based on `71074bb`, with offline planning and no model calls. The browser intercepted and rejected non-loopback requests. The release receipt identifies the corpus and the acceptance record lists the source pages, output and screenshot digests, browser version, template decisions and geometry findings. [Release inventory](TEAMS_CORPUS_RELEASE.md) · [Acceptance record](../examples/corpus_release/native-acceptance.json)

## What users could do

Three fresh Edge sessions sent briefs in English, Arabic and Chinese through the same Teams UI. They opened the complete PowerPoint preview, selected an original slide, inspected its publisher and page number, downloaded the source-format PowerPoint, applied the NSA design, previewed it, downloaded the second editable file and opened Shared files. The browser rendered 5, 10 and 5 slides respectively at 1280 × 720, with no external requests or JavaScript errors. The English One Health request drew four pages from four editions across ILRI, MedEd and Zenodo. The Chinese request selected UK-VARSS 2022 pages 3, 4, 9 and 17. The source drawer retained the original page number after the generated cover.

Separate HTTP sessions tested the following three briefs. In each, a request to move output slide 3 to slide 2 changed precisely that pair. The preview, source-format deck, NSA deck and uploaded ordinary two-slide template all kept the revised order. Every deck included one authored cover. Figures below count each original object once per brief. Each of its three exports passed the same comparison.

| Brief | Output | Verified content across the original slides | Geometric errors / warnings per version |
|---|---:|---|---:|
| English livestock stewardship | 5 slides from 4 source editions | 14 text shapes, 4 pictures and crops, 1 group, original notes on 2 pages | 1 / 6 |
| Chinese UK-VARSS 2022 veterinary sales and monitoring | 5 slides from 1 source edition | 21 text shapes, 4 pictures and crops, 4 groups, 1 editable chart and its embedded workbook | 5 / 17 |
| Arabic One Health governance, reporting and awareness | 10 slides from 3 source editions | 42 text shapes and 10 pictures and crops | 8 / 23 |

The verifier opened each local publisher file after matching its SHA-256 to the ledger. It compared the original slide's text shapes, image byte digests and crop settings, editable table cells, chart XML, embedded workbook bytes, nested groups and existing notes with the exported slide. It also checked the new source ID, hash, page and publisher link in the notes. All three Arabic covers retained the authored text and right-to-left paragraph direction. The publisher's scientific slides retained their source language. [HTTP verifier](../scripts/exercise_native_teams_http.py)

All 14 geometric errors across the three briefs also occurred under the same shape name and error code on the corresponding source slides. The checker flags shape bounds and overlaps, including original publisher artwork. Those pages still warrant visual inspection. A preliminary browser run also showed a generic picture symbol on an original-format slide. The final English browser sample rendered its publisher photograph and process diagram, and the Chinese sample rendered the UK sales figure. The workstation rendering checks do not establish parity with desktop PowerPoint.

The Arabic ten-slide brief drew seven different pages headed *Sales of Antibiotics* from UK-VARSS 2019. It therefore demonstrates a working Arabic request, revision, editable export and reading direction, while its scope and narrative variety still need editorial review. The case is an acceptance example, not an independently judged relevance benchmark. The English animal-only request excluded human-only clinical training sources. [Independent retrieval holdout](RETRIEVAL_EXPERIMENTS.md) · [Curation evaluation](ORIGINAL_SLIDE_CURATION.md)

## Repeat the checks

Start the candidate with the final SQLite release, eligibility file, verified source manifest, originals and renderer. Run the HTTP verifier from the checkout root. It opens new sessions, writes the plans, previews, sample custom template, nine PPTXs, source reports and QA reports under the output directory, and compares them with the indicated original files.

```powershell
python -m scripts.exercise_native_teams_http --url http://127.0.0.1:17144 --out runs/native-http --originals path/to/originals/presentations
```

For browser verification, make Playwright Core available to Node and set the local Chromium executable if Edge is installed elsewhere. Supply a fresh output directory for each run. Each run produces a browser trace JSON, eight screenshot PNGs and two editable downloads. The browser script accepts `en`, `ar` and `zh`. [Browser verifier](../scripts/exercise_native_teams_browser.cjs)

```powershell
$env:PLAYWRIGHT_CORE = 'C:\path\to\node_modules\playwright-core'
$env:CHROMIUM_EXECUTABLE = 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
foreach ($benchLanguage in 'en','ar','zh') {
    $env:STUDIO_BENCH_LANGUAGE = $benchLanguage
    node scripts/exercise_native_teams_browser.cjs "runs/browser-$benchLanguage"
}
```
