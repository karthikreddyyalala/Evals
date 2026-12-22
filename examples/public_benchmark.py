"""Run two published evaluation datasets locally, without model APIs."""
import argparse
from collections import Counter, defaultdict
import csv
from hashlib import sha256
import io
import json
from math import log1p
from pathlib import Path
import re
import contextlib
import runpy
from statistics import fmean
import tarfile
from zipfile import ZipFile, BadZipFile

from ky_evals.compare import compare
from ky_evals.dashboard import render_dashboard
from ky_evals.gate import evaluate_gate
from ky_evals.metrics import score
from ky_evals.qa import evaluate, squad_cases
from ky_evals.registry import METRICS

SOURCES = {
    "scifact.zip": ("https://public.ukp.informatik.tu-darmstadt.de/thakur/BEIR/datasets/scifact.zip",
                    "536e14446a0ba56ed1398ab1055f39fe852686ecad24a6306c80c490fa8e0165"),
    "scifact.tar.gz": ("https://scifact.s3-us-west-2.amazonaws.com/release/latest/data.tar.gz",
                       "11c621288d41ac144d29b13b0f8503b3820b7d6e8b1f6ff24dff335c196d76be"),
    "squad.json": ("https://rajpurkar.github.io/SQuAD-explorer/dataset/dev-v1.1.json",
                   "95aa6a52d5d6a735563366753ca50492a658031da74f301ac5238b03966972c9"),
}
REFERENCE_URL = "https://raw.githubusercontent.com/huggingface/evaluate/main/metrics/squad/compute_score.py"
REFERENCE_SHA256 = "6c27d9393600a8e6c665adb2dc2c966ae7c7a70960064eb032711dc58914956a"
K = 10


def load_pinned(path, digest):
    data = path.read_bytes()
    if sha256(data).hexdigest() != digest:
        raise ValueError(f"Unexpected SHA-256 for {path.name}")
    return data


def load_scifact(raw):
    def records(archive, path, document):
        rows = {}
        for line in archive.read("scifact/" + path).decode("utf-8").splitlines():
            item = json.loads(line)
            key, value = item["_id"], item["text"]
            if not isinstance(key, str) or not key or key in rows or not isinstance(value, str):
                raise ValueError(f"Invalid or duplicate entry in {path}")
            if document:
                value = item["title"] + " " + value
            rows[key] = value
        return rows
    with ZipFile(io.BytesIO(raw)) as archive:
        docs = records(archive, "corpus.jsonl", True)
        queries = records(archive, "queries.jsonl", False)
        reader = csv.DictReader(io.StringIO(archive.read("scifact/qrels/test.tsv").decode("utf-8")),
                                delimiter="\t")
        if reader.fieldnames != ["query-id", "corpus-id", "score"]:
            raise ValueError("Invalid test judgments header")
        gold = defaultdict(set)
        for row in reader:
            q, d = row["query-id"], row["corpus-id"]
            if q not in queries or d not in docs or d in gold[q] or row["score"] != "1":
                raise ValueError("Invalid, nonbinary or duplicate test judgment")
            gold[q].add(d)
    if not gold or not docs:
        raise ValueError("Empty test split")
    return docs, {q: queries[q] for q in sorted(gold)}, {q: sorted(ids) for q, ids in gold.items()}


def check_scifact_provenance(raw, queries, gold):
    # BEIR's test split is the original SciFact development split. Its retrieval
    # targets are the union of originally cited abstracts and annotated evidence.
    expected, labels = {}, {}
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
        source = archive.extractfile("data/claims_dev.jsonl")
        for line in source:
            item = json.loads(line)
            key = str(item["id"])
            if key in labels:
                raise ValueError("Duplicate original claim")
            labels[key] = item["claim"]
            expected[key] = sorted({str(v) for v in item["cited_doc_ids"]} | set(item["evidence"]))
    if expected != gold or labels != queries:
        raise ValueError("BEIR test labels or claims differ from original SciFact development data")
    return {"claims_verified": len(labels), "judgments_verified": sum(map(len, gold.values()))}


def tokens(text):
    return re.findall(r"[^\W_]+", text.casefold(), flags=re.UNICODE)


class LexicalIndex:
    def __init__(self, documents):
        self.postings = defaultdict(dict)
        self.lengths = {}
        for key, text in documents.items():
            words = Counter(tokens(text))
            self.lengths[key] = sum(words.values())
            for word, count in words.items():
                self.postings[word][key] = count
        self.avg = fmean(self.lengths.values())
        if self.avg == 0:
            raise ValueError("Empty token index")

    def rank(self, query, method, k=K):
        if method not in ("overlap", "bm25"):
            raise ValueError("Unsupported ranking method")
        scores = defaultdict(float)
        for word in sorted(set(tokens(query))):
            posting = self.postings.get(word, {})
            if not posting:
                continue
            idf = log1p((len(self.lengths)-len(posting)+.5)/(len(posting)+.5))
            for doc, tf in posting.items():
                scores[doc] += (1 if method == "overlap" else
                                idf * tf * 2.2 / (tf + 1.2*(.25+.75*self.lengths[doc]/self.avg)))
        return sorted(scores, key=lambda d: (-scores[d], d))[:k]


