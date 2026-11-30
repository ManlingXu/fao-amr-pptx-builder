# Teams Mode corpus release candidate

This is the historical PR #12 baseline at `9157558`. The current consolidated candidate retains the same verified inventory and admits 467 native pages. Its current instructions, hosting evidence and promotion gates are in the [leadership readiness report](LEADERSHIP_READINESS.md). For the exact earlier 413-page decision file and receipt, use the [immutable baseline](https://github.com/ManlingXu/fao-amr-pptx-builder/tree/9157558ab32cc2ebb5bdd283a7bc2d5dc3c8f49e/examples/corpus_release).

## What is running

The public demonstration runs the Node service on the `render-leadership-demo` branch at `1342671`. Its packed library exposes 184 source records and 4,697 historical slide locators. The build attaches 65 editorial notes. Its live chat, browser assembly and historical source pack are separate from the native assembly path below. The Render service metadata confirmed one Free instance in Frankfurt with automatic deployments and PR previews off. A read-only health request returned OK. [Public demonstration](https://amr-studio-demo.onrender.com/) · [Deployment branch](https://github.com/ManlingXu/fao-amr-pptx-builder/tree/render-leadership-demo)

The review branch uses the **same Render Teams HTML, JavaScript, Node server and public library**. An opt-in same-origin adapter forwards the Teams session, preview, export and template routes to a loopback Python process. The library's public catalogue and connector endpoints continue to serve their own historical release. The native session exposes the larger searchable collection and uses local, deterministic planning. No model credentials are needed. [Render adapter](../deploy/render/native-teams.mjs) · [Teams host](../scripts/serve_studio.py) · [Copilot boundary](TEAMS_KNOWLEDGE_ARCHITECTURE.md)

## Inventory on 1 December 2026

| Stage | Documents | Slides |
|---|---:|---:|
| Current pinned catalogue with known ordinals | 184 | 4,708 |
| Historical packed records with slide locators | 183 | 4,697 |
| Currently acquired and SHA-256 verified original PPTX | 179 | 4,621 |
| Parsed and searchable through the local native Teams candidate | 179 | 4,621 |
| At least one slide passes the native package-copy probe | 176 | 4,025 |
| Eligible for whole-slide reuse under available terms and technical checks | 24 | 413 |
| PDF-only records in this release | 0 | 0 |
| Publisher refused the current download with HTTP 403 | 5 | 87 |

Five CABI nursing chapters account for all 87 missing historical slides. The present verification includes an 11-slide BSAC presentation missing from the historical pack. This explains the two different totals. Each unavailable chapter and ordinal appears in the coverage receipt. The downloadable files that did verify occupied 1,151,990,150 bytes, before cache duplication, indexes and previews. Acquisition retried the initial failures with normal system certificate validation. Every recovered edition matched the existing catalogue digest.

The final index contains 17,031 text objects, 6,670 images, 1,607 notes objects, 414 charts and 242 tables. These are counts of extracted objects, not a population-wide human assessment of their interpretation. Nested categories retain group and leaf labels. A large embedded picture can be identified by streaming its digest even when it exceeds the standalone asset export limit. Previews render selected, authorized decks on demand. The release does not distribute a public cache of 4,621 thumbnails.

For each known ordinal the compressed coverage manifest identifies its edition, current file availability, searchable status, editorial-note status, reuse decision, and all applicable exclusions. There are 2,836 pages with missing source terms, 1,013 with purpose-limited terms, 185 with individual terms and 168 with an asset-only grant. The release screen found no additional unresolved page-level rights exceptions in the 506 pages with a recorded whole-slide grant. Of the 413 eligible pages, 375 have no editorial note. Separately, 596 searchable pages failed the native copy test. Reasons overlap. A technically supported page can still need permissions. [Machine-readable receipt](../examples/corpus_release/receipt.json) · [Full per-page manifest, gzip JSON](../examples/corpus_release/coverage.json.gz)

## How selection and export work

In Teams, “Find original slides about veterinary surveillance” searches the entire normalized release, including pages held for permission or package compatibility. The reply returns publisher links, original page numbers and reuse status without replacing the current outline. “Create a five-slide presentation about veterinary surveillance” starts a reusable-slide plan. [Eligibility rules](SLIDE_REUSE_ELIGIBILITY.md)

1. A Teams user specifies a topic, count, audience and language. SQLite retrieves candidates across the verified editions. The planner uses document metadata, original page order, nearby slides, edition scope and duplication checks. Coverage records determine whether a candidate may enter a whole-slide plan. A request can also pin an exact source ID, edition SHA-256 and page.
2. The planner keeps publisher pages intact. A generated cover occupies a separate position in the requested count and has no scientific source. Review or revise the proposed deck in Teams. A restyle reuses the selected originals.
3. Before assembly, the service opens the pinned local file or fetches its registered publisher URL into a bounded cache and rechecks the digest. The package copier follows the original slide's supported relationships into an editable PPTX. Provenance travels with the page in speaker notes and a downloadable ledger. Original source language is preserved. Translation of a scientific slide would require a separately identified derivative.
4. The preview materializes a PPTX before template selection. Original design, the pinned NSA template, and an uploaded PPTX/POTX use the same selected pages. The template profiler distinguishes real layouts from patterns found only on ordinary example slides. Compatibility warnings and per-slide preservation details accompany the export. [Template behavior and limitations](TEMPLATE_ENGINEERING.md)

An editorial note, a verified edition, a machine transcription, a rights decision and a scientifically reviewed claim are independent records. The manifest includes 65 historically labelled editorial notes and zero supplied reviewer-attested scientific sign-offs. Source dates, charts and wording remain those of the cited edition. Coverage cannot establish the truth of every original assertion. Unavailable originals remain discoverable as historical citations in the existing public library. [Verification logic](../scripts/build_reuse_coverage.py) · [Retrieval evaluation](RETRIEVAL_EXPERIMENTS.md)

## Reproduce the release

Run from the root of this branch with Python 3.11+ and the project installed. These commands contact public publishers during acquisition. Later commands use local original files. The fetch CLI writes a receipt and returns a nonzero exit if any publisher fails. Review the receipt and continue with the verified subset.

```sh
python -m scripts.fetch_public_corpus --catalog examples/public_corpus/amr/catalog.csv --corpus-dir private/corpus
python -m scripts.build_corpus_release --corpus private/corpus --out private/release
python -m scripts.build_evidence_search_db build --manifest private/release/index.json --catalogue examples/public_corpus/amr/catalog.csv --out private/release/search.sqlite
python -m scripts.build_reuse_coverage --catalog examples/public_corpus/amr/catalog.csv --verified private/corpus/verified.csv --fetch-report private/corpus/report.json --index private/release/index.json --originals private/corpus/presentations --locators deploy/render/vendor/library/corpus/public-corpus.json.gz --notes deploy/render/vendor/studio/dist/evidence/notes.json --out private/release/coverage.json
python -m scripts.build_evidence_search_db measure --index private/release/search.sqlite
```

Keep the release outside version control. Re-running acquisition rechecks its cached bytes. Extraction keys include the source ID, edition digest, parameters and extraction revision. The publisher builds per-document shards and retries individual pages when necessary. SQLite publishes by replacement. Pin the catalogue, coverage and search database from the same run. Source editions, input hashes, technical details and rights reason codes are recorded per release. Publish a new data directory as a unit and restart the candidate; an active plan detects replacements and requires a fresh review.

## Run the actual website locally

Start the engine from the repository root in one shell. The public catalogue and cache settings are optional when every verified original is already present. The cache defaults to 384 MiB and retains in-use files during eviction. `PPT_STUDIO_NSA_TEMPLATE` should point to the exact pinned file prepared by the Render package. A separately provisioned LibreOffice Impress plus Poppler can provide server-rendered previews with `PPT_STUDIO_PREVIEW_RENDERER=libreoffice`. The user can also download the full editable preview. [NSA asset verification](../deploy/render/scripts/prepare-template.mjs)

```sh
export PPT_STUDIO_ENABLE_OPENAI=0
export PPT_STUDIO_REUSE_COVERAGE="$PWD/private/release/coverage.json"
export PPT_STUDIO_NSA_TEMPLATE="$PWD/deploy/render/vendor/studio/dist/templates/nsa.pptx"
export PPT_STUDIO_PUBLIC_CATALOGUE="$PWD/examples/public_corpus/amr/catalog.csv"
export PPT_STUDIO_ORIGINAL_CACHE="$PWD/private/cache"
python -m scripts.serve_studio --render-teams --port 17145 --evidence-catalogue private/corpus/verified.csv --originals-dir private/corpus/presentations --evidence-manifest private/release/search.sqlite
```

Start the Node front door in a second shell with Node 22 or 24, then open `http://127.0.0.1:17144/`. Substitute the path of a Python 3 interpreter in `PYTHON` if needed. On PowerShell set each environment variable with `$env:NAME='value'`.

```sh
cd deploy/render
export PORT=17144 PUBLIC_ORIGIN=http://127.0.0.1:17144 PPT_NATIVE_TEAMS_UPSTREAM=http://127.0.0.1:17145
npm ci
node build.mjs && node server.mjs
```

## Hosting and operating limits

With prebuilt assets and both processes freshly launched on loopback, the Node health check responded at 1.23 seconds and the first authenticated, offline full-index session at 3.66 seconds. Five on-demand original-design PNGs occupied 563,791 bytes. The five corresponding NSA preview PNGs occupied 1,072,505 bytes. Rendered cost varies with slide content, canvas, fonts and renderer. Cached previews are private to the session.

On the Windows verification machine, opening the full SQLite index used 10.51 ms. Across 24 queries, median search time was 150.64 ms and p95 was 219.76 ms. The Python process peaked at 48,439,296 bytes. In separate processes the JSON form took 10.22 seconds to open, peaked at 218,259,456 bytes and returned median/p95 times of 123.93/413.02 ms. Timing includes disk cache and load on this machine. The 14,241,792-byte SQLite build took 11.41 seconds. A real 20,199,647-byte Zenodo original took 31.27 seconds to acquire and verify on a cache miss, and 0.11 seconds on a repeat read including verification.

A five-slide request through the Node front door took 1.39 seconds to plan, 9.92 seconds to prepare its first editable preview and 8.56 seconds to export the pinned NSA variant on local originals. After these operations observed Node/Python process peak working sets were 145,850,368 and 189,456,384 bytes respectively. These peaks were sampled separately and exclude the preview-renderer subprocess. Neither these timings nor a database-open benchmark establish hosted capacity. See the acceptance record for renderer output and runtime caveats.

For an approved staging host, the optional Docker recipe builds the same website and Python engine in one service. Prepare a private directory containing only `search.sqlite`, `verified.csv` and `coverage.json`. Build from the repository root with Docker BuildKit and a local named context. The release files are in the private image and ready after a cold start. Configure an explicit review password via `PPT_STUDIO_USER_PASSWORD` or opt into anonymous offline guests via `PPT_STUDIO_PUBLIC_GUESTS=1`. The launcher drops model credentials and starts both processes. The public URL must match the build-time origin. The Docker packaging and LibreOffice rendering path require a staging smoke test; the local acceptance uses the real Node service, the Python sidecar and the workstation renderer. [Container](../deploy/render/Dockerfile.native) · [Launcher](../deploy/render/start-native.sh)

```sh
docker buildx build --load -f deploy/render/Dockerfile.native --build-context corpus=/absolute/path/to/three-release-files --build-arg REVIEW_ORIGIN=http://127.0.0.1:10000 -t amr-teams-review .
docker run --rm -p 127.0.0.1:10000:10000 amr-teams-review
```

The current Render Node-only deployment cannot gain this engine through a branch merge alone. The free instance loses runtime files on restart or idle spin-down and cannot attach a persistent disk. Store the prebuilt private index in the image, use a bounded ephemeral cache for public originals and purge generated session files. A licensed durable store could later reduce repeated publisher traffic. The first request after Render's idle spin-down typically waits around a minute. Candidate Linux RSS including the renderer, concurrent-session latency, real host cold start and eviction under pressure still need a separately approved staging release. [Render free service limits](https://render.com/docs/free)

## Follow-up and ownership

The browser and HTTP acceptance record covers English, Chinese and Arabic, source review, editable download, RTL and template switching. A separate mixed-aspect comparison reopens six publisher editions and verifies object data, notes and geometry. Both reports record residual rendering and retrieval limitations. [Teams acceptance](NATIVE_TEAMS_ACCEPTANCE.md) · [Native export comparison](NATIVE_EXPORT_ACCEPTANCE.md)

| Priority | Work | Acceptance criterion |
|---|---|---|
| P0 | Review reuse terms and specific technical exclusions with a source owner | Each changed decision names the source digest, original pages, allowed use, reviewer and reference. Previously denied pages stay blocked unless the decision changes. |
| P0 | Run the private candidate under the intended hosting limit | Measure cold startup, separate renderer peak, active sessions, publisher-cache miss and recovery after restart. Preview, revision, template switch and editable download pass through the same Teams URL. |
| P1 | Expand judgement of full-corpus search and curation | Independently label new multilingual briefs, wrong-sector and wrong-edition results, multi-deck storylines and unsupported requests. Compare methods against the frozen baseline. |
| P1 | Recover excluded native object types selectively | Reproduce an actual rejected original, preserve its editable graph and original notes, compare rendered output with the source, retain refusal for unsupported active or external dependencies. |
| P1 | Verify institutional-template and multilingual rendering | Open a five- and ten-slide mixed-canvas deck in Microsoft PowerPoint. Confirm chart values, image placement, grouped shapes, Arabic RTL covers, Chinese text and source attribution. |
| P2 | Pilot the tool boundary in an authorized tenant | Test Copilot orchestration against stable evidence and generation tools with per-user permission trimming, tenant security review and a named corpus/template approver. |

Corpus rights, label adjudication, NSA distribution, tenant licensing/authentication and production release authority need named organizational owners. Private SharePoint libraries, new infrastructure and paid model processing require separate authorization.
