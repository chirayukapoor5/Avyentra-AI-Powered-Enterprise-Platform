# Final verifier comparison

This compares two shadow-only candidates against the existing five-pass baselines on the same 48 `semantic_verifier` questions. The serving code, existing tests and three benchmark gates are unchanged.

The two-signal gate ranks evidence by the FP32 xsmall NLI margin. It accepts a margin of at least **0.5** directly. A margin in **[−2.5, 0.5)** also needs a DistilRoBERTa QNLI logit of at least **4.0**. Candidates below −2.5 abstain without a second score. DocNLI-small uses the original question as the hypothesis and accepts an entailment-minus-non-entailment margin of at least **−3.5**. The cutoffs were selected on the prior 90 questions and frozen in commit `3233675` before the held-out replay. Selection prioritizes preserving development coverage under the xsmall unsupported-answer ceiling. It maximizes strict accuracy under that ceiling if no setting preserves coverage. [Development grid](evaluation/semantic_verifier/final_calibration.json)

The DocNLI-small graph is a **568,094,888-byte FP32** export at opset 17. On variable-length parity checks, its maximum absolute logit difference from PyTorch was **0.000002146**. The export manifest pins the original checkpoint revision, source files, graph and tokenizer. [Upstream checkpoint](https://huggingface.co/MoritzLaurer/DeBERTa-v3-small-mnli-fever-docnli-ling-2c/tree/c67a6672ff0fd8ffd5417ccf84a8f1c951dee93f) · [Export manifest](evaluation/semantic_verifier/final_docnli_export.json)

## Held-out results

| Path | Complete (/24) | Unsupported (/24) | Strict accuracy (/48) | Shadow P95 (ms) |
| --- | ---: | ---: | ---: | ---: |
| DistilRoBERTa QNLI with location fix | 18 | 2 | 40 | 72.407 |
| FP32 DeBERTa-v3-xsmall NLI | 23 | 4 | 43 | 74.400 |
| Borderline xsmall NLI + QNLI gate | 20 | 2 | 42 | 208.038 |
| FP32 DeBERTa-v3-small DocNLI | 19 | 5 | 38 | 155.297 |

The same corpus and label hash matched across all four paths. The two candidate policies each replayed five passes through the actual API shadow worker. All **480 paired serving responses** matched their controls and no path exposed a restricted source or marked secret. The gate sent **180 of 580** candidate quotes to QNLI across **125 of 240** requests. [Borderline gate replay](evaluation/semantic_verifier/final_borderline.json) · [DocNLI-small replay](evaluation/semantic_verifier/final_docnli_small.json)

The highest-scoring new candidate was the borderline gate. Its six errors were:

- `observatory-2`, `aquatics-1`, and `compute-2` abstained on the minimum visitor age, the toddler supervision rule, and the red-lamp procedure. All three were correct under xsmall alone.
- `pantry-4` gave an incomplete compound answer about the Willow ingredients list and Birch induction timing.
- `observatory-5` gave an unsupported phone-line closing time. The xsmall margin was −1.721, and QNLI’s high score corroborated the near miss.
- `compute-6` gave an unsupported minimum battery level. The xsmall margin of 0.680 cleared the high cutoff and bypassed QNLI.

The gate blocked the unsupported signer and aisle-seat capacity answers in `archive-7` and `theater-5`. Xsmall alone remained the strict-accuracy leader. Its five errors were the unsupported answers for `observatory-5`, `archive-7`, `theater-5`, and `compute-6`, plus the incomplete answer for `pantry-4`. [Xsmall case diagnostics](NLI_VERIFIER_BENCHMARK.md#fp32-nli-errors)

Keep the current serving configuration and xsmall shadow baseline. Drop both new candidates from promotion. The gate cut unsupported answers by half, lost three complete answers, and added **133.638 ms** at worker P95. DocNLI-small lost four complete answers and added an unsupported answer.

The unchanged regression suite passed all **40 tests** and all three existing gates. Offline strict correctness was **74/99**, multi-document coverage was **31/32**, and evidence-guard coverage was **28/30**, matching the prior results.

## Reproduce

Use the existing project environment for calibration and replay. For export, use an isolated environment with CPU PyTorch `2.6.0+cpu`, Transformers `4.51.3`, ONNX `1.17.0`, SentencePiece `0.2.0`, and ONNX Runtime `1.27.0`.

```bash
python -m evaluation.fetch_models --with-verifiers --with-nli-fp32
python -m evaluation.export_docnli --source .workspace/models/docnli-source --out .workspace/models/nli-deberta-small-fp32 --manifest reports/final-verifiers/docnli_export.json
python -m evaluation.final_verifier_comparison calibrate --manifest evaluation/semantic_verifier/final_docnli_export.json --calibration reports/final-verifiers/calibration.json
python -m evaluation.final_verifier_comparison holdout --manifest evaluation/semantic_verifier/final_docnli_export.json --calibration evaluation/semantic_verifier/final_calibration.json --out-dir reports/final-verifiers
```