def retrieval_benchmark(documents, queries, gold, corpus):
    index = LexicalIndex(documents)
    cases = [dict(case_id=q, corpus=corpus, relevant=gold[q]) for q in sorted(queries)]
    runs = {method: [dict(case_id=q, corpus=corpus, ranked=index.rank(queries[q], method))
                     for q in sorted(queries)] for method in ("overlap", "bm25")}
    # Simulate a serving outage on every tenth claim by ID order, irrespective
    # of labels or retrieved documents.
    runs["outage"] = [dict(row, ranked=[] if i % 10 == 0 else row["ranked"])
                      for i, row in enumerate(runs["bm25"])]

    def pair(first, second):
        return dict(compare(cases, runs[first], runs[second], K, scorer=score),
                    plan=dict(goal=f"SciFact: {first} vs {second}", k=K, metrics=list(METRICS)))

    comparison = pair("overlap", "bm25")
    control = pair("bm25", "outage")
    policy = dict(schema_version=1, min_coverage=1, min_scored_cases=len(cases), critical_cases=[],
                  metrics={m: dict(min_candidate_mean=0, max_mean_drop=0, max_case_drop=0,
                                   max_regressed_cases=0) for m in METRICS})
    return dict(cases=cases, runs=runs, comparison=comparison, control_comparison=control,
                policy=policy, candidate_gate=evaluate_gate(comparison, policy),
                control_gate=evaluate_gate(control, policy))


def answer_benchmark(cases):
    predictions = {"first_sentence": {}, "lexical_sentence": {}, "oracle": {}, "missing": {}}
    for key, case in cases.items():
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", case["context"]) if s.strip()]
        words = set(tokens(case["question"]))
        predictions["first_sentence"][key] = sentences[0] if sentences else ""
        predictions["lexical_sentence"][key] = max(
            sentences, key=lambda s: len(words & set(tokens(s))), default="")
        # Only a scoring control, never a model result.
        predictions["oracle"][key] = case["references"][0]
    return dict(predictions=predictions, reports={name: evaluate(cases, outputs)
                                                 for name, outputs in predictions.items()})


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False)+"\n", encoding="utf-8")


def compare_reference_scores(ours, reference):
    for metric in ("exact_match", "f1"):
        if not abs(ours[metric] - reference[metric]/100) < 1e-12:
            raise ValueError(f"Reference scorer disagreement for {metric}")
    return 2


def reference_validation(path, dataset, answers):
    # Explicit opt-in only. Check the known source bytes before executing the
    # independent, standard-library scorer published in Hugging Face Evaluate.
    load_pinned(path, REFERENCE_SHA256)
    reference = runpy.run_path(str(path))["compute_score"]
    checked = 0
    for name, predictions in answers["predictions"].items():
        with contextlib.redirect_stderr(io.StringIO()):
            actual = reference(dataset["data"], predictions)
        checked += compare_reference_scores(answers["reports"][name]["means"], actual)
    return dict(url=REFERENCE_URL, sha256=REFERENCE_SHA256, aggregate_values_verified=checked,
                tolerance=1e-12)


def run(directory, output, reference_scorer=None):
    raw = {name: load_pinned(directory / name, digest) for name, (_, digest) in SOURCES.items()}
    docs, queries, gold = load_scifact(raw["scifact.zip"])
    verified = check_scifact_provenance(raw["scifact.tar.gz"], queries, gold)
    dataset = json.loads(raw["squad.json"])
    cases = squad_cases(dataset)
    if (len(docs), len(queries), sum(map(len, gold.values())), len(cases)) != (5183, 300, 339, 10570):
        raise ValueError("Unexpected dataset size")
    retrieval = retrieval_benchmark(docs, queries, gold, SOURCES["scifact.zip"][1])
    answers = answer_benchmark(cases)
    if retrieval["control_gate"]["decision"] != "block" or answers["reports"]["oracle"]["means"]["exact_match"] != 1:
        raise ValueError("Benchmark control failed")
    summary = dict(schema_version=1, sources={k: dict(url=url, sha256=h) for k, (url,h) in SOURCES.items()},
                   retrieval=dict(documents=len(docs), claims=len(queries), provenance=verified,
                                  k=K, means=retrieval["comparison"]["means"],
                                  outage_means=retrieval["control_comparison"]["means"],
                                  candidate_gate=retrieval["candidate_gate"]["decision"],
                                  control_gate=retrieval["control_gate"]["decision"],
                                  recall_regressions=len(retrieval["candidate_gate"]["metrics"]["recall"]["regressed_cases"]),
                                  outage_regressions=len(retrieval["control_gate"]["metrics"]["recall"]["regressed_cases"])),
                   answers={k: {field:r[field] for field in ("total","predicted","coverage","means")}
                            for k,r in answers["reports"].items()})
    if reference_scorer is not None:
        summary["answer_reference_validation"] = reference_validation(reference_scorer, dataset, answers)
    output.mkdir(parents=True, exist_ok=True)
    write_json(output / "summary.json", summary)
    write_json(output / "retrieval.json", retrieval)
    write_json(output / "answers.json", answers)
    (output / "retrieval.html").write_text(render_dashboard(retrieval["comparison"]), encoding="utf-8")
    (output / "outage.html").write_text(render_dashboard(retrieval["control_comparison"]), encoding="utf-8")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--reference-scorer", type=Path, help="Opt in to running the pinned SQuAD reference script")
    args = parser.parse_args()
    try:
        result = run(args.directory, args.output, args.reference_scorer)
    except (ValueError, OSError, KeyError, BadZipFile, tarfile.TarError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
