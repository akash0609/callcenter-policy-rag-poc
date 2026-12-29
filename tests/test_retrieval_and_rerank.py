import unittest

from callcenter_rag.config import RerankingConfig, RetrievalConfig
from callcenter_rag.reranking import HeuristicReranker
from callcenter_rag.retrieval import HybridRetriever
from callcenter_rag.schemas import Chunk


class TestRetrievalAndRerank(unittest.TestCase):
    def setUp(self) -> None:
        self.chunks = [
            Chunk(
                id="c1",
                doc_id="d1",
                source="ACL_PDF.pdf",
                title="Allowances for Credit Losses",
                page=5,
                chunk_index=0,
                category="credit_losses",
                version_tag="current",
                text="Financial assets are evaluated collectively or individually under ASC Topic 326 CECL.",
                word_count=12,
            ),
            Chunk(
                id="c2",
                doc_id="d2",
                source="ALLL_PDF.pdf",
                title="ALLL Legacy Guidance",
                page=7,
                chunk_index=0,
                category="credit_losses",
                version_tag="legacy",
                text="FAS 114 requires lenders to evaluate impairment of a loan.",
                word_count=10,
            ),
            Chunk(
                id="c3",
                doc_id="d3",
                source="Asset_Securitization.pdf",
                title="Asset Securitization",
                page=1,
                chunk_index=0,
                category="securitization",
                version_tag="standard",
                text="A special purpose wholly owned subsidiary transfers loans to a trust.",
                word_count=11,
            ),
        ]
        self.retriever = HybridRetriever(self.chunks, RetrievalConfig(candidate_pool_size=10, top_k=3))
        self.reranker = HeuristicReranker(RerankingConfig())

    def test_hybrid_search_and_rbac_filter(self) -> None:
        hits = self.retriever.search("special purpose trust", top_k=3, allowed_categories={"credit_losses"})
        self.assertEqual(hits, [])

        allowed_hits = self.retriever.search("special purpose trust", top_k=3, allowed_categories={"securitization"})
        self.assertEqual(allowed_hits[0].chunk.id, "c3")

    def test_feedback_boost_changes_ranking(self) -> None:
        candidates = self.retriever.search("credit losses loan", top_k=3)
        base = self.reranker.rerank("credit losses loan", candidates, top_k=3)
        self.assertEqual(base[0].chunk.id, "c1")

        boosted = self.reranker.rerank(
            "credit losses loan",
            candidates,
            top_k=3,
            feedback_scores={"c2": 3, "c1": -2},
        )
        self.assertEqual(boosted[0].chunk.id, "c2")


if __name__ == "__main__":
    unittest.main()
