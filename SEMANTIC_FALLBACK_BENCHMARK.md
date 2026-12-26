# Verified fallback for DistilRoBERTa

`verified_semantic_fallback` runs DistilRoBERTa at the existing 0.97 threshold. For each unresolved part, TinyRoBERTa proposes exact quotes from the top five authorized passages. The pool also includes eligible sentences found by lexical overlap, capped at six quotes per unresolved part. Each proposed sentence must pass DistilRoBERTa’s 0.27 recovery floor, score at least 0.50 with independently trained ELECTRA, and support a TinyRoBERTa span that beats the no-answer token by at least four logit points when the model reads just that sentence. The cascade retains parts already verified and returns an answer only when every part passes. Citations contain the verbatim quotes.

The fallback never reruns a fully supported answer or a clarification. It runs in the bounded shadow worker with the same authorized corpus snapshot as the live request. Audit records include the decision, elapsed time and number of pairs scored. The API response and saved history come from the serving rules. All models run on local CPU. Their pinned model artifacts are checked by the downloader and benchmark.

## Model comparison

The first fallback only considered reader proposals and used a higher corroboration threshold. On a frozen 60-question set covering bakeries, broadcasting, couriers, hotels, laundries and marinas, it attempted recovery on **185/300** requests and accepted none. Complete answers stayed at **21/30** and unsupported answers at **2/30**. The shadow worker P95 increased from **57.158 ms** to **101.706 ms**. That comparison used five serial TestClient passes for DistilRoBERTa and the first fallback and one for the other shadow paths. The MiniLM and llama.cpp variants used the same labels and one serial pass through the direct answer pipeline. Their timings include retrieval or reranking and quote selection, with a warmed ranker and no API persistence. [Model comparison in the README](README.md#local-model-comparison-on-the-same-questions) · [All 60 cases and raw runs](evaluation/semantic_fallback)

The original cascade measurements used the implementation at `1d4e060`. For the revised cascade, the development sweep used 198 previously seen questions, including the first 60-question recovery set. Opening the pool to eligible sentences and lowering the recovery floor with independent confirmation recovered nine complete answers without adding an unsupported answer on the development sweep. The independent recovery run below uses separately frozen labels.

## Fresh recovery results

The second set contains 48 synthetic questions about tailoring, recycling, floristry, a photo lab, cabinetry and a sports desk. It includes 24 answerable questions, six of which are compound, and 24 unanswerable questions, two of which test role or tenant access. The 20 documents and labels were frozen at `d189410`, before the revised cascade was evaluated. [Source documents and labels](evaluation/semantic_recovery)

| Shadow path | Complete answers | Unsupported answers | Strict accuracy | Worker P95 | Paired API control P95 | Shadow-enabled API P95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| DistilRoBERTa | 17/24 (70.83%) | 1/24 (4.17%) | 40/48 (83.33%) | 54.182 ms | 27.443 ms | 27.052 ms |
| DistilRoBERTa with verified recovery | 19/24 (79.17%) | 1/24 (4.17%) | 42/48 (87.50%) | 181.382 ms | 26.322 ms | 28.724 ms |

Coverage improved by **8.33 percentage points**. The fallback recovered the Poppy negative’s **six lab days** retention period and both facts in the Alder jointer checklist and Hazel panel rework question. It accepted no additional unsupported or incomplete answers in the replay. Both paths gave the same unsupported answer about who created a recycling transfer form. No result included a restricted source or marked secret.

Five serial TestClient passes per policy produced **480 matched API response pairs**. The cascade tried recovery on **150/240** requests and accepted quotes on **10/240**, corresponding to two distinct questions across five passes. Recovery took **177.828 ms P95** when invoked. Overall worker P95 increased **127.200 ms**. Its paired serving API P95 increased **2.402 ms (9.13%)** at 100% sampling. The cascade stays in shadow. The replay measures serial local behavior on synthetic data. [DistilRoBERTa replay](evaluation/semantic_recovery/roberta_results.json) · [Verified fallback replay](evaluation/semantic_recovery/fallback_results.json)

## Reproduce

```bash
python -m evaluation.fetch_models --with-reader --with-verifiers --compare-llms
python -m evaluation.shadow_benchmark --dataset evaluation/semantic_recovery --policy verified_semantic --verifier .workspace/models/qnli-roberta --verifier-model qnli-roberta --min-score 0.97 --passes 5 --out reports/distilroberta.json
python -m evaluation.shadow_benchmark --dataset evaluation/semantic_recovery --policy verified_semantic_fallback --verifier .workspace/models/qnli-roberta --verifier-model qnli-roberta --reader .workspace/models/tinyroberta --fallback-verifier .workspace/models/qnli-electra --passes 5 --out reports/semantic-fallback.json
python -m evaluation.shadow_benchmark --dataset evaluation/semantic_fallback --policy verified_rules --passes 1 --out reports/fixed.json
python -m evaluation.shadow_benchmark --dataset evaluation/semantic_fallback --policy verified_semantic --verifier .workspace/models/qnli-electra --verifier-model qnli-electra --passes 1 --out reports/electra.json
python -m evaluation.shadow_benchmark --dataset evaluation/semantic_fallback --policy reader --reader .workspace/models/tinyroberta --passes 1 --out reports/tinyroberta.json
python -m evaluation.local_model_comparison --dataset evaluation/semantic_fallback --llama-server /path/to/llama-server --model-dir .workspace/models --out reports/local-models.json
```

Use the [deployment guide](DEPLOYMENT_GUIDE.md) to enable the policy in an extractive-serving instance. The environment defaults to 10% shadow sampling, while the paired replay samples 100%.
