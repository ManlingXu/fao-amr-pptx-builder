# Testing guide

For the native candidate, run the [container resource rehearsal](../scripts/probe_teams_container.py), [curation benchmark](LEADERSHIP_CURATION.md) and [Teams acceptance](NATIVE_TEAMS_ACCEPTANCE.md). The [leadership report](LEADERSHIP_READINESS.md) distinguishes hosted, workstation and human review.

Use a local checkout or staging service. Start with no live model key and no production database connection. A passing result applies to the entry point, data and renderer exercised.

## Baseline verification

All rows dated 30 November 2026 refer to [1342671da793](https://github.com/ManlingXu/fao-amr-pptx-builder/commit/1342671da793a5d87496c1f45bb8286d12722c41).

| Scope | Observed result | Boundary |
|---|---|---|
| Vendored Node suite | Node 24.20.0, 11 test files, 42 tests, 33 passed, 9 skipped, 0 failed. Covers source scope, distinct originals, revisions, panel labels, verification/repair, browser logic and error replay. | Nine require the private original-page pack. Browser logic fixtures and the SQLite replay fixture do not exercise production PostgreSQL, paid inference or a complete browser session. |
| Hosted adapter with isolated dependencies | On loopback, `/` and `/library/` returned 200. `/studio` redirected to `/`. Two sibling evidence assets returned 200 and `/evidence/brief-request.mjs` returned 404 HTML. | Audit used the actual dispatcher and workers, public corpus plus curated overlay, with database and private build input isolated. [H1](KNOWN_ISSUES.md) |
| Public search → build → file | A Zambia query returned E002 and E005. The two-slide English PPTX contained editable title/body text, notes, and publisher/library relationships for original pages 5 and 9 in order. XML and ZIP checks passed. | Public OOXML exporter. This test did not invoke the hosted private agent or a Microsoft service. |
| Arabic public export | The same two IDs exported with locale `ar`. The Arabic summaries matched the curated entries and the corresponding slide paragraphs had `rtl="1"` and `algn="r"`. | Structural check. Preview, Office font shaping, notes, mixed script and custom template fidelity still need visual review. |
| Local Python baseline | [Earlier V2 CI run](https://github.com/ManlingXu/fao-amr-pptx-builder/actions/runs/45173582029) succeeded. The November 28 offline evaluation recorded 31/37 checks. | These counts describe the historical runs. The handover PR also passed the current Python 3.11 and 3.12 CI jobs and the Windows launcher job on its initial documentation commit. [Handover CI run](https://github.com/ManlingXu/fao-amr-pptx-builder/actions/runs/46426139032) [Verification](VERIFICATION.md) · [Evaluation](studio/EVALUATION.md) |

## Repeat the inexpensive checks

From the repository root, run the hosted logic tests with Node 24. They use Node's built-in test runner and do not require a live service, a model key or an `npm ci` installation.

```sh
node --test "deploy/render/vendor/studio/tests/*.test.mjs"
```

Record all skips. To exercise the full corpus cases, use an authorized local private package matching [pack metadata](../deploy/render/vendor/studio/src/originals/pack-meta.json) and set `PPT_PRIVATE_CORPUS_FILE` to its path. Keep the public-only result identifiable when publishing test evidence.

For the Python path use Python 3.11+ in a virtual environment. Install the repository test extra, then run `python -m pytest`. The [existing verification guide](VERIFICATION.md#reproduce) gives commands for assembly, template upload/replacement and revisioned storyline demos. Use the [local evaluation bank](studio/evaluation-questions.csv) when changing retrieval.

### Recount the packaged inventory

From the repository root, start `node` and paste the block below. It reads only tracked local files. Compare the verified source count and the number of distinct source/page pairs with the public coverage and private manifest. The overlay replaces or extends base checked records. Run it again whenever a corpus or registry changes.

```js
{
  const fs = require('node:fs');
  const { gunzipSync } = require('node:zlib');
  const dir = 'deploy/render/vendor/';
  const read = name => fs.readFileSync(dir + name);
  const index = JSON.parse(gunzipSync(read('library/corpus/public-corpus.json.gz')));
  const overlay = JSON.parse(read('studio/src/evidence/notes.json'));
  const pack = JSON.parse(read('studio/src/originals/pack-meta.json'));
  const key = page => page.sourceId + '#' + page.page;
  const locators = new Set(index.pages.map(key));
  const verified = new Set(index.sources.filter(s => s.status === 'verified').map(s => s.id));
  if (index.pages.some(p => !verified.has(p.sourceId)) || locators.size !== index.pages.length)
    throw Error('Duplicate locator or page from an unverified source');
  if (overlay.pages.some(p => !locators.has(key(p)))) throw Error('Unknown curated locator');
  const summaries = new Map(index.pages.filter(p => p.evidenceId && p.summary).map(p => [key(p), p]));
  for (const p of overlay.pages) summaries.set(key(p), p);
  console.table({
    catalogued: index.sources.length, verified: verified.size, originalPages: locators.size,
    checkedPages: summaries.size, checkedSources: new Set([...summaries.values()].map(p => p.sourceId)).size,
    privateManifestSources: pack.presentations, privateManifestPages: pack.pages
  });
}
```

## Acceptance through normal entry points

1. **Public export.** Against a locally running or authorized staging host, search `GET /api/v1/search?q=Zambia&scope=evidence&limit=5`. Submit the ordered checked IDs to `POST /api/v1/decks/build`, for example `{"pageIds":["E002","E005"],"theme":"teal","locale":"en"}`. Retrieve the returned download URL and inspect the actual file. Check for editable text, correct slide and original-page order, both notes parts, and external publisher and catalogue link targets. Repeat with locale `ar`. [Public route implementation](../deploy/render/vendor/library/tools/deck.mjs)
2. **Hosted fallback.** Use a fresh browser session with live mode unavailable, select offline mode and create a two-slide presentation. Verify that its required module returns JavaScript, then open preview, change design and download. Assert zero provider calls using a rejecting provider stub or request counter. Exercise the independent public-library route too.
3. **Revisions and provenance.** Compare a fresh retrieval prompt, a count-only follow-up, source substitution, language change and restyle. Preserve the active edition/order on edits, keep prior versions inspectable, confirm every primary/supporting page, and return a gap when evidence is insufficient.
4. **Template and Arabic acceptance.** Exercise briefing, NSA and a representative custom template. Open every slide in preview and desktop PowerPoint. Inspect Arabic/Latin labels, digits, units, punctuation, external links, notes, fonts and clipping. Compare the source report and slide count before and after restyling, accounting for optional cover/closing pages.
5. **Operational and tenant tests.** Use disposable PostgreSQL to test a repeated ID, concurrent requests, a provider failure, cooldown and restart. Use fake model successes/failures for cost tests. The [tenant acceptance checklist](ACCEPTANCE.md) requires actual identities, grants, attachments and delivery in an authorized tenant.

For a review, record the command or user route, application SHA, model mode, corpus digest, fixture, pass/fail/skip totals and remaining acceptance work. Link the evidence to the applicable issue and requirement.
## Native Teams evaluation runner

The offline baseline and the operator-run hosted comparison use three frozen briefs, one each in English, Chinese and Arabic. Each has one natural-language revision and three independently labelled evidence groups. The runner scores only pages in the editable selection. It records planned pages, missing evidence groups, the revised first and final groups, native object checks, styling, preview completeness and provider usage. The local baseline produced six editable five-slide decks. Each covered one of its three labelled groups. [Frozen prompts and labels](../examples/corpus_release/integrated-holdouts.json) · [Evaluation runner](../scripts/evaluate_native_agent.py)

Run the baseline with the mounted release directory and digest-pinned originals. The same output directory holds both sides of the comparison. The staging command requires the operator's approved HTTPS origin, participant password in `PPT_STUDIO_USER_PASSWORD` and separate evaluation credential in `PPT_AGENT_EVALUATION_TOKEN`. The client does not need an OpenAI key.

```sh
python -m scripts.evaluate_native_agent baseline --release RELEASE --originals ORIGINALS --out RESULTS
python -m scripts.evaluate_native_agent staging --url https://APPROVED-HOST --originals ORIGINALS --out RESULTS --browser
```

The hosted run pins the release receipt by canonical JSON digest before the first charged request. Twelve single-card requests and six approved planning turns share the server’s 36-call and USD 3 limits. On a completed run the client closes the grant and reports each acceptance criterion. Exit status 2 means the run completed and at least one criterion failed. The optional browser pass opens the already-evaluated history in Chromium, allows same-origin reads, and saves the rendered cover and a source-slide screenshot. Set `PLAYWRIGHT_CORE` and `CHROMIUM_EXECUTABLE` for installations outside the default locations.

A local journal records each charged request before dispatch. An uncertain response requires reconciliation against the server audit. The runner rejects automatic replay and a changed owner session. On Windows, the client checks current-user DPAPI encryption and decryption before login. An unavailable Windows profile or the explicit `--memory-session` option keeps the session cookie in memory. An independently supplied `PPT_EVAL_SESSION_COOKIE` can resume a clean checkpoint after matching the participant session. The operator credential and password stay out of artifacts. [Runner regression tests](../tests/test_evaluate_native_agent.py)

### Planning continuation

The original close recorded 12 image attempts, six retained annotations, and three rejected planning briefs. No revision reached the provider. The 15 attempts cost USD 0.01357155. The operator retired the personal grant with zero requests. The continuation requires this original results tree, its journal, `grant-settled.json`, the offline baseline, and the reviewed carry-in receipt. It writes its journal, exports and `results.json` under `RESULTS/planning-continuation/`. [Reviewed carry-in receipt](../examples/corpus_release/staging-continuation.json)

```sh
python -m scripts.evaluate_native_agent continuation --url https://APPROVED-HOST --originals ORIGINALS --out RESULTS --signer PRIVATE-KEY-PATH --memory-session --browser
```

Use the staging credentials described above. The operator signs one authenticated server boot with the single-use workstation key. The server receives the six pinned observations during activation. Each subsequent audit must reconcile the full original attempt prefix and cumulative USD 3 and 36-call limits. Only the six frozen planning messages can spend additional calls. A definitive planning or native-export failure closes the run and records the remaining phases as unattempted. An uncertain delivery leaves a checkpoint requiring operator reconciliation.

Each phase records its own offline evidence groups, the selected groups and native artifacts when available, and the incremental provider receipts. The closing report records production criteria and the server’s actual personal-trial offer separately. The personal handoff requires verified operations across all six planning turns and a remaining server allowance. Editorial scores and the six missing original annotations remain visible even when the finite personal trial is available. [Continuation regression tests](../tests/test_planning_continuation.py)

### Planning and visual-card phase

The controlled Render staging host accepts one separately signed USD 5 grant. The public verifier is packaged with the release. Its challenge binds the Teams session, server boot, corpus receipt, reviewed card manifest, model snapshots, prices and limits. The operator keeps the private key and its single-use issuance marker outside the checkout. Use `python -m scripts.phase_grant init --key PATH` for initialization and `python -m scripts.phase_grant sign --key PATH` with the challenge JSON on standard input. [Signed grant](../scripts/phase_grant.py)

All controls use POST under `/api/phase/` with the signed Teams participant session cookie and `X-AMR-Evaluation` header. After `challenge` and `activate`, send an empty JSON object to `models`. The server retrieves metadata for each allowlisted snapshot using its existing API credential. A positive match enables that snapshot for the current boot. Send `select` a model, a `planningVariant` of `seeded` or `agentic`, and a boolean `useVisualCards`. The choice applies to the regular Teams chat. Reset rotates the cookie and starts a fresh chat using the same signed grant.

Before each batch, send `estimate` the snapshot, number of calls, and `kind` of `text` or `image`. It returns an upper bound and the remaining allowance. Each provider attempt reserves against the shared ledger before network I/O. Submit one approved PNG at a time to `card`, with its `sourceId`, edition `sha256`, `originalSlide` and `pngBase64`. The grant allows 50 image attempts and 240 total attempts. Read `audit` for response IDs, usage, cached tokens, settled cost and outstanding reserves. An uncertain provider attempt retains its reserve and cannot be dispatched a second time with the same fingerprint. Close the grant after collecting results. [Meter, rates and source URLs](../presentation_search/phase_evaluation.py) · [Offline route and accounting tests](../tests/test_phase_evaluation.py)

For automated Teams chat submissions, supply a stable `requestId` in the ordinary chat JSON. A duplicate with the same draft, planner selection and body recovers the original completed reply. An interrupted or changed submission under the same ID returns HTTP 409 for operator reconciliation.

## 7 December 2026 public-site and publisher check

The public gateway and engine reported live application revision `8e508bf`. The branch under test was `4874c90`. The public home page, readiness check, both UK-VARSS source pages and the 2025 original-figure links for pp. 3–4 responded successfully. The figure links returned PNG bytes. Only public GET requests were made on the demo. Export checks below ran locally with the public reuse decisions, offline planning and no OpenAI key.

The original request `Create a briefing from the UK-VARSS report for "2025"` failed to restrict the search to that edition. Quoting the year immediately after the word “report” could also make the planner interpret it as an unknown title. Three regression cases failed at the base revision. The edition parser now recognizes those forms, while a question about sales in a year can still search across editions. The regression uses a two-edition corpus and includes an unavailable edition, English, Chinese and Arabic. Run `pytest tests/test_adaptive_native_planner.py -k 'when_quoted or observation_year'`.

| Local replay using pinned VMD originals | Original PPT positions, in order | Checks after export |
|---|---|---|
| UK-VARSS 2022, five slides | 3, 4, 10, 18 after the generated cover | Original, NSA and uploaded custom designs retained page order, edition digest and page IDs. Original p. 4 retained the chart series values and identical embedded workbook bytes. |
| UK-VARSS 2025, five slides | 3, 6, 7, 9 after the cover | All three designs retained the exact five-slide count, original p. 3 picture bytes and source identities. |
| UK-VARSS 2025, ten slides | 3, 6, 7, 8, 9, 10, 12, 13, 15 after the cover | All three designs retained the ten-slide count, distinct original pages, original p. 3 picture bytes and source identities. |

For each case, the HTTP host returned the complete preview PPTX before template selection. Each exported PPTX was reopened. The NSA deck measured 12,192,000 × 6,858,000 EMU. The tests used explicit selections to isolate preview and export from semantic ranking. The focused run passed 126 Python and 21 Node tests. Browser rendering on physical devices and live model selection were outside this run.

### Source watch

| Publisher, edition and source | Page or asset | Reuse decision for this review |
|---|---|---|
| [VMD, UK-VARSS 2025](https://www.gov.uk/government/publications/veterinary-antimicrobial-resistance-and-sales-surveillance-2025), released 17 Nov 2026 | 16-slide PPTX. Original p. 3 contains sales graphics and cites report p. 9. Original p. 4 contains the priority-antibiotic sales chart and cites report Fig. 1.4, p. 22. | Download matched the existing catalogue SHA-256 `57f85dc063c9ee71f850a1108ed19bcc691475ade9684983c881844abd56a6ea`. OGL v3 subject to exceptions. The existing public decisions permit p. 3. Pp. 4–5 fail the native copier’s workbook external-link/connection/attachment check. P. 4 remains viewable via the existing source-page PNG. |
| [VMD, UK-VARSS 2022](https://www.gov.uk/government/publications/veterinary-antimicrobial-resistance-and-sales-surveillance-2022), comparison edition | 19-slide PPTX. Original p. 4 cites report Fig. 1.4, p. 17. | The original matched catalogue SHA-256 `f14249d2bad163d07958591ab7f835a6876283fbd88f23db7da28c9b47b1c040`. Its p. 4 editable chart passed under the existing OGL v3 decision. |
| [WHA79(19), Global action plan on antimicrobial resistance 2026–2036](https://apps.who.int/gb/ebwha/pdf_files/WHA79/A79_%2819%29-en.pdf), adopted 23 May 2026 | Decision p. 1 gives the adoption and reporting timetable. | Text citation candidate. No chart on the decision page. No page-export permission added. |
| [Quadripartite, World AMR Awareness Week 2026 campaign guide](https://www.who.int/publications/m/item/world-amr-awareness-week-2026---campaign-guide), 9 Oct 2026 | Eight-page outreach manual. Publisher identifies multilingual campaign resources and actions for stakeholders. | Publisher lists WHO copyright. Asset-specific page numbers, artwork credits and reuse terms await review. Link only. |
| [FAO elearning Academy, Raising awareness on the responsible use of antibiotics in livestock](https://elearning.fao.org/course/view.php?id=1131&lang=en), course 1131 | Training for livestock farmers and processors. Web course with no stable slide numbers or edition date established on its public description. | Training link only. Original figure permissions and a downloadable edition remain unverified. |
