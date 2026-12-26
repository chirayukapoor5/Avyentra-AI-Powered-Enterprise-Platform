# Avyentra Knowledge Workspace

Avyentra lets employees ask questions about company procedures and check the source for each answer. An employee can find where to get a temporary badge, see the relevant policy excerpt, and open the original document. Access is limited to the organization and documents associated with the employee’s account.

[![CI workflow](https://github.com/chirayukapoor5/Avyentra-AI-Powered-Enterprise-Platform/actions/workflows/ci.yml/badge.svg)](https://github.com/chirayukapoor5/Avyentra-AI-Powered-Enterprise-Platform/actions/workflows/ci.yml)

This AI-assisted portfolio extension adds versioned PDF, DOCX, Markdown and text ingestion, role-based document access, cited answers, employee and admin views, and repeatable evaluation. The workspace runs locally with Python 3.12 and needs no API key in its default configuration.


## V3 industrial validation review

V3 adds page-level evaluation over eight pinned public OSHA, DOE and NIST PDFs, including a superseded NIST revision. The benchmark contains 54 development and 108 held-out questions and separates source families by split. The PDF pipeline extracts sections and supported tables, reports uncertain layouts, and can use local OCR for a bounded set of scanned pages.

The default serving answer path still uses the original extractive rules. The draft carries a shadow-only adaptive verifier, user and group document grants, citation integrity checks and tested SQLite backup. The PostgreSQL vector experiment and Azure staging configuration are available for engineering review.

The follow-up evidence-recovery candidate cut unsupported holdout answers from 54 to 18 and increased complete answers from 19 to 32. Coverage remained below the release floor, so the candidate stays in shadow. [Evidence-recovery review](docs/V3_EVIDENCE_RECOVERY_REPORT.md)

See the [V3 assessment](docs/V3_RELEASE_ASSESSMENT.md), [baseline and plan](docs/V3_BASELINE.md), and [reproduction commands](EVALUATION_REPORT.md#v3-public-document-replay).

## DeBERTa entailment in shadow

The location shortlist now recognizes phrases such as “above the stage,” recovering the Juniper captions answer under DistilRoBERTa QNLI. On the same 48 questions, the repaired QNLI path completed **18/24** and produced **2/24** unsupported answers. FP32 DeBERTa NLI completed **23/24** and produced **4/24** unsupported answers at **74.400 ms** shadow P95. The threshold was set on 90 prior questions. DeBERTa remains in shadow because of the additional unsupported answers. [NLI benchmark and per-part diagnostics](NLI_VERIFIER_BENCHMARK.md)

## Verified fallback for DistilRoBERTa

When DistilRoBERTa abstains, the fallback tries additional authorized quotes and requires agreement from ELECTRA and a TinyRoBERTa span check. On a separate **48-question set spanning six domains**, complete-answer coverage rose from **17/24 (70.83%) to 19/24 (79.17%)**, with **1/24 unsupported answers** in both runs. The fallback recovered a film negative retention period and a compound workshop question.

Shadow P95 increased from **54.182 ms to 181.382 ms**. At 100% cascade shadow sampling, serving API P95 was **28.724 ms** against **26.322 ms** in its control. The policy stays opt-in in shadow. [Recovery results, setup and raw replays](SEMANTIC_FALLBACK_BENCHMARK.md#fresh-recovery-results)

## Local model comparison on the same questions

All rows use the same 60 labeled questions across six domains. Complete answers require the labeled facts and sources. Unsupported answers count responses to questions with no authorized answer. P95 measures the answer path or background shadow worker as indicated. The local model runs incurred zero inference API charges. [Benchmark setup and raw results](SEMANTIC_FALLBACK_BENCHMARK.md#model-comparison)

| Model or path | Role | Complete answers | Unsupported answers | Strict accuracy | P95 |
| --- | --- | ---: | ---: | ---: | ---: |
| Serving rules | Extractive control | 23/30 | 21/30 | 32/60 | 3.494 ms serving pipeline |
| Fixed verifier | Rule checks in shadow | 1/30 | 0/30 | 31/60 | 1.087 ms shadow |
| MiniLM-L6-v2 | Hybrid retrieval | 23/30 | 21/30 | 32/60 | 5.658 ms pipeline |
| MS MARCO MiniLM-L6-v2 | Candidate reranking | 26/30 | 21/30 | 35/60 | 13.566 ms pipeline |
| TinyRoBERTa SQuAD2 | Span reader in shadow | 28/30 | 7/30 | 51/60 | 37.470 ms shadow |
| QNLI ELECTRA | Quote verification in shadow | 18/30 | 1/30 | 47/60 | 116.847 ms shadow |
| QNLI DistilRoBERTa | Quote verification in shadow | 21/30 | 2/30 | 49/60 | 57.158 ms shadow |
| DistilRoBERTa + first fallback | Verified recovery in shadow | 21/30 | 2/30 | 49/60 | 101.706 ms shadow |
| SmolLM2-360M Q8_0 | Local quote selector | 15/30 | 16/30 | 29/60 | 3,615.246 ms pipeline |
| IBM Granite 4.0 350M Q4_K_M | Local quote selector | 12/30 | 14/30 | 28/60 | 1,228.259 ms pipeline |
| Qwen3.5 0.8B Q4_K_M | Local quote selector | 18/30 | 5/30 | 43/60 | 2,033.798 ms pipeline |

TinyRoBERTa covered the most answerable questions. ELECTRA produced the fewest unsupported answers among the model-assisted paths. The first fallback added latency without recovering any complete answers. [Follow-up recovery benchmark](SEMANTIC_FALLBACK_BENCHMARK.md)

## Shared evidence shortlist and section-aware verification

Single and compound questions now use the same shortlist. QNLI reads the section heading with the quote and records the highest logit for each replay case. On the original 48 questions, DistilRoBERTa recovered the Juniper ticket deadline and improved from **16/24 to 17/24** complete answers, with **2/24** unsupported answers in both runs. The serving rules reduced unsupported answers from **24/24 to 18/24**, with complete answers moving from **20/24 to 19/24**. ELECTRA completed **10/24**, down from **12/24**, with **1/24** unsupported answers in both runs. [Before-and-after results and per-case diagnostics](SEMANTIC_VERIFIER_BENCHMARK.md#shortlisting-and-section-context-follow-up)

## Semantic evidence verification in shadow

Avyentra can use a local QNLI model to check whether a cited sentence answers each part of a question. On **48 fresh labeled questions across six domains**, DistilRoBERTa completed **16/24 (66.67%)** answerable questions, compared with **0/24** for the fixed verifier and **20/24 (83.33%)** for the serving rules. It returned **2/24** unsupported answers versus **24/24** for the serving rules, a **91.67% reduction** on this challenge set. ELECTRA completed **12/24** and returned **1/24** unsupported answers.

DistilRoBERTa ran at **66.680 ms P95** in the background. Serving API P95 was **24.529 ms** with DistilRoBERTa shadowing at 100% and **23.948 ms** in its control (+2.42%). The models use local CPU inference. Both remain in shadow because they withheld some correct answers. [Benchmark and setup](SEMANTIC_VERIFIER_BENCHMARK.md) · [Raw DistilRoBERTa replay](evaluation/semantic_verifier/roberta_results.json)

## Serving evidence verification in shadow

Avyentra can replay the serving rules with a check that each selected quote supports the requested fact. On **42 fresh labeled questions**, unsupported answers fell from **19/22 (86.36%) to 0/22** and complete-answer coverage held at **19/20 (95%)**. Strict accuracy rose from **22/42 (52.38%) to 41/42 (97.62%)**. Verification corrected an enrollment-form answer and missed a valid device-loan duration.

Across **210 paired requests** in a serial local replay, API P95 was **23.442 ms** with shadow off and **23.432 ms** with it on at 100% sampling. The background candidate pipeline took **0.773 ms** at P95 and made zero model calls. All serving answers and citations matched their controls. Enable the shadow policy with `AVYENTRA_SHADOW_POLICY=verified_rules`. [Methodology and limitations](VERIFIED_RULES_BENCHMARK.md) · [Raw results](evaluation/verified_rules/shadow_results.json)

A separate replay on the earlier **32-question cross-domain set** lowered complete-answer coverage from **10/16 to 2/16**, with unsupported answers down from **1/16 to 0/16**. Keep the verifier in shadow while evaluating evidence checks that cover a wider range of question types. [Cross-domain replay](evaluation/verified_rules/generalization_replay.json)

## Verified fallback in shadow

The verified fallback calls TinyRoBERTa after the rules abstain and checks the requested subject, fact and value in each cited sentence. On **34 fresh labeled questions**, it moved complete answers from **13/16 to 14/16** and added **zero** unsupported answers. It inherited the rules' **15/18** unsupported answers, while the full reader shadow returned **4/18**. The fallback stays in shadow.

The verified policy invoked the reader on **20/170** requests. At 100% shadow sampling, serving API P95 was **23.315 ms** versus **23.879 ms** in its rules-only control. These are serial local measurements. [Verified fallback benchmark and setup](VERIFIED_FALLBACK_BENCHMARK.md)

## TinyRoBERTa shadow evaluation

Avyentra can evaluate TinyRoBERTa in a bounded background worker while serving the rules answer. On **32 of the same labeled questions**, shadow accuracy was **27/32 (84.38%)** versus **25/32 (78.13%)** for the rules. TinyRoBERTa completed **14/16** answerable questions versus **10/16**, and gave **3/16** unsupported answers versus **1/16**.

Across **160 paired API requests**, all serving responses matched the rules-only control. API P95 was **22.122 ms** with the worker off and **23.995 ms** with shadow sampling at 100%. The background reader pipeline took **35.679 ms** at P95. The test used serial local replay. [Shadow setup and benchmark](SHADOW_EVALUATION.md) · [Raw results](evaluation/generalization/shadow_results.json)

## Generalization to unseen domains

On **32 held-out questions** from transit, gardening, festival operations and housing, the local TinyRoBERTa reader with BM25 completed **14/16** answerable questions versus **10/16** with the existing evidence rules. It correctly abstained on **13/16** versus **15/16**, and P95 increased from **0.357 ms** to **41.495 ms**. Hybrid retrieval reached **15/16** complete answers at **158.138 ms** P95.

The reader abstained on the previous undocumented birthdate case. It remains optional because it returned more unsupported answers on the fresh set. The evidence rules are the default. The comparison used the pretrained model without fine-tuning or paid API calls. [Cross-domain benchmark](GENERALIZATION_BENCHMARK.md) · [Raw results](evaluation/generalization/results.json)

## Evidence checks and sentence reranking

The pipeline now checks each requested asset or identifier against the evidence and excludes superseded policy text from current-policy answers. It correctly abstained on the earlier Nimbus and Saturn case. On **46 fresh held-out questions**, complete answers improved from **23/30 to 28/30** and appropriate abstention from **8/16 to 15/16**.

| Pipeline | Complete answers | Appropriate abstentions | P95 answer pipeline |
| --- | ---: | ---: | ---: |
| Previous multi-document pipeline | 23/30 | 8/16 | 0.706 ms |
| **Required evidence** | **28/30** | **15/16** | **0.807 ms** |
| Required evidence + MiniLM sentence reranking | 25/30 | 15/16 | 23.423 ms |

The evidence checks gained **16.67 percentage points** in complete answers for **0.101 ms** additional P95 latency. MiniLM delivered fewer complete answers and remains optional. One question about an undocumented birthdate still received an unrelated quote. [Evidence benchmark and open-source components](EVIDENCE_BENCHMARK.md) · [Raw results](evaluation/evidence_guard/results.json)

## Earlier multi-document improvement and free local models

On **41 fresh held-out questions** from a separate 14-document corpus, complete answers improved from **12/32 (37.50%)** to **23/32 (71.88%)**, a **34.38 percentage-point gain**. Appropriate abstention improved from **2/9 to 8/9**. Citation relevance rose from **71.21% to 91.94%**. P95 answer-pipeline latency increased from **0.286 ms to 0.667 ms** on the same laptop, an increase of **0.381 ms** or **133.43%**.

| Answer pipeline | Complete answers | Appropriate abstentions | P95 |
| --- | ---: | ---: | ---: |
| Previous extractive | 12/32 | 2/9 | 0.286 ms |
| **New extractive default** | **23/32** | **8/9** | **0.667 ms** |
| Qwen3.5 0.8B Q4_K_M | 16/32 | 8/9 | 2,597 ms |
| IBM Granite 4.0 350M Q4_K_M | 5/32 | 8/9 | 981 ms |
| SmolLM2-360M Q8_0 | 5/32 | 8/9 | 2,540 ms |

Qwen was the highest-scoring local model and Granite had the lowest model latency. Each ran through llama.cpp on CPU with **$0 in inference API fees**. That revision still answered a question about a missing second subject. The report includes token totals, exact timings, earlier SmolLM2 results and commands to reproduce the comparison. [Multi-document report](MULTIDOC_BENCHMARK.md) · [Raw results](evaluation/multidoc/results.json)

## Original retrieval and answer benchmark

The corpus contains 22 mostly synthetic documents. The benchmark defines 131 questions across 32 development and 99 held-out cases. Retrieval quality uses the 80 held-out questions with labeled evidence. Retrieval latency uses five passes over all 99 held-out questions on an Intel Core i5-10300H CPU.

| Retrieval | Recall@5 | Precision@5 | MRR@5 | P50 | P95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Exact phrase control | 0.00% | 0.00% | 0.0000 | 0.051 ms | 0.080 ms |
| BM25 baseline and default | 95.63% | 21.50% | 0.9188 | 0.121 ms | 0.201 ms |
| MiniLM dense | 97.50% | 21.75% | 0.9240 | 3.151 ms | 4.816 ms |
| Hybrid BM25 + dense with RRF | **98.75%** | 22.00% | 0.9271 | 3.071 ms | 4.736 ms |
| Hybrid + cross-encoder | 98.13% | 22.00% | **0.9542** | 77.790 ms | 169.784 ms |

- **Quality improvement.** Hybrid raised Recall@5 by **3.13 percentage points** over BM25, a **3.27% relative increase**. The cross-encoder raised MRR@5 from 0.9271 to 0.9542 compared with hybrid and lowered Recall@5 by 0.63 points.
- **Retrieval efficiency.** BM25 had **95.75% lower P95 retrieval latency** than hybrid and **99.88% lower** P95 than reranking on this corpus. Its speed and retained recall make it the local default.
- **Answer correctness at the preceding PR revision.** Extractive selection scored **62/99 (62.63%)**. A real SmolLM2-360M CPU run using the same BM25 retrieval scored **45/99 (45.45%)**. The extractive lead was **17.17 percentage points**. That revision scored **0/10** for extractive and **1/10** for SmolLM2 on the original multi-document cases.
- **Citation accuracy and abstention.** The extractive selector produced **81.71%** relevant citations and correctly abstained or requested clarification on **18/19** cases. SmolLM2 had **73.68%** citation accuracy and **19/19** appropriate abstentions. All returned quotes matched their cited passages.
- **Access and cost.** Each selector exposed **0/6** labeled unauthorized markers and **0/4** instruction-fixture markers. SmolLM2 made 76 reported model calls using 9,949 input tokens and 1,174 output tokens. Local provider fees were **$0**. Electricity and hardware costs were outside the measurement.

These measurements cover the workspace benchmark. The inherited OpenAI-backed pipeline had no credentialed run, so no end-to-end speedup or quality gain is claimed against it. Warm retrieval timing excludes index construction, HTTP, browser rendering and LLM work. See the [benchmark results](BENCHMARK_RESULTS.md), [methodology](EVALUATION_REPORT.md) and [raw held-out report](evaluation/results/heldout.json).

## Five-minute demo after setup

```bash
python -m pip install -r requirements.txt
python -m app.knowledge.cli demo
python -m uvicorn main:app --host 127.0.0.1 --port 8000 --no-access-log
```

1. Open [the workspace](http://127.0.0.1:8000/workspace/) and sign in with the demo reader token printed by the CLI.
2. Ask **“Where do I collect a temporary badge if I forgot mine?”** Open the source next to the excerpt and select **Helpful**.
3. Ask **“What is the policy?”** to see a clarification. Sign out and use the admin token to upload a small file, change its access, and inspect activity and benchmark results.

For Docker Compose, optional local models and the separate inherited prototype, see the [deployment guide](DEPLOYMENT_GUIDE.md). Developers can use [local OpenAPI](http://127.0.0.1:8000/docs) and run `python -m pytest tests -q`.

The current branch passes 40 automated tests. The original workspace verification includes Docker startup and a Chromium workflow covering document upload, citation download and permission changes. Separate FastAPI checks returned two cited sources with the local Qwen selector, MiniLM reranker and TinyRoBERTa reader. [Original verification](EVALUATION_REPORT.md#workspace-verification) · [Multi-document evaluation](MULTIDOC_BENCHMARK.md)

## Engineering and review

- [Baseline audit](docs/BASELINE_AUDIT.md) and [before-and-after architecture](ARCHITECTURE.md)
- [Security model](SECURITY.md), [deployment guide](DEPLOYMENT_GUIDE.md) and [known limitations](KNOWN_LIMITATIONS.md)
- [Contributions and provenance](CONTRIBUTIONS.md), [interview preparation](INTERVIEW_PREPARATION.md) and [resume evidence](RESUME_BULLETS.md)

The inherited application, design assets and original CI scaffold came from [aramradif/Enterprise-AI-Platform](https://github.com/aramradif/Enterprise-AI-Platform). The upstream README describes an MIT license. The audit found no standalone license or copyright notice, and their status should be confirmed before organizational redistribution or deployment. The new implementation and verification are attributable to this feature branch and were AI-assisted.
