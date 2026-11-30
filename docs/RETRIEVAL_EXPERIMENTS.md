# Offline retrieval comparison

On the 100-page public pilot, a local TF-IDF index retrieved all required pages for 14 of 16 answerable briefs. The service ranker retrieved all required pages for 13. Both found at least one required page for 15 briefs. Each method returned candidates for four of six unsupported questions, including all three plausible AMR requests for missing evidence. Search and evidence sufficiency need separate evaluation before using retrieved material in an answer or slide. [Frozen questions](../examples/evidence_pilot/holdout-v1.json) · [Per-case results and measurements](../examples/evidence_pilot/holdout-results.json)

## Which pages were judged

A single author selected page targets from the extracted public source material and wrote 22 new prompts before running or comparing the five systems. The targets cover governance, publication context, survey reporting, animal-use reporting and veterinary sales. The set contains 14 single-page questions, two questions requiring pages from different sources, and six questions with no known answer in this pilot. Language counts are 13 English, three Spanish, three Chinese, two French and one Swedish. Each target includes a source ID, an original one-based page number and a short text witness.

The evaluator verified all 18 witnesses against the indexed objects. The 15 distinct target pages come from seven of the nine indexed editions. The earlier, independent extraction audit compared the same index bytes with the publisher PPTX files and passed 1,468 comparisons, with 22 skipped checks. Four target pages appeared as accepted pages in the earlier question bank. All 22 prompt strings are new. This is a question holdout on a shared corpus, with one author and a source-informed selection of questions. Broader user-intent and real-world accuracy estimates require separate judgments. [Original-file audit](../examples/evidence_pilot/benchmark.json)

The evaluator pins the canonical JSON SHA-256 of the questions to `a1c00c130cd31d4c23b2e94f64e1713b7e6b3ad59c86a4d5764fc311645575af` and requires the same index edition as the comparison with original files. It records the code digests, prompt overlap, target overlap, rankings and eligible denominators. The feature rules, latent rank, fusion constant and splitting rule were fixed before reading scores. The experiment used no holdout labels to fit the corpus index or change production ranking.

## Retrieval quality

| Method | Positive hit@1 | Positive hit@5 | Mean target recall@5 | MRR@5 | Both targets on two-page briefs | Empty on unsupported |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Service lexical and controlled concepts | 9/16 | 15/16 | .8750 | .7292 | 0/2 | 2/6 |
| Page TF-IDF cosine | 11/16 | 15/16 | .9062 | .7760 | 1/2 | 2/6 |
| Rank-24 LSA cosine | 6/16 | 11/16 | .6562 | .4813 | 0/2 | 2/6 |
| Service + LSA, RRF60 | 8/16 | 15/16 | .8750 | .6615 | 0/2 | 2/6 |
| Full query and up to two clauses, RRF60 | 9/16 | 13/16 | .8125 | .6771 | 0/2 | 2/6 |

Hit@5 counts questions with any accepted page. Recall@5 gives each question equal weight and measures the fraction of its required pages found in five results. Reciprocal rank uses the first accepted page in the top five. These are retrieval outcomes against known page targets. Correct claim wording, figures, licences and attribution through export require their own checks.

TF-IDF found one additional required page on a two-page request. Every method missed the Chinese question about voluntary UK industry reporting and minimum coverage. The split-fusion method missed both targets on both combined briefs. The country/year/topic overlap on unsupported requests often sufficed to retrieve plausible-looking material. These results favor a larger paired trial of TF-IDF with object-level evidence selection before changing the service. They provide little evidence for the extra cost of the tested LSA fusion or simple conjunction splitting.

## What each method computed

