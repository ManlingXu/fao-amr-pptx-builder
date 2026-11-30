# Slide evidence pilot

This directory contains a reproducible, offline evaluation of the Teams presentation backend. Start with the [two-page sample index](sample-index.json), the [edition and slide selection](selection.json) or the [per-question results and original-file checks](benchmark.json). The [Teams architecture](../../docs/TEAMS_KNOWLEDGE_ARCHITECTURE.md) describes how a future Copilot Studio agent could use these records.

## Corpus and selection

The [offline retrieval comparison](../../docs/RETRIEVAL_EXPERIMENTS.md) adds a frozen 22-question holdout and measures TF-IDF, local latent semantic indexing, reciprocal rank fusion and bounded query splitting against the service ranker.

The project's 28 November 2026 verification receipt records 184 catalogue entries, 183 verified PPTX files and 4,697 slides. One publisher download differed from its pinned checksum. For this pilot we reverified **nine original files containing 167 slides** and indexed **100** of those slides. The complete corpus has not been reverified in this run. [Catalogue](../public_corpus/amr/catalog.csv) · [Historical receipt](../../docs/studio/corpus-verification.json)

The nine editions cover policy and surveillance material from Italy, Spain, Sweden, Zambia, Ethiopia, Uganda and three UK-VARSS reporting years. They include English, Spanish and Swedish sources. Public availability, language, topic and comparable editions guided document selection. One additional French candidate could not be verified over TLS and was excluded. Within the selected decks, distribute the 100 positions round-robin in sorted source-ID order up to each deck's length, then take evenly spaced original slide ordinals including both endpoints. The checked-in selection pins the resulting ordinals and file hashes. This purposive sample is suitable for checking several extraction and ranking behaviors. It cannot estimate accuracy for the full collection, Arabic sources, PDFs or unseen questions.

## Reproduce from the repository root

Use Python 3.11 or 3.12 in a local virtual environment. The first command installs dependencies. The second downloads only the nine pinned public originals and reuses matching local files on subsequent runs. The remaining commands operate offline. No API key is required. Use a dedicated output directory because the fetcher updates its verification manifest to match the selected catalogue.

```shell
python -m pip install -e ".[test,evidence-pdf]"
python -m scripts.fetch_public_corpus --catalog examples/public_corpus/amr/catalog.csv --selection examples/evidence_pilot/selection.json --corpus-dir .local/evidence-pilot
python -m scripts.build_evidence_index --verified-csv .local/evidence-pilot/verified.csv --originals .local/evidence-pilot/presentations --selection examples/evidence_pilot/selection.json --cache .local/evidence-pilot/shards.sqlite --out .local/evidence-pilot/index.json
python -m scripts.evaluate_evidence_pilot --index .local/evidence-pilot/index.json --originals .local/evidence-pilot/presentations --questions docs/studio/evaluation-questions.csv --out .local/evidence-pilot/benchmark.json
python -m pytest tests/test_evidence_ingest.py tests/test_evidence_index_build.py tests/test_evidence_search.py tests/test_evidence_api.py tests/test_evidence_evaluation.py tests/test_public_corpus_fetch.py
```

The pilot expects nine matching SHA-256 digests. If a publisher replaces or removes a file, inspect the fetch receipt. An approved local copy of the pinned edition can be used. A new edition needs a new selection and benchmark. Keep originals, full indexes and local caches in the ignored `.local` directory. The public [sample](sample-index.json) contains the complete first page records of the UK-VARSS 2022 and 2024 sets. Contains public sector information licensed under the Open Government Licence v3.0, subject to the publishers' stated exceptions. Image entries identify source objects by digest and package part. See the [2022 publisher record](https://www.gov.uk/government/publications/veterinary-antimicrobial-resistance-and-sales-surveillance-2022), [2024 publisher record](https://www.gov.uk/government/publications/veterinary-antimicrobial-resistance-and-sales-surveillance-2024) and [licence](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/).

## What was compared

