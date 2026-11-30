# Native drawing support and rendering checks

## Classic slide comments, 1 December 2026

The controlled demonstration ledger at `fd9f778` identified five pages whose first native-copy failure was a comment relationship. The review matched each original to its catalogue SHA-256 and exported each page individually. Three exports retained a classic text comment, its timestamp, position, author and source index. The two clinical scenario pages also retained the source timezone annotation.

| Publisher original | Page | ZIP comparison |
|---|---:|---|
| Antimicrobial stewardship, everyone has a role | 3 | 9 reachable parts matched. |
| RCGP Clinical Scenario 8, Acute Rhinosinusitis | 3 | 10 reachable parts matched. |
| RCGP Clinical Scenario 8, Acute Rhinosinusitis | 5 | 10 reachable parts matched. |
| RCGP Back-up/Delayed Antibiotic Prescriptions | 12 | Held. The selected author has an account-presence extension. |
| RCGP Urinary Tract Infections, Applying Diagnostic Tools | 30 | Held. This page uses modern comments and a slide identifier anchor. |

Across the three exports, the selected comment bytes and author attributes matched the sources, with zero navigation omissions. Each author list included only the selected author. After the exporter added notes and saved through python-pptx, Studio verified the comment text, timestamp, author and anchor again. The baseline rights decision for all three was purpose-limited. This check covers package fidelity. Desktop display for these comments remains unverified.

