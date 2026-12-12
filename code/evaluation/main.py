#!/usr/bin/env python3
"""Check output shape, case coverage, budget, scope, and evidence traceability."""

from __future__ import annotations

import csv
import json
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[2]
CODE = ROOT / "code"
sys.path.insert(0, str(CODE))

import main as agent  # noqa: E402


OUTPUT = ROOT / "output.csv"
REPORT = CODE / "evaluation" / "evaluation.md"
JSON_COLUMNS = (
    "allocations_json",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
)


def parse_array(value: str) -> list[dict[str, Any]]:
    parsed = json.loads(value)
    if not isinstance(parsed, list) or any(not isinstance(item, dict) for item in parsed):
        raise ValueError("JSON column must contain an array of objects")
    return parsed


def evaluate() -> tuple[list[str], Counter[str]]:
    data = agent.load_data()
    tables = data["tables"]
    with (ROOT / "dataset" / "marketing_requests.csv").open(
        "r", encoding="utf-8-sig", newline=""
    ) as stream:
        requests = list(csv.DictReader(stream))
    with OUTPUT.open("r", encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != agent.OUTPUT_COLUMNS:
            raise ValueError("output.csv header does not match the published contract")
        plans = list(reader)
    if len(plans) != len(requests):
        raise ValueError(f"Expected {len(requests)} plans, found {len(plans)}")
    if [row["case_id"] for row in plans] != [row["case_id"] for row in requests]:
        raise ValueError("Output case IDs must match request order and coverage exactly")

    indexes = {
        "scopes": {row["scope_id"]: row for row in tables["scopes"]},
        "ads": {row["ad_id"]: row for row in tables["ads"]},
        "deliveries": {row["delivery_id"]: row for row in tables["deliveries"]},
        "outcomes": {row["report_id"]: row for row in tables["outcomes"]},
        "secondary": {row["report_id"]: row for row in tables["secondary"]},
        "limits": {row["limit_id"]: row for row in tables["limits"]},
        "tests": {row["comparison_id"] for row in tables["tests"]},
        "segments": {row["segment_report_id"] for row in tables["segments"]},
    }
    known_ids = set(indexes["scopes"]) | set(indexes["ads"]) | set(indexes["deliveries"])
    known_ids |= set(indexes["outcomes"]) | set(indexes["secondary"]) | set(indexes["limits"])
    known_ids |= indexes["tests"] | indexes["segments"]
    known_ids |= {r["case_id"] for r in requests}
    known_ids |= {r["campaign_id"] for r in requests}

    verdicts: list[str] = []
    counts: Counter[str] = Counter()
    for request, plan in zip(requests, plans):
        case_id = request["case_id"]
        issues: list[str] = []
        parsed: dict[str, list[dict[str, Any]]] = {}
        try:
            parsed = {column: parse_array(plan[column]) for column in JSON_COLUMNS}
        except (ValueError, json.JSONDecodeError) as error:
            issues.append(f"invalid JSON contract ({error})")

        allocations = parsed.get("allocations_json", [])
        metrics = parsed.get("decision_metrics_json", [])
        refs = parsed.get("evidence_refs_json", [])
        budget = Decimal(request["budget_usd"])
        allocated = Decimal("0")
        for allocation in allocations:
            ad_id = allocation.get("ad_variant_id")
            scope_id = allocation.get("scope", {}).get("scope_id")
            amount = allocation.get("allocation_usd")
            scope = indexes["scopes"].get(scope_id)
            ad = indexes["ads"].get(ad_id)
            if not isinstance(amount, (int, float)) or amount <= 0:
                issues.append("allocation has a non-positive or invalid amount")
                continue
            allocated += Decimal(str(amount))
            if not scope or scope["case_id"] != case_id or scope["eligible"] != 1:
                issues.append(f"allocation uses an ineligible or foreign scope {scope_id}")
            if not ad or ad["campaign_id"] != request["campaign_id"] or ad["ad_source"] != "campaign":
                issues.append(f"allocation uses a peer or foreign ad {ad_id}")
            metric = next(
                (m for m in metrics
                 if m.get("ad_variant_id") == ad_id
                 and m.get("scope", {}).get("scope_id") == scope_id),
                None,
            )
            if not metric:
                issues.append(f"allocation {ad_id}/{scope_id} has no supporting decision metric")
            elif metric.get("secondary", {}).get("meets_limit") is not True:
                issues.append(f"allocation {ad_id}/{scope_id} lacks a passing secondary check")
            if scope:
                cap = Decimal(str(scope["max_spend_usd"] or 0))
                active_limits = [
                    row for row in tables["limits"]
                    if row["scope_id"] == scope_id
                    and row["ad_id"] == ad_id
                    and row["effective_on"] <= request["as_of"]
                    and row["reported_on"] <= request["as_of"]
                ]
                if active_limits:
                    latest = max(active_limits, key=lambda row: (row["effective_on"], row["reported_on"], row["limit_id"]))
                    if latest["max_spend_usd"] is None:
                        cap = Decimal("0")
                    else:
                        cap = min(cap, Decimal(str(latest["max_spend_usd"])))
                    if latest["remaining_capacity"] is not None and latest["remaining_capacity"] <= 0:
                        cap = Decimal("0")
                if Decimal(str(amount)) > cap:
                    issues.append(f"allocation exceeds current scope/ad cap for {ad_id}/{scope_id}")

        unallocated = Decimal(str(plan["unallocated_budget_usd"]))
        if allocated + unallocated != budget:
            if abs(allocated + unallocated - budget) > Decimal("0.011"):
                issues.append("allocation and unallocated amounts do not reconcile to budget")

        for reference in refs:
            source_id = reference.get("source_id")
            if source_id not in known_ids:
                issues.append(f"unknown evidence source {source_id}")
                continue
            outcome = indexes["outcomes"].get(source_id)
            secondary = indexes["secondary"].get(source_id)
            if outcome and (
                outcome["reported_on"] > request["as_of"]
                or (outcome["settles_on"] and outcome["settles_on"] > request["as_of"])
            ):
                issues.append(f"future or unsettled outcome cited: {source_id}")
            if secondary and (
                secondary["reported_on"] > request["as_of"]
                or (secondary["settles_on"] and secondary["settles_on"] > request["as_of"])
            ):
                issues.append(f"future or unsettled secondary report cited: {source_id}")

        for comparison in parsed.get("comparisons_json", []):
            comparison_id = comparison.get("comparison_id")
            if comparison.get("status") == "analyzed" and comparison_id not in indexes["tests"]:
                issues.append(f"analyzed comparison has no linked source records: {comparison_id}")
            if comparison.get("status") == "proposed" and comparison_id is not None:
                issues.append("proposed comparison must use a null comparison_id")

        if issues:
            counts["REVIEW"] += 1
            verdict = "REVIEW"
            reason = "; ".join(dict.fromkeys(issues))
        else:
            counts["PASS"] += 1
            verdict = "PASS"
            reason = (
                f"{len(allocations)} allocation(s), ${float(allocated):.2f} funded, "
                f"${float(unallocated):.2f} unallocated; scope, ad, budget, JSON, and cited-date checks pass."
            )
        verdicts.append(f"| `{case_id}` | **{verdict}** | {reason} |")
    return verdicts, counts


def main() -> None:
    verdicts, counts = evaluate()
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    with REPORT.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write("# Scored-case evaluation\n\n")
        stream.write(
            "The deterministic evaluator checks exact case coverage, the published CSV/JSON shape, "
            "budget reconciliation, case eligibility, campaign-ad ownership, current spend caps, "
            "secondary-limit support for each allocation, and whether cited outcome/secondary reports "
            "were available and settled by `as_of`. It does not claim independent statistical "
            "validation of the campaign strategy or visual judgments.\n\n"
        )
        stream.write(f"- Scored cases: {len(verdicts)}\n")
        stream.write(f"- PASS: {counts['PASS']}\n")
        stream.write(f"- REVIEW: {counts['REVIEW']}\n\n")
        stream.write("| Case | Verdict | Checks and reason |\n|---|---|---|\n")
        stream.write("\n".join(verdicts))
        stream.write("\n")
    print(f"Wrote {len(verdicts)} case verdicts to {REPORT}")
    print(f"PASS={counts['PASS']} REVIEW={counts['REVIEW']}")


if __name__ == "__main__":
    main()