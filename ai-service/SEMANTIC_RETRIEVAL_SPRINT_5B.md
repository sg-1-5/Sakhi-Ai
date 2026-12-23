# Sprint 5B · Real multilingual embeddings and semantic retrieval

## Scope and baseline

This is an offline, in-memory retrieval experiment over invented labels. No public or clinical corpus, private user records, persistent store, pgvector, external inference or HTTP integration is introduced. Model construction is lazy and requires a caller-supplied absolute local snapshot path whose final directory name is the pinned 40-character revision. The adapter uses `local_files_only=True`, CPU, and `trust_remote_code=False`; app startup never creates an embedding provider or downloads model files.

The Sprint 5A merge is present at `0f8b38b` (`Merge pull request #19`). The follow-up review fixes from commit `39f8f31` were not part of that merge. Sprint 5B carries them forward: rejected clinical status always fails source approval, untrusted publisher/version metadata is encoded in evidence headers, abstentions use an application-owned answer without citations, and citation validation receives only passages that fit the actual bounded context. These are defense-in-depth protections and do not eliminate arbitrary prompt injection.

The existing exact source URL, version, license and normalized-content hash approval remains. The existing shared inference session and deadline path is unchanged. Retrieval continues to expose only a trusted, explicitly bound synthetic index; no model argument chooses source, account or permission.

## Model candidates and local snapshots

Model cards and repository metadata were checked on 2026-12-23. Revisions are full immutable commits in `app/semantic_embeddings.py`.

| Model | Revision | Declared license | Model card language coverage | Embedding width | `model.safetensors` | Repository UI total |
| --- | --- | --- | --- | ---: | ---: | ---: |
| `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` | `e8f8c211226b894fcb81acc59f3b34ba3efd5f42` | Apache-2.0 | 50 languages | 384 | 470,641,600 bytes (about 471 MB) | 4.62 GB, including alternate framework and optimized artifacts |
| `intfloat/multilingual-e5-small` | `614241f622f53c4eeff9890bdc4f31cfecc418b3` | MIT | Model card says 100 languages; Hub tags currently list 94 | 384 | 471 MB | 2.28 GB, including alternate framework and optimized artifacts |

The repository total is not the planned download size. Provision only the safetensors weights and required tokenizer/configuration files for these local experiments. Keep E5's required `query: ` and `passage: ` prefixes, including for Hindi and Hinglish text. MiniLM uses no asymmetric prefix.

The optional `requirements-embeddings.txt` pins `sentence-transformers==6.3.0`. The isolated benchmark environment used Sentence Transformers 6.3.0, Transformers 5.27.1, Hugging Face Hub 2.8.0 and PyTorch 2.16.0+cpu; `pip check` passed. PyTorch was installed from its CPU wheel index after the default PyPI wheel began resolving NVIDIA CUDA packages. The approved model snapshots contain only their safetensors weights and required tokenizer/configuration files, outside the repository under `/tmp/sakhi-5b-semantic-models`. Runtime benchmark processes set Hub/Transformers offline mode, `trust_remote_code=False`, CPU device and one PyTorch thread.

Official references:

