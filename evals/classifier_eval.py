"""Score the classifier on labelled log lines.

Run: python -m evals.classifier_eval             keyword rules only, free
     python -m evals.classifier_eval --live      the configured model, which costs money

For --live, set OPENROUTER_API_KEY and OPENROUTER_MODEL first. The cases are a small smoke
test written for this project, not a benchmark. "under" counts severities below the label,
which is the costlier mistake because it can hide a problem.
"""

import json
import sys
from pathlib import Path

from app.agents.classifier import classify
from app.agents.llm import MAX_LLM_INCIDENTS, load_models
from app.ingest.parser import group_incidents, parse_events
from app.schemas.models import Severity, Source

CASES = Path(__file__).with_name("classifier_cases.json")


def main() -> int:
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    model = None
    if "--live" in sys.argv:
        model, _ = load_models()
        if model is None:
            print("Set OPENROUTER_API_KEY and OPENROUTER_MODEL to run with --live.")
            return 1

    incidents = [group_incidents(parse_events(case["log"]))[0] for case in cases]
    results = []
    # The agent sends a limited number of incidents in one request.
    for start in range(0, len(incidents), MAX_LLM_INCIDENTS):
        batch, warnings = classify(incidents[start : start + MAX_LLM_INCIDENTS], model)
        results.extend(batch)
        for warning in warnings:
            print(warning)

    category_ok = severity_ok = under = 0
    for case, result in zip(cases, results, strict=True):
        expected = Severity(case["severity"])
        right_category = result.category == case["category"]
        right_severity = result.severity == expected
        category_ok += right_category
        severity_ok += right_severity
        under += result.severity.rank < expected.rank
        if not (right_category and right_severity):
            print(f"miss: {case['log']!r} -> {result.category}, {result.severity}")

    by_model = sum(result.classified_by == Source.LLM for result in results)
    print(f"engine: {'model' if model else 'rules'} ({by_model} of {len(cases)} by the model)")
    print(f"category: {category_ok}/{len(cases)}")
    print(f"severity: {severity_ok}/{len(cases)}, under-rated: {under}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
