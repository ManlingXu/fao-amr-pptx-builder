# Native Teams acceptance on the verified corpus

This record preserves the earlier 413-page native eligibility snapshot and the Arabic curation regression on that snapshot. The final eligibility review admitted 467 pages from 27 editions. The same catalogue contains 4,621 verified source pages. [Final curation comparison](LEADERSHIP_CURATION.md)

The local Node front door and Python sidecar served 4,621 verified original slides from 179 presentations. The release admitted 413 pages from 24 editions for complete native reuse. The initial English and Chinese tests ran on Windows against the working tree based on `71074bb`. The Arabic governance regression was repeated on the leadership working tree based on `9157558`. All sessions used offline planning with no model calls. The browser intercepted and rejected non-loopback requests. The release receipt identifies the corpus and the acceptance record lists the source pages, output and screenshot digests, browser version, template decisions and geometry findings. [Release inventory](TEAMS_CORPUS_RELEASE.md) · [Acceptance record](../examples/corpus_release/native-acceptance.json)

## What users could do

Three fresh Edge sessions sent briefs in English, Arabic and Chinese through the same Teams UI. They opened the complete PowerPoint preview, selected an original slide, inspected its publisher and page number, downloaded the source-format PowerPoint, applied the NSA design, previewed it, downloaded the second editable file and opened Shared files. The browser rendered 5, 10 and 5 slides respectively at 1280 × 720, with no external requests or JavaScript errors. The English One Health request drew four pages from four editions across ILRI, MedEd and Zenodo. The Chinese request selected UK-VARSS 2022 pages 3, 4, 9 and 17. The source drawer retained the original page number after the generated cover.

Separate HTTP sessions tested the following three briefs. In each, a request to move output slide 3 to slide 2 changed precisely that pair. The preview, source-format deck, NSA deck and uploaded ordinary two-slide template all kept the revised order. Every deck included one authored cover. Figures below count each original object once per brief. Each of its three exports passed the same comparison.

| Brief | Output | Verified content across the original slides | Geometric errors / warnings per version |
|---|---:|---|---:|
| English livestock stewardship | 5 slides from 4 source editions | 14 text shapes, 4 pictures and crops, 1 group, original notes on 2 pages | 1 / 6 |
| Chinese UK-VARSS 2022 veterinary sales and monitoring | 5 slides from 1 source edition | 21 text shapes, 4 pictures and crops, 4 groups, 1 editable chart and its original 1,536-byte OLE data container | 5 / 17 |
| Arabic One Health governance, reporting and awareness | 10 slides from 8 source editions | 23 text shapes, 32 pictures and crops, original notes on 2 pages | 2 / 9 |

The verifier opened each local publisher file after matching its SHA-256 to the ledger. It compared the original slide's text shapes, image byte digests and crop settings, editable table cells, chart XML, embedded workbook bytes, nested groups and existing notes with the exported slide. It also checked the new source ID, hash, page and publisher link in the notes. All three Arabic covers retained the authored text and right-to-left paragraph direction. The publisher's scientific slides retained their source language. [HTTP verifier](../scripts/exercise_native_teams_http.py)

All eight geometric errors across the three briefs also occurred under the same shape name and error code on the corresponding source slides. The checker flags shape bounds and overlaps, including original publisher artwork. Those pages still warrant visual inspection. A preliminary browser run also showed a generic picture symbol on an original-format slide. The final English browser sample rendered its publisher photograph and process diagram, and the Chinese sample rendered the UK sales figure. Desktop PowerPoint fidelity remains a separate check.

On the earlier build the Arabic ten-slide brief drew seven UK-VARSS pages headed *Sales of Antibiotics*. It covered One Health but missed governance, data collection and awareness. The planner had translated only two words, *use* and *antibiotics*. Adding the missing Arabic expressions and giving visibly supported, expressly requested topics a place in the plan recovered original evidence for all four subjects. The new slides include a governance working group, a farmer and veterinarian awareness study, and an explanation of how questionnaire designers aligned livestock survey tools. Eight distinct editions appear, with no slide headed *Sales of Antibiotics*. This tested prompt is a regression case. English livestock, Chinese UK-VARSS and plain Arabic UK sales controls kept their exact page order. Adding the Arabic adjective for veterinary to the UK sales question changed its final contextual page within the specified edition. Citation and selection remain subject to editorial judgement. [Independent retrieval holdout](RETRIEVAL_EXPERIMENTS.md) · [Curation evaluation](ORIGINAL_SLIDE_CURATION.md)

## Repeat the checks

The full-slide viewer displays one selected page. On the 4 December 2026 candidate, the archived UK-VARSS 2022 NSA export lost 196 CSS pixels below slide 3 at 1366 × 550 in the previous viewer. The corrected viewer fit the same page within both axes, including after rotating to 844 × 390. Edge 158 also displayed the corrected UK-VARSS output slide 5 (publisher page 18), a portrait custom slide and a 4:3 SVG slide with all four edges visible. The mobile check used Pixel 7 emulation.

The browser verifier now checks five viewport sizes, both drawers, arrow and page keys, the active slide number and the image aspect ratio for each design. It compares the bytes downloaded before and after restoring the original draft from the version selector. The native host retains the four most recently prepared draft snapshots in each session. Each handle resolves its PowerPoint and rendered pages together. Older saved export versions retain their existing download URLs. [Viewport measurements](../scripts/check_preview_viewports.cjs) · [Snapshot isolation and eviction test](../tests/test_preview_snapshots.py)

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