- [MiniLM model card and files](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2/tree/e8f8c211226b894fcb81acc59f3b34ba3efd5f42)
- [MiniLM Hub metadata including immutable revision and safetensors size](https://huggingface.co/api/models/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2)
- [E5 model card and files](https://huggingface.co/intfloat/multilingual-e5-small/tree/614241f622f53c4eeff9890bdc4f31cfecc418b3)
- [E5 model card prefix instructions and language notes](https://huggingface.co/intfloat/multilingual-e5-small)
- [Sentence Transformers installation requirements](https://sbert.net/docs/installation.html)
- [SentenceTransformer local-only and pinned-revision arguments](https://sbert.net/docs/package_reference/sentence_transformer/model.html)
- [PyTorch CPU installation selector](https://pytorch.org/get-started/locally/)

## Implementation

`SentenceTransformerEmbeddingProvider` imports Sentence Transformers only on the first embedding call, after validating the explicit revision snapshot path. It processes bounded batches (default 16, maximum 64), rejects empty or overlong text and oversized batches, requests CPU normalized embeddings, checks the configured 384 dimensions, finite values, unit norm and output count, and raises on any problem. It never substitutes hash embeddings. `DeterministicHashEmbedding` remains an explicitly selected test double.

`InMemoryKnowledgeIndex` batch-encodes passage vectors when a provider supports it. Queries use `embed_query`; passages use `embed_passages`. Keyword-only indexes accept no provider and fail explicitly if semantic search is requested. Keyword and semantic searches return at most one chunk per document. Hybrid ranking combines each de-duplicated ranking with reciprocal-rank fusion (`rrf_k=60` by default); the normalized bounded RRF score remains configurable at the trusted registry boundary for abstention.

The invented evaluation set has nine relevant query/document pairs (three each for English, Devanagari Hindi and Latin-script Hinglish) and three language-matched irrelevant queries. Fixtures are synthetic label descriptions with no health guidance or copied source text. Precision@3 is the binary single-relevant-document hit divided by three slots, averaged over the 9 relevant queries; Recall@3 is relevant hits divided by those 9 queries. MRR and binary nDCG@3 are also averaged over those 9 relevant queries. Irrelevant-query abstention accuracy is correct abstentions divided by the 3 irrelevant queries; relevant abstentions are counted separately. `evaluate_rag.py` reports these metrics, latency, throughput, index construction time, passage throughput and process peak RSS.

Run a keyword-only baseline with no model installation:

```sh
python evaluate_rag.py
```

After explicitly provisioning an approved local snapshot under a directory named for the pinned revision, compare one model at a time:

```sh
python evaluate_rag.py --model paraphrase-multilingual-MiniLM-L12-v2 --local-model-path /absolute/path/e8f8c211226b894fcb81acc59f3b34ba3efd5f42
python evaluate_rag.py --model multilingual-e5-small --local-model-path /absolute/path/614241f622f53c4eeff9890bdc4f31cfecc418b3
```

No startup path invokes these commands. A local model must be provisioned separately; all runtime loading is local-only.

## Measurements and limitations

Benchmarks ran in separate fresh CPU processes on an AMD Ryzen 5 7530U, x86_64 Linux, with one PyTorch thread. Each process indexed 9 synthetic documents, measured 12 queries (9 relevant and 3 irrelevant), and ran 60 warm timing calls per method after three warmup calls. `Cold load + index` includes process-cold loading from the local snapshot and passage embedding; the first-query column is the first query after index construction. The OS file cache may have held downloaded artifacts, so this is not a cold-disk benchmark. RSS is process peak; delta is relative to process RSS after Python/PyTorch imports and before model load.

Thresholds below are score cutoffs applied to the top result. At `0.15`, both keyword baselines abstain on all irrelevant inputs. Semantic-only E5 does not abstain on any irrelevant input at either `0.15` or `0.5` (also checked at `0.7`). Hybrid needs `0.5` on this fixture: both models then retain all 9 relevant queries and abstain on all 3 irrelevant queries, with zero relevant abstentions.

| Model / method | Threshold | Precision@3 | Recall@3 | MRR | nDCG@3 | Irrelevant abstention accuracy |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Keyword (same for both) | 0.15 | 0.3333 | 1.0000 | 0.8889 | 0.9180 | 1.0000 |
| MiniLM semantic | 0.15 / 0.5 | 0.3333 | 1.0000 | 0.8148 | 0.8624 | 1.0000 |
| MiniLM hybrid | 0.15 | 0.3333 | 1.0000 | 0.9444 | 0.9590 | 0.0000 |
| MiniLM hybrid | 0.5 | 0.3333 | 1.0000 | 0.9444 | 0.9590 | 1.0000 |
| E5 semantic | 0.15 / 0.5 / 0.7 | 0.3333 | 1.0000 | 1.0000 | 1.0000 | 0.0000 |
| E5 hybrid | 0.15 | 0.3333 | 1.0000 | 1.0000 | 1.0000 | 0.0000 |
| E5 hybrid | 0.5 | 0.3333 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |

Per-language Recall@3 was 1.0 for all three languages. Hybrid MRR was English/Hindi/Hinglish **1.0/1.0/0.8333** for MiniLM and **1.0/1.0/1.0** for E5. Precision@3 is 0.3333 because this fixture has one relevant document per query and the metric counts three result slots.

| Model | Cold load + index | Passage throughput (9 passages) | First semantic query | Warm semantic mean / p95 / qps | Warm hybrid mean / p95 / qps | Peak RSS / delta |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| MiniLM | 8.40 s | 1.07 passages/s | 29.72 ms | 31.68 / 39.80 ms / 31.56 qps | 31.51 / 37.59 ms / 31.74 qps | 824.97 / 592.89 MB |
| E5-small | 9.90 s | 0.91 passages/s | 34.00 ms | 35.81 / 40.93 ms / 27.92 qps | 34.46 / 38.17 ms / 29.02 qps | 864.20 / 631.59 MB |

**Provisional experiment recommendation: E5-small with hybrid retrieval.** It ranked the hand-authored multilingual targets better (MRR 1.0 versus 0.9444; nDCG@3 1.0 versus 0.9590) and retained perfect irrelevant-query abstention with threshold 0.5 on this fixture. It used about 39 MB more peak RSS, took about 1.5 seconds longer to load/index, and served warm hybrid queries about 3 ms slower than MiniLM. Use MiniLM when those resource differences matter more than the small fixture's ranking gap.

**Threshold selection limitation:** threshold 0.5 was chosen after examining and evaluating the same 12-query fixture. It was not selected on a development set and then validated on a separate holdout. The abstention result is therefore in-sample, potentially optimistic, and not independent threshold validation. Treat the threshold and recommendation as provisional until calibration and evaluation use separate, larger multilingual sets.

Reproduction commands use the installed isolated `/tmp` environment and paths:

```sh
env HF_HOME=/tmp/sakhi-5b-hf-home HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 /tmp/sakhi-5b-semantic-venv/bin/python /tmp/sakhi-5b-model-benchmark.py paraphrase-multilingual-MiniLM-L12-v2 /tmp/sakhi-5b-semantic-models/paraphrase-multilingual-MiniLM-L12-v2/e8f8c211226b894fcb81acc59f3b34ba3efd5f42
env HF_HOME=/tmp/sakhi-5b-hf-home HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 /tmp/sakhi-5b-semantic-venv/bin/python /tmp/sakhi-5b-model-benchmark.py multilingual-e5-small /tmp/sakhi-5b-semantic-models/multilingual-e5-small/614241f622f53c4eeff9890bdc4f31cfecc418b3
env HF_HOME=/tmp/sakhi-5b-hf-home HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 /tmp/sakhi-5b-semantic-venv/bin/python evaluate_rag.py --model multilingual-e5-small --local-model-path /tmp/sakhi-5b-semantic-models/multilingual-e5-small/614241f622f53c4eeff9890bdc4f31cfecc418b3 --minimum-score 0.5
```

The measured fixture is tiny and hand-authored. It does not establish general Hindi/Hinglish retrieval, medical quality, clinical validity, citation entailment or production performance. Thresholds need calibration on a larger, independently reviewed licensed corpus. Process memory includes interpreter, PyTorch and model; query throughput is for batch-one queries and this fixture's small in-memory index.

The fixture is tiny, hand-authored and deliberately easy to inspect. Its lexical terms can favor keyword retrieval, and each language has only three target concepts. Results do not establish broad Hindi/Hinglish recall, medical quality, citation entailment, safety, clinical validity or production performance. Latency/RSS are single-process local observations; peak RSS includes interpreter and imported dependencies, not just model weights. The score threshold needs calibration on an independently reviewed, licensed, multilingual query set before any user-facing use. Clinical behavior remains provisional and disabled for real users.

## Review corrections and verification · 2026-12-23

Document identity is source-qualified throughout retrieval as `(source_id, document_id)`. Keyword and semantic document deduplication and RRF fusion now retain separately approved sources even when they share a document ID. Chunk IDs include the source identity so citation identifiers cannot collide for identical content from those sources. Source approval still validates each document against its own source registry. Existing unique-source ordering is preserved through the prior stable hash tie-break, followed by source/document identity for collisions. Regression coverage verifies that separate sources remain distinct and multiple chunks within one source document still deduplicate.

`evaluate_rag.py` no longer requires the POSIX-only `resource` module at import time. Memory snapshots distinguish current RSS from process peak RSS, use MB with explicit unit conversion, and expose measurement status; unsupported or failed measurements are `null` and marked `unavailable`. Linux current RSS is read from `/proc`; Windows uses Python's standard-library `ctypes` with `GetProcessMemoryInfo`; POSIX peak RSS uses `getrusage`. No dependency was added. The Windows path was simulated but not executed on a Windows host.

Actual checks on this revision: **595 full AI tests passed**, **31 focused RAG/semantic/evaluator tests passed**, **4 shared contract tests passed**, Ruff lint passed, all four changed Python files passed Ruff formatting, and `pip check` reported no broken requirements. Offline keyword demonstrations passed. The pinned local MiniLM evaluator retained hybrid P@3 0.3333, R@3 1.0, MRR 0.9444 and nDCG@3 0.9590. E5-small at threshold 0.5 retained P@3 0.3333 and R@3/MRR/nDCG@3 1.0, with correct abstention on all three irrelevant fixture queries. Existing benchmark ranking results remain valid because benchmark documents have unique IDs under one source and the prior tie ordering is preserved; recorded historical load/latency measurements were reused. The benchmark remains a small in-sample synthetic mechanics check, not medical-quality validation or independent threshold calibration.
