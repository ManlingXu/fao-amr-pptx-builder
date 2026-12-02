# Hosted leadership evaluation

The controlled Teams demonstration uses a separate, authenticated Free Docker service. The public Node demonstration at `amr-studio-demo.onrender.com` still has its own code, configuration and release decision. The owner reserved four personal turns. Automated tests use separately signed operator sessions. The service reserves the worst-case cost before each model dispatch and retains that reservation if the provider returns no verifiable usage. [Technology choices](LEADERSHIP_PHASE_TECHNOLOGY.md) · [Deployment guide](DEPLOYMENT.md)

## What the index and visual records cover

The signed release covers 4,621 original pages from 179 verified files. Search and planning can use every indexed page. The native-copy probe supported 4,376 pages. Recorded permissions permit 530 pages for the controlled use. The intersection is 459 exportable originals from 26 editions. Among the technically compatible pages, 3,917 remain on a rights hold. Another 71 have appropriate permissions but the technical probe failed. There are also 87 historical locators outside the verified files. These counts describe the staged release, not inventory in a future tenant. [Release receipt](../examples/corpus_release/receipt.json)

The visual pilot comprises 50 English source slides in 14 editions. Each has a stable locator, objective source record and pinned rendering. Thirty-eight pages were new, with a total confirmed processing cost of USD 0.02448270. Thirty-seven returned schema-valid interpretations. One incomplete response carried verified usage but produced no annotation. The other 12 pages came from the earlier pilot, including six usable observations. A cold boot restores all 43 usable observations and the failed-attempt record without a model call. AI annotations can help find, sequence or inspect a slide. They do not establish numerical claims or confer reuse rights. [Pilot inventory](../examples/knowledge_cards/phase-cards.json) · [Settled observations](../examples/knowledge_cards/phase-settled-observations.json)

## How to read the measurements

Each holdout fixes the brief, language, audience, required publisher edition, required original pages and their positions before scoring. The grader downloads the actual presentation and compares its source report, notes and native objects with the local verified editions. An endpoint gets credit only when its required original survives into the verified artifact. The opening and closing positions are checked separately. A gap with genuinely unavailable evidence has its own test. Treatment verification requires model receipts and matching tool traces. An image pilot outside a brief's scope cannot demonstrate an effect from multimodal retrieval. [First holdout](../tests/fixtures/leadership_phase_holdout.json) · [Second holdout](../tests/fixtures/leadership_phase_holdout_2.json) · [Grader](../scripts/grade_leadership_phase.py)

| Hosted treatment | Initial evidence coverage | Second independent set |
|---|---:|---:|
| A. Deterministic | 2/8 | 1/8 |
| B. Previous hosted AI planner | 3/8 | 2/8 |
| C. GPT‑5.4 full, seeded candidates | 5/8 | 5/8 |
| D. GPT‑5.4 full, adaptive research | 0/8 | 3/8 |
| E. Adaptive research with visual cards enabled | 0/8 | 1/8 |

The first panel used `9b0ad58`. The second used `3d89c15`, which bound inspection arguments to issued source and question identifiers. Its D score includes one interrupted turn. For E, only one of four turns verified the card treatment. The resulting scores retain the full denominator so that missing, interrupted or unverified outputs do not inflate coverage. The first panel included one additional genuinely unsupported expenditure request. A produced a false positive, while B, C, D and E correctly flagged the gap.

On the identical Chinese and Arabic seeded prompts, with the same evidence release and planner, GPT‑5.4 full placed all four required endpoints correctly at USD 0.0391810 across the two briefs. GPT‑5.4 mini placed one correctly at USD 0.01046685. This small matched test supports using the full model for those requests. It does not establish a default for other audiences or languages.

The repaired adaptive planner retrieved both required Uganda project pages, bound both to original evidence and exported them in the requested order. A subsequent natural-language revision reversed the two pages correctly. The initial brief took 7.4 seconds for chat and USD 0.0246525 in model calls. The revision took 15.7 seconds and USD 0.0268575. Export time is additional. The correct result on this case does not resolve failures on the other briefs.

## Stronger model comparison and routing

The staging key returned HTTP 200 on the exact model metadata endpoints for GPT‑5.4 mini, nano and full, GPT‑5.5, GPT‑6.2 Sol and Astra, GPT‑4.1 mini and GPT‑5 mini. Responses with real billed function outputs independently confirmed inference for 5.4 mini/nano/full and 6.2 Sol. Astra was discovery-only. The phase did not use every discoverable model for generation.

