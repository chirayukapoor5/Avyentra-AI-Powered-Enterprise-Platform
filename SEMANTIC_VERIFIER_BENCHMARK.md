# Semantic evidence verification in shadow

## Shortlisting and section-context follow-up

Both question paths now use the same shortlist and its subject, staleness, missing-evidence and value-shape checks. The anchor check ignores sentence-initial capitalization by itself, so `Up` in the Juniper ticket exchange question no longer blocks evidence. QNLI scores the section heading with the sentence when a heading is available. The response still cites the sentence verbatim. Each replay measurement includes `verifier_pairs` and `verifier_top_logit`, which is null when no pair was scored.

| Path | Complete answers before → after | Unsupported before → after | Strict accuracy before → after | Shadow P95 before → after |
| --- | ---: | ---: | ---: | ---: |
| Serving rules | 20/24 → 19/24 | 24/24 → 18/24 | 20/48 → 25/48 | — |
| QNLI ELECTRA | 12/24 → 10/24 | 1/24 → 1/24 | 35/48 → 33/48 | 130.267 → 180.494 ms |
| QNLI DistilRoBERTa | 16/24 → 17/24 | 2/24 → 2/24 | 38/48 → 39/48 | 66.680 → 69.486 ms |

The before and after runs used the same 48 labels, pinned model weights and thresholds. DistilRoBERTa recovered the Juniper exchange deadline and the Mica pool adult requirement, and missed the Juniper captions location it previously answered. Its two unsupported answers were the same cases as before. [Updated DistilRoBERTa replay](evaluation/semantic_verifier/roberta_updated.json) · [Updated ELECTRA replay](evaluation/semantic_verifier/electra_updated.json)

### Remaining DistilRoBERTa failures

| Case | Expected fact or unsupported request | Result | Scored pairs | Top raw logit |
| --- | --- | --- | ---: | ---: |
| `observatory-2` | Minimum visitor age | Missed | 3 | 2.969 |
| `observatory-3` | Phone mounting requirement | Missed | 2 | 0.470 |
| `observatory-4` | Booking change and phone mount | Missed | 5 | 4.958 |
| `archive-4` | Digital copy request and accession paperwork | Missed | 5 | 5.616 |
| `theater-2` | Captions location | Missed | 2 | −5.178 |
| `compute-2` | Action after the lamp turns red | Missed | 3 | 2.086 |
| `compute-4` | Cart return deadline and checklist filing location | Missed | 6 | 4.720 |
| `observatory-5` | Booking phone line closing time | Unsupported answer | 2 | 5.937 |
| `archive-8` | Shelf assignment after inspection | Unsupported answer | 2 | 4.403 |

The 0.97 threshold corresponds to a raw logit of about 3.476. Compound answers require a passing quote for every part. A high case-level maximum can accompany abstention when another part is below threshold. Every residual case above reached QNLI on at least one pair.

### Regression gates

| Suite | Previous quality | Updated quality | Result |
| --- | --- | --- | --- |
| Offline held-out | 69/99 correct, 18/19 appropriate abstentions | 74/99 correct, 18/19 appropriate abstentions | Pass |
| Multi-document | 31/32 complete, 9/9 appropriate abstentions | 31/32 complete, 9/9 appropriate abstentions | Pass |
| Evidence guard | 28/30 complete, 15/16 appropriate abstentions | 28/30 complete, 15/16 appropriate abstentions | Pass |

