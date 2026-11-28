"""Score runbook search with the real local embedding model.

Run: python -m evals.retrieval_eval            (add --distances to see every score)

A case passes when the closest match is the expected section, or when nothing matches a
case that has no runbook. "calibration" cases were used to choose the distance limit, so
only the "held_out" score says how well that choice carries over.
"""

import json
import sys
from pathlib import Path

from app.rag.index import MAX_DISTANCE, RunbookIndex

CASES = Path(__file__).with_name("retrieval_cases.json")


def main() -> None:
    index = RunbookIndex()
    for name, cases in json.loads(CASES.read_text(encoding="utf-8")).items():
        passed = 0
        print(f"== {name}")
        for case in cases:
            [(section, distance), *_] = index.nearest(case["query"])
            found = section.ref if distance <= MAX_DISTANCE else None
            ok = found == case["expected"]
            passed += ok
            if not ok or "--distances" in sys.argv:
                label = "pass" if ok else "FAIL"
                print(f"{label} {distance:.3f} {case['query']!r} -> closest: {section.ref}")
        print(f"{name}: {passed}/{len(cases)} passed")


if __name__ == "__main__":
    main()