GPT‑6.2 Sol with seeded candidates and two available model steps scored 7/8 ordered evidence endpoints on the first set and 8/8 on the independent second set. All eight scored exports retained the required source traceability checks. No wrong-edition page was exported in those eight turns. Spending was USD 0.083384 and USD 0.095706 respectively. On the second set, the model independently selected the outline search on all four turns, followed by slide selection or revision. The comparison used the same briefs and evidence releases as the other planners. The earlier seeded treatment allowed up to three steps. Seven of eight first-set endpoints met the threshold as a proportion, but one requested item was missing. The small multilingual sample cannot establish safety across the corpus.

The authenticated staging operator can select the measured profile using `POST /api/phase/select` with `{"profile":"leadership-review"}` after model discovery. It selects two-step Sol with seeded candidates. The adaptive variant remains available for targeted source exploration and explicit object-level inspection. The owner's separate four-turn grant retains its own mini-model and spending limits.

## Templates, language and review

Browser tests on staging previewed every page of a five-slide English deck and a ten-slide Arabic deck, inspected the source drawer and downloaded original, NSA and custom POTX versions. NSA and custom outputs had no out-of-canvas layout errors in these two cases. The original-format Arabic deck had two errors. The NSA and custom decks retained overlap warnings, four in English and nine in Arabic. The visual comparison shows template-derived paper, header, citation and footer around the editable publisher content. The chart and publisher branding remain visible. Framing can reduce the apparent size of dense source labels. Desktop PowerPoint and expert scientific review remain separate checks. Arabic cover text follows right-to-left reading order. Embedded publisher slides retain their original language. [Template verification](NATIVE_DRAWING_READINESS.md)

The visual review of actual exports found two editorial issues. A classroom page with three complete questions rendered clearly, but its preview navigation label used the first correct-answer line instead of the visible slide title. The original 2014–2021 UK sales chart retained all eight years, dual axes, original figure credit and editable series. Its secondary-axis title crowded the tick labels in the local raster. The sales example distinguishes the reporting period from the publisher’s copyright year. These checks cover selected samples.

On `22af0b6`, a five-slide education request in the Teams browser produced the requested cover and four originals with the Sol profile. A natural-language switch to NSA preserved source pages 2, 14, 13 and 16 and used zero model calls. The separate mini-model profile returned only one original for that five-slide brief. A ten-slide technical request restricted to UK-VARSS 2023 returned five originals and a cover in the Sol profile and disclosed the shortfall. In the zero-cost browser suite, a separate Chinese five-slide deck also passed complete preview, source drawer and original, NSA and custom export.

## Final browser acceptance on 3 December 2026

The measured Sol profile produced a five-slide education briefing in the Teams browser. Its two model-selected tools were `SearchOutlineTopics` and `SelectSlides`. Each of the four originals came from the requested 2026 awareness initiative. The unsupported expenditure holdout produced no slide, correctly identified the missing financial evidence and used two calls costing USD 0.020099. The medians for the two Sol panels were about 8.1 and 7.8 seconds per chat turn, excluding rendering and downloads. Across both panels 15 of 16 required endpoints were present in the correct positions. The 93.75% result clears the 85% evidence target for this sample.

A browser test on `e27da6f` exposed a source-scope error. A request to replace slide three with an original from the same initiative retained the rest of the sequence but selected an unrelated workshop. The fix at `fb85092` uses the replaced page's edition as the verified scope when a presenter refers back to the same initiative. In an ordinary authenticated Teams session, we restored the exact four source references from the Sol draft and submitted the original failing request through the browser. The original source pages changed from 2, 14, 13, 16 to 2, 3, 13, 16. The replacement is titled “Explain antibiotic resistance clearly”. The subsequent NSA switch retained these references. Both five-page downloads passed source, native object and preview checks, with zero layout flags. Neither edit invoked a model. Replaying a pinned source sequence recreates the cover, so the two files are suitable for comparing their source pages.

On the broader ten-slide request for One Health programme directors, Sol delivered a cover plus eight distinct originals from seven editions and disclosed the missing tenth slide. The browser displayed all nine pages. The exported content check verified 26 text objects, eight pictures and one grouped object. Two canvas-boundary errors and nine overlap warnings remain in the original-format deck. No test establishes that the corpus lacks sufficient eligible originals to complete this brief. This counts as an unmet product requirement pending editorial review and better coverage.

