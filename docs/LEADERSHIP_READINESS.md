# Teams leadership release review

## Release decision

Draft #13 compares the consolidated candidate directly with the public demonstration branch. The candidate includes the handover from #10, evidence engine from #11 and native Teams assembly from #12. The public website runs the earlier Node-only application at `1342671da793`. No release, service change or paid model call formed part of verification. [Consolidated diff](https://github.com/ManlingXu/fao-amr-pptx-builder/pull/13) · [Public demonstration](https://amr-studio-demo.onrender.com/)

The measurements below describe the earlier 467-slide export baseline. The controlled demonstration update records the current selection pool, native compatibility, authorization and acceptance results. [Current controlled release](CONTROLLED_DEMONSTRATION.md)

## Leadership rehearsal baseline

| Verified capability | Result |
|---|---|
| Search | 179 pinned originals, 4,621 original pages. Five catalogued CABI editions representing 87 pages could not be verified and remain outside the index. The earlier public finder still serves 4,697 historical locators. |
| Whole-slide reuse | 467 pages in 27 editions, up from 413. Evidence of publisher permission unlocked 31 pages already supported by the copier. Native compatibility work unlocked another 23 previously permitted pages. 544 pages pass the rights screen and 4,111 pass native copying. |
| Selection | On eleven labelled requests, the new planner covered 21/25 required evidence groups versus 11/25 for the prior planner against the same 467-page release. Corpus-wide retrieval remains available when the brief lacks a strong report or audience cue. The four misses and method comparisons are in the curation report. |
| Teams workflows | Five real Edge sessions produced 28 selected output slides across English, Chinese and Arabic. Fifteen revised original/NSA/custom editable files passed source comparison. The ten-slide Arabic brief covers all four requested subjects. Reused scientific slides retain their original language. Generated covers use the requested language. The Teams interface language can differ from the presentation language. |
| Fidelity | A separate seven-slide exercise used the original design, NSA and two custom template structures. Six scientific pages per deck supplied the 24 source comparisons. All four seven-slide outputs opened in installed Microsoft PowerPoint without a repair prompt. Its native renderer displayed the original ILRI chart annotation and the corrected TIFF credit. The QA checks native graphics, independent geometry, workbook and source bytes, notes, ink, and the original TIFF. The same questionnaire EMF displays correctly in desktop PowerPoint and as a placeholder in the optional workstation renderer. Desktop PowerPoint displayed the Arabic cover in reading order and kept the Chinese cover’s UK-VARSS 2022 identifier intact. The optional workstation raster reverses Arabic words on a cover; its Teams preview now includes the cover title as selectable right-to-left text. |

The tests use development labels. An independent scientific reviewer has yet to judge claim selection, narrative and contextual accuracy for the leadership pilot. The receipt reports zero documented human scientific review pages. Publisher-specific teaching, noncommercial and asset-only permissions remain scoped to their stated use. [Per-edition rights evidence](PUBLISHER_RIGHTS_REVIEW.md) · [Native formats and comparison](NATIVE_DRAWING_READINESS.md) · [Ranking evaluation](LEADERSHIP_CURATION.md) · [Final end-to-end results and artifact hashes](../examples/corpus_release/final-teams-acceptance.json) · [Release receipt](../examples/corpus_release/receipt.json)

## Runtime and operations

The Node server serves Teams assets and the existing public library. A same-origin adapter forwards the Teams session contract to FastAPI on loopback. The Python engine warms a shared SQLite index, authorizes exact source editions and pages, retrieves originals into a checksum-verified cache, then composes the editable deck. LibreOffice Impress and Poppler render the same composed PPTX in the Linux image. Neither tool requires a model key. The front door probes the evidence engine for readiness without creating a session. A bounded worker serializes costly presentation and rendering operations across sessions. A second request can wait up to 45 seconds. Further requests receive a retryable 503.

Render lists one Free Node service in Frankfurt, with manual deployments, no PR previews, `deploy/render` as its root, `npm ci` at build time and `npm start` at launch. Free web instances have 512 MB and 0.1 CPU, sleep after inactivity, and lose runtime storage on restart. A Free private service is unavailable. The staging proposal uses a separate **publicly addressable, password-gated** Free web service with an approved private image. It shares the workspace's free hours and bandwidth. Access restrictions, an exact staging origin, registry access and an operator must be agreed before provisioning. [Render compute limits](https://render.com/docs/compute-plans) · [Free service behavior](https://render.com/docs/free) · [Image deployment](https://render.com/docs/deploying-an-image) · [Proposed configuration](../deploy/render/native-staging.example.yaml)

