# V3 baseline and implementation order

Baseline is main at 95f35c3682ffdf667218e992032da252e5679c58. The existing CI reported success on that commit. Local reruns used Python 3.12 and the pinned CPU ONNX artifacts.

| V2 replay | Observed |
| --- | --- |
| Automated suite | 40 passed |
| 99-case held-out regression | 74 correct, 18/19 expected abstentions |
| Multi-document gate | 31/32 complete, 9/9 expected abstentions |
| Evidence guard | 28/30 complete, 15/16 expected abstentions |
| Retrieval Recall@5 | Dense 0.975, hybrid 0.988, rerank 0.981 |

## Defects and implementation order

1. PDF ingestion indexes flat page text. Tables, column order, partial scans and document sections need explicit handling and diagnostic results.
2. Serving can return a source quotation without enough support for the question. Preserve the existing rules as the control, reuse the existing verifiers as shadow candidates, and freeze promotion targets before held-out evaluation.
3. SQLite filters by tenant and role before retrieval, then rebuilds lexical statistics from all accessible passages. Add explicit user and group grants and use the same policy for corpus reads, downloads, history, feedback and citation validation. Evaluate a separate persistent PostgreSQL retrieval path with synthetic concurrent load before wiring it to serving.
4. Existing audit rows provide stage timing and token counts but offer limited request correlation. Extend the trace and keep offline labels, telemetry and voluntary feedback distinct.
5. The Azure account list is empty. Stage a local container validation and a costed Azure profile. Verify inherited licensing before publishing any application image or starting an Azure deployment.
6. Run release checks, archive raw results, document the supervised pilot and prepare a draft PR. Merge remains contingent on quality, security and repository gates.
