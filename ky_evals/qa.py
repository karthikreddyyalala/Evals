"""SQuAD v1.1-style answer scoring with explicit coverage and multiple references."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
from statistics import fmean
import string


def normalize(text):
    if not isinstance(text, str):
        raise ValueError("Answers must be strings")
    text = text.lower().translate(str.maketrans("", "", string.punctuation))
    return " ".join(re.sub(r"\b(a|an|the)\b", " ", text).split())


def score_answer(prediction, references):
    if not isinstance(references, list) or not references:
        raise ValueError("Expected at least one reference")
    actual = normalize(prediction)
    tokens = actual.split()
    exact, f1 = [], []
    for ref in references:
        expected = normalize(ref)
        gold = expected.split()
        overlap = sum((Counter(tokens) & Counter(gold)).values())
        exact.append(int(actual == expected))
        f1.append(2 * overlap / (len(tokens) + len(gold)) if overlap else 0)
    return {"exact_match": max(exact), "f1": max(f1)}


def squad_cases(dataset):
    try:
        if dataset["version"] != "1.1":
            raise ValueError("Only SQuAD v1.1 (answerable questions) is supported")
        cases = {}
        for article in dataset["data"]:
            for paragraph in article["paragraphs"]:
                context = paragraph["context"]
                for qa in paragraph["qas"]:
                    key, question = qa["id"], qa["question"]
                    if not isinstance(key, str) or not key.strip() or key in cases:
                        raise ValueError("Invalid or duplicate question ID")
                    if not isinstance(question, str) or not question.strip() or not isinstance(context, str):
                        raise ValueError("Expected question and context text")
                    refs = []
                    for answer in qa["answers"]:
                        text, start = answer["text"], answer["answer_start"]
                        if (not isinstance(text, str) or not text.strip()
                                or type(start) is not int or start < 0
                                or context[start:start+len(text)] != text):
                            raise ValueError(f"Invalid answer span for {key}")
                        refs.append(text)
                    if not refs:
                        raise ValueError(f"Missing references for {key}")
                    cases[key] = dict(question=question, context=context, references=refs)
        if not cases:
            raise ValueError("Dataset has no cases")
        return cases
    except (KeyError, TypeError, IndexError) as exc:
        raise ValueError("Invalid SQuAD v1.1 dataset") from exc


def evaluate(cases, predictions):
    if not cases or not isinstance(predictions, dict) or predictions.keys() - cases.keys():
        raise ValueError("Predictions must map known question IDs to strings")
    rows = {}
    for key, case in cases.items():
        if key in predictions:
            rows[key] = dict(status="scored", **score_answer(predictions[key], case["references"]))
        else:
            rows[key] = dict(status="missing", exact_match=0, f1=0)
    return dict(total=len(rows), predicted=len(predictions), coverage=len(predictions)/len(rows),
                means={m: fmean(row[m] for row in rows.values()) for m in ("exact_match", "f1")},
                rows=rows)


def main():
    from .__main__ import unique_keys
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("predictions", type=Path)
    args = parser.parse_args()
    try:
        cases = squad_cases(json.loads(args.dataset.read_text(encoding="utf-8"), object_pairs_hook=unique_keys))
        result = evaluate(cases, json.loads(args.predictions.read_text(encoding="utf-8"), object_pairs_hook=unique_keys))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, allow_nan=False))
    return int(result["coverage"] != 1)


if __name__ == "__main__":
    raise SystemExit(main())
