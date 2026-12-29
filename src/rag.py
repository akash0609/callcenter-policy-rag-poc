"""Dependency-light OCC RAG index with optional OpenAI answer synthesis."""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path

TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9'/-]{1,}")


def tokens(text: str) -> list[str]:
    return [token.lower() for token in TOKEN_RE.findall(text)]


def build_index(pdf_dir: Path, index_path: Path, chunk_words: int = 220) -> int:
    from pypdf import PdfReader

    chunks: list[dict] = []
    for pdf_path in sorted(pdf_dir.glob("*.pdf")):
        reader = PdfReader(str(pdf_path))
        for page_number, page in enumerate(reader.pages, start=1):
            words = (page.extract_text() or "").split()
            for start in range(0, len(words), chunk_words):
                chunk = " ".join(words[start : start + chunk_words]).strip()
                if chunk:
                    chunks.append({
                        "id": f"{pdf_path.name}:{page_number}:{start}",
                        "text": chunk,
                        "source": pdf_path.name,
                        "page": page_number,
                    })
    index_path.parent.mkdir(parents=True, exist_ok=True)
    index_path.write_text(json.dumps(chunks), encoding="utf-8")
    return len(chunks)


class LocalRetriever:
    def __init__(self, index_path: Path) -> None:
        self.chunks = json.loads(index_path.read_text(encoding="utf-8"))
        self.document_frequency = Counter(
            term for chunk in self.chunks for term in set(tokens(chunk["text"]))
        )

    def search(self, query: str, top_k: int = 5) -> list[dict]:
        query_terms = Counter(tokens(query))
        scored = []
        for chunk in self.chunks:
            counts = Counter(tokens(chunk["text"]))
            score = sum(
                count * (1 + math.log(len(self.chunks) / (1 + self.document_frequency[term])))
                for term, count in query_terms.items()
                if term in counts
            )
            if score:
                scored.append({**chunk, "score": round(score, 3)})
        return sorted(scored, key=lambda item: item["score"], reverse=True)[:top_k]


def answer_question(question: str, retriever: LocalRetriever, top_k: int = 5) -> dict:
    results = retriever.search(question, top_k)
    confidence = (results[0]["score"] / (results[0]["score"] + 8)) if results else 0.0
    citations = [{"source": item["source"], "page": item["page"], "score": item["score"]} for item in results]
    if confidence < 0.25:
        return {"answer": "I could not find enough support in the OCC handbook corpus.", "confidence": round(confidence, 3), "citations": citations, "evidence": results}
    context = "\n\n".join(f"[{i}] {item['text']}" for i, item in enumerate(results, 1))
    answer = "Relevant OCC handbook passages:\n" + "\n".join(f"[{i}] {item['text'][:500]}" for i, item in enumerate(results, 1))
    try:
        import os
        from openai import OpenAI
        if os.getenv("OPENAI_API_KEY"):
            prompt = "Answer only from the supplied OCC passages. Cite passage numbers. If unsupported, say so.\n\n" + context
            response = OpenAI().chat.completions.create(
                model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                temperature=0,
                messages=[{"role": "system", "content": prompt}, {"role": "user", "content": question}],
            )
            answer = response.choices[0].message.content or answer
    except Exception:
        pass
    return {"answer": answer, "confidence": round(confidence, 3), "citations": citations, "evidence": results}


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Build the local OCC handbook index.")
    parser.add_argument("--pdf-dir", type=Path, default=Path("data/occ_handbook"))
    parser.add_argument("--index", type=Path, default=Path("data/index.json"))
    args = parser.parse_args()
    print(f"indexed {build_index(args.pdf_dir, args.index)} chunks")
