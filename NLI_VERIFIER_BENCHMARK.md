# DeBERTa NLI verification in shadow

## Shortlist bottleneck

For `theater-2`, BM25 ranked `theater-1.md#Access` first. The passage supported three of the four normalized focus terms and received a weighted passage score of **0.733193**, above the **0.25** cutoff for a named subject. Its gold sentence, “Juniper performance captions are displayed above the stage,” failed the `where` question’s required location shape. `PLACE` omitted `above`, so the sentence was discarded before scoring or the three-candidate cap. The two remaining candidates passed the location shape via “to the Juniper performance” and “on the previous day.”

`PLACE` now recognizes `above` and `below` followed by a location phrase. The subject, exact identifier, passage score, missing-evidence, staleness and candidate-limit checks still apply. The test also covers filtering a retired location statement. The resulting quote is still copied verbatim from the document.

## Model and calibration

The MIT-licensed DeBERTa-v3-xsmall model has a binary head trained on MultiNLI, FEVER-NLI, ANLI and LingNLI. Both ONNX exports come from the same upstream revision. The quantized graph is **87,246,195 bytes** and the FP32 graph is **284,191,249 bytes**. The download pins the revision and hashes of the ONNX graph, tokenizer and label configuration. [Upstream model and training data](https://huggingface.co/MoritzLaurer/DeBERTa-v3-xsmall-mnli-fever-anli-ling-binary/tree/b80e2b3219194b8685948dedfb73d594ed088732) · [Artifact manifest](evaluation/fetch_models.py)

The two inputs were the question itself and a question-derived claim filled with a TinyRoBERTa span from the same quote. The claim path also tests positive and negative hypotheses for recognized permission questions. Both formats use the evidence as the premise, with the section heading when available. The score comparison used the entailment logit and the margin obtained by subtracting the non-entailment logit.

Thresholds were selected on the prior 90 questions only. Those questions came from the generalization dev and held-out splits and the prior fixed-verifier cohort. The sweep maximized strict accuracy under a ceiling of the QNLI control’s unsupported-answer count, with ties preferring complete answers, then fewer unsupported answers. The chosen configuration and the full grid were committed before replaying the 48-question semantic-verifier set. [Calibration record](evaluation/semantic_verifier/nli_calibration.json)

| Calibration path | Best score | Logit floor | Complete answers | Unsupported answers | Strict accuracy |
| --- | --- | ---: | ---: | ---: | ---: |
| DistilRoBERTa QNLI | QNLI logit | 3.476 | 33/44 | 5/46 | 74/90 |
| FP32 DeBERTa, question | NLI margin | −2.0 | 30/44 | 1/46 | 75/90 |
| FP32 DeBERTa, question | Entailment logit | −1.0 | 31/44 | 4/46 | 73/90 |
| FP32 DeBERTa, span-filled claim | NLI margin | −1.0 | 30/44 | 4/46 | 72/90 |
| INT8 DeBERTa, question | Entailment logit | −1.0 | 30/44 | 2/46 | 74/90 |
| INT8 DeBERTa, span-filled claim | NLI margin | 1.5 | 27/44 | 1/46 | 72/90 |

The winning FP32 threshold is an empirical answer-selection cutoff. A margin between −2 and 0 still ranks the non-entailment logit higher, so a passing result at that threshold is insufficient to establish logical entailment. The label calibration and the replay measure quote selection on these corpora.

## Held-out results

| Policy | Complete answers | Unsupported answers | Strict accuracy | Worker P95 |
| --- | ---: | ---: | ---: | ---: |
| Previous DistilRoBERTa QNLI | 17/24 | 2/24 | 39/48 | 69.486 ms |
| DistilRoBERTa QNLI with the location fix | 18/24 | 2/24 | 40/48 | 72.407 ms |
| FP32 DeBERTa NLI, calibration winner | 23/24 | 4/24 | 43/48 | 74.400 ms |
| INT8 DeBERTa NLI, best compact calibration variant | 22/24 | 7/24 | 39/48 | 62.938 ms |

Each new policy used five serial FastAPI TestClient passes with 100% shadow sampling. All 720 live responses matched their paired controls and there were zero restricted sources or marked secrets. FP32 serving API P95 was **24.019 ms** against **23.735 ms** in its control. INT8 API P95 was **25.203 ms** against **24.603 ms** in its control. [Matched QNLI replay](evaluation/semantic_verifier/qnli_shape_fixed.json) · [FP32 replay](evaluation/semantic_verifier/nli_fp32.json) · [INT8 replay](evaluation/semantic_verifier/nli_int8.json)

With the location fix, DistilRoBERTa scores the captions case at **4.458** and returns the gold sentence. That is the only change in case correctness from the previous QNLI replay. The remaining coverage gain under FP32 comes from changing the verifier on the same shortlist.

### QNLI compound diagnostics

The weakest best score identifies the failing part at the **3.476** QNLI logit threshold. A null value means at least one part sent no evidence pair to the model. The replay lists the text, candidate count and min/max scores for every part.

| Case | Part that failed under QNLI | Best logit for failing part | Best logit for other part | FP32 NLI outcome |
| --- | --- | ---: | ---: | --- |
| `observatory-4` | How to move the Ember dome booking | 1.912 | 4.958 | Complete |
| `archive-4` | How to request a digital Reed collection copy | 1.917 | 5.616 | Complete |
| `compute-4` | When to return the Hazel cart | 2.203 | 4.720 | Complete |

### FP32 NLI errors

Ranges are per-part minimum and maximum entailment margins across the candidates the model scored. The calibrated acceptance floor is **−2.000**.

| Case | Error | Verifier pairs | Part 1 min / max | Part 2 min / max |
| --- | --- | ---: | ---: | ---: |
| `observatory-5` | Wednesday afternoon schedule used as an exact closing time | 2 | −5.840 / −1.721 | — |
| `archive-7` | Requirement for a signed manifest used as evidence of who signs it | 2 | −3.309 / −0.458 | — |
| `pantry-4` | Selected allergy guidance in place of the ingredients list. Induction timing was correct. | 4 | 0.697 / 1.146 | −0.875 / 1.611 |
| `theater-5` | Availability of aisle seating used as evidence of its capacity | 2 | −5.034 / −1.236 | — |
| `compute-6` | Battery-check procedure used as evidence of a minimum charge level | 3 | −5.287 / 0.680 | — |

FP32 fixed the previous unsupported shelf-assignment case (`archive-8`) and retained the phone-line error. It introduced three new unsupported answers. Its battery-level mistake scored **0.680**, above the **−0.873** best score for the valid captions answer and the **0.130** best score for the valid phone-mount part of `observatory-4`. A single stricter cutoff cannot reject that error and retain both correct decisions. The new NLI policies remain in shadow.

### Regression gates

All 40 tests passed. Offline extractive correctness remained **74/99**, with **18/19** appropriate abstentions. Multi-document coverage remained **31/32**, with **9/9** appropriate abstentions. Evidence-guard coverage remained **28/30**, with **15/16** appropriate abstentions.

## Reproduce

```bash
python -m evaluation.fetch_models --with-verifiers --with-reader --with-nli --with-nli-fp32
python -m evaluation.nli_calibration --out reports/nli-calibration.json
python -m evaluation.shadow_benchmark --dataset evaluation/semantic_verifier --passes 5 --policy verified_semantic --verifier .workspace/models/qnli-roberta --verifier-model qnli-roberta --min-score 0.97 --out reports/qnli-shape-fixed.json
python -m evaluation.shadow_benchmark --dataset evaluation/semantic_verifier --passes 5 --policy verified_nli --verifier .workspace/models/nli-deberta-xsmall-fp32 --verifier-model nli-deberta-xsmall-fp32 --min-score 0.11920292202211755 --nli-input question --nli-score margin --out reports/nli-heldout.json
python -m evaluation.shadow_benchmark --dataset evaluation/semantic_verifier --passes 5 --policy verified_nli --verifier .workspace/models/nli-deberta-xsmall --verifier-model nli-deberta-xsmall --min-score 0.2689414213699951 --nli-input question --nli-score entailment --out reports/nli-int8-heldout.json
```
