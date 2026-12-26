# Evidence verification for the serving rules

Set `AVYENTRA_SHADOW_POLICY=verified_rules` to replay the extractive rules in the existing bounded shadow worker. It uses the same authorized corpus snapshot and retrieval configuration as the serving request. For each requested fact, the policy checks candidate quotes for the requested subject, relationship, qualifiers and expected value type. For example, a clock time in an opening clause cannot establish a closing time in the next clause. The policy also checks for superseded evidence on current questions. Compound answers require a passing quote for every part. The API returns and records the existing rules response while the worker records comparison metrics.

## Held-out quality

The [frozen labels](evaluation/verified_rules/heldout.json) cover 42 synthetic questions across studio operations, rail services, school administration and a museum. The 14-document corpus includes a restricted document and a document from another tenant. The labels were committed before the implementation and replay. The 22 unanswerable cases emphasize questions with nearby facts that could be mistaken for the requested evidence.

| Metric | Serving rules | Verified rules in shadow | Change |
| --- | ---: | ---: | ---: |
| Complete answers among answerable questions | 19/20 (95%) | 19/20 (95%) | 0 pp |
| Unsupported answers among unanswerable questions | 19/22 (86.36%) | 0/22 (0%) | −86.36 pp |
| Strict accuracy across all questions | 22/42 (52.38%) | 41/42 (97.62%) | +45.24 pp |
| Restricted sources or forbidden markers in outputs | 0 | 0 | 0 |

A complete answer includes the required facts and labeled citations. Strict accuracy counts complete answers and correct abstentions. Verification recovered the enrollment transfer form (`ET-21`) by selecting the citation that names it. It also withheld a correct tablet loan duration, “five school days,” because that unit modifier falls outside the current duration pattern. The balanced gains and losses kept aggregate coverage at 95%. Verification uses fixed patterns and can abstain on valid answers phrased outside those patterns.

## Latency and workload

| Measurement | P50 | P95 |
| --- | ---: | ---: |
| Serving API, shadow off | 20.706 ms | 23.442 ms |
| Serving API, shadow on at 100% sampling | 21.135 ms | 23.432 ms |
| Verified rules candidate pipeline in the worker | 0.384 ms | 0.773 ms |
| Shadow elapsed from submission to candidate result | 4.606 ms | 5.810 ms |

Five serial FastAPI TestClient passes produced 210 pairs, 210 candidate evaluations, zero reader invocations and zero differences in the served results. The API P95 changed by −0.009 ms (about −0.04%). Worker pipeline time includes ranker creation, retrieval and answer verification. This local replay measures the shadow policy under serial load. The results describe a synthetic challenge set and leave production traffic, concurrent contention and latency under inline verification unmeasured. Keep the candidate in shadow for evaluation on representative traffic.

## Cross-domain regression check

A separate one-pass replay used the 32 questions from the [earlier generalization cohort](evaluation/generalization/heldout.json). Verification reduced unsupported answers from **1/16 to 0/16**, but complete-answer coverage dropped from **10/16 (62.5%) to 2/16 (12.5%)**, and strict accuracy fell from **25/32 to 18/32**. It lost correct answers about bike permissions, planting temperature, watering days and required paperwork, along with three compound answers. The coverage regression rules out enabling this verifier across all serving questions. [Cross-domain replay data](evaluation/verified_rules/generalization_replay.json)

## Reproduce

```bash
python -m evaluation.shadow_benchmark --dataset evaluation/verified_rules --policy verified_rules --passes 5 --out reports/verified-rules.json
python -m evaluation.shadow_benchmark --dataset evaluation/generalization --policy verified_rules --passes 1 --out reports/verified-rules-generalization.json
```

For application shadowing, use the default extractive serving path. `AVYENTRA_SHADOW_SAMPLE_RATE` defaults to 0.10 and `AVYENTRA_SHADOW_CAPACITY` defaults to four active and queued requests per process. The `verified_rules` policy requires no model weights or API key. [Recorded replay](evaluation/verified_rules/shadow_results.json)
