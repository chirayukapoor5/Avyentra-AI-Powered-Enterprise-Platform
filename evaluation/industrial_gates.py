"""Evaluate the frozen offline quality gates. Operational gates require separate evidence."""

import argparse
import json
from pathlib import Path

from evaluation.industrial_benchmark import HERE, read


def judge(control, candidate, gates):
    supported = candidate["citations_supported"] / max(candidate["citations"], 1)
    control_supported = control["citations_supported"] / max(control["citations"], 1)
    complete = candidate["complete_positive"] / candidate["positive"]
    return {
        "unsupported_reduction": candidate["unsupported_answers"] <= (
            1 - gates["minimum_relative_unsupported_reduction"]
        ) * control["unsupported_answers"],
        "retained_coverage": candidate["complete_positive"] >= (
            gates["minimum_relative_complete_coverage"] * control["complete_positive"]
        ),
        "absolute_coverage": complete >= gates["minimum_absolute_complete_coverage"],
        "citation_integrity": candidate["citations"] > 0 and candidate["citations_exact"] / candidate["citations"]
        >= gates["minimum_exact_citation_rate"],
        "gold_citation_precision": supported >= gates["minimum_relative_gold_citation_precision"] * control_supported,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dev", type=Path, required=True)
    parser.add_argument("--heldout", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    gates = json.loads(read(HERE / "release-gates.json"))
    reports = {"development": json.loads(read(args.dev)), "heldout": json.loads(read(args.heldout))}
    decisions = {}
    for split, report in reports.items():
        if report["inputs"] != gates[f"{split}_inputs"] or report["profile"] != "layout":
            raise ValueError(f"{split} report does not match the frozen release inputs.")
        control = report["answer"]["serving"]
        decisions[split] = {
            label: judge(control, candidate, gates)
            for label, candidate in report["answer"].items() if label != "serving"
        }
    eligible = [
        label for label, checks in decisions["development"].items()
        if all(checks.values()) and all(decisions["heldout"][label].values())
    ]
    report = {
        "decisions": decisions,
        "eligible_for_api_load_and_security_validation": eligible,
        "serving_promotion_authorized": False,
        "reason": "Offline quality gates failed." if not eligible else "API load and independent security evidence required.",
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(report["reason"])


if __name__ == "__main__":
    main()
