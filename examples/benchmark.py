"""A small, fully offline, deliberately constructed support-search benchmark."""

import json
import re

from ky_evals.compare import compare
from ky_evals.metrics import score
from ky_evals.registry import METRICS

# ID, document text, direct query, paraphrase query, paraphrase expansion.
SCENARIOS = (
    ("refund", "refund window thirty days", "refund window", "reimbursement deadline", "reimbursement", "refund"),
    ("delivery", "delivery tracking parcel status", "delivery tracking", "shipment whereabouts", "shipment", "delivery"),
    ("cancel", "cancel subscription renewal", "cancel subscription", "terminate membership", "terminate", "cancel"),
    ("invoice", "invoice download payment statement", "download invoice", "receipt copy", "receipt", "invoice"),
    ("warranty", "warranty coverage product defects", "warranty coverage", "guarantee protection", "guarantee", "warranty"),
    ("exchange", "exchange eligible sizes colors", "exchange sizes", "swap merchandise", "swap", "exchange"),
    ("password", "password reset account access", "reset password", "forgotten credentials", "credentials", "password"),
    ("privacy", "privacy data retention consent", "privacy retention", "personal information storage", "information", "privacy"),
    ("discount", "discount code redemption checkout", "discount code", "voucher redemption", "voucher", "discount"),
    ("contact", "contact support assistance email", "contact support", "helpdesk channel", "helpdesk", "contact"),
    ("tax", "tax exemption purchase documentation", "tax exemption", "duty waiver", "duty", "tax"),
    ("address", "address update shipping destination", "update address", "relocation location", "relocation", "address"),
)
CORPUS = "synthetic-support-v1"
DOCUMENTS = {row[0]: row[1] for row in SCENARIOS}
ALIASES = {row[4]: row[5] for row in SCENARIOS}


def _tokens(text):
    return set(re.findall(r"[a-z]+", text.casefold()))


def search(query, expand=False, omitted=frozenset()):
    """Rank by unique word overlap; optionally expand manually selected aliases."""
    words = _tokens(query)
    if expand:
        words |= {ALIASES[w] for w in words if w in ALIASES}
    ranked = [(len(words & _tokens(text)), doc_id)
              for doc_id, text in DOCUMENTS.items() if doc_id not in omitted]
    return [doc_id for hits, doc_id in sorted(ranked, key=lambda row: (-row[0], row[1]))
            if hits > 0]


def benchmark():
    """Replay three actual local retrievers on a fixed labeled fixture."""
    queries, cases, families = [], [], []
    for doc_id, _, direct, paraphrase, _, _ in SCENARIOS:
        for kind, query in (("direct", direct), ("paraphrase", paraphrase)):
            case_id = f"{doc_id}-{kind}"
            queries.append(dict(case_id=case_id, corpus=CORPUS, query=query))
            cases.append(dict(case_id=case_id, corpus=CORPUS, relevant=[doc_id]))
            families.append(dict(case_id=case_id, family=doc_id))
    runs = {
        name: [dict(case_id=q["case_id"], corpus=CORPUS,
                    ranked=search(q["query"], expand=expanded, omitted=omitted))
               for q in queries]
        for name, expanded, omitted in (
            ("baseline", False, frozenset()),
            ("candidate", True, frozenset()),
            ("regression", True, frozenset({"refund"})),
        )
    }

    def comparison(first, second):
        report = compare(cases, runs[first], runs[second], 3, scorer=score)
        report["plan"] = dict(metrics=list(METRICS), k=3)
        report["regressions"] = {
            metric: [row["case_id"] for row in report["rows"]
                     if row["candidate"][metric] < row["baseline"][metric]]
            for metric in METRICS
        }
        return report

    return dict(fixture="synthetic_support_v1", corpus=DOCUMENTS, queries=queries,
                cases=cases, families=families, runs=runs,
                comparisons=dict(baseline_to_candidate=comparison("baseline", "candidate"),
                                 candidate_to_regression=comparison("candidate", "regression")))


if __name__ == "__main__":
    print(json.dumps(benchmark(), indent=2, sort_keys=True, allow_nan=False))
