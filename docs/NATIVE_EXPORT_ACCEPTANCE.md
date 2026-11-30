# Complete-slide export acceptance

The Studio HTTP API produced a seven-slide PowerPoint from six pinned public PPTX editions in the 4,621-page search release. The first page was the requested cover. The same six publisher pages appeared in the same order in the pre-template preview and in the original-design, NSA and uploaded-template exports.

| Output | Original | Page | Features checked |
|---:|---|---:|---|
| 2 | UK-VARSS 2024 | 1 | Editable table, original picture |
| 3 | ILRI, Antimicrobial use in smallholder livestock systems | 5 | Text and two photographs |
| 4 | ILRI, Efforts to reduce antimicrobial use in poultry | 3 | Seven groups, seven pictures, fourteen text objects |
| 5 | Frontiers in Public Health, figshare supplement 20077985 | 3 | Two groups, eleven pictures, seven text objects |
| 6 | UK-VARSS 2020 | 25 | Grouped chart, original data container, credits |
| 7 | UK-VARSS 2022 | 4 | Editable chart with three series, original data container |

An independent reader compared text, table contents, chart XML, image bytes, crops and nested geometry with the original editions. All 18 source-page comparisons passed, including 58 measured shape bounds in each deck. No shape differed from its intended centered position at six decimal places of canvas width or height. Two additional ILRI originals with substantive presenter notes preserved all 380 and 57 original non-padding characters respectively. All eight selected pages retained their edition digest and page identifier in the notes.

The two published charts carry cached data and an empty 1,536-byte original data container. The export preserved those bytes and reported the absence of an embedded workbook. A separate generated fixture with an actual XLSX workbook verified byte-identical workbook preservation. Package dependencies that the native copier cannot preserve are excluded from native reuse. The report retains the original SHA-256, page and permission basis.

### Rendering and templates

The publisher files use both 4:3 and 16:9 canvases. We rendered each original page directly and each exported page using the same offline renderer, then compared the corresponding source content rectangle. Across all three exports, five pages matched to 0.00 and one to 0.01 mean absolute RGB difference on a 0–255 scale, rounded to two decimals. The source and exported chart marks, legends and units remained visible in the side-by-side review. The renderer reported unsupported TIFF content during import. Its comparison covers what it renders. The package checks also compared original picture bytes independently.

The uploaded 4:3 template exercised the mixed-canvas fallback. The output enlarged the common canvas and retained the source objects at their authored physical size. This prevented observed paragraph reflow in grouped shapes under downsizing. The QA report records that adjustment and identifies the template design decision for each slide. Layout heuristics reported the same five out-of-canvas objects and fifteen overlap warnings in the six original and exported pages. They remain visible for editorial review.

### Reproducing an original-to-export check

Run the independent verifier against a trusted originals directory, the Studio export and its source ledger. The directory uses the catalogue convention of one file named `<source_id>.pptx` for each edition.

```sh
python scripts/verify_native_export.py --originals originals --pptx brief.pptx --source-report source-report.json --out comparison.json
```

The verifier exits nonzero on missing source features, lost notes or source references, mismatched source digests, or changed measured shape positions. Native route regressions also exercise original package paths with different extension case, missing release coverage, page-specific approval and denial, publisher notices on a slide master, source-order edits and explicit reconstruction.
