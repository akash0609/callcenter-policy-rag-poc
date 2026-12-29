import json
import tempfile
import unittest
from pathlib import Path

from callcenter_rag.config import IngestionConfig
from callcenter_rag.ingestion import chunk_words_with_overlap, infer_category, is_toc_like, run_ingestion


class TestIngestion(unittest.TestCase):
    def test_overlap_chunking(self) -> None:
        words = [f"w{i}" for i in range(10)]
        chunks = chunk_words_with_overlap(words, chunk_words=5, overlap_words=2)
        self.assertEqual(chunks[0], ["w0", "w1", "w2", "w3", "w4"])
        self.assertEqual(chunks[1], ["w3", "w4", "w5", "w6", "w7"])
        self.assertEqual(chunks[2], ["w6", "w7", "w8", "w9"])

    def test_toc_detection_and_category(self) -> None:
        self.assertTrue(is_toc_like("Policies ............ 12\nProcedures ............ 18"))
        self.assertFalse(is_toc_like("Lenders must evaluate credit losses over the contractual life."))
        self.assertEqual(infer_category("Fair_Credit_Reporting_Act.pdf"), "consumer_protection")
        self.assertEqual(infer_category("ACL_PDF.pdf"), "credit_losses")

    def test_run_ingestion_from_index_with_pii_and_toc_filtering(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            legacy_index = tmp_path / "index.json"
            legacy_index.write_text(
                json.dumps(
                    [
                        {
                            "id": "doc1:1:0",
                            "source": "Fair_Credit_Reporting_Act.pdf",
                            "page": 1,
                            "text": "Table of contents ............... 1 ............... 2 ............... 3 ............... 4",
                        },
                        {
                            "id": "doc1:2:0",
                            "source": "Fair_Credit_Reporting_Act.pdf",
                            "page": 2,
                            "text": (
                                "Under the Fair Credit Reporting Act adverse action notices must be delivered "
                                "accurately to consumers without exposing SSN 123-45-6789 or email test@example.com "
                                "during call center handling and regulatory examination procedures."
                            ),
                        },
                    ]
                ),
                encoding="utf-8",
            )
            out_dir = tmp_path / "out"
            report = run_ingestion(
                source_mode="index",
                pdf_dir=tmp_path / "missing_pdfs",
                input_index_path=legacy_index,
                output_dir=out_dir,
                cfg=IngestionConfig(chunk_words=100, chunk_overlap_words=20, min_chunk_chars=40),
            )
            self.assertEqual(report["skipped_toc_chunks"], 1)
            self.assertEqual(report["total_chunks"], 1)
            self.assertGreaterEqual(report["pii_redactions_applied"], 2)

            chunks = json.loads((out_dir / "corpus_index.json").read_text(encoding="utf-8"))
            self.assertNotIn("123-45-6789", chunks[0]["text"])
            self.assertNotIn("test@example.com", chunks[0]["text"])


if __name__ == "__main__":
    unittest.main()
