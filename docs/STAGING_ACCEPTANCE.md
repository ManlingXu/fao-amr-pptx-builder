# Controlled Teams staging acceptance

The [December 3 hosted release review](HOSTED_TEAMS_RELEASE_REVIEW.md) records the subsequent independent acceptance budget, seven browser-submitted AI turns and production decision.

On 1 December 2026 the Frankfurt Free staging service served commit `34b8fc84a50559e5165ea58543a2b438d4b60481`, deploy `dep-dc71ait9el5s739v9keg`. An authenticated operator exercised model planning, natural-language revision, preview, template changes and editable downloads through the Teams front door. The production service remained at `1342671da793` with automatic deployment off. The candidate is available for a limited personal test. Two acceptance criteria remain open. [Staging](https://amr-teams-controlled-staging-uq1u.onrender.com/) · [Reviewed application commit](https://github.com/ManlingXu/fao-amr-pptx-builder/commit/34b8fc84a50559e5165ea58543a2b438d4b60481) · [Draft PR](https://github.com/ManlingXu/fao-amr-pptx-builder/pull/13)

## Results

The three held-out briefs each requested five slides and one revision. Six real model-assisted turns produced six editable presentations. All six met their slide count. All three revised decks opened in Chromium and rendered every page. The source verifier checked original edition hashes, page sequence, notes and editable content in PowerPoint exports and separately generated previews. Original and NSA versions retained the same scientific sequence. The ordinary participant browser test also uploaded a synthetic custom reference, previewed it and downloaded the restyled deck. Source-slide text stays in the publisher's language. Arabic covers had native RTL paragraph properties. Mixed-script reading order in desktop PowerPoint still needs review. [Holdouts](../examples/corpus_release/integrated-holdouts.json) · [Verification procedure](TESTING_GUIDE.md)

| Brief or revision | Offline groups | AI groups | Local offline planning | Hosted AI turn | New Responses calls |
|---|---:|---:|---:|---:|---:|
| English brief | 1/3 | 3/3 | 1.44 s | 8.59 s | 2 |
| English revision | 1/3 | 3/3 | 0.02 s | 2.14 s | 1 |
| Chinese brief | 1/3 | 2/3 | 0.92 s | 8.42 s | 2 |
| Chinese revision | 1/3 | 1/3 | 0.00 s | 3.19 s | 1 |
| Arabic brief | 1/3 | 1/3 | 0.88 s | 4.53 s | 1 |
| Arabic revision | 1/3 | 1/3 | 0.01 s | 2.02 s | 1 |

Each case has three independently labelled evidence groups. Editable-page coverage rose from 6/18 to 11/18. The English revision met its requested sequence. The Chinese revision missed the focus and partner groups. The Arabic revision missed the administration and implementation groups. The local offline measurement ran on a workstation. Hosted time includes the network and the Free service. The six cases support conclusions about these briefs only.

**The two failed criteria were revision order and 12 accepted visual annotations.** The visual pilot sent 12 images once. Six model annotations passed the application's additional validation. The first runner retained the failure status and usage for the others without their validation detail. All 12 have a separate, digest-bound visual inspection. Five of the six retained nano annotations suggested the same evidence-gap role, including pages that present clinical education and recommendations. Treat this field as an unreviewed suggestion. [Visual pilot](../examples/knowledge_cards/README.md)

Layout QA flagged off-canvas objects and overlaps on selected English and Chinese source pages. The original and NSA exports have identical finding codes and output positions on the revised decks. The Arabic revised deck had no layout flags. The repaired cover layout was checked across three languages and the original, NSA and custom designs. The QA file's draft-model flag describes prose adaptation. The planning trace and provider receipts identify the actual model-assisted page selections.

## Spend and access

The combined receipt records **USD 0.03550230 across 23 Responses requests**. Twelve nano vision calls cost USD 0.00975405. Eleven mini calls cost USD 0.02574825. The first pass settled 15 calls for USD 0.01357155. The continuation settled eight further planning calls, added zero vision calls, and restored six accepted observations. The ledger reconciled every attempt and showed no outstanding reservation. The figure is calculated from provider-reported token usage at the configured rates. Personal testing after the closing receipt draws on the remaining allowance. [Spend controls](../presentation_search/agent_provider.py) · [Signed continuation receipt](../examples/corpus_release/staging-continuation.json)

Anonymous chat, export, history and activation returned HTTP 401. Two concurrent ordinary participant sessions each saw the full inventory and received HTTP 403 for model access and operator activation. The continuation required both operator authentication and a signature for the current boot, session and settled receipt. One personal login can claim up to four reasoning turns for 45 minutes under the same aggregate USD 3 and 36-call limits. A Free-service restart ends the trial. The local operator retains the closing receipt and the controlled decks outside Git. [Operator instructions](DEPLOYMENT.md) · [Render Free instance behavior](https://render.com/docs/free)

## Coverage and recovery

Hosted sessions reported 4,621 indexed pages in 179 editions, 4,376 native-copyable pages and 459 permitted, copyable demonstration pages in 26 editions. Of the 245 technical holds, 181 have OLE object dependencies, 29 have external links, connections or attachments in chart workbooks, and 17 have linked media, external data or non-web link targets. The other 18 have less common relationship or format limitations. Another 3,917 technically copyable pages remain held from demonstration export under the applicable source decisions. [Receipt and reason counts](../examples/corpus_release/receipt.json) · [Permissions](PUBLISHER_RIGHTS_REVIEW.md)

Before enabling inference, the operator returned staging to its transfer service, verified that Teams session routes were unavailable, reuploaded the 8,951,774-byte sealed artifact, checked its digest and restored the native service. Two independent logins then reproduced the exact inventory and access gates. That exercised recovery from the retained release on staging. Free-instance telemetry during testing sampled about 289 MiB against a 512 MiB memory limit and CPU usage reaching the 0.15 CPU limit. Sampling can miss transient peaks. Both the Linux/Windows core CI workflow and constrained native-host rehearsal passed on the hosted commit. [Core CI](https://github.com/ManlingXu/fao-amr-pptx-builder/actions/runs/46545626151) · [Native hosting rehearsal](https://github.com/ManlingXu/fao-amr-pptx-builder/actions/runs/46545625926)

## Next development task

Prioritize multilingual revision planning. Preserve each requested topic and destination position through candidate selection. Identify coverage gaps before saving the changed sequence. Accept the change when a fresh, independently labelled Chinese and Arabic comparison verifies the requested opening and closing groups, retains the source IDs and preserves the successful English result. Exercise it with offline replay first. For future vision work, align provider and application constraints, retain a safe rejection category and preserve rejected observations for offline review before requesting another paid image run.
