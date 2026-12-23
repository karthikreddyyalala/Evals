import io
import json
import tempfile
import tarfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from examples.public_benchmark import (
    LexicalIndex, load_scifact, retrieval_benchmark, check_scifact_provenance,
    load_pinned, answer_benchmark, compare_reference_scores,
)
from ky_evals.qa import evaluate, normalize, score_answer, squad_cases


def squad():
    return {"version": "1.1", "data": [{"title": "Example", "paragraphs": [
        {"context": "A blue bird. The bird lives on islands.", "qas": [
            {"id": "q1", "question": "Where does the bird live?", "answers": [
                {"text": "islands", "answer_start": 31},
                {"text": "on islands", "answer_start": 28},
            ]}]}]}]}


def collection(qrels="query-id\tcorpus-id\tscore\nq\tb\t1\n", duplicate=False):
    stream = io.BytesIO()
    docs = [{"_id": "a", "title": "", "text": "cat cat cat cat"},
            {"_id": "b", "title": "cat", "text": "bird"}]
    with ZipFile(stream, "w") as archive:
        for key, rows in [("corpus.jsonl", docs + (docs[:1] if duplicate else [])),
                          ("queries.jsonl", [{"_id": "q", "text": "cat bird"},
                                             {"_id": "train", "text": "cat"}])]:
            archive.writestr("scifact/" + key, "\n".join(map(json.dumps, rows)))
        archive.writestr("scifact/qrels/test.tsv", qrels)
    return stream.getvalue()


class QATests(unittest.TestCase):
    def test_normalized_and_multiple_references(self):
        self.assertEqual(normalize(" The, BLUE bird! "), "blue bird")
        self.assertEqual(score_answer("The bird", ["fish", "bird"]), {"exact_match": 1, "f1": 1})
        self.assertAlmostEqual(score_answer("bird bird", ["bird"])["f1"], 2/3)
        self.assertEqual(score_answer("", ["bird"]), {"exact_match": 0, "f1": 0})

    def test_missing_extra_and_bad_offsets(self):
        cases = squad_cases(squad())
        report = evaluate(cases, {})
        self.assertEqual(report["coverage"], 0)
        self.assertEqual(report["means"], {"exact_match": 0, "f1": 0})
        with self.assertRaises(ValueError):
            evaluate(cases, {"q1": "islands", "unknown": "x"})
        doc = squad()
        doc["data"][0]["paragraphs"][0]["qas"][0]["answers"][0]["answer_start"] = 0
        with self.assertRaises(ValueError):
            squad_cases(doc)

    def test_reference_scale_and_disagreement(self):
        own = {"exact_match": .2, "f1": .3}
        self.assertEqual(compare_reference_scores(own, {"exact_match": 20, "f1": 30}), 2)
        with self.assertRaises(ValueError):
            compare_reference_scores(own, {"exact_match": 20, "f1": 31})

    def test_benchmark_controls(self):
        result = answer_benchmark(squad_cases(squad()))
        self.assertEqual(result["reports"]["oracle"]["means"]["exact_match"], 1)
        self.assertEqual(result["reports"]["missing"]["coverage"], 0)
        self.assertEqual(result["reports"]["lexical_sentence"]["coverage"], 1)


class RetrievalTests(unittest.TestCase):
    def test_import_and_index(self):
        docs, queries, gold = load_scifact(collection())
        self.assertEqual(set(queries), {"q"})
        self.assertEqual(gold, {"q": ["b"]})
        self.assertEqual(LexicalIndex(docs).rank("cat bird", "overlap"), ["b", "a"])
        self.assertEqual(LexicalIndex(docs).rank("unknown", "bm25"), [])

    def test_reject_corruption(self):
        for data in [collection(duplicate=True), collection(qrels="query-id\tcorpus-id\tscore\nq\tmissing\t1\n"),
                     collection(qrels="query-id\tcorpus-id\tscore\nq\tb\t2\n")]:
            with self.assertRaises(ValueError):
                load_scifact(data)

    def test_end_to_end_gate(self):
        docs, queries, gold = load_scifact(collection())
        result = retrieval_benchmark(docs, queries, gold, "test")
        self.assertEqual(result["comparison"]["scored"], 1)
        self.assertEqual(result["control_gate"]["decision"], "block")
        self.assertEqual(result["control_comparison"]["means"]["candidate"]["recall"], 0)

    def test_original_label_reconciliation(self):
        stream = io.BytesIO()
        data = (json.dumps({"id": 1, "claim": "claim", "cited_doc_ids": [2],
                            "evidence": {"3": []}}) + "\n").encode()
        with tarfile.open(fileobj=stream, mode="w:gz") as archive:
            info = tarfile.TarInfo("data/claims_dev.jsonl")
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
        self.assertEqual(check_scifact_provenance(stream.getvalue(), {"1": "claim"},
                        {"1": ["2", "3"]})["judgments_verified"], 2)
        with self.assertRaises(ValueError):
            check_scifact_provenance(stream.getvalue(), {"1": "claim"}, {"1": ["2"]})

    def test_checksum(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad"
            path.write_bytes(b"not data")
            with self.assertRaises(ValueError):
                load_pinned(path, "0" * 64)


if __name__ == "__main__":
    unittest.main()