The independent reader opens the original PPTX packages with python-pptx and resolves the presentation's relationship order. Across all 100 selected pages **1,468 comparisons passed**. These include nine source hashes, all 100 original page parts, 381 native text objects, 198 embedded image placements and their file hashes, nine notes bodies, six tables and 41 comparable chart series. Counts include multiple checks on each object. **22 checks were skipped** – 18 series outside the oracle's named, single-level category comparison and four pictures without an embedded part. The audit exposed 19 values omitted by an earlier extractor on two UK slides. Regression coverage now exercises charts that share category labels within one plot. The audit verifies supported source structure. It does not assess rendering, rights clearance or the factual interpretation of charts.

The evaluation uses the repository's pre-existing 33-question bank and page labels. Fifteen positive questions had eligible original pages, two had partly supported requests, six were negative, and ten had no gold page in the pilot. Publication-year filtering admits only records with a known qualifying year. Positive macro recall compares retrieved pages with the eligible labelled pages for each question. A negative passes this retrieval check when search returns zero hits. [Question bank](../../docs/studio/evaluation-questions.csv)

| Positive questions, n = 15 | Plain term overlap | Weighted lexical and controlled concepts |
|---|---:|---:|
| Recall@1 | 0.167 | 0.500 |
| Recall@5 | 0.467 | 0.900 |
| Hit@5 | 0.467 | 0.933 |
| MRR@5 | 0.274 | 0.744 |
| Negative questions returning no hits, n = 6 | 3/6 | 5/6 |

One out-of-domain Spanish query still returned evidence candidates. Both partial cases found the supported component. A planning layer must still reject unsupported claims. Existing AMR vocabulary and evaluation prompts come from the same project. These figures describe a development benchmark. An independently labelled holdout is needed for a release decision.

## Use the evidence service

```python
from pathlib import Path
from presentation_search.evidence_search import EvidenceIndex

index = EvidenceIndex.from_manifest(Path("examples/evidence_pilot/sample-index.json"))
hit = index.search("UK-VARSS 2022", limit=1)["results"][0]
page = index.get_page(hit["page_id"])
print(page["source_id"], page["source_sha256"], page["page_number"])
```

For a configured local instance of the Python API, set `EVIDENCE_INDEX_PATH` to the index and use the existing authentication mechanism. `GET /api/v1/evidence/search?q=...` accepts optional source, format, object kind, language, minimum publication year and result limit. `GET /api/v1/evidence/pages/{page_id}` returns the source edition, original position and native objects. A search excerpt uses Unicode code-point offsets into the detail object's text. A hit may match only metadata. Verify the object's content before using it as evidence. The [two-action connector definition](../../integrations/copilot-studio/evidence-api-key.swagger.json) supplies parameter and error schemas. Exercise a public or single-audience manifest in development. Mixed private access needs file-level authorization across the workflow.

For permitted local use, `read_visual_asset(original_path, page, object_id)` in `presentation_search.evidence_ingest` returns the original embedded PPTX picture after rechecking the edition, source page, picture relationship and digest. It does not fetch external images. PDF extraction currently covers digital text objects and encoded image identities. PDF visual reconstruction, OCR, chart interpretation, semantic section assignment and records of verified factual claims remain future work.

## Local files and incremental processing

A local JSON manifest is an array of records such as `[{"source_id":"training-report","file":"reports/report.pdf","language":"en","issued":"2024","pages":[1,3]}]`. Supply the actual edition's `sha256` to pin input, and a credential-free public `source_uri` when appropriate. Omit `pages` for all pages. Source IDs survive moves within the configured originals root. A new file digest produces new evidence IDs.

```shell
python -m scripts.build_evidence_index --local-manifest .local/inputs.json --originals .local/originals --cache .local/shards.sqlite --out .local/index.json --max-new-sources 5
```

For a full **already verified** corpus, use its `--verified-csv` and `--originals` paths and omit `--selection`. Repeat the same command with a bounded `--max-new-sources` until the summary reports `published: true`. Each completed source is cached. The active index changes by atomic replacement only after every current source succeeds. An edition, page selection, metadata or extractor revision change requires a fresh shard. Removal from the manifest removes the pages from the next published snapshot. Use one writer per output and size the service against a full index before rollout. Old shards and backups require an operator retention policy, particularly before enabling private sources.

**Cost and deployment.** This pipeline has no model provider dependency. Obtain explicit approval before using the operator's OpenAI key, making a paid model call or running a corpus-wide model job. Preserve the public demonstration while evaluating this branch. Tenant import, private data, release and deployment each require their applicable approvals.
