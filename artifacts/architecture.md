Architecture Overview
---------------------

Components

- Ingest Service: pulls policy docs, normalizes text, chunks, extracts metadata, and writes to staging storage.
- Embedding Service: computes embeddings for chunks (model configurable) and pushes vectors + metadata to Vector DB.
- Vector DB: stores vectors and supports approximate nearest neighbor search.
- Retriever: queries vector DB and returns top-K chunks with metadata.
- Reranker: optional trained model to reorder retrieved chunks using historical query/feedback signals.
- RAG Service (Generator): constructs prompts with retrieved context and asks the LLM for an answer; attaches provenance.
- API Gateway / UI: serves Q&A and live suggestions to agent clients; role-based views.
- Feedback Collector: captures agent feedback events and writes to feedback store for later curation/training.

Data Flow
1. Documents → Ingest → chunks + metadata → Embedding → Vector DB
2. Agent query → Retriever → top-K → Reranker → Generator → Answer + provenance → UI
3. Agent feedback → Feedback store → curation → retraining / reranker update

Notes
- Use metadata (policy id, section, effective date) in answers to increase trust.
- Consider hybrid retrieval (dense + sparse/keyword) for better recall on policy clause references.
