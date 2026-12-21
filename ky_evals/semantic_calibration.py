"""Export blank human labels or measure agreement against a semantic report offline."""
import argparse
import json
from pathlib import Path

from .conversations import _load
from .judge import calibrate_answers, human_template


def _judgments(report):
    if (not isinstance(report, dict) or type(report.get("schema_version")) is not int
            or report["schema_version"] != 1 or "judgments" not in report):
        raise ValueError("Expected a version 1 semantic report with completed judgments.")
    return report["judgments"]


def summary(rows, labels):
    criteria = calibrate_answers(labels, rows)
    return dict(schema_version=1, judge_id=rows[0]["judge_id"],
                rubric_sha256=rows[0]["rubric_sha256"], criteria=criteria)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("labels", type=Path, nargs="?",
                        help="Independent labels. Omit to export a blank template.")
    args = parser.parse_args(argv)
    try:
        rows = _judgments(_load(args.report.read_bytes()))
        if args.labels is None:
            result = human_template(rows)
        else:
            result = summary(rows, _load(args.labels.read_bytes()))
    except (OSError, RecursionError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
