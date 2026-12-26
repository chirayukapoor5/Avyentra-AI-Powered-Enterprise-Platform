# Verified TinyRoBERTa fallback

Set `AVYENTRA_SHADOW_POLICY=verified_fallback` alongside `AVYENTRA_SHADOW_READER_DIR` to evaluate the policy. The rules still serve the API response. Their completed answers and requests for clarification bypass TinyRoBERTa. When the rules report insufficient evidence, the reader proposes an extractive answer for each part of the question. A candidate must pass the subject, relationship and value checks supported by the verifier. Compound answers require a passing candidate for every part.

The verifier distinguishes related facts such as a delivery fee and a deposit, a storage location and a manufacturer, and a closing time and an opening time. It checks the quoted sentence and the span that the reader selected. Questions outside its recognized fact patterns stay abstentions when the reader is invoked. This is a conservative pattern-based verifier with limited language and fact coverage.

## Fresh paired results

The cohort contains 34 synthetic questions across maker equipment, supply orders, campus services and a museum. Sixteen questions have answers and 18 are unanswerable. The negative cases deliberately include plausible wrong facts about documented subjects and two authorization cases. The fixture and labels were committed before the implementation and replay.

| Path | Answered | Complete answers | Unsupported answers | Strict accuracy |
| --- | ---: | ---: | ---: | ---: |
| Serving rules | 30/34 | 13/16 | 15/18 | 16/34 |
| TinyRoBERTa on every question in shadow | 18/34 | 14/16 | 4/18 | 28/34 |
| Verified fallback in shadow | 31/34 | 14/16 | 15/18 | 17/34 |

The verified fallback recovered one complete answer, a temporary key pickup question, and added zero unsupported answers. The serving rules had already answered 15 of the 18 unanswerable questions, so a policy that intervenes only after abstention preserves those errors. Plain TinyRoBERTa gave the same decisions on the four fresh cases eligible for fallback. In a separate replay of the earlier cohort, the verified fallback withheld both known unsupported proposals about a manufacturer and a refundable deposit. The fresh results support further shadow testing and verification of the serving rules before promotion.

| Latency or workload | Reader on every question | Verified fallback |
| --- | ---: | ---: |
| Rules-only control API P95 | 23.462 ms | 23.879 ms |
| Shadow-enabled serving API P95 | 23.334 ms | 23.315 ms |
| P95 for shadow pipeline when reader invoked | 27.834 ms | 15.022 ms |
| Reader invocations across five runs | 170/170 | 20/170 |

The two called-reader latency figures describe different question mixes. The serving API comparisons use the existing serial in-process replay and alternate each sampled request with its own rules-only control. Across both modes, the served answer and citations matched the control on all 340 pairs. Strict quality uses 34 distinct cases. Repetitions provide latency samples. The synthetic cohort emphasizes near-miss negatives, so the percentage of unsupported answers describes these cases. No fixture path emitted a restricted source or marked secret. [Unverified reader replay](evaluation/verified_fallback/reader_results.json) · [Verified fallback replay](evaluation/verified_fallback/verified_results.json)

## Reproduce

```bash
python -m evaluation.fetch_models --with-reader
python -m evaluation.shadow_benchmark --reader .workspace/models/tinyroberta --dataset evaluation/verified_fallback --policy reader --passes 5 --out reports/fallback-reader.json
python -m evaluation.shadow_benchmark --reader .workspace/models/tinyroberta --dataset evaluation/verified_fallback --policy verified_fallback --passes 5 --out reports/fallback-verified.json
```
