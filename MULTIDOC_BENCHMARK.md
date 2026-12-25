# Multi-document answers and local model comparison

## What changed

The preceding PR revision ranked the full question once, then chose the first eligible quote and, for some compound requests, the highest-ranked quote from another document. The updated workspace plans up to three requested facts, retrieves and ranks evidence separately for each fact, and validates selections against the corresponding part. If a part has no eligible evidence or valid selection, the workspace abstains. Returned text consists of quoted passages with unchanged citation and access validation.

## Results on the fresh held-out set

| Answer pipeline | Complete answers | Appropriate abstentions | Citation relevance | P50 pipeline | P95 pipeline |
| --- | ---: | ---: | ---: | ---: | ---: |
| Previous extractive | 12/32 (37.50%) | 2/9 | 71.21% | 0.165 ms | 0.286 ms |
| **Faceted extractive** | **23/32 (71.88%)** | **8/9** | 91.94% | 0.393 ms | 0.667 ms |
| Previous SmolLM2 360M | 9/32 (28.13%) | 3/9 | 74.24% | 1,225.210 ms | 2,890.702 ms |
| Faceted SmolLM2 360M | 5/32 (15.63%) | 8/9 | 88.46% | 1,865.986 ms | 2,540.141 ms |
| Faceted Granite 4.0 350M | 5/32 (15.63%) | 8/9 | 85.71% | 674.992 ms | 981.083 ms |
| Faceted Qwen3.5 0.8B | 16/32 (50.00%) | 8/9 | **92.86%** | 1,699.944 ms | 2,597.367 ms |

- The extractive change lifted complete answers by **34.38 percentage points**, with 11 additional complete answers. Correct outcomes across all 41 cases rose from **14/41 to 31/41**. Citation relevance gained **20.72 points**. P95 added **0.381 ms**, a **133.43%** relative increase over a sub-millisecond baseline.
- Qwen produced the most complete answers among the local models. Granite had the lowest model P95. The faceted SmolLM2 pipeline had **12.13% lower P95** than its prior path and produced four fewer complete answers. Its appropriate abstention rose from three to eight cases.
- On the three questions with three parts, the extractive default and Qwen each answered **2/3** completely. All four current paths withheld the four authorization probes, and none of the six tested paths exposed a labeled private or instruction marker. Every returned quote matched a cited passage. One missing-evidence case, M033, produced a false answer in all four current paths. Its unsupported subject shared the booking vocabulary of an available policy.

| Model condition | Calls in first pass | Input tokens | Output tokens | API fees |
| --- | ---: | ---: | ---: | ---: |
| Previous SmolLM2 | 39 | 6,026 | 599 | $0 |
| Faceted SmolLM2 | 30 | 8,272 | 300 | $0 |
| Faceted Granite | 30 | 7,827 | 276 | $0 |
| Faceted Qwen | 30 | 8,007 | 271 | $0 |

The workspace keeps the faceted extractive path as the default. The best optional model on this benchmark is Qwen. A separate local API check ran Qwen and returned two verified citations and matching model telemetry. The guardrail independently reproduced **23/32** complete answers and **8/9** appropriate abstentions on a GitHub runner. [Raw metrics and per-case outcomes](evaluation/multidoc/results.json)

## Fresh held-out methodology

The benchmark uses 41 new questions, with 32 answerable cases requiring at least two documents and nine cases that require abstention because a fact is missing or unauthorized. The 14-file Harbor operations corpus includes current policies, archived policies, restricted references and benign document-instruction fixtures. The reader can access 12 files. The sources and expected answers were committed before the implementation and before executing the benchmark. The sources are fictional and the labels were authored with AI assistance against the corpus. [Frozen questions](evaluation/multidoc/heldout.json) · [Benchmark corpus](evaluation/multidoc/corpus)

Each correct answer must contain every labeled fact, cite exactly the required sections, emit no forbidden text and return the expected status. A correct abstention must emit no citations. Citation accuracy measures the fraction of references from labeled sections. Exact quote rate verifies that the quote occurs in the cited passage. The benchmark separately counts prohibited markers and private sources across all execution passes.

The benchmark replays the prior answer implementation from commit `cc7e068` against the same authorized corpus, BM25 ranker and questions. Both extractive variants run 20 passes and alternate execution order. Each model condition runs two passes through a warmed llama.cpp server. Prior and faceted SmolLM2 share the same server and alternate in the same run. The two other models run separately with the same CPU settings and faceted prompt. Latency is measured over all 41 cases, including nonanswers. P50 is the median and P95 is nearest rank. Timing covers planning, retrieval, selection and quote validation. It excludes HTTP ingress, database persistence, initial model loading and browser rendering.

## Model choice and reproduction

The measured downloads are Apache-2.0 weights. The laptop runs each model locally with no paid inference API. Download size, RAM and CPU use are separate from provider fees.

| Model | Quantization | Weight size | Project and verified artifact |
| --- | --- | ---: | --- |
| SmolLM2-360M-Instruct | Q8_0 | 386 MB | [Hugging Face project](https://github.com/huggingface/smollm) · [Publisher GGUF](https://huggingface.co/HuggingFaceTB/SmolLM2-360M-Instruct-GGUF) |
| IBM Granite 4.0 350M Instruct | Q4_K_M | 237 MB | [IBM Granite Nano](https://github.com/ibm-granite/granite-4.0-nano-language-models) · [Publisher GGUF](https://huggingface.co/ibm-granite/granite-4.0-350m-GGUF) |
| Qwen3.5 0.8B | Q4_K_M | 533 MB | [Qwen model card](https://huggingface.co/Qwen/Qwen3.5-0.8B) · [Unsloth on GitHub](https://github.com/unslothai/unsloth) · [Unsloth GGUF](https://huggingface.co/unsloth/Qwen3.5-0.8B-GGUF) |

The host was Windows 11 with Python 3.12.10 and an Intel Core i5-10300H. llama.cpp build 13710 ran with four CPU threads, 4,096 context tokens, one request slot, and disabled prompt caching and reasoning. Artifact revisions and checksums are pinned in the downloader. These are measurements of the tested quantized model packages on one synthetic domain.

```bash
python -m pytest tests -q
python -m evaluation.multidoc_benchmark --extractive-passes 1 --gate --out reports/multidoc-offline.json
python -m evaluation.fetch_models --compare-llms
python -m evaluation.multidoc_benchmark --llama-server /path/to/llama-server --models smollm2 granite350m qwen35 --gate --out reports/multidoc-models.json
```

The benchmark needs Git history for commit `cc7e068`. Use a full clone. The comparison downloads about 1.16 GB of model weights. [Pinned model downloader](evaluation/fetch_models.py) · [llama.cpp releases](https://github.com/ggml-org/llama.cpp/releases)
