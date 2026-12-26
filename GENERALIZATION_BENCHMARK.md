# Cross-domain generalization benchmark

The optional TinyRoBERTa reader uses a pretrained SQuAD 2.0 model to find a supporting span and score it against a no-answer token. For compound questions, every part must produce a supported answer. The response quotes the sentence containing each selected span. The reader runs locally through ONNX Runtime. The approach follows the extractive reader pattern documented by Haystack. The benchmark uses the existing Avyentra retrieval and authorization pipeline. [Haystack reader](https://docs.haystack.deepset.ai/docs/transformersextractivereader) · [Haystack integration source](https://github.com/deepset-ai/haystack-core-integrations/tree/main/integrations/transformers) · [TinyRoBERTa model](https://huggingface.co/deepset/tinyroberta-squad2) · [ONNX export](https://huggingface.co/onnx-community/tinyroberta-squad2-ONNX)

## Held-out results

| Pipeline | Complete answers | Correct abstentions | Correct overall | P95 |
| --- | ---: | ---: | ---: | ---: |
| Current evidence rules | 10/16 | **15/16** | 25/32 | **0.357 ms** |
| TinyRoBERTa + BM25 | 14/16 | 13/16 | 27/32 | 41.495 ms |
| TinyRoBERTa + hybrid retrieval | **15/16** | 13/16 | **28/32** | 158.138 ms |

With BM25, the reader raised complete-answer accuracy by **25 percentage points**, from 62.50% to 87.50%. Hybrid retrieval added one complete answer and increased P95 by 116.644 ms relative to the BM25 reader. Both reader configurations produced two more unsupported answers than the evidence rules. Citation relevance was 93.75% for the rules, 85.71% for the BM25 reader, and 86.36% for the hybrid reader. All returned quotes matched their cited passages. No path surfaced restricted evidence in the three authorization tests.

| Held-out domain | Current rules | TinyRoBERTa + BM25 | TinyRoBERTa + hybrid |
| --- | ---: | ---: | ---: |
| Public transit | 7/8 | 8/8 | 8/8 |
| Community gardening | 6/8 | 6/8 | 6/8 |
| Festival operations | 6/8 | 7/8 | 8/8 |
| Residential services | 6/8 | 6/8 | 6/8 |

The reader also abstained on the earlier undocumented birthdate case, G041. It still answered unsupported questions about a wheelbarrow manufacturer, soil pH, and a refundable deposit. The evidence rules remain the default. The reader is configurable through `AVYENTRA_READER_DIR`. The real model returned two authorized citations and withheld a private birthdate through a local FastAPI test. [Question-by-question results](evaluation/generalization/results.json)

## Scope and reproduction

The synthetic corpus and questions were frozen in commit `ae0fd7c`. Library lending and museum admissions supplied the 16 development questions. The 32 held-out questions and their source documents came from four other domains. Each comparison accessed only its split's corpus. The pretrained model ran without fine-tuning, with a threshold of zero for the score difference between a span and no answer. The held-out set contained sixteen answerable and sixteen unanswerable questions, including three authorization cases. Complete answers required every labeled fact and the exact expected sections. Five runs per question measured warm, serial CPU latency on Windows with Python 3.12.10. Timings cover retrieval and reading. This evaluation tests transfer between authored domains. Performance on real customer documents and other languages remains unmeasured.

```bash
python -m evaluation.fetch_models --with-reader
python -m evaluation.generalization_benchmark --split heldout --reader .workspace/models/tinyroberta --dense .workspace/models/minilm --passes 5 --out reports/generalization.json
```