The owner review deployment `ff5eb40` packages and verifies the signed receipt chain inside its Docker image. It carries the closed cumulative ledger into a separately signed session. On the owner's Windows machine the leadership review launcher opens the hosted Teams application with the measured Sol profile. Opening the window submits zero model prompts. Replies are charged against the same USD 5 phase cap. Closing the review ends that grant. The existing four-turn personal trial has its own launcher and uses GPT‑5.4 mini. A live zero-cost check validated the deployed challenge against the local signed spending receipt, opened the Teams UI in an ordinary test browser and confirmed the staging API reported 4,621 planning candidates. Both owner grants remained unclaimed. A Free-service restart after a grant has been claimed can require a reconciled handover.

The final deployed image passed the same five-page replacement, template, full-preview and file-download check again. Both GitHub checks passed on deployed commit `ff5eb40e358453442286e7b1f31c90018ad41975`. The two public health endpoints returned HTTP 200 after testing. The production deployment stayed at its previously recorded commit. [Core workflow](https://github.com/ManlingXu/fao-amr-pptx-builder/actions/runs/46998312289) · [Native hosting rehearsal](https://github.com/ManlingXu/fao-amr-pptx-builder/actions/runs/46998312184)

Captured model-selected tool results identify all six runtime skills across multiple briefs. In the adaptive profile, presentation review also runs as part of the structured final selection. The review bundle includes actual per-call origins, inputs, selected page identifiers and results. Its browser scenarios identify the separately executed zero-model edits. [Runtime contracts](../presentation_search/planning_skills.py)

### Accounting at automated test closure

| Provider model | Dispatch attempts | Confirmed USD |
|---|---:|---:|
| GPT‑5.4 full | 79 | 0.67149100 |
| GPT‑5.4 mini | 28 | 0.09120255 |
| GPT‑5.4 nano, new visual cards | 38 | 0.02448270 |
| GPT‑6.2 Sol | 27 | 0.33725160 |
| **Total** | **172** | **1.12442785** |

Of those attempts, 167 completed successfully, one yielded a billed but unusable response and four returned HTTP 503 with no usage receipt. At the published rates the confirmed usage is USD 1.12442785. The four unresolved calls retain USD 1.69 in worst-case reservations. The maximum committed amount is USD 2.81442785, leaving USD 2.18557215 available for the owner's review. The previous two evaluation phases separately recorded USD 0.08477985 of metered usage. The reported USD 37.90 account balance is a single point in time. Reconciling an account debit also requires the account's billing transactions for the relevant UTC period and project. The signed ledger includes cache-write charges where applicable. [Closed settlement](../examples/corpus_release/staging-phase-owner-review-settlement.json) · [Billing comparison method](LEADERSHIP_PHASE_TECHNOLOGY.md)

## Prioritized acceptance backlog

| Priority | Work | Acceptance criterion |
|---|---|---|
| 1 | Broader multi-source decks and constrained revisions | On independent five- and ten-slide briefs, meet the count whenever distinct eligible originals exist. Preserve every unrequested page and its position on an explicit replacement. Document legitimate evidence or permission gaps. |
| 2 | Editorial and scientific review | A subject specialist checks claim, edition, reporting period, narrative purpose and audience suitability on the rendered files. Include dense charts and Arabic and Chinese decks. Verify native Office behavior, including the cover and custom templates. |
| 3 | Pilot coverage | Stratify the next image sample by language, visual type and independent retrieval need. Expand only if matched blind comparisons show better evidence selection per dollar. Retain digest-based caching. |
| 4 | Production controls | Resolve corpus and template authority, tenant licensing and identity. Verify persistent per-user budgets, a deploy-independent audit, access permissions and the rollback procedure on the approved infrastructure. |

## Release and rollback

Keep the candidate on the controlled staging URL and the production domain on its existing service until the owner approves a tested cutover. Release review requires at least 85% coverage where eligible sources exist, correct requested order, reviewed scientific evidence and acceptable visual fidelity. Sol cleared the numerical coverage gate on the two small panels. The broad ten-slide brief, chart readability, desktop PowerPoint behavior and expert scientific review remain open release gates.

Before any approved cutover, record the production service ID, branch, environment references, domain mapping and last successful deploy. On 3 December the public homepage and health endpoint both returned HTTP 200. The observed public deploy is `dep-dc6ktgu1egvs73ff8p7g` at `1342671da793a5d87496c1f45bb8286d12722c41`. Production uses Node and staging uses Docker. Merging the branch alone does not reproduce the authenticated native engine or its verified corpus. Approve an architecture for that public hostname, authenticated endpoints, durable usage accounting and release inputs before switching traffic. Keep anonymous paid access disabled. Verify the canonical URL, public library, login, zero-cost export, source links, full previews and budget gates after cutover. If a check fails, route the original domain to the preserved service or restore the recorded compatible deploy, then repeat those checks. No traffic switch or production rollback was executed in this phase.
