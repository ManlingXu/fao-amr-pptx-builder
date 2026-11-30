# Original slide selection and sequencing

The native planner selects complete PPTX pages and returns their version-bound IDs, source digest, original ordinal, object matches, role, selection rationale and prerequisite page IDs. Native import and template adaptation consume that plan. Choosing source passages for explanatory notes is a separate operation. [Planner](../presentation_search/slide_curation.py)

The planner applies the caller's authorized source, publication-year and blocked-page constraints before candidate ranking. A request for the latest edition groups dated source IDs only when their publisher, declared series and stable identifier stem agree. An explicit source allowlist and date range restrict the available editions. Indexes can contain PDF pages for discovery. Native curation admits PPTX pages.

Topic matching uses lexical evidence and controlled multilingual aliases. The target audience and purpose give a small preference to candidates with matching source content. The planner considers native chart/table presence, visible text or image evidence, text density and reuse role. These are structural signals. Precise font size, overlapping labels and visibility after adapting to a template require a rendered slide check. Title-only pages backed by an original visual remain eligible when the topic matches.

Routine source covers, navigational pages, agendas, thanks and acknowledgements are filtered unless explicitly requested. The selection rule balances relevance, publisher variety and similarity between already selected findings. It uses original text, token shingles, numerical values and picture digests to suppress conservative near-duplicates. Different numeric observations or different visuals preserve separate candidates. This rule can miss paraphrases and slides whose duplicate finding uses different images. It is inspired by relevance/diversity reranking. [Carbonell and Goldstein, 1998](https://www.cs.cmu.edu/afs/cs/Web/People/jgc/publication/MMR_DiversityBased_Reranking_SIGIR_1998.pdf)

An explicit continuation marker or numbered continuation requires its previous original page in the same source edition and section. The planner follows a chain backwards and skips it when a required member is unavailable, blocked or too large for the available slide budget. It groups selected pages by edition, sequences groups by source-content role, and preserves the source authors' order within each edition. Unlabelled dependencies, cross-references to distant figures and prerequisite concepts without native cues need editorial review. A generic “continued” heading can also be overly restrictive. The planner leaves a shortfall when necessary.

## Recorded comparison on the public pilot

Seven fixed event briefs were written before running the comparison. Six are answerable and jointly specify 13 groups of acceptable original pages. Two require multiple publishers, one is a latest-edition brief, one asks for a historical comparison, one is Chinese and one requests an unavailable edition. The comparator takes the highest-ranked native pages under the same supplied source scope. Detailed selections, per-brief coverage, timings and exclusion counts are recorded. UK-VARSS 2022 page 5 is an out-of-pilot alternative for two groups. Each has other eligible targets. [Fixed briefs](../examples/evidence_pilot/curation-cases.json) · [Per-brief results](../examples/evidence_pilot/curation-results.json)

| Measure | Ranked pages | Whole-slide curation |
| --- | ---: | ---: |
| Required groups represented | 9/13 | 10/13 |
| Answerable briefs covering all required groups | 3/6 | 4/6 |
| Multi-publisher briefs reaching two publishers | 0/2 | 2/2 |
| Selected pages previously labelled routine | 2 | 0 |
| Wrong-edition pages in the latest-edition brief | 2 | 0 |
| Within-edition order inversions | 10 | 0 |
| Explicit-source violations | 0 | 0 |

The broad farm brief still covers only one of its three required groups. The scoped Chinese brief covers one of two with curation and two with raw ranking. This is an acceptance set. The initial curation run exposed a branded title-only cover, a navigational page and a near-duplicate differing by an appendix reference. The implementation gained regression tests and fixes for those structures before the final measurements. For an independent frozen retrieval comparison, see the earlier question holdout. [Retrieval holdout](RETRIEVAL_EXPERIMENTS.md)

The real pilot has no authored section labels. Four synthetic checks exercise an available predecessor, a missing predecessor, a section boundary and duplicate findings. The planner satisfies all four. Native creation of a slide still requires approval for the source, file-integrity and original relationship checks. [Structural tests](../tests/test_slide_curation.py)

Run the comparison from the repository root against the recorded 100-page phase-four index.

```powershell
python scripts/evaluate_slide_curation.py --index path/to/phase4-index.json --out curation-local.json
python -m pytest -q tests/test_slide_curation.py
```
