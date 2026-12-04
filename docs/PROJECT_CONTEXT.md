# Project context

Since 4 December 2026, the original public Render hostname serves the authenticated Teams experience through a gateway to the reviewed Docker engine. The November audit below describes the historical application. [Current public deployment, acceptance and rollback](PUBLIC_LEADERSHIP_RELEASE.md)

The AMR PowerPoint Builder helps a presenter turn a public antimicrobial resistance source into a briefing whose claims can be checked slide by slide. The audience for the current Render prototype is a demonstration audience. A future FAO Teams and Copilot Studio pilot is a product objective. No institutional production approval, tenant permissions, licences or formal corpus/template approvers have been established in this handover. [Provisional decisions and open questions](DECISIONS.md)

## Where to start

| If you need to… | Start here |
|---|---|
| Understand intended behavior and its evidence status | [Product requirements](PRODUCT_REQUIREMENTS.md) |
| Find the runtime, state, index or exporter that owns a behavior | [Architecture](ARCHITECTURE.md) |
| Understand how an older requirement or count arose | [Development history](DEVELOPMENT_HISTORY.md) |
| Reproduce a defect or select the next task | [Known issues](KNOWN_ISSUES.md) and [roadmap](ROADMAP.md) |
| Check a change or compare verification records | [Testing guide](TESTING_GUIDE.md) |
| Operate the demonstration or prepare a staging rehearsal | [Deployment](DEPLOYMENT.md) |
| Contribute, or prepare Microsoft tenant work | [Agent instructions](../AGENTS.md) and [CSI handoff](CSI_HANDOFF_EN.md) |

## Inventory at the audited release

Counted on 30 November 2026 at [1342671da793](https://github.com/ManlingXu/fao-amr-pptx-builder/commit/1342671da793a5d87496c1f45bb8286d12722c41), also the commit reported live by Render at the check. Counts refer to the packaged snapshot. Recount after an ingest or overlay change. [Inventory verification procedure](TESTING_GUIDE.md#recount-the-packaged-inventory)

| Layer | Count | Meaning |
|---|---:|---|
| Public source catalogue | 184 entries | One BSAC file was excluded in the recorded download run after its digest changed. |
| Verified sources with page locators | 183 presentations, 4,697 unique original slide positions | Recounted from the committed public bundle. Each location identifies a source slide. The next row gives the subset with reviewed factual summaries. |
| Public checked summaries | 65 pages in 14 presentations | The base index has 40 checked pages. The curated overlay includes those records and brings the merged total to 65. All 65 have an Arabic summary entry. |
| Discovery descriptions | 183 reading-note files | Page descriptions and labels help find candidate slides. Claim verification uses checked summaries or evidence fields from a verified original. |
| Private original-page pack | 4,381 substantive pages, 351 native-chart pages, 214 native-table pages, 1,596 notes pages, 13 reviewed visual pages | Counts declared by the pinned pack manifest. The categories can overlap. Private bytes were unavailable for an independent recount. |
| Reusable publisher images | 25 figures in 5 presentations | Entries in the figure catalogue carry credit and licence metadata. A specific reviewed image is the unit of reuse. |

[Public index](../deploy/render/vendor/library/corpus/public-corpus.json.gz) · [Curated overlay](../deploy/render/vendor/studio/src/evidence/notes.json) · [Figure registry](../deploy/render/vendor/studio/dist/figures/catalog.json) · [Private pack metadata](../deploy/render/vendor/studio/src/originals/pack-meta.json) · [Historical file verification](studio/corpus-verification.json)

## Maintaining the baseline

Use the requirements matrix for capability status, the issue register for reproducible gaps and the roadmap for proposed work. Keep measurements with their commit, data edition, environment and test boundary. A historical local test or a working model stub cannot establish a live tenant outcome. Update this inventory together with its manifests when the corpus changes.
