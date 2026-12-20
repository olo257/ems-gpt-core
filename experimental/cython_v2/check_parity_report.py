"""Reject incomplete or mismatched ARM64 benchmark artifacts."""
import argparse
from itertools import product
import json
import math
from pathlib import Path

OFFSETS = tuple(range(0, 108, 18))
LABELS = {"python", "cython_v1", "cython_v2"}
CASES = [f"{d}d-{s}-{p}-{pv}-{soc}" for d,s,p,pv,soc in
         product((1,2), ("winter","transition","summer"), (.45,1.2,2.4), (0.,.35,1.2), (40,85))]
BASELINE = "85a3d192c9f7a998daf3fc3b8212af7def2b37eb"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify(root, revision):
    for offset in OFFSETS:
        path = root / f"cython-v2-arm64-{offset}" / f"arm64-{offset}.json"
        data = json.loads(path.read_text())
        require(data["revision"] == revision, f"{offset}: wrong revision")
        require(data["architecture"] == "aarch64" and data["python"].split(".")[:2] == ["3","13"], f"{offset}: wrong runtime")
        require(data["baseline"] == BASELINE, f"{offset}: wrong baseline")
        rows = data["results"]
        require([r["case"] for r in rows] == CASES[offset:offset+18], f"{offset}: missing, duplicate or wrong cases")
        require(set(data["summary"]) == LABELS, f"{offset}: missing summary")
        for label in LABELS:
            require(data["summary"][label]["count"] == 18 and data["summary"][label]["exact"] == 18, f"{offset}: incomplete summary {label}")
        for row in rows:
            require(set(row["exact"]) == LABELS and all(v is True for v in row["exact"].values()), f"{row['case']}: parity failed")
            require(set(row["metrics"]) == LABELS, f"{row['case']}: missing backend")
            for label, metrics in row["metrics"].items():
                require(metrics["economics"]["errors"] == [], f"{row['case']}: audit failed {label}")
                for key in ("cpu_s","wall_s","peak_rss_kib","baseline_rss_kib","increment_peak_kib"):
                    value = metrics[key]
                    require(type(value) in (int,float) and math.isfinite(value) and value >= 0, f"{row['case']}: invalid {key}")
    print(f"PARITY_GATE_PASS: 108 cases / 324 backend results / {revision}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--revision", required=True)
    args = parser.parse_args()
    verify(args.root, args.revision)
