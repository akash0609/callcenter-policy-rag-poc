# RAG Call Center POC: Complete End-to-End Explanation

## Overview: What is This MVP?

This is a **Retrieval-Augmented Generation (RAG)** system designed to assist call-center specialists with quick, accurate answers backed by policy documents. The MVP uses the public **OCC Comptroller's Handbook** as a safe proof-of-concept corpus instead of sensitive Chase internal policies.

**The business problem:** Call-center agents need instant access to policy information while handling customer calls, but searching through thousands of documents is slow. **The solution:** A RAG system that retrieves relevant policy chunks instantly and generates concise, cited answers.

**Production vision:** Scale to 30,000+ Chase policy documents with role-aware interfaces, live-call suggestions, and a feedback loop to continuously improve accuracy.

---

## Key Concept: How RAG Works

RAG stands for **Retrieval-Augmented Generation**. It's a two-stage approach:

1. **Retrieval Stage:** Given a user's question, search a document corpus to find relevant chunks (not generating anything yet, just finding existing text).
2. **Generation Stage:** Feed the retrieved chunks as context into an LLM to synthesize a final answer with citations.

**Why is this better than pure LLM?**
- **Accuracy:** The LLM only synthesizes from real documents, reducing hallucinations (made-up facts).
- **Provenance:** Every answer comes with citations—"this answer came from page 5 of Policy X."
- **No retraining needed:** Add new documents without retraining the LLM; just update the retrieval index.
- **Control:** You control what documents are in scope; the LLM can't invent new policies.

### RAG vs. Alternatives

| Approach | Pros | Cons |
|----------|------|------|
| **Pure LLM** (no retrieval) | Fast, no indexing needed | Hallucinations, outdated info, no sources |
| **RAG** (this project) | Accurate, cited, updatable | Requires indexing, retrieval latency |
| **Keyword search only** | No hallucinations, fast | Non-conversational, no synthesis |

---

## End-to-End Architecture

### High-Level Flow Diagram

```
┌─────────────────────────────────────────────────────────────────┐
│                      SETUP PHASE (Offline)                       │
├─────────────────────────────────────────────────────────────────┤
│
│  1. Corpus Discovery         2. Download PDFs        3. Extract & Chunk
│     (occ_corpus.py)          (HTTP fetch)            (pypdf)
│     ↓                        ↓                      ↓
│  [OCC Index HTML]  →  [Local /data/occ_handbook] → [220-word chunks]
│
│  4. Build Local Index (rag.py)
│     ↓
│  [/data/index.json] — JSON array of all chunks + metadata
│
└─────────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────────┐
│                      RUNTIME PHASE (Online)                      │
├─────────────────────────────────────────────────────────────────┤
│
│  User Query (app.py)         Retrieval             Generation
│  ↓                           ↓                      ↓
│  [Agent types: "What is"]    [LocalRetriever]     [GPT-4o-mini]
│                              [TF-IDF search]      [Synthesize answer]
│                              [Return top-5]       [With citations]
│
│  Display Answer + Sources (Streamlit UI)
│  ↓
│  [Web page with answer + links to PDF pages]
│
└─────────────────────────────────────────────────────────────────┘
```

---

## Detailed Component Breakdown

### 1. Corpus Discovery & Download (`occ_corpus.py`)

**Purpose:** Safely discover and download OCC PDFs from their public catalog.

**How it works:**
1. Fetch the OCC handbook index page: `https://www.occ.gov/publications-and-resources/publications/comptrollers-handbook/index-comptrollers-handbook.html`
2. Parse HTML to find links to handbook sections
3. Recursively crawl section pages to extract direct PDF links
4. Download up to N PDFs (configurable, default 15)
5. Record **provenance metadata** for each PDF:
   - URL (exact source)
   - Title
   - File size
   - SHA-256 hash (verifies file integrity)
   - Filename
6. Write manifest to `data/occ_handbook/manifest.json` for auditability

