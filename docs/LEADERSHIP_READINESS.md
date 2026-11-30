# Teams leadership release review

## Release decision

Draft #13 compares the consolidated candidate directly with the public demonstration branch. The candidate includes the handover from #10, evidence engine from #11 and native Teams assembly from #12. The public website runs the earlier Node-only application at `1342671da793`. No release, service change or paid model call formed part of verification. [Consolidated diff](https://github.com/ManlingXu/fao-amr-pptx-builder/pull/13) · [Public demonstration](https://amr-studio-demo.onrender.com/)

## What is in the candidate

| Verified capability | Result |
|---|---|
| Search | 179 pinned originals, 4,621 original pages. Five catalogued CABI editions representing 87 pages could not be verified and remain outside the index. The earlier public finder still serves 4,697 historical locators. |
| Whole-slide reuse | 467 pages in 27 editions, up from 413. Evidence of publisher permission unlocked 31 pages already supported by the copier. Native compatibility work unlocked another 23 previously permitted pages. 544 pages pass the rights screen and 4,111 pass native copying. |
| Selection | On eleven labelled requests, the new planner covered 21/25 required evidence groups versus 11/25 for the prior planner against the same 467-page release. Corpus-wide retrieval remains available when the brief lacks a strong report or audience cue. The four misses and method comparisons are in the curation report. |
| Teams workflows | Five real Edge sessions produced 28 selected output slides across English, Chinese and Arabic. Fifteen revised original/NSA/custom editable files passed source comparison. The ten-slide Arabic brief covers all four requested subjects. Reused scientific slides retain their original language. Generated covers and interface text follow the requested language. |
| Fidelity | A separate seven-slide exercise used the original design, NSA and two custom template structures. Six scientific pages per deck supplied the 24 source comparisons. The QA checks native graphics, independent geometry, workbook and source bytes, notes, ink, and the original TIFF. One questionnaire-page EMF produced a placeholder in the workstation renderer. |

The tests use development labels. An independent scientific reviewer has yet to judge claim selection, narrative and contextual accuracy for the leadership pilot. The receipt reports zero documented human scientific review pages. Publisher-specific teaching, noncommercial and asset-only permissions remain scoped to their stated use. [Per-edition rights evidence](PUBLISHER_RIGHTS_REVIEW.md) · [Native formats and comparison](NATIVE_DRAWING_READINESS.md) · [Ranking evaluation](LEADERSHIP_CURATION.md) · [Final end-to-end results and artifact hashes](../examples/corpus_release/final-teams-acceptance.json) · [Release receipt](../examples/corpus_release/receipt.json)

## Runtime and operations

The Node server serves Teams assets and the existing public library. A same-origin adapter forwards the Teams session contract to FastAPI on loopback. The Python engine warms a shared SQLite index, authorizes exact source editions and pages, retrieves originals into a checksum-verified cache, then composes the editable deck. LibreOffice Impress and Poppler render the same composed PPTX in the Linux image. Neither tool requires a model key. The front door probes the evidence engine for readiness without creating a session. A bounded worker serializes costly presentation and rendering operations across sessions. A second request can wait up to 45 seconds. Further requests receive a retryable 503.

Render lists one Free Node service in Frankfurt, with manual deployments, no PR previews, `deploy/render` as its root, `npm ci` at build time and `npm start` at launch. Free web instances have 512 MB and 0.1 CPU, sleep after inactivity, and lose runtime storage on restart. A Free private service is unavailable. The staging proposal uses a separate **publicly addressable, password-gated** Free web service with an approved private image. It shares the workspace's free hours and bandwidth. Access restrictions, an exact staging origin, registry access and an operator must be agreed before provisioning. [Render compute limits](https://render.com/docs/compute-plans) · [Free service behavior](https://render.com/docs/free) · [Image deployment](https://render.com/docs/deploying-an-image) · [Proposed configuration](../deploy/render/native-staging.example.yaml)

## Pre-release and rollback

1. An authorized operator verifies the candidate commit and all three file digests from the receipt, then builds a private image from the reviewed checkout. Use an isolated named context containing only `search.sqlite`, `verified.csv` and `coverage.json`. Set `REVIEW_ORIGIN` to the exact authorized staging URL. Record the resulting immutable image digest, base image digest and dependencies. Keep originals, templates uploaded by users, session files and secrets out of the build context.
2. Run the container rehearsal at its declared CPU, memory and swap limits. Exercise the exact digest at the staging origin after a cold start, after idle spin-down, with live publisher failures and with two independent sessions. Check a real ten-slide preview, Arabic cover/notes, EMF rendering and a source-linked export before inviting leadership. A failed capacity or scientific gate keeps the live deployment at the recorded revision.
3. Record the existing service and deploy IDs, branch, runtime, region, canonical hostname, manual deployment setting, access owner and database configuration before any authorized promotion. Preserve the existing Node service and its ledger during staging. Changing the runtime or transferring the public hostname requires a separate cutover plan and approval. A code merge alone does not install the new runtime or private index.
4. For a staging failure, stop directing reviewers to the candidate and restore the previously approved immutable image if available. For a later approved cutover, restore traffic to the preserved original service or select its recorded successful Node deployment as appropriate to the approved topology. Verify the canonical URL, health check, Teams page, public library, login and no-key export. Capture the rollback timestamp and result. Legacy database or model tests require separately authorized credentials and budget. Session-local generated files are ephemeral; users should download reviewed versions.

## Next acceptance gates

| Order | Work | Acceptance |
|---|---|---|
| 1 | Rehearse the exact production-size private image on approved staging | Verified receipt, cold/warm measurements, two independent clients, ten-slide export, no killed process, bounded session/cache storage, and recovery after spin-down. Confirm reviewer access and free-hours availability. |
| 2 | Approve the scientific and visual result | Named reviewers inspect all five briefs, excluded claims and source ordinals, chart units, multilingual text and desktop PowerPoint appearance. Record edition-bound decisions and repeat a held-out labelled test. |
| 3 | Expand usable sources under documented terms | Resolve high-impact edition/page permissions and remaining native dependencies. Prove newly admitted pages preserve original graph and assets. Report additive eligibility and regressions on the same release inventory. |
| 4 | Evaluate a Copilot Studio tenant pilot | Agree authority, data sources and licensing. Exercise the documented tool contracts with file-level access trimming and synchronization against tenant-approved test data. |

The backend remains reusable through its evidence, curation, assembly, template and validation interfaces. Teams is the active user-facing workflow. Copilot orchestration and tenant authorization remain future integration work. [Integration architecture](TEAMS_KNOWLEDGE_ARCHITECTURE.md)
