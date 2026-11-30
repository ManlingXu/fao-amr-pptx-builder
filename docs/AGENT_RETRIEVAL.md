# Retrieval on the public AMR slide corpus

On 11 established development briefs, routing open searches through the top four presentations recovered 22 of 25 required evidence groups. The current lexical planner recovered 21. The extra group was the purpose of an Indian dairy outreach programme. All six full-corpus configurations returned four irrelevant clinical pages for the unrelated astronomy brief. An agent needs evidence to justify its answer or abstention even when the retriever returns candidates. [Per-case results](../examples/corpus_release/agent-retrieval.json)

## What was measured

The test ran against 4,621 verified original slides in 179 public source editions. Ten answerable briefs specify 25 evidence groups and allow 33 selected pages in total. A group counts once when at least one selected original page belongs to its acceptable set. One negative brief allows four pages and expects zero. An unlabelled selection can still have editorial value. Seven briefs specify eligible source editions. All methods honored them. The existing labels reflect one reviewer's preferences and previous development. The new integrated holdouts were excluded from this comparison. [Fixed briefs and acceptable pages](../examples/corpus_release/curation-briefs.json)

| Method | Groups / 25 | Complete briefs / 10 | Labelled selections / 37 | Pages on negative | Page-search calls |
|---|---:|---:|---:|---:|---:|
| Frozen planner at `9157558`, current index | 10 | 3 | 10 | 4 | 11 |
| Current lexical planner | 21 | 6 | 22 | 4 | 19 |
| Route open searches to top four editions | 22 | 7 | 23 | 4 | 19 |
| Boost matching adjacent pages | 20 | 5 | 23 | 4 | 19 |
| Decompose coordinated clauses and fuse ranks | 21 | 6 | 24 | 4 | 33 |
| Disable duplicate suppression and overlap penalties | 21 | 6 | 23 | 4 | 19 |

Page-search calls count invocations against the page index and exclude deck-title lookups. Each method uses the same original page budgets, explicit source restrictions, index and catalogue. Current variants retain the existing optional deck corroboration and audience handling. All newly run arms use the local lexical index. The earlier full-corpus evaluation of the corpus-trained latent semantic reranker recorded 21 groups and 23 labelled selections. Its lexical control matched all 37 selections in the new run. Timings in the JSON are sequential, warm-workstation observations. The new comparison made zero model calls. [Full-corpus semantic comparison](../examples/corpus_release/demo-retrieval.json) · [Experiment code](../scripts/compare_agent_retrieval.py)

## Where the methods changed the evidence

* **Hierarchy.** Limiting open searches to the top four deck matches recovered the missing purpose page for the Indian outreach brief. The current planner still missed the survey's value for decision-makers and the partner-responsibility group on both Uganda briefs. Earlier tests confined to 467 exportable slides found 20 groups with hard deck routing and 21 with the current planner. The additional eligible sources and different corroborating deck path in this test matter when interpreting the reversal. PageIndex constructs a document tree and lets an LLM search it. Our inexpensive hierarchy test used deck titles and original pages. It measures the local routing choice. [PageIndex](https://github.com/VectifyAI/PageIndex) · [Earlier eligible-only results](../examples/corpus_release/final-curation-comparison.json)

* **Neighbors.** Giving a retrieved page 15% of the strongest adjacent result's score within its edition and section lost the study-design group on the Indian education methods brief. It left the source's testing and analysis material. Explicitly needed predecessor slides already have a separate dependency check in the current planner. [Selection rules](../presentation_search/slide_curation.py)

* **Query decomposition and fusion.** The added queries split a coordinated topic at commas or “and,” reuse up to three words of shared context, and retain every original eligibility constraint. Up to three clause rankings join the whole-brief ranking using reciprocal rank fusion with a constant of 60. The extra 14 page searches yielded two additional labelled selections within already-covered groups. Azure's agentic retrieval uses a configurable planning layer, can decompose requests using an LLM and conversation history, reranks the subquery results, and can return sources and activity logs. The local test isolates deterministic splitting and rank fusion. [Microsoft agentic retrieval](https://learn.microsoft.com/en-us/azure/search/agentic-retrieval-overview) · [Cormack, Clarke and Büttcher on RRF](https://cormack.uwaterloo.ca/cormacksigir09-rrf.pdf)

* **Diversity and duplicates.** Removing duplicate suppression and the overlap penalty changed one open survey plan. A second labelled questionnaire-design slide occupied a slot previously given to a different edition. It added no new group. The existing comparison treats differing numeric strings or image hashes as reasons to preserve distinct pages. MMR provides a general relevance–novelty criterion. This particular ablation disabled the existing page-similarity rules and kept the planner's source and publisher diversity terms. [Carbonell and Goldstein on MMR](https://www.cs.cmu.edu/~jgc/publication/The_Use_MMR_Diversity_Based_LTMIR_1998.pdf) · [Current similarity rule](../presentation_search/slide_curation.py)

## What the image pilot can establish

Two of the twelve pilot slides, survey pages 15 and 17, appear in the existing relevance labels. They can support three of the 25 group instances across two briefs. The group labels are about survey benefits and recommendations. They do not ask about a visual feature, and the same underlying evidence is available as source text. These data cannot establish an improvement from visual retrieval. The training, stewardship and surveillance examples can instead test whether an agent inspects the right original image, distinguishes a native chart from a pictured one, and retains the cited page and caveats. A visual retrieval comparison needs independent image-dependent queries, distractors, and the same candidate pool in the image and text arms. [Pilot inventory and attribution](../examples/knowledge_cards/README.md)

ColPali embeds page images into multiple vectors and matches them to a query using late interaction. Its published ViDoRe results come from a different benchmark. No ColPali weights or external embedding services were used in this experiment. [Faysse et al., ColPali](https://arxiv.org/abs/2407.01449)

## Reproduce the comparison

From a checkout containing commit `9157558`, use the verified public-corpus release assembled for the native Teams engine. The report records the local database digest, catalogue digest and normalized label digest. A second run reproduced all 66 method–brief records with identical original locators, outcomes, aggregate counts and digests. Latency varies by host.

```sh
python -m scripts.compare_agent_retrieval --index path/to/release/search.sqlite --catalogue path/to/release/verified.csv --out agent-retrieval.json
```