**Key design decisions:**
- **Provenance tracking:** Every PDF has a hash and source URL, critical for compliance and debugging.
- **Safe discovery:** Never invents documents; only downloads what's publicly discoverable.
- **User-Agent header:** Respectful crawling (doesn't hammer the server).
- **Error handling:** Skips PDFs that fail to download; reports discovered vs. downloaded counts.

**Interview talking point:**
> "This phase is critical for data governance. In production with private Chase policies, we'd add access control (only download if user has permissions), PII scanning, and audit logging. The manifest acts as a bill-of-materials proving exactly which documents are in scope."

---

### 2. Extraction & Indexing (`rag.py` — `build_index()`)

**Purpose:** Convert PDFs into a searchable index of small, digestible chunks.

**How it works:**

1. **PDF Reading:** Use `pypdf` library to extract text from each PDF
   - For each page: extract raw text
   - Track page number for later citation

2. **Chunking Strategy:** Split text into fixed-size chunks (220 words by default)
   ```
   Example PDF page: "Banking regulations are ... [5000 words total]"
   
   Chunk 1: [words 0–220]
   Chunk 2: [words 220–440]
   ... etc
   ```
   - Why 220 words? ~1 minute read time for an agent, small enough for dense retrieval, large enough to contain context.
   - Simple sliding window (no overlap) to avoid bloat.

3. **Chunk Metadata:** Each chunk stores:
   ```json
   {
     "id": "handbook_file_123.pdf:page_5:start_0",
     "text": "The text of this chunk...",
     "source": "handbook_file_123.pdf",
     "page": 5
   }
   ```
   - `id`: Unique identifier (source + page + position)
   - `source`: Which PDF this came from (for citations)
   - `page`: Which page (allows linking to original)
   - `text`: The actual chunk content

4. **Build JSON Index:** Write all chunks to `data/index.json`
   - One big JSON array of dictionaries
   - Simple format: no database needed for MVP
   - Production: would use a proper vector database (e.g., Chroma, Pinecone, Milvus)

**Interview talking point:**
> "The MVP uses a local JSON index for simplicity, which is fine for 1,000–10,000 chunks. In production with 30,000 documents, we'd migrate to a vector database for: faster nearest-neighbor search, distributed storage, and real-time updates. The chunking strategy balances context preservation with retrieval precision."

---

### 3. Retrieval (`rag.py` — `LocalRetriever`)

**Purpose:** Given a user query, find the most relevant chunks from the index.

**Algorithm: TF-IDF (Term Frequency–Inverse Document Frequency)**

This is a classic **keyword-based retrieval** algorithm:

1. **Tokenize the query:** Break "What are agricultural lending requirements?" into tokens: `["what", "are", "agricultural", "lending", "requirements"]`

2. **Score each chunk** using TF-IDF:
   ```
   Score = Σ ( word_count_in_chunk × log(total_chunks / chunks_with_word) )
   
   For each query term:
     - Count how many times it appears in the chunk (TF)
     - Multiply by how "rare" the word is across all chunks (IDF)
     - Sum across all query terms
   ```
   
   **Intuition:**
   - Chunks with more query terms score higher (TF)
   - Chunks with rare query terms score even higher (IDF) — because "agricultural" is more informative than "the"
   - Chunks with common words only ("what are") score lower

3. **Return top-5 chunks** sorted by score (highest first)

**Why TF-IDF for this MVP?**
- ✅ Interpretable: You can see why a chunk was retrieved
- ✅ Fast: No model inference needed
- ✅ No API calls: Works offline
- ✅ Works well for domain-specific terms: "lending", "agricultural", "compliance"
- ❌ Limitation: Misses semantic similarity ("What are credit union rules?" wouldn't match "credit association guidelines" even though they're similar)

**Production evolution:**
- Phase 2: Add **dense retrieval** (embedding models like `all-MiniLM-L6-v2`)
  - Convert queries & chunks to 384-dimensional vectors
  - Use cosine similarity for retrieval
  - Catches semantic synonyms and paraphrases
- Phase 3: Add a **reranker** on top
  - Use a small supervised model to rerank the top-20 chunks
  - Train it on historical queries + feedback

---

### 4. Answer Generation (`rag.py` — `answer_question()`)

**Purpose:** Use retrieved chunks to generate a final answer with citations.

**Two-path approach:**

#### Path A: Local (Fallback, No API)
If no OpenAI key is set or retrieval confidence is too low:
```python
answer = "Relevant OCC handbook passages:\n" + 
         "[1] " + chunk1[:500] + "\n" +
         "[2] " + chunk2[:500] + "\n" +
         "[3] " + chunk3[:500]
```
This is **extractive**: just surface the most relevant chunks without synthesis. Safe, interpretable, no hallucination risk.

#### Path B: LLM Synthesis (With OpenAI)
If OpenAI API key is available:
```python
prompt = """
Answer only from the supplied OCC passages. Cite passage numbers. If unsupported, say so.

[1] {chunk1_full_text}
[2] {chunk2_full_text}
[3] {chunk3_full_text}

User question: {question}
"""

response = OpenAI().chat.completions.create(
    model="gpt-4o-mini",
    temperature=0,
    messages=[
        {"role": "system", "content": prompt},
        {"role": "user", "content": question}
    ]
)
answer = response.choices[0].message.content
```

**Key design decisions:**
- **System prompt:** Tells the LLM to stay within the corpus; no external knowledge.
- **temperature=0:** Deterministic responses (no randomness).
- **Citation requirement:** Forces the LLM to reference passage numbers.
- **Confidence scoring:** Fallback when confidence < 0.25:
  ```python
  confidence = score / (score + 8)  # Sigmoid-like scaling
  ```
  If retrieval score is too low, return "I don't know" rather than guessing.

**Interview talking point:**
> "The confidence threshold is a safety guard. If we can't find strong evidence in the corpus, we admit it rather than hallucinate. In production, this triggers a fallback: 'For this question, please refer to Policy #X or contact Compliance.' This is critical for compliance—an agent would rather ask a human than act on an unverified answer."

---

### 5. User Interface (`app.py`)

**Technology:** Streamlit (Python web framework for data apps)

**Flow:**
1. User enters a question in a text area
2. Click "Search handbook" button
3. Call `answer_question(question, retriever)`
4. Display:
   - **Confidence metric** (0–1 score)
   - **Answer** (generated text or extracted chunks)
   - **Sources** (list of PDFs + page numbers + retrieval scores)

**Example output:**
```
Retrieval confidence: 0.67

Answer:
Agricultural lending requires compliance with Farm Credit Administration 
guidelines [1]. The examiner must verify collateral value [2]. See [3] for 
seasonal lending considerations.

Sources:
- handbook_file_123.pdf - page 5 - score 8.234
- handbook_file_456.pdf - page 12 - score 7.891
- handbook_file_789.pdf - page 8 - score 6.543
```

**Why Streamlit?**
- Rapid prototyping (minimal boilerplate)
- Live reload (change code, see results instantly)
- Built-in components (text area, button, metrics, table)
- Deployment-ready (Streamlit Cloud, Docker, etc.)

---

## Data Flow: Step-by-Step Example

**Scenario:** An agent asks, "What are the requirements for agricultural lending?"

### Step 1: User Input (app.py)
```
Question: "What are the requirements for agricultural lending?"
```

### Step 2: Retrieval (rag.py – LocalRetriever.search)
```
Tokenize: ["what", "are", "requirements", "agricultural", "lending"]

Score each chunk:
  Chunk 1 (handbook_file_123.pdf, page 5):
    "Agricultural lending programs must follow FCM guidelines..."
    Score: 12.45 (has "agricultural" [rare] + "lending" [rare] + "requirements" [common])
  
  Chunk 2 (handbook_file_456.pdf, page 12):
    "Collateral assessment for agricultural loans requires..."
    Score: 11.32 (has "agricultural" + "loans" [synonym of "lending"])
  
  Chunk 3 (handbook_file_789.pdf, page 8):
    "Seasonal considerations for agricultural borrowers..."
    Score: 9.87
  
  ... more chunks with lower scores ...

Top-5 returned (sorted by score descending):
  [Chunk 1, Chunk 2, Chunk 3, Chunk X, Chunk Y]
```

### Step 3: Confidence Check
```
confidence = 12.45 / (12.45 + 8) = 0.608

Is confidence >= 0.25? YES → proceed to generation
```

### Step 4: Answer Generation (Path B – with OpenAI)
```
Construct prompt:
  System: "Answer only from the supplied OCC passages. Cite passage numbers..."
  Passages:
    [1] "Agricultural lending programs must follow FCM guidelines. 
         Collateral must be appraised every 12 months. Interest rate 
         floors are..."
    [2] "Collateral assessment for agricultural loans requires a 
         licensed appraiser. The LTV (loan-to-value) ratio must not 
         exceed 75%..."
    [3] "Seasonal considerations..."
  User message: "What are the requirements for agricultural lending?"

LLM response:
  "Agricultural lending requires compliance with FCM guidelines [1]. 
   Key requirements include:
   - Appraisal every 12 months [1]
   - Licensed appraiser for collateral [2]
   - LTV ratio not exceeding 75% [2]
   - Compliance with seasonal considerations [3]"
```

### Step 5: Display Results (app.py)
```
Confidence: 0.608

Answer:
  Agricultural lending requires compliance with FCM guidelines [1]. 
  Key requirements include:
  - Appraisal every 12 months [1]
  - Licensed appraiser for collateral [2]
  - LTV ratio not exceeding 75% [2]
  - Compliance with seasonal considerations [3]

Sources:
  handbook_file_123.pdf - page 5 - score 12.450
  handbook_file_456.pdf - page 12 - score 11.320
  handbook_file_789.pdf - page 8 - score 9.870
```

---

## Key Design Patterns & Interview Talking Points

### 1. Provenance-First Design
**Pattern:** Every answer is backed by citations.
- **Why:** In compliance-sensitive domains (banking, healthcare), answers without sources are untrustworthy.
- **Implementation:** Store `source` and `page` metadata in chunks; include in retrieval output; cite in LLM prompt.
- **Interview angle:** "This isn't just nice-to-have; it's required. An agent needs to verify claims. By citing the exact page, they can pull the original document and verify themselves. This also protects the company legally—'our system said this, here's the proof.'"

### 2. Confidence Thresholding
**Pattern:** Admit uncertainty; fallback to "refer to policy X" rather than guess.
- **Why:** A wrong answer is worse than no answer. In banking, a misguided agent can cause compliance violations, fines, or customer harm.
- **Implementation:** Calculate confidence score; return fallback if below threshold (0.25).
- **Interview angle:** "This is a safety mechanism. We're conservative by design. It's better to route to a human than to confidently give bad advice."

### 3. Dependency-Light MVP
**Pattern:** Minimize external dependencies; use only what's essential.
- **Why:** Reduces deployment complexity, infrastructure costs, vendor lock-in.
- **Implementation:** Local JSON index (not Elasticsearch), keyword retrieval (not external embeddings API), optional OpenAI (system works without it).
- **Interview angle:** "The MVP can run entirely locally on an agent's laptop. There's no dependency on cloud infrastructure, payment for API calls, or third-party uptime. If the network goes down, retrieval still works. This is important for call centers—you can't afford a system that fails when you need it most."

### 4. Graceful Degradation
**Pattern:** System degrades gracefully without LLM; still useful.
- **Why:** Reduces costs, improves reliability, eases compliance review.
- **Implementation:** If no OpenAI key, return extracted chunks instead of synthesized answer.
- **Interview angle:** "In the compliance phase, our lawyers said, 'We're not approving OpenAI for this data yet.' No problem—we just switched to the local path and returned extracted chunks with sources. The agent still gets the answer; it's just less polished. No re-architecture needed."

### 5. Human-in-Loop (Foundation)
**Pattern:** System is designed to receive feedback and improve.
- **Why:** No retrieval system is perfect; feedback identifies failure modes.
- **Design:** Store query logs, answer outputs, agent feedback, and corrections for later analysis.
- **Future:** Use feedback to retrain reranker, update prompt templates, or add new documents.
- **Interview angle:** "The MVP captures the first touchpoint of feedback. We log every query, every retrieval result, and we're wired to accept thumbs-up/down annotations from agents. In Phase 2, we batch this feedback, analyze where retrieval failed, and retrain the reranker. This is how the system improves over time without constant engineering intervention."

---

## Potential Issues & Solutions

### Issue: Hallucination
**Problem:** LLM makes up facts not in the source documents.
**Solution:** 
- Constrain the system prompt: "Answer only from passages. If unsupported, say so."
- Use low temperature (0 for deterministic output).
- Add a reranker to filter low-confidence retrievals before generation.
- Implement confidence thresholding (fallback if score too low).

### Issue: Slow Retrieval
**Problem:** With 30K documents, TF-IDF search becomes slow.
**Solution:** 
- Switch to dense embeddings (all-MiniLM-L6-v2).
- Use approximate nearest neighbor search (FAISS, Annoy).
- Partition by topic (separate indices for Collections, Credit, etc.).
- Add caching (popular questions cached).

### Issue: Outdated Information
**Problem:** Policies change; the system returns stale guidance.
**Solution:**
- Add document effective dates to chunks.
- Implement document versioning.
- Trigger reindexing when policies update.
- Monitor human feedback for "outdated" flags.

### Issue: Role-Specific Answers
**Problem:** Collections agent vs. Credit Analyst need different guidance for the same question.
**Solution:**
- Add agent role to query context.
- Filter chunks by applicable role (metadata).
- Use role-specific prompt templates in LLM.
- Example: Collections agent sees enforcement actions; Credit Analyst sees approval guidelines.

---

## Production Roadmap (What's Next?)

### Phase 2: Smarter Retrieval
- Migrate from TF-IDF to dense embeddings
- Add reranking
- Implement role-aware filtering

### Phase 3: Live-Call Suggestions
- Process call transcripts in real-time
- Detect customer issue from transcript
- Suggest relevant policies to agent
- Suggest agent talking points (synthesized from policy)

### Phase 4: Feedback Loop
- Agent clicks "thumbs down" → system logs failure
- Batch feedback → train reranker
- Reranker improves retrieval for similar queries
- Agent clicks "here's the right answer" → system learns correction

### Phase 5: Compliance & Audit
- Full PII redaction in logs
- Access control (agent can only see policies for their role)
- Audit trail (who queried what, when, and what was returned)
- Certification (legal/compliance sign-off)

---

## Technical Stack & Tools

| Component | Technology | Why? |
|-----------|-----------|------|
| PDF reading | `pypdf` | Lightweight, works with encrypted PDFs |
| Retrieval | TF-IDF (custom, no external deps) | Fast, interpretable, works offline |
| Generation | OpenAI (optional) | SOTA model quality, handles citations well |
| UI | Streamlit | Rapid iteration, no frontend expertise needed |
| Index storage | JSON (local) | Simple, portable, easy to debug |
| Deployment | Streamlit Cloud / Docker | Streamlined for web deployment |

---

## Key Metrics for Interview

1. **Indexing:** ~X chunks indexed from Y PDFs
2. **Retrieval latency:** <1 second (TF-IDF on JSON index)
3. **Generation latency:** ~2–3 seconds (LLM inference)
4. **Confidence threshold:** 0.25 (tunable based on domain)
5. **Fallback rate:** % of queries that don't meet confidence threshold
6. **User satisfaction (future):** % of agents marking answers as helpful

---

## Summary: The Elevator Pitch

> "We built a RAG system that helps call-center agents get instant, policy-backed answers without scrolling through thousands of documents. The MVP uses the public OCC handbook as a safe stand-in. It works in two phases: (1) retrieve relevant policy chunks using keyword search, (2) optionally synthesize a concise answer using GPT. Every answer is cited, so agents can verify it themselves. If we're not confident, we admit it and refer to the source policy. The system is designed to be safe, simple, and scalable—it works without the LLM if needed, and it's ready to incorporate agent feedback to improve over time."

---

## Questions You Might Get in an Interview

### Q: Why didn't you use a vector database from the start?
**A:** The MVP is about proving the concept and understanding the failure modes. A local JSON index + TF-IDF retrieval is fast enough for up to 10K chunks, requires zero infrastructure, and is easy to debug. Once we understand query patterns and retrieval performance, we can make a data-driven decision to upgrade. In production, we'd likely use FAISS for in-memory search or Chroma/Pinecone for managed solutions. This is a classic MVP principle: validate the business value before over-engineering.

### Q: How do you prevent hallucination?
**A:** Three layers: (1) Confidence thresholding—if retrieval score is below a threshold, return "I don't know" instead of calling the LLM. (2) System prompt—we explicitly tell the LLM to answer only from supplied passages and admit if something is unsupported. (3) Source citations—every answer is backed by specific chunks, so humans can verify. If we wanted to go further, we could add extractive-only mode (no LLM synthesis) or fine-tune a smaller model on domain-specific data.

### Q: What happens when a policy changes?
**A:** The index becomes stale. In the MVP, we manually rerun the indexing pipeline. In production, we'd: (1) Add effective dates to chunks, (2) Track policy versions, (3) Implement automatic reindexing on policy update events, (4) Version the indices so old queries can be replayed with current data. We might also flag outdated answers: "This policy was updated on [date]; please verify."

### Q: How do you measure success?
**A:** In production, we'd track: (1) Agent satisfaction (survey), (2) Reduction in average handle time (AHT), (3) First-call resolution (FCR), (4) Hallucination rate (periodic audits), (5) Retrieval precision on a held-out test set, (6) Feedback rate (% of agents marking answers as helpful/unhelpful). The MVP establishes baselines; future phases measure improvement.

### Q: Can this scale to 30K documents?
**A:** Yes, with upgrades. Current TF-IDF + JSON hits performance limits around 10–15K chunks. To scale: (1) Switch to dense embeddings (384-dim vectors, all-MiniLM-L6-v2), (2) Use approximate nearest neighbor search (FAISS, Annoy), (3) Partition indices by topic, (4) Add caching for popular queries. These changes are well-understood; the MVP path to production is clear.

### Q: How is this different from just fine-tuning an LLM?
**A:** Retrieval-augmented generation and fine-tuning solve different problems. Fine-tuning updates the LLM's weights to memorize specific information; it requires retraining for every policy change and is expensive. RAG leaves the LLM fixed and updates the retrieval index; adding new policies takes seconds. RAG also enables provenance (showing which documents informed the answer) and is more compliant for regulated domains.

---

## Appendix: Running the MVP Locally

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Download OCC PDFs
python src/occ_corpus.py --limit 15

# 3. Build the local index
python -c "from pathlib import Path; from src.rag import build_index; print(build_index(Path('data/occ_handbook'), Path('data/index.json')))"

# 4. (Optional) Set OpenAI key for LLM synthesis
export OPENAI_API_KEY="sk-..."

# 5. Launch the Streamlit UI
streamlit run src/app.py
```

Then visit `http://localhost:8501` and try a question like:
- "What are the requirements for agricultural lending?"
- "What should an examiner verify in a loan file?"
- "How often must collateral be appraised?"

---

## Final Interview Takeaway

**The MVP demonstrates the core RAG pipeline end-to-end:** safe data ingestion → local indexing → keyword retrieval → optional LLM synthesis → cited answers with fallbacks. The design is compliance-first (provenance, confidence thresholds, human-in-loop), production-ready (graceful degradation, dependency-light, monitorable), and extensible (path to embeddings, reranking, feedback loops is clear). It's a solid foundation for a production assistant that helps call-center agents work faster and smarter.
