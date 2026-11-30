# Controlled Teams demonstration

This page records the preceding 473-exportable-page release. The integrated agent release includes three technical recoveries and a corrected corporate-signature review. [Current counts and architecture](INTEGRATED_TEAMS_AGENT.md)


The signed-in review candidate ranks every verified original slide when it builds a storyline. Each proposed page has a source title, edition SHA-256, original page number, and copying status. Presenters can see the evidence a brief calls for even when an original needs permission review or has an unsupported PowerPoint dependency. The public Render service was last verified on the Free Node runtime at commit `1342671da793`. Promotion is a separate operator decision. [Review PR](https://github.com/ManlingXu/fao-amr-pptx-builder/pull/13) · [Earlier hosting and template measurements](LEADERSHIP_READINESS.md)

## Inventory

| Verified measure | Original slides |
|---|---:|
| Searchable and available for storyline planning across 179 editions | 4,621 |
| Native single-slide assembly succeeds across 178 editions | 4,373 |
| Documented whole-slide permission under the configured demonstration scope | 544 |
| Both compatible and permitted for demonstration export, across 27 editions | 473 |
| Technically compatible and pending an applicable permission or page-exception review | 3,900 |
| Documented permission with a remaining technical blocker | 71 |

Of the 473 exportable pages, 429 have no curated editorial note. The preceding snapshot had 4,111 technically supported pages and 467 exportable pages. Six previously permitted pages became exportable. The other technical recoveries remain available for evidence planning and for copying once permission applies.

Among the 3,900 compatible slides held for the demonstration, 2,381 lack recorded terms, 1,206 carry purpose-limited terms, 148 require individual terms review, 139 grant reuse only of specified assets, and 26 carry a CC BY source grant with a page-specific exception or unresolved credit. These are mutually exclusive page counts for this release. Recording a valid scoped grant can change the demonstration count without changing the technical or search totals.

Among the 248 unsupported pages, 181 first encounter OLE dependencies, including 174 charts pointing to absent external workbooks. A chart cache cannot reconstruct the original workbook. Other first failures comprise 38 workbook dependencies, 17 external media or unsupported links, five comment graphs, four VML drawings, two macro-enabled or unsupported embedded workbook packages, and one missing package target. These are counts of distinct pages by first blocker. The per-page ledger preserves both copying and permission reasons.

A curated reading note is optional. Its presence does not confer permission, and its absence does not prevent native copying. The technical test exercises each slide's package dependency graph independently of its licence. A source reviewed for the internal demonstration can have a blank or nonstandard catalogue licence. Its granting authority, edition, covered pages, conditions and intended use belong in the operator's private permission register. No real private grants accompanied this snapshot. Five additional catalogue editions, representing 87 positions, lacked verifiable publisher bytes. [Release receipt](../examples/corpus_release/receipt.json) · [Public terms and reviewed publisher evidence](PUBLISHER_RIGHTS_REVIEW.md) · [Private register contract and example](SLIDE_REUSE_ELIGIBILITY.md)

## From a brief to editable slides

1. The Teams front door passes the signed-in session to the Python evidence service. Topic, audience, language, source edition and requested count guide search. SQLite FTS5 proposes candidates. A latent semantic model trained offline on the same pinned SQLite release reranks them. Unknown query terms fall back to lexical and concept matching. Training uses the public index at image build time. Serving requires no model key.
2. The planner ranks the complete index and returns the storyline with original locators, roles, reasons, dependencies and copy statuses. The presenter sees which pages can be exported and which need review. When a broad brief has eligible alternatives they are labelled. Explicitly pinned sources are enforced, including when a pin cannot be copied. A review-only storyline remains available when no matching slide can be copied.
3. For preview and export, the service opens the pinned PPTX, verifies its digest and original page, reads the actual source notices and checks the relevant permission again. It keeps native scientific slides in their source language. A generated cover and presenter commentary are identified separately. Original, NSA and custom templates use the same selected pages. The exported source report and notes retain original locators and credit. Template validation records source objects, chart/table data, images and notes. Desktop PowerPoint visual acceptance remains a separate check.
4. An operator can add a genuine whole-slide permission for a defined demonstration without rebuilding the search index. The evaluator binds it to the edition and original pages. Browser-supplied settings cannot grant permission. The controlled host requires authentication and session-private previews and downloads. A change to mounted evidence or permission files invalidates existing drafts and download URLs. The service cannot recall files already downloaded. [Native Teams entry point](../scripts/serve_studio.py) · [Page eligibility](../presentation_search/reuse_eligibility.py) · [Assembly and integrity checks](../presentation_search/native_slides.py)

## Native verification

Every one of the 262 recovered pages was written to a real PPTX and compared with the corresponding original. Across 64 editions the comparison matched 3,551 reachable package parts, including 92 charts with embedded workbooks, eight editable tables and 902 notes runs. It found no lost original navigation links in this recovered set. The proof covers editable package structure and object content. Pixel-level or desktop PowerPoint validation of every slide has not been performed. [Per-page comparison](../examples/corpus_release/controlled-copy-verification.json.gz) · [Verification method](NATIVE_DRAWING_READINESS.md)

## Selection benchmark

The same eleven frozen briefs, audience labels and page-level relevance judgements were used for both methods. On the full 4,621-page planning pool, the lexical baseline and learned reranker each covered 21 of 25 required evidence groups. The learned model selected 23 labelled relevant pages across the 37 returned positions, compared with 22 for the baseline. Median planning time on this workstation rose from 192 to 268 ms. The difference is one page on a small regression set. These measurements do not establish an improvement on other briefs or an independent multilingual quality rating. [Case-by-case results](../examples/corpus_release/demo-retrieval.json) · [Frozen cases](../examples/corpus_release/curation-briefs.json)

To reproduce the comparison, use the reviewed `search.sqlite`, `verified.csv` and `coverage.json`. Install NumPy on the build machine. The serving process uses the Python standard library for the semantic model.

```sh
python -m scripts.train_semantic_ranker "$RELEASE/search.sqlite" "$RELEASE/semantic.json"
python -m scripts.compare_leadership_curation --planning \
  --index "$RELEASE/search.sqlite" --semantic-model "$RELEASE/semantic.json" \
  --catalogue "$RELEASE/verified.csv" --coverage "$RELEASE/coverage.json" \
  --out demo-retrieval.json
```

## Teams and hosting acceptance

Five signed-in briefs produced all 28 requested slides across the five decks. Each brief was revised and exported with original, NSA and custom templates. All 15 exports passed native object and source checks. The layout checker flagged overlapping elements and objects outside the canvas. Comparing each output slide with the corresponding original found no additional flags in the 15 exports. The Arabic ten-slide case needed six permitted alternatives. The plan displayed those substitutions. An edition whose matching pages all required review retained its storyline and blocked native preview and export. A separate export verified all six newly permitted-and-compatible pages against the originals. [Acceptance receipt and file digests](../examples/corpus_release/controlled-teams-acceptance.json)

Three Edge sessions completed sign-in, discovery, preview, source inspection, template switching and downloads in English, Chinese and Arabic. Together they displayed 20 rendered pages, including the Arabic right-to-left cover. The browser exercises recorded zero JavaScript errors and zero external requests. These results cover the native Render application running on loopback. No production service was changed.

The Linux container rehearsal enforced a 512,000,000-byte memory cap and 0.1 CPU. The same container served Node, Python and LibreOffice. It reached readiness in 11.21 seconds, peaked at 394,981,376 bytes (377 MiB), and recorded no out-of-memory events. The first uncached rendered page took 15.1 seconds and an overlapping export succeeded. The runner fetched 178 of 179 publisher editions, yielding 4,600 rehearsal pages. The European Commission teaching deck was unavailable on that fresh fetch. The complete local release and local acceptance used all 179 checksum-verified editions. [Constrained hosting job](https://github.com/ManlingXu/fao-amr-pptx-builder/actions/runs/46526184155/job/142227713192)

## Operating the review candidate

Build the digest-verified native image with the three reviewed release inputs. The build trains the local model from the exact database in that image and removes the training dependencies. Serve the model using `PPT_STUDIO_SEMANTIC_MODEL`. For the controlled setting configure `PPT_STUDIO_USE_CONTEXT=fao-internal-noncommercial-demo`, supply a strong reviewer password through `PPT_STUDIO_USER_PASSWORD`, and mount any authorized decisions in a private file referenced by `PPT_STUDIO_DEMO_PERMISSIONS`. Use a reference safe to include in a reviewer's exported source report. Keep private permissions and publisher originals out of the web root, public repository and public image. The default unscoped configuration applies public reuse policy. [Image and staging proposal](../deploy/render/native-staging.example.yaml) · [Release, resource limits and rollback](LEADERSHIP_READINESS.md)

In a separate approved review service, verify anonymous denial, the indexed slide count, an unlicensed-but-authorized fixture, a real held source, a five-slide preview and template export. Roll back by restoring the previously reviewed image and its matching release inputs, ending active review sessions. Publishing on the current URL requires explicit release approval. A tenant-integrated Teams/Copilot pilot additionally needs organizational identity, file-level authorization and agreed ownership of source permissions. [Deployment handover](DEPLOYMENT.md)
