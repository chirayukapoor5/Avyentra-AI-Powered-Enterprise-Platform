# Interview preparation

- **Describe the problem.** A new employee has to search different policy documents for a routine answer and confirm it is usable. Show one cited answer, one request that needs clarification and the same restricted document queried with two different roles.
- **Explain retrieval selection.** Compare BM25, dense retrieval and RRF against the same source labels. Separate retrieval quality from the ability of a selector to identify a directly relevant sentence. Bring the held-out results and discuss which regression you accepted and why.
- **Explain the security boundary.** Walk through token derivation, query-time filtering, source download, history ownership and version revalidation. Explain why the prompt never decides access and where the local token approach falls short of a corporate identity system.
- **Explain transactional ingestion.** Revisit the invalid revision, conflicting version and re-index tests. Describe the separation between parsing, committing and refreshing the authorized corpus.
- **Explain what the metrics missed.** Exact quote faithfulness is a provenance check. Discuss stale documents, multi-document relevance, context coverage, small sample sizes and the absence of long-tail domain and load measurements.
- **Compare workflow approaches.** LangChain offers reusable RAG integrations and LlamaIndex documents reciprocal-rank fusion. This code makes pre-ranking access checks and evaluation especially easy to inspect. Azure AI Search brings managed indexing and document permission integration that the SQLite pilot does not provide. [LangChain retrieval](https://docs.langchain.com/oss/python/deepagents/retrieval) · [LlamaIndex RRF](https://developers.llamaindex.ai/python/framework/integrations/retrievers/reciprocal_rerank_fusion/) · [Azure AI Search access filtering](https://learn.microsoft.com/en-us/azure/search/search-document-level-access-overview)
- **State contribution honestly.** Identify the inherited application and the AI-assisted branch. Use commits, structured reports, tests and a short demonstration to support any claim.
## V3 interview walkthrough

1. Show an original PDF, its physical page, and the workspace citation. Explain how table layout and row alignment change the quality of retrieval before generation happens.
2. Contrast retrieval recall with support for individual claims. Show the public-source control and verifier trade-off. Explain the decision to keep the candidate in shadow when complete-answer coverage missed its gate.
3. Demonstrate granting access to a group, revoking membership, and checking the document list, source download and saved history. Explain why the check must precede ranking and be repeated when releasing citations.
4. Explain the pgvector test's synthetic workload and exact-neighbor reference. Describe the throughput and recall trade-off and the additional work before moving the serving store.
5. Present the Azure Bicep and cost assumptions as deployment preparation. Explain the missing account access, upstream attribution question, persistent storage, identity and rollback requirements.
