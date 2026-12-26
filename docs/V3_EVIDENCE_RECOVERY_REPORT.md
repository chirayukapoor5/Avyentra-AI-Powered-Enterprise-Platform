# Avyentra V3 evidence-recovery release review

**Decision.** Keep evidence recovery in shadow on draft PR #3. The frozen held-out replay showed a two-thirds reduction in unsupported answers and a net increase in complete answers. The candidate completed 32 of 94 answerable cases, below the required 38. It also lost five of the control's 19 complete answers.

## Frozen comparison

The candidate and thresholds were committed at 2235dbe before running the follow-up held-out replay. The 54 OSHA development cases and 108 DOE/NIST held-out cases use the original source and label hashes, PDFs, scoring and promotion thresholds. The DOE and NIST cases had already been used for the previous release comparison. A future confirmatory test needs fresh, independently reviewed cases. The candidate reused the existing DistilRoBERTa QNLI and TinyRoBERTa span models. [Research and design](V3_EVIDENCE_RECOVERY_RESEARCH.md) · [Preregistration](V3_EVIDENCE_RECOVERY_FREEZE.md)

| Metric | Development control | Development recovery | Held-out control | Held-out recovery |
| --- | ---: | ---: | ---: | ---: |
| Complete answers on answerable cases | 21/47 | 24/47 | 19/94 | 32/94 |
| Unsupported answers | 22/54 | 3/54 | 54/108 | 18/108 |
| Appropriate abstentions on unanswerable cases | 3/6 | 6/6 | 7/12 | 11/12 |
| Strict correct answers or expected safe responses | 25/54 | 31/54 | 28/108 | 45/108 |
| Exact authorized citations | 48/48 | 27/27 | 89/89 | 52/52 |
| Citations matching a labeled claim and page | 24/48 | 24/27 | 24/89 | 34/52 |

The development candidate retained all 21 previously complete answers and gained three. In the holdout it retained 14, gained 18 and lost five. Complete answers increased from 13 to 23 in DOE and from six to nine in NIST. Unsupported answers declined from 32 to 11 in DOE and from 22 to seven in NIST. The earlier borderline cascade recorded 13 complete and 11 unsupported held-out answers, while this recovery candidate recorded 32 complete and 18 unsupported.

## Gate results and runtime

| Gate | Development | Held-out |
| --- | --- | --- |
| At least 50% unsupported-answer reduction | Pass, 86.4% | Pass, 66.7% |
| At least 90% of the control's total complete-answer count | Pass, 24 versus 21 | Pass, 32 versus 19 |
| At least 40% of answerable cases complete | Pass, 51.1% | **Fail, 34.0%** |
| Exact authorized citation integrity | Pass, 27/27 | Pass, 52/52 |
| No decrease in gold citation precision | Pass, 88.9% versus 50.0% | Pass, 65.4% versus 27.0% |

The relative coverage gate compares totals. The five lost case IDs in the report matter for workflows where a previously reliable question must stay reliable. The counting rule treats incomplete answers with verified excerpts separately from unsupported answers and flags both outcomes at the case level.

All 162 response bodies matched the original serving control after removing the generated answer IDs during live shadow replay. Shadow worker decisions matched the offline candidate status on all cases. Held-out API P95 was 116.8 ms for the control and 114.3 ms with shadow enabled in this sequential run. Candidate worker P95 was 1,431.5 ms. Recovery windows used the reader on 90 of 108 held-out requests. The observed worker latency and one-host sampling provide a screening result. The 500 ms candidate serving P95, 300 ms permitted increment and concurrent workload still require direct validation before promotion. Local CPU workloads overlapped during the run, so small control timing differences have limited meaning. [Frozen outputs and gate decisions](../evaluation/industrial/runs/)

## Remaining reliability bottlenecks

The development diagnostic found all frozen anchors available in stored chunks for all 47 answerable cases. The bounded candidate pools exposed all required anchors in just 26 of them. Procedure cases accounted for 15 of 19 with all anchors in proposals. Table cases accounted for one of six, and none of the three multi-document cases met that proposal criterion. These are optimistic availability counts that allow support to appear anywhere in the candidate pool. They are distinct from correct final answers. This evidence points to table-row retrieval and explicit multi-document evidence planning as the next engineering work before another threshold study. [Calibration and proposal diagnostic](../evaluation/industrial/runs/recovery-calibration.json)

## Security, operations and milestones

| Milestone | Follow-up evidence | Remaining gate |
| --- | --- | --- |
| Industrial benchmark | Replayed 162 cases with the original family split and fixed labels. Published paired transitions and proposal diagnostics. | Independent technical label review and a fresh confirmatory split. |
| Answer reliability | Recovered 18 held-out complete answers and reduced unsupported answers by 66.7%. | Close the six-answer gap to the absolute threshold on a fresh evaluation, preserve formerly complete cases, and validate candidate API latency. |
| Scalable retrieval | Reran the isolated pgvector tenant, role, group, user and revision probes. The 1,000-vector smoke returned zero unauthorized hits across its tested load scenarios. | The original 30,000-vector recall result still limits promotion of pgvector. Serving stays on SQLite. |
| Security | Passed 49 local tests, including private and superseded evidence, instruction-like source text, grant revocation during inference and ambiguous-request handling. Reran live Docker, browser and pgvector checks. | Entra, cloud secrets, and distributed protections require a configured Azure environment and integration evidence. |
| Azure | Compiled internal staging Bicep again. Azure CLI had no signed-in subscription. | Subscription and offer verification, inherited-code notice, persistent serving storage, Entra sign-in and a rollback drill. No cloud resources were created. |
| LLMOps | Added reproducible calibration, exact served-response parity checks, and recovery inference counters. Replayed all three existing regression gates and updated CI artifact upload to the supported Node.js 24 runtime. | Dedicated concurrent latency and saturation tests, then a controlled promotion and rollback drill if quality qualifies. [GitHub action release notes](https://github.com/actions/upload-artifact/releases/tag/v6.0.0) |
| Pilot | The public-document protocol and prepared workflows are available. | A supervised pilot still requires release acceptance and volunteers. No participation or productivity results were recorded. [Pilot protocol](V3_PILOT_PROTOCOL.md) |

The original regression results reproduced at 74/99 strict correct, 31/32 multi-document complete and 28/30 evidence-guard complete. The test scope and raw local proof are in the [run artifacts](../evaluation/industrial/runs/). The [reproduction commands](../EVALUATION_REPORT.md#evidence-recovery-follow-up) cover development calibration, frozen replay, API parity checks, gate scoring and pytest.

The portfolio can now demonstrate both quality improvement and a defensible decision to withhold release. The evidence supports a local engineering demo with public documents. Enterprise pilot and production readiness remain pending.