When two source decks assign the same ID to different authors, the writer assigns a free ID and updates the affected comments. The canvas fitter preserves comment placement using PowerPoint’s eighth-point coordinate convention. Regression tests exercise author collisions, canvas resizing, changed text and authors, displaced anchors, missing authors, unsupported extensions and external dependencies. [Microsoft’s comment position implementation notes](https://learn.microsoft.com/en-us/openspecs/office_standards/ms-oi29500/34ada90e-9cb8-4efb-b20e-027eed8c75e3)

To repeat the five-source-page checks and the synthetic cases, set `NATIVE_TEST_ORIGINALS` to the digest-pinned originals directory and run `python -m pytest -q tests/test_native_comments.py`. The baseline controlled coverage JSON had SHA-256 `9149955c5b5d4639f132210f9d915fff22d3148b9564330844bbec3094f1dafa`.

## Controlled demonstration compatibility review, 1 December 2026

The previous release had 510 single-page copy failures. A new compatibility pass recovered 262 pages in 64 pinned editions. Each recovered page was exported on its own and compared against the original ZIP graph. All 262 comparisons passed, matching 3,551 reachable parts across the exports. The selected pages retained 92 native charts with 92 complete embedded workbooks, eight editable tables and 902 original speaker-note text runs. All 262 preserved their original navigation references. Desktop rendering and scientific review of this 262-page set remain separate checks.

| First failure in the 510-page baseline | Recovered pages | What the export preserves |
|---|---:|---|
| Linked image | 111 | An email content ID paired with the original embedded image on every referencing picture. |
| Chart workbook relationship | 81 | The original XLSX bytes, including supported chart sheets, drawing images, chart annotations, theme overrides and worksheet print setup. Four pages contain pivot tables and cached records whose source cells are in named worksheets inside the same workbook. |
| Macro-enabled content elsewhere in the source | 47 | The selected page has no reachable macro-enabled workbook. Output MIME declarations and files come solely from its selected graph. The two pages that need the macro workbook remain excluded. |
| Embedded 3D model | 18 | Local binary glTF geometry and offline textures, with their original placement, camera settings and fallback graphics. |
| HD Photo on a layout | 4 | The inherited JPEG XR edit layer and regular embedded picture. |
| Chart drawing extension | 1 | Original editable chart drawing and decorative metadata. Five other pages with previously unsupported chart shapes also need external chart workbooks. |

Of the 181 remaining OLE first failures, 174 are chart data relationships that resolve outside the source presentation. These comprise 127 file URIs, 36 scheme-less paths and 11 HTTPS references. None of the 174 chart owners has another embedded workbook. A chart cache exists in 171 cases. Seven other first failures involve an embedded bitmap OLE object (three pages), a think-cell object, an Acrobat object, a legacy Excel chart or a zero-byte unreferenced container. The last of these pages also depends on a separate legacy Excel OLE object.

To repeat the 262-page export comparison, supply the preceding release’s keyed crosswalk CSV and the directory of digest-matched originals. The audit compares source MIME types, relationship IDs, destinations and part bytes including master/layout inheritance. It allows only the standard remapping of master layout IDs and exclusion of relationships to unselected pages or layouts. The output lists any omitted navigation links for each selected page. Workbook payloads are compared as original binary packages. The regression fixtures also exercise linked-only images, foreign 3D resources and external pivot data sources.

```sh
python -m scripts.verify_native_recovery --originals originals --baseline copy-crosswalk-pages.csv --out copy-comparison.json --expected-recovered 262
NATIVE_TEST_ORIGINALS=originals python -m pytest -q tests/test_publisher_native_formats.py
```

| Verification file | SHA-256 |
|---|---|
| Previous 510-failure crosswalk CSV | `a9623653bc619592146802e2c8896379f812cfd8fd47e603999bf8edd17c21a8` |
| 262-page graph comparison JSON | `11bb04fde8a6133d8cb70aa9e95bb85464583572902b293f41860f8563145221` |

The print-data check follows the public header and private data lengths recorded in the source. The 3D validation accepts a version-2 binary container with one embedded buffer and the supported static material extension. [Microsoft DEVMODEW](https://learn.microsoft.com/en-us/windows/win32/api/wingdi/ns-wingdi-devmodew) · [Khronos glTF 2.0](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html)

## Earlier release

The original release identified 596 of 4,621 verified pages that the copier could not reproduce. These counts describe the first failing dependency. A page can contain several independent blockers.

| First failure in the original release | Pages | Handling |
|---|---:|---|
| OLE object | 166 | Ordinary OLE and external chart data remain excluded. An already-recognized empty source container retains its exact bytes. |
| Linked media, data or unsupported hyperlink | 128 | The copier requires a self-contained selected slide. |
| Chart user drawing | 76 | Recognized DrawingML chart annotations now retain their original XML, relationship IDs, labels and formatting. |
| Unsupported workbook dependency | 71 | A self-contained worksheet may contain its own drawing, chart, chart style and colors, or a supported document thumbnail. |
| Macro-enabled or active Office content | 49 | Retained as an exclusion. |
| HD Photo layer | 33 | The package retains the original JPEG XR edit layer and its normal PowerPoint fallback picture. |
| PowerPoint tags | 26 | Recognized bounded name/value tags retain their original slide relationships. |
| 3D model | 18 | Retained as an exclusion. |
| Custom XML | 17 | A selected-slide InkML drawing with self-contained pen strokes and local references is supported. Other custom XML remains excluded. |
| External data or embedded objects in workbook | 5 | Retained as an exclusion. |
| Comments | 5 | Retained as an exclusion. |
| Missing part or invalid internal target | 1 | Retained as an exclusion. |
| VML drawing | 1 | Retained as an exclusion. |

The release build runs the native copy against each original page and independently checks the page’s reuse terms. Support for one dependency does not by itself release a page.

## Release comparison

The final sweep covered the same 179 original editions and 4,621 source pages. Matching source ID, edition SHA-256 and original page number shows 86 new technically supported pages. Overall support increased from 4,025 to 4,111. Of the original 596 exclusions, 510 remain. Every previously supported page retained support. The machine-readable comparison groups each remaining page by its original and final first failing dependency. [Release crosswalk](../examples/corpus_release/native-copy-crosswalk.json)

| Original first failure | Originally blocked | Now supported | Now permitted for native reuse among recoveries |
|---|---:|---:|---:|
| JPEG XR edit layer | 33 | 29 | 1 |
| PowerPoint tags | 26 | 22 | 6 |
| Workbook dependency | 71 | 18 | 2 |
| Custom XML containing native ink | 17 | 13 | 13 |
| Chart annotation drawing | 76 | 4 | 1 |
| All other first failures | 373 | 0 | 0 |
| **Total** | **596** | **86** | **23** |

Jointly permitted and supported pages increased from 413 to 467. Restored copy support accounted for 23 pages and newly documented permission covered a further 31 already-supported pages. For example, 57 pages that formerly failed at a chart annotation still fail on an embedded workbook dependency.

## Publisher-to-export verification

Studio created the requested cover and the following six pages from SHA-verified, edition-matched publisher originals. The same selection went through original design, NSA, an uploaded 16:9 master-based design and an uploaded 4:3 painted example-slide design. All 24 structural comparisons passed. Each version had 43 measured source-object positions with zero deviation at six decimal places of canvas width or height. The machine-readable receipt records the input editions, output hashes and measurements. [Native format readiness receipt](../examples/corpus_release/native-format-readiness.json)

| Source | Page | Checked content |
|---|---:|---|
| UK-VARSS 2023 | 4 | Editable chart and byte-identical underlying XLSX, including its worksheet drawing and chart |
| UK-VARSS 2024 | 13 | Three native ink drawings, three groups, chart and original data container |
| ILRI, Antimicrobial use in smallholder livestock systems | 21 | Editable chart, its native annotation part and byte-identical underlying workbook |
| ILRI, Comparing the effectiveness of different approaches | 5 | Original JPEG XR picture edit layer and its regular picture |
| Frontiers in Public Health, figshare supplement 20077985 | 3 | Eleven pictures, two groups, native text and publisher TIFF credit |
| MedEdPORTAL 10726 | 8 | Published figure, native title and original slide tags |

The six source content regions and their corresponding exports had mean absolute RGB differences of 0.004 or less on a 0–255 scale in all four designs. The generated cover used the NSA cover artwork, the uploaded master footer or the example-slide layout, as requested. The QA report identifies the source-preserved content designs and the common-canvas adjustment for the smaller custom template. Raster comparison used the same offline renderer on both inputs. That renderer can omit unsupported WMF when importing a presentation. Structural verification separately checks original slide and image payloads.

Office encodes the UK-VARSS ink annotations as two alternate representations for different PowerPoint clients. A placement check detected a 12.5% slide-width displacement in the first mixed-canvas output even though its drawing bytes were intact. Canvas fitting now offsets the ink stroke and its fallback together. Final verification measures those anchors independently of renderer support.

## Windows desktop PowerPoint

All four seven-slide exports opened in the PowerPoint desktop editor without a repair prompt. The NSA cover showed its gradient and artwork. The 16:9 master-based cover and the 4:3 painted example cover retained their distinct footer designs. On the NSA export the native editor rendered the orange annotation around the chart bars on slide 4 and the ILRI and CGIAR TIFF credit on slide 6. The offline comparison renderer omitted the chart’s orange ellipse. The review package includes a desktop screenshot of each NSA slide and each custom cover for inspection.

### Final Teams downloads

| Check | Desktop result | Comparison and limits |
|---|---|---|
| Analyst survey illustration | The publisher’s original page 7 and final analyst output slide 3 both show the lower-right diagram and its corner credit. Both PPTX files contain the same EMF bytes. | The earlier workstation browser preview for that source page displayed an image placeholder. |
| Arabic NSA cover | PowerPoint displays the first title line starting at the right with **حوكمة** and ending at the left with **في**. Arabic letters join, the three lines share a right edge, and the next publisher slide retains its English text. | The corresponding final workstation preview places **حوكمة** at the left and **في** at the right, reversing the word sequence within the first line. The downloaded cover has native RTL and right alignment on both the title and audience paragraphs. The title contains Arabic words only, so this example does not test mixed-script order within one Arabic line. |
| Chinese NSA cover | The three-line title displays Chinese characters with the Latin and numeric sequence **UK-VARSS 2022** intact. | Both language covers use a small dark audience caption. It is difficult to read at 44% desktop editing zoom. |

## TIFF preview

PowerPoint downloads retain the original compressed TIFF, picture identity, crop and geometry. The LibreOffice preview renderer opens the native image directly. For a renderer that needs PNG, a temporary package points each original picture relationship at a PNG appearance. It copies shared media once, processes one image at a time, and removes the derivative after rendering. The decoder uses the first TIFF image. It preserves supported grayscale bit depths, alpha and embedded RGB profiles, and applies an embedded CMYK profile during RGB conversion. Other TIFF pixel modes require a native renderer. The preview cache includes the renderer and decoder version.

On the public figshare page, the earlier preview showed an image placeholder in place of publisher attribution. The corrected preview displayed the ILRI and CGIAR marks across a 167 × 80 pixel region, changing 13,355 luminance pixels. Synthetic coverage additionally verifies exact RGBA values and alpha, a shared cropped image, source bytes and cache refresh.

To reproduce a package comparison, run the verifier against the exported source report and a directory of digest-matched `<source_id>.pptx` originals.

```sh
python scripts/verify_native_export.py --originals originals --pptx brief.pptx --source-report source-report.json --out comparison.json
python -m pytest tests/test_native_drawing_parts.py tests/test_tiff_preview.py tests/test_assembly.py
```
