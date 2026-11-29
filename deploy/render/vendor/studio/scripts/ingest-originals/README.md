# Private PowerPoint image evidence

This offline importer supplements the slide text, speaker notes, charts and tables from the native PowerPoint extractor. It uses the catalog, originals and extracted page geometry supplied by the owner. Outputs retain each slide number, embedded image SHA-256, source part and PowerPoint crop.

Run with Python 3.11 or later, Pillow, Tesseract 5 with the required language files, and Inkscape for Windows metafiles and SVG. Both executables must be on the command search path. The Tesseract shared library must be discoverable. The default OCR language is English.

```sh
python extract_visuals.py \
  --catalog "$AMR_CATALOG" \
  --presentations "$AMR_PPT_DIRECTORY" \
  --extracted "$AMR_NATIVE_DIRECTORY" \
  --output "$AMR_PRIVATE_OUTPUT" \
  --reviewed "$AMR_PRIVATE_REVIEWS" \
  --exclusions "$AMR_PRIVATE_EXCLUSIONS" \
  --workers 4
```

Omit either optional file argument if the corresponding file is unavailable. Use `--cache` to reuse a private cache across runs. Use `--ocr-language` for a language model installed in this environment. An interrupted run resumes from committed batches in SQLite. The importer verifies the originals and fails on a source or owner-review mismatch.

| Input | Contents |
| --- | --- |
| Catalog | A JSON source array, optionally under `sources`, with `id`, `expectedSha256` or `sha256`, and optional `language`. |
| Presentations directory | One verified `<id>.pptx` per catalog source. |
| Native extraction directory | `public/locators.json` and `private/<id>.json.gz` emitted by the corresponding PowerPoint extractor. Each picture identifies its source part, SHA-256 and placement. Crops use signed left, top, right and bottom margins in hundred-thousandths. |
| Owner-reviewed figures | Optional JSON array. Each entry has `sourceId`, `p`, `sha256`, `kind` (`reviewed-chart`, `reviewed-table` or `reviewed-figure`), `summary`, `reviewBasis`, `sourceLanguage`, and `quantitiesVerified`. Structured tables also include `cells`. Reviewers may pin `sourceSha256`, `slidePartSha256`, and a specific `crop`. A review of an image placed with multiple different crops on the same page must specify its crop. |
| Owner exclusions | Optional JSON array with `sourceId`, `p`, `sha256` and `status` for a locally reviewed graphic, such as a photograph with personally identifiable content. |

The output file `ocr-pages.jsonl` contains one entry for every original slide with embedded pictures. Its `placements` list preserves the source order, including duplicate and hidden pictures. Automated OCR produces short text labels for retrieval and excludes numbers. Reviewed findings remain bound to the matching source image and slide. For an uncited value, the agent can examine the visible source crop and the chart's printed units. Blank or unreadable images retain a status.

`coverage.json` records the counts of unique pictures, distinct visible crops, placements, slides with usable image evidence, manually reviewed figures and reading statuses. Keep the outputs, SQLite cache, originals and review files in the owner's private data store. Only the Python source and these instructions belong in a source-code repository.
