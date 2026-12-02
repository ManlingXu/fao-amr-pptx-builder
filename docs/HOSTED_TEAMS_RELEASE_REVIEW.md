# Hosted Teams release review

**3 December 2026, Shanghai. Release decision: hold the production rollout.** The controlled staging service passed authenticated AI planning, editable export and version-specific template preview. Its Chinese and Arabic revisions missed the requested storyline order. Production remains on the existing public service. [Staging](https://amr-teams-controlled-staging-uq1u.onrender.com/) · [Production](https://amr-studio-demo.onrender.com/)

## What ran

Seven natural-language turns were submitted through the hosted Teams web UI on commit `a79843d`. They produced one ten-slide deck and six five-slide decks. Nine AI-assisted PowerPoints were checked against checksum-matched originals, including the NSA and uploaded custom variants of one Arabic revision. Verification compared the source page, edition hash, original text, pictures, charts and tables where present, and notes. Every draft contained distinct original page IDs. The source verifier does not establish that a page answers the brief.

The index exposed 4,621 planning candidates in 179 editions. Native copying passed technical checks for 4,376 pages. The controlled demonstration allowed whole-slide export of 459. Of the 4,162 outside that combined gate, 245 had technical holds and 3,917 were technically copyable with unresolved or restrictive permissions. Search and planning used the entire index.

| Hosted case | Evidence groups in offline export | Evidence groups in AI export | Outcome |
|---|---:|---:|---|
| English ethics, ministry leadership, 10 slides | 1/3 | 2/3 | Covered burden and access. Missed the community perspective. |
| Chinese partnership briefing, 5 slides | 1/3 | 2/3 | Covered coordination and partners. Missed the hub's focus. |
| Chinese revision | 1/3 | 2/3 | Requested opening and closing sequence failed. |
| Arabic stewardship briefing, hospital managers, 5 slides | 1/3 | 0/3 | Pages came from the requested edition. The selection missed the labelled evidence. |
| Arabic revision | 1/3 | 1/3 | Recovered the goals group. Missed the requested close. |

These are page-level matches to pre-existing independent labels. The offline comparison used the same briefs, audiences and counts with the native compilation setting. The AI UI used native hybrid mode. The UK surveillance brief and revision tested an unsupported 2035 total for a technical audience. Both flagged partial coverage. Their public warning was generic and did not identify the missing year and measure. In a separate zero-cost Arabic test, the targeted replacement changed only output slide 3. [Historical five-slide comparison](STAGING_ACCEPTANCE.md) · [Evaluation labels](../examples/corpus_release/integrated-holdouts.json)

## Model, source inspection and templates

All 15 model tool selections matched settled provider receipts. The model chose PlanPresentation four times, RevisePresentationPlan six times, GetDraftStatus twice and ReviewPresentation, GetSlideEvidence and SelectSlides once each. The revision to the surveillance brief inspected an original page with five text objects and an image. No visual annotation or specialist card was available for that page. Curation, review and inspection were exercised. The runtime seeded the search and supplied edition context. None of the recorded model calls independently selected SearchSlides or SearchOutlineTopics. Evidence-gap flags on the surveillance case did not generalize to all missed holdout topics.

The Arabic revision showed all five pages for each of the original, NSA and custom versions. Browser checks matched the loaded images to each new export ID. The cover adapted to the selected template. Four content pages retained the publisher's styling and source language. Arabic cover paragraphs retained RTL properties. Cover translation and a complete slide-by-slide translation are different user requirements. English ethics and UK surveillance exports retained publisher layout flags. The files require editorial inspection before leadership use.

## Spending and access

The additional text-only grant closed with 15 completed requests to `gpt-5.4-mini-2026-03-17`, 80,683 input tokens including 20,864 cached tokens, and 633 output tokens. Settled cost was **USD 0.04927755** of USD 0.50. The earlier evaluation settled **USD 0.03550230** on 23 requests. Combined measured evaluation cost was **USD 0.08477985**. Figures are provider-reported usage priced at the configured published rates. The runs used separate ledgers. The cost of personal use after the original offer closed cannot be reconstructed from a lost Free instance. The controlled operator-only budget, closed receipt, model traces, exports and comparisons are retained in the owner's local review package. [Model pricing](https://developers.openai.com/api/docs/models/gpt-5.4-mini)

Staging commit `b06c0d2` adds owner-initiated personal access recovery to the tested planner. The operator tested the new route through its unsigned challenge and compared the release and key pins. The acceptance tests never claimed the owner's offer or submitted a personal prompt. An owner who did not claim or use the earlier offer can start the local trial launcher when ready. It confirms prior non-use, signs for one boot, and opens a claim window. Personal sign-in starts up to four turns in 45 minutes against the initial ledger. Render Free can sleep and invalidate the session. A restore after a claimed grant requires reconciling its actual usage.

## Production change proposed for review

1. Keep the existing Render service and its public URL. Retain the current production commit `1342671` and deploy `dep-dc6ktgu1egvs73ff8p7g` as rollback references. The current public Node service and the staging Docker image have different runtimes.
2. Before scheduling a release, verify the population, edition and source page for each required topic. Run fresh independent Chinese and Arabic revisions. Require the requested first and last evidence groups, reporting any unavailable group by name. Inspect flagged original slides and mixed-script output in desktop PowerPoint. Confirm access-controlled rights, budget ownership and hosting approval.
3. Rehearse a trusted, authenticated route from the existing public service to the approved native engine in staging. Retain the public demonstration route by default. Test the original hostname, session isolation, authenticated preview and download, and denial of anonymous spending. The current native adapter expects a loopback upstream. A separate service requires an authenticated transport and a reviewed routing change. Provisioning and promotion require owner approval.
4. On approval, record the exact front-door and engine revisions, assets and configuration. Roll out the protected Teams route on the existing public hostname. If sign-in, source verification, download or cost controls fail, disable the new route, restore the previous production deploy if necessary, and verify the existing public demo and library. Keep the sealed corpus and matching engine image for recovery. No database migration or production mutation was performed in this review. [Deployment and recovery](DEPLOYMENT.md)
