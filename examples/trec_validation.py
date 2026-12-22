"""Verify a local copy of the pinned NIST trec_eval example, without network access."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from ky_evals.trec import evaluate, verify

REVISION = "5a3423cf19024371c2ca8c666ac70d83b4a36b71"
HASHES = {
    "qrels.test": "6c44a070a10bfb14b123cadc597227fc63c1acec109bc6d1e5a6bc4763906698",
    "results.test": "69019319f6cb9ce861b4ad08d90898170d3d2b27da580fb3cba59e557ff2fd20",
    "out.test.aq": "6e884d1ab060f5cede2e85490fb1f62e6ca664b8da99e7a8dfffeedefe9433eb",
}


def validate(files):
    for name, expected in HASHES.items():
        if sha256(files[name]).hexdigest() != expected:
            raise ValueError(f"Unexpected checksum for {name}")
    scores = evaluate(files["qrels.test"].decode(), files["results.test"].decode())
    checked = verify(scores, files["out.test.aq"].decode())
    if checked != 108:
        raise ValueError("Expected 108 reference comparisons")
    return dict(revision=REVISION, verified_values=checked, scores=scores)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    try:
        result = validate({name: (args.directory / name).read_bytes() for name in HASHES})
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
