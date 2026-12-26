# Contributions and provenance

The initial import derives from the [Enterprise AI Platform maintained by aramradif](https://github.com/aramradif/Enterprise-AI-Platform). Original contributors retain credit for the backend RAG orchestration, Chroma and OpenAI integrations, frontend, Docker/CI scaffold, sample files, screenshots and health test. The existing metadata audit documented matching Git blobs and the project-specific brand and README edits. See the [baseline audit](docs/BASELINE_AUDIT.md).

The new AI-assisted feature branch adds an independently reviewable knowledge workspace, versioned ingestion, role and tenant checks, five retrieval modes, evidence-constrained answers, an employee and admin view, and a reproducible benchmark. Review the separate commits between the baseline and this branch for exact implementation evidence. The open fixture quality-gate change is a separate contribution reviewed in [PR #1](https://github.com/chirayukapoor5/Avyentra-AI-Powered-Enterprise-Platform/pull/1).

The [upstream README](https://github.com/aramradif/Enterprise-AI-Platform#license) declares MIT. The audit found no standalone license or copyright notice in either repository. Preserve attribution and obtain any missing permissions or notices before organizational redistribution or deployment. This branch does not assign a license to inherited code or assets.

The benchmark corpus has fictional organizations, policies, and values. The one public-reference file paraphrases AC-3, AC-5 and AC-6 from the September 2020 edition of [NIST SP 800-53 Rev. 5](https://doi.org/10.6028/NIST.SP.800-53r5). The benchmark cases were authored against those frozen sources with AI assistance, without using tested model outputs to create gold labels. Runtime model artifacts stay outside Git and retain their upstream terms.
## V3 provenance and scope

The new [source manifest](evaluation/industrial/sources.json) records official PDF URLs, document revisions, reuse basis and checksums. The V3 files contain evaluation prompts, paraphrased labels and retrieval metadata. Source PDFs and model artifacts are fetched separately under their own terms.

The V3 audit rechecked the upstream main tree at e507ae9c47417b7b5e205ceba57f1d4547a0e541. Its README still declares MIT, while GitHub license detection returns null and the tree lacks a standalone LICENSE or copyright notice. The inherited attribution remains in place. The owner should obtain the applicable notice and code and asset scope before publishing a deployment image or relying on redistribution rights. [Upstream README](https://github.com/aramradif/Enterprise-AI-Platform/blob/e507ae9c47417b7b5e205ceba57f1d4547a0e541/README.md#license)