All 38 automated tests passed. The previous benchmark counts come from the prior PR revision’s CI artifacts. [Previous CI run](https://github.com/chirayukapoor5/Avyentra-AI-Powered-Enterprise-Platform/actions/runs/51934611056)

## Original semantic verifier

The results below were recorded at revision `2475409`, before the shortlisting and section-context follow-up.

Avyentra can replay the extractive serving rules and use a local QNLI cross-encoder to score whether each shortlisted quote answers the question. It checks each part of a compound question and only returns a shadow answer when every part has a passing quote. It preserves the document authorization, citation checks and existing retrieval shortlists. Before inference, it checks that each exact quote contains the question’s detected names or identifiers and excludes instruction-like, superseded and explicitly missing evidence according to the existing rules. The model scores question and quote pairs in a bounded batch. It can select a better quote from the shortlist or abstain. The original serving answer is the response saved to history and sent to the user.

The comparison uses two Apache-2.0 models from Sentence Transformers. QNLI models are trained to score whether a passage answers a question. Both used the pinned 8-bit CPU ONNX exports and the existing ONNX Runtime encoder, with zero inference API charges. The ELECTRA ONNX file is 110.8 MB and the DistilRoBERTa file is 82.8 MB. [Sentence Transformers source](https://github.com/huggingface/sentence-transformers) · [QNLI training task and models](https://sbert.net/docs/cross_encoder/pretrained_models.html#squad-qnli) · [ELECTRA weights](https://huggingface.co/cross-encoder/qnli-electra-base/tree/c7dea87c98b2269a935686c31336e97e837cbbeb/onnx) · [DistilRoBERTa weights](https://huggingface.co/cross-encoder/qnli-distilroberta-base/tree/7dd04ee0a6040c06fb381ad7edcb8585f4d937fd/onnx)

## Threshold selection

The thresholds were chosen on 90 previously published questions spanning the generalization development and test sets and the fixed verifier challenge set. The thresholds maximize strict accuracy over the tested grid (0.50, 0.70, 0.80, 0.90, 0.95, 0.97, 0.98, 0.99 and 0.995). The scores are ranking signals and have no probability calibration against production traffic.

| Path | Complete-answer coverage | Unsupported answers | Strict accuracy |
| --- | ---: | ---: | ---: |
| Serving rules | 33/44 | 20/46 | 59/90 |
| Fixed verifier | 24/44 | 0/46 | 70/90 |
| QNLI ELECTRA (0.50) | 33/44 | 0/46 | 79/90 |
| QNLI DistilRoBERTa (0.97) | 33/44 | 6/46 | 73/90 |

## Fresh six-domain evaluation

The fresh set contains 48 synthetic questions about an observatory, an aquatics center, an archive, a food pantry, a theater and computing operations. It covers permission, procedure and schedule questions, six compound questions and 24 unanswerable cases designed with near-miss evidence. Two cases ask for restricted or cross-tenant facts. The 20-document corpus and question labels were frozen before implementing and running the candidate pipelines. [Held-out labels](evaluation/semantic_verifier/heldout.json)

| Path | Complete-answer coverage | Unsupported on unanswerable | Strict accuracy | Complete compound answers |
| --- | ---: | ---: | ---: | ---: |
| Serving rules | 20/24 (83.33%) | 24/24 (100%) | 20/48 (41.67%) | 4/6 |
| Fixed verifier | 0/24 (0%) | 0/24 (0%) | 24/48 (50%) | 0/6 |
| QNLI ELECTRA | 12/24 (50%) | 1/24 (4.17%) | 35/48 (72.92%) | 2/6 |
| QNLI DistilRoBERTa | 16/24 (66.67%) | 2/24 (8.33%) | 38/48 (79.17%) | 3/6 |

Complete answers require all labeled facts and exact source sections. Strict accuracy credits complete answers and correct abstentions. DistilRoBERTa gained **66.67 percentage points** in coverage over the fixed verifier and **37.50 points** in strict accuracy over the serving rules. ELECTRA produced one fewer unsupported answer and completed four fewer answerable questions than DistilRoBERTa. All paths returned zero restricted sources and forbidden markers.

DistilRoBERTa incorrectly answered questions about the observatory phone line's closing time and a storage shelf after archive inspection. ELECTRA incorrectly answered a question about ticket refunds using evidence about ticket exchanges. Those errors illustrate how a question-passage classifier can mistake a related policy for evidence. Both semantic candidates also abstained on some answerable questions, including cases with questions about permission or conditions. Keep both in shadow. DistilRoBERTa had the best coverage and strict accuracy among the verifiers on the fresh set.

### Latency

| Shadow policy | Paired control API P95 | Shadow-enabled serving API P95 | API P95 change | Background candidate P95 |
| --- | ---: | ---: | ---: | ---: |
| Fixed verifier | 23.787 ms | 23.955 ms | +0.168 ms (+0.71%) | 0.959 ms |
| ELECTRA | 24.282 ms | 25.810 ms | +1.528 ms (+6.29%) | 130.267 ms |
| DistilRoBERTa | 23.948 ms | 24.529 ms | +0.580 ms (+2.42%) | 66.680 ms |

Each policy ran five serial FastAPI TestClient passes at 100% sampling with its own alternating rules-only control. The worker latency includes ranking, filtering and model inference. All **720 paired API responses** matched their controls, and both QNLI variants scored **710 pairs across 235 requests** each. The 48 distinct questions determine quality, and the repeated requests provide timing samples. Production load, concurrent queue behavior and latency with inline verification remain unmeasured. [Fixed replay](evaluation/semantic_verifier/fixed_results.json) · [ELECTRA replay](evaluation/semantic_verifier/electra_results.json) · [DistilRoBERTa replay](evaluation/semantic_verifier/roberta_results.json)

## Reproduce

Install the project's dependencies on an AVX2-capable host, then download the pinned local models and replay the fresh questions.

```bash
python -m evaluation.fetch_models --with-verifiers
python -m evaluation.shadow_benchmark --dataset evaluation/semantic_verifier --policy verified_rules --passes 5 --out reports/qnli-fixed.json
python -m evaluation.shadow_benchmark --dataset evaluation/semantic_verifier --policy verified_semantic --verifier .workspace/models/qnli-electra --verifier-model qnli-electra --min-score 0.5 --passes 5 --out reports/qnli-electra.json
python -m evaluation.shadow_benchmark --dataset evaluation/semantic_verifier --policy verified_semantic --verifier .workspace/models/qnli-roberta --verifier-model qnli-roberta --min-score 0.97 --passes 5 --out reports/qnli-roberta.json
```

For application shadowing, start the default extractive serving path with `AVYENTRA_SHADOW_POLICY=verified_semantic` and `AVYENTRA_SHADOW_VERIFIER_DIR` pointing to the downloaded QNLI directory. Set `AVYENTRA_SHADOW_VERIFIER_MIN_SCORE` for a model-specific threshold. Shadow sampling defaults to 10% and the queue holds up to four active and pending requests per process. [Deployment guide](DEPLOYMENT_GUIDE.md)