- **Service** used the normal Python search interface, including metadata, literal tokens, CJK features, controlled AMR and country aliases, ranking and object-level matched excerpts.
- **TF-IDF** flattened the same source, title, section, source-language, format, object-kind and object-text fields into one bag per page. It used the shared word normalization, CJK bigrams and controlled aliases, log-scaled term frequency and smoothed IDF. Ranking used cosine similarity. The vocabulary and IDF were fitted only on indexed pages.
- **LSA** projected the TF-IDF page matrix and query onto its leading 24 singular directions, computed from the page Gram matrix. This is a corpus-trained linear representation, with no pretrained encoder, remote embedding service or model inference. [Original latent semantic indexing paper](https://www.cs.csustan.edu/~mmartin/LDS/Deerwester-et-al.pdf)
- **RRF60** combined up to 50 service and 50 LSA candidates with equal votes of `1/(60 + rank)`. **Split RRF60** additionally split at the first supported conjunction when both fragments contained at least two features, ran the same fusion for both fragments, then fused the complete and fragment rankings. Each search returned at most five page locators. [Original reciprocal rank fusion paper](https://cormack.uwaterloo.ca/cormack/cormacksigir09-rrf.pdf)

All methods used identical pages, questions, source editions, gold targets and eligibility. A zero vector returned no hits. Cosine modes retained positive scores above numerical zero. No relevance threshold was fitted. TF-IDF and LSA return page locators in this experiment. The service also produces object IDs, offsets, excerpts and metadata, including for up to 50 candidates per channel during fusion.

## Local resource use

| Method | Build ms | Warm p50 ms | Warm p95 ms | Mean process CPU ms/query | Traced retained / peak MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| Service | 236 | 7.70 | 52.88 | 10.94 | 2.45 / 2.45 |
| TF-IDF | 241 | .53 | .68 | .57 | 1.84 / 3.86 |
| LSA24 | 255 | .36 | .58 | .43 | .63 / 3.86 |
| RRF60 | 545 | 64.51 | 271.82 | 29.12 | 3.08 / 6.31 |
| Split RRF60 | 554 | 60.78 | 237.56 | 38.64 | 3.08 / 6.31 |

The recorded run used Python 3.12.14 and NumPy 2.3.5 on Windows AMD64, with BLAS thread limits set to one. Each method warmed on the case set before five rotated passes of all 22 queries. Build measurements exclude corpus file reads, package imports and the separate memory-profiling pass. Memory measures traced allocations above the preloaded manifest baseline. Process RSS and external native workspaces can be larger. Shared-host wall latency varied between runs. Service and fusion timings include evidence materialization. These samples characterize a local 100-page process. The dense TF-IDF prototype allocates a page-by-term matrix, and fitting LSA adds a page-by-page Gram matrix. Larger-corpus latency and memory require a separate benchmark. All five strategies made zero model-service calls and used zero API tokens.

## Existing Spanish regression

The historical astronomy question matched Spanish function words *al*, *una* and *cómo* on real Spanish AMR pages. The small production change extends the existing stopword set before lexical candidate lookup. The earlier suite now returns an empty result for six of six negatives, up from five of six. Its positive recall@5 stays .900 across 15 eligible questions and both partial questions retain full recall@5. A new regression test exercises positive Spanish content after filtering. The frozen holdout still contains an unrelated Spanish mortgage question that retrieves candidates. [Regression test](../tests/test_evidence_search.py) · [Historical scores](../examples/evidence_pilot/benchmark.json)

## Reproduce

Use the retained 100-page pilot index, or rebuild it with the pilot builder and selection from Git revision `84aec14` in a separate checkout. Later extractor revisions can change the indexed bytes. Run the comparison script from the current repository root using the project's Python dependencies and NumPy, with the frozen JSON and earlier question bank in place. [Pilot build instructions](../examples/evidence_pilot/README.md)

```powershell
$env:OPENBLAS_NUM_THREADS = "1"
$env:MKL_NUM_THREADS = "1"
$env:OMP_NUM_THREADS = "1"
python scripts/compare_evidence_retrieval.py --index path/to/pilot-release-index.json --output local-holdout-results.json
python -m pytest -q tests/test_evidence_holdout.py tests/test_evidence_search.py
```

The committed report records the reference run. Timing varies on rerun. [Evaluator](../scripts/compare_evidence_retrieval.py)