## What the Free-limit test established

The Linux container delivered the five-slide report and ten-slide Arabic briefing under a hard 512,000,000-byte memory cap, zero swap and a 10% single-CPU quota. The Ubuntu runner retrieved 178 of 179 pinned editions, giving it 4,600 pages. It could not fetch the Commission teaching deck. The workstation release verified all 179 editions and 4,621 pages. The Arabic scientific slide selection can therefore differ between these two tests. The final product examples use all 179.

| Measurement in the larger Linux rehearsal | Observed |
|---|---:|
| Cold readiness / readiness after recreation | 10.95 s / 6.46 s |
| Five-slide report planning, two sessions | 2.10 s / 1.40 s |
| First editable preview / first rendered page | 3.30 s / 18.20 s |
| Independent overlapping editable export | 21.70 s, HTTP 200 |
| Repeated rendered-page read | Below 0.01 s |
| Ten-slide Arabic plan / editable preview / NSA export | 8.30 s / 13.50 s / 24.01 s |
| Arabic first rendered page / each remaining page | 35.89 s / 1.30–3.30 s |
| Peak memory for the entire container, including the renderer | 401,629,184 bytes (402 MB), zero OOM events |
| Session workspace for two five-slide visitors before / after logout | 3,768 / 20 KiB |

LibreOffice converts the complete presentation to a session-private PDF once. Poppler rasterizes each requested page and caches it. The previous all-pages approach took 29.95 s to return the first five-slide image on a 177-edition rehearsal. Concurrent scheduling and publisher availability varied between runs. Waiting for the first image remains visible to a leadership audience. After a separate empty-cache restart, UK-VARSS planning fetched and verified the original in 4.29 s. Cache size grew from 4 to 3,788 KiB; the next original and NSA exports took 4.40 s and 8.60 s respectively. [Instrumented cache refill](https://github.com/ManlingXu/fao-amr-pptx-builder/actions/runs/46511493146/job/142175705489) Logout and restart checks rejected prior session credentials. Offline regressions cover publisher 403, temporary suppression of repeat failed requests, cache eviction, in-use files and recovery. No database or model key was supplied.

The full-corpus Windows job-object rehearsal configured the same numeric CPU and memory targets. Planning and editable preview succeeded. The workstation rasterizer returned HTTP 409 under pressure and the concurrent export returned a retryable HTTP 503. Windows reported 519,630,848 bytes peak job commit. The Linux container uses LibreOffice and passed the workload above. The workstation result and the two different remote corpus counts are reasons to verify the **exact private image on approved Render staging**. Local Edge also exercised the streamed Node assets and rendered the Chinese five-slide deck with zero JavaScript errors. [Measured runs and reproduction data](../examples/corpus_release/hosting-measurements.json) · [Large Linux rehearsal](https://github.com/ManlingXu/fao-amr-pptx-builder/actions/runs/46509779009/job/142169651630) · [One-edition reproduction](https://github.com/ManlingXu/fao-amr-pptx-builder/actions/runs/46509798502/job/142169718034)

## Exact image build for an approved origin

Run these commands from the repository root. Create a three-file directory from the private release and use the exact origin agreed with the staging operator. Docker verifies the digests against the committed receipt during a normal build. CI explicitly opts into a separate loopback-only rehearsal for publicly re-fetched inputs. The named context avoids sending the source archive, private templates or workspaces to the image builder.

```sh
python -m scripts.verify_native_release "$RELEASE_DIR"
docker buildx build --load -f deploy/render/Dockerfile.native \
  --build-context "corpus=$RELEASE_DIR" --build-arg "REVIEW_ORIGIN=$STAGING_ORIGIN" \
  -t amr-teams-review .
```

The staging example uses Render's prebuilt-image configuration and a credential scoped to the approved private registry. The Docker default starts a single Node/Python service. Sessions expire after four hours, logout reclaims session files, and the original cache evicts unleased editions. The configured cache allowance is a disk limit. A recreated Free instance starts with an empty cache. [Blueprint image and registry fields](https://render.com/docs/blueprint-spec#pulling-a-prebuilt-image)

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
