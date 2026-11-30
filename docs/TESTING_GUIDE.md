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
