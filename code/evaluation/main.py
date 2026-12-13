#!/usr/bin/env python3
"""Check output shape, case coverage, budget, scope, and evidence traceability."""

from __future__ import annotations

import csv
import json
import re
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


def report_status(
    records: list[dict[str, Any]],
    delivery_ids: list[str],
    as_of: str,
    required_fields: tuple[str, ...] = (),
) -> tuple[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in records:
        grouped.setdefault(row["delivery_id"], []).append(row)
    statuses: list[str] = []
    selected: list[dict[str, Any]] = []
    for delivery_id in dict.fromkeys(delivery_ids):
        candidates = grouped.get(delivery_id, [])
        published = [row for row in candidates if row["reported_on"] <= as_of]
        if not published:
            statuses.append("pending" if candidates else "unavailable")
            continue
        settled = [
            row for row in published
            if not row.get("settles_on") or row["settles_on"] <= as_of
        ]
        if not settled:
            statuses.append("pending")
            continue
        latest = max(settled, key=lambda row: (row["reported_on"], row["report_id"]))
        if any(latest.get(field) is None for field in required_fields):
            statuses.append("unavailable")
            continue
        statuses.append("confirmed")
        selected.append(latest)
    if statuses and all(status == "confirmed" for status in statuses):
        return "confirmed", selected
    if "confirmed" in statuses:
        return "partial_window", selected
    if "pending" in statuses:
        return "pending", selected
    return "unavailable", selected


def audit_metrics(
    request: dict[str, str],
    metrics: list[dict[str, Any]],
    tables: dict[str, list[dict[str, Any]]],
    deliveries_by_pair: dict[tuple[str, str], list[dict[str, Any]]],
    outcomes_by_delivery: dict[str, list[dict[str, Any]]],
    secondary_by_delivery: dict[str, list[dict[str, Any]]],
) -> list[str]:
    issues: list[str] = []
    case_id = request["case_id"]
    eligible_scopes = {
        row["scope_id"]: row for row in tables["scopes"]
        if row["case_id"] == case_id and row["eligible"] == 1
    }
    campaign_ads = {
        row["ad_id"]: row for row in tables["ads"]
        if row["campaign_id"] == request["campaign_id"] and row["ad_source"] == "campaign"
    }
    expected_pairs = {
        (scope_id, ad_id)
        for scope_id in eligible_scopes
        for ad_id in campaign_ads
        if (scope_id, ad_id) in deliveries_by_pair
    }
    metric_by_pair: dict[tuple[str, str], dict[str, Any]] = {}
    for metric in metrics:
        if not isinstance(metric.get("ad_variant_id"), str):
            issues.append("decision metric has no valid ad_variant_id")
            continue
        scope_info = metric.get("scope")
        if not isinstance(scope_info, dict):
            issues.append("decision metric has no valid scope object")
            continue
        if not isinstance(scope_info.get("scope_id"), str):
            issues.append("decision metric has no valid scope_id")
            continue
        scope_id = scope_info.get("scope_id")
        pair = (scope_id, metric.get("ad_variant_id"))
        if pair in metric_by_pair:
            issues.append(f"duplicate decision metric for {pair[1]}/{pair[0]}")
        metric_by_pair[pair] = metric
    if set(metric_by_pair) != expected_pairs:
        issues.append("decision metrics do not cover exactly the eligible campaign delivery pairs")

    for scope_id, ad_id in expected_pairs & set(metric_by_pair):
        metric = metric_by_pair[(scope_id, ad_id)]
        if isinstance(metric.get("spend_usd"), bool) or not isinstance(
            metric.get("spend_usd"), (int, float)
        ):
            issues.append(f"invalid historical spend field for {ad_id}/{scope_id}")
        qualifying_outcomes = metric.get("qualifying_outcomes")
        if qualifying_outcomes is not None and (
            isinstance(qualifying_outcomes, bool) or not isinstance(qualifying_outcomes, int)
        ):
            issues.append(f"invalid qualifying outcome count for {ad_id}/{scope_id}")
        deliveries = deliveries_by_pair[(scope_id, ad_id)]
        observed_deliveries = [
            row for row in deliveries if row["delivery_date"] <= request["as_of"]
        ]
        delivery_ids = [row["delivery_id"] for row in observed_deliveries]
        outcome_records = [
            row for delivery_id in delivery_ids
            for row in outcomes_by_delivery.get(delivery_id, [])
            if row["event"] == request["success_event"] and row["stage"] == "outcome"
        ]
        secondary_records = [
            row for delivery_id in delivery_ids
            for row in secondary_by_delivery.get(delivery_id, [])
            if row["metric"] == request["secondary_metric"]
        ]
        outcome_state, usable_outcomes = report_status(
            outcome_records, delivery_ids, request["as_of"], ("count",)
        )
        secondary_state, usable_secondary = report_status(
            secondary_records, delivery_ids, request["as_of"], ("numerator", "denominator")
        )
        outcome_count = sum(
            int(row["count"]) for row in usable_outcomes if row.get("count") is not None
        )
        spend = sum(
            (Decimal(str(row["spend_usd"])) for row in observed_deliveries),
            Decimal("0"),
        )
        numerator = sum(
            int(row["numerator"]) for row in usable_secondary
            if row.get("numerator") is not None
        )
        denominator = sum(
            int(row["denominator"]) for row in usable_secondary
            if row.get("denominator") is not None
        )
        secondary_value = 100 * numerator / denominator if denominator else None
        if secondary_state == "confirmed" and denominator == 0:
            secondary_state = "unavailable"
        meets_limit = (
            agent.compare_to_limit(
                secondary_value,
                request["secondary_operator"],
                float(request["secondary_limit_pct"]),
            )
            if secondary_state == "confirmed" else None
        )

        if metric.get("spend_usd") is None or abs(
            Decimal(str(metric["spend_usd"])) - spend
        ) > Decimal("0.011"):
            issues.append(f"historical spend does not match delivery records for {ad_id}/{scope_id}")
        expected_outcomes = (
            outcome_count if outcome_state in ("confirmed", "partial_window") else None
        )
        if metric.get("qualifying_outcomes") != expected_outcomes:
            issues.append(f"qualifying outcomes do not match settled reports for {ad_id}/{scope_id}")

        scope = eligible_scopes[scope_id]
        active_limit = agent.limit_for_pair(
            {"tables": tables}, scope_id, ad_id, request["as_of"]
        )
        contribution = agent.unit_contribution(request, ad_id, active_limit)
        incentive = agent.as_decimal(
            request.get("incentive_cost_usd"), Decimal("0")
        ) or Decimal("0")
        objective = request["objective"]
        primary_state = outcome_state
        primary_value: float | int | None = None
        if objective == "cost_per_outcome":
            if outcome_state == "confirmed" and outcome_count > 0:
                primary_value = float(spend / outcome_count)
            elif outcome_state == "confirmed":
                primary_state = "unavailable"
        elif objective == "max_confirmed_outcomes":
            if outcome_state == "confirmed":
                primary_value = outcome_count
        elif outcome_state == "confirmed" and contribution is not None:
            primary_value = float(
                Decimal(outcome_count) * (contribution - incentive) - spend
            )
        elif outcome_state == "confirmed":
            primary_state = "unavailable"
        historical_primary = metric.get("historical_primary")
        primary = metric.get("primary")
        if not isinstance(primary, dict):
            issues.append(f"missing primary metric for {ad_id}/{scope_id}")
            continue
        if not {"name", "value", "unit", "status"}.issubset(primary):
            issues.append(f"primary metric fields are incomplete for {ad_id}/{scope_id}")
        if primary.get("unit") != ("USD" if objective in ("cost_per_outcome", "net_value") else "count"):
            issues.append(f"wrong primary metric unit for {ad_id}/{scope_id}")
        projected = primary.get("status") == "projected"
        checked_primary = historical_primary if projected else primary
        if not isinstance(checked_primary, dict):
            issues.append(f"missing historical metric for projected candidate {ad_id}/{scope_id}")
        else:
            if checked_primary.get("name") != objective:
                issues.append(f"wrong primary metric name for {ad_id}/{scope_id}")
            if checked_primary.get("status") != primary_state:
                issues.append(f"wrong primary status for {ad_id}/{scope_id}")
            actual_value = checked_primary.get("value")
            if primary_value is None:
                if actual_value is not None:
                    issues.append(f"unsupported primary value for {ad_id}/{scope_id}")
            elif actual_value is None or abs(float(actual_value) - primary_value) > 0.011:
                issues.append(f"primary value does not match source metrics for {ad_id}/{scope_id}")

        secondary = metric.get("secondary")
        if not isinstance(secondary, dict):
            issues.append(f"missing secondary metric for {ad_id}/{scope_id}")
        else:
            if not {
                "name", "value", "unit", "status", "operator", "limit", "meets_limit"
            }.issubset(secondary):
                issues.append(f"secondary metric fields are incomplete for {ad_id}/{scope_id}")
            if secondary.get("unit") != "percent":
                issues.append(f"wrong secondary metric unit for {ad_id}/{scope_id}")
            if secondary.get("name") != request["secondary_metric"]:
                issues.append(f"wrong secondary metric name for {ad_id}/{scope_id}")
            if secondary.get("status") != secondary_state:
                issues.append(f"wrong secondary status for {ad_id}/{scope_id}")
            actual_secondary = secondary.get("value")
            expected_secondary = (
                round(secondary_value, 4)
                if secondary_value is not None and secondary_state == "confirmed"
                else None
            )
            if actual_secondary != expected_secondary:
                issues.append(f"secondary rate does not match source counts for {ad_id}/{scope_id}")
            if secondary.get("operator") != request["secondary_operator"]:
                issues.append(f"wrong secondary operator for {ad_id}/{scope_id}")
            if secondary.get("limit") != float(request["secondary_limit_pct"]):
                issues.append(f"wrong secondary limit for {ad_id}/{scope_id}")
            if secondary.get("meets_limit") is not meets_limit:
                issues.append(f"wrong secondary-limit result for {ad_id}/{scope_id}")

        safety_checks = metric.get("safety_checks", [])
        if not isinstance(safety_checks, list):
            issues.append(f"invalid safety checks for {ad_id}/{scope_id}")
            safety_checks = []
        safety_by_name = {
            check.get("name"): check for check in safety_checks if isinstance(check, dict)
        }
        for safety_name in agent.required_zero_metrics(request):
            safety_records = [
                report for delivery_id in delivery_ids
                for report in secondary_by_delivery.get(delivery_id, [])
                if report["metric"] == safety_name
            ]
            safety_state, usable_safety = report_status(
                safety_records,
                delivery_ids,
                request["as_of"],
                ("numerator", "denominator"),
            )
            safety_numerator = sum(int(row["numerator"]) for row in usable_safety)
            safety_denominator = sum(int(row["denominator"]) for row in usable_safety)
            safety_passes = (
                safety_state == "confirmed"
                and safety_denominator > 0
                and safety_numerator == 0
            )
            recorded = safety_by_name.get(safety_name)
            if not isinstance(recorded, dict) or any(
                recorded.get(key) != expected
                for key, expected in {
                    "status": safety_state,
                    "numerator": safety_numerator,
                    "denominator": safety_denominator,
                    "passes": safety_passes,
                }.items()
            ):
                issues.append(f"incorrect or missing {safety_name} safety check for {ad_id}/{scope_id}")

        if projected:
            quote = (
                agent.as_decimal(active_limit.get("max_spend_usd"))
                if active_limit else None
            )
            if (
                quote is None or quote <= 0 or spend <= 0 or outcome_count <= 0
                or quote > Decimal(str(scope.get("max_spend_usd") or 0))
                or quote > Decimal(request["budget_usd"])
            ):
                issues.append(f"unsupported projection basis for {ad_id}/{scope_id}")
                continue
            projected_count = int(
                (quote * Decimal(outcome_count) / spend).to_integral_value(
                    rounding="ROUND_FLOOR"
                )
            )
            if metric.get("projected_outcomes") != projected_count:
                issues.append(f"projected outcome count is incorrect for {ad_id}/{scope_id}")
            if metric.get("quoted_block_usd") != round(float(quote), 2):
                issues.append(f"projected block quote is incorrect for {ad_id}/{scope_id}")
            if primary.get("name") == "projected_confirmed_outcomes":
                expected_projection = projected_count
            elif primary.get("name") == "projected_net_value" and contribution is not None:
                expected_projection = float(
                    Decimal(projected_count) * (contribution - incentive) - quote
                )
            else:
                issues.append(f"unsupported projection metric for {ad_id}/{scope_id}")
                continue
            if primary.get("value") is None or abs(
                float(primary["value"]) - expected_projection
            ) > 0.011:
                issues.append(f"projected primary value is incorrect for {ad_id}/{scope_id}")
    return issues


def audit_comparisons(
    request: dict[str, str],
    comparisons: list[dict[str, Any]],
    tables: dict[str, list[dict[str, Any]]],
    deliveries_by_pair: dict[tuple[str, str], list[dict[str, Any]]],
    outcomes_by_delivery: dict[str, list[dict[str, Any]]],
    secondary_by_delivery: dict[str, list[dict[str, Any]]],
    scopes: dict[str, dict[str, Any]],
    ads: dict[str, dict[str, Any]],
    reference_ids: set[str],
    allocations: list[dict[str, Any]],
) -> list[str]:
    issues: list[str] = []
    eligible_scopes = {
        row["scope_id"] for row in tables["scopes"]
        if row["case_id"] == request["case_id"] and row["eligible"] == 1
    }
    campaign_ads = {
        row["ad_id"] for row in tables["ads"]
        if row["campaign_id"] == request["campaign_id"] and row["ad_source"] == "campaign"
    }
    candidate_deliveries = {
        delivery["delivery_id"]: delivery
        for (scope_id, ad_id), rows in deliveries_by_pair.items()
        if scope_id in eligible_scopes and ad_id in campaign_ads
        for delivery in rows
        if delivery["delivery_date"] <= request["as_of"]
    }
    tests_by_comparison: dict[str, list[dict[str, Any]]] = {}
    for row in tables["tests"]:
        tests_by_comparison.setdefault(row["comparison_id"], []).append(row)
    active_limit_candidates = []
    for scope_id, ad_id in deliveries_by_pair:
        if scope_id not in eligible_scopes or ad_id not in campaign_ads:
            continue
        active_limit = agent.limit_for_pair(
            {"tables": tables}, scope_id, ad_id, request["as_of"]
        )
        if active_limit:
            active_limit_candidates.append({"active_limit": active_limit})
    test_terms = agent.parse_test_terms(request, active_limit_candidates)
    allocated_rollout = sum(
        (
            amount for allocation in allocations
            if (amount := agent.as_decimal(allocation.get("allocation_usd"))) is not None
        ),
        Decimal("0"),
    )
    budget = agent.as_decimal(request.get("budget_usd"), Decimal("0")) or Decimal("0")

    for comparison in comparisons:
        status = comparison.get("status")
        if status not in ("analyzed", "proposed"):
            issues.append("comparison has an invalid status")
            continue
        for field in ("arms", "varied", "held_fixed"):
            value = comparison.get(field)
            if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
                issues.append(f"{status} comparison has invalid {field}")
        if status == "proposed":
            if comparison.get("comparison_id") is not None:
                issues.append("proposed comparison must use a null comparison_id")
            if not isinstance(comparison.get("decision_rule"), str):
                issues.append("proposed comparison has no decision rule")
            if "per_arm" in test_terms:
                expected_cost = (
                    2 * test_terms["per_arm"] + test_terms.get("fee", Decimal("0"))
                )
                expected_available = max(
                    Decimal("0"), budget - allocated_rollout
                )
                recorded_cost = agent.as_decimal(
                    comparison.get("estimated_cost_usd")
                )
                recorded_available = agent.as_decimal(
                    comparison.get("available_for_test_usd")
                )
                if (
                    recorded_cost is None
                    or abs(recorded_cost - expected_cost) > Decimal("0.011")
                ):
                    issues.append("proposed comparison has an incorrect estimated cost")
                if (
                    recorded_available is None
                    or abs(recorded_available - expected_available) > Decimal("0.011")
                ):
                    issues.append("proposed comparison has an incorrect remaining test budget")
                if comparison.get("fits_budget") is not (expected_cost <= expected_available):
                    issues.append("proposed comparison has an incorrect budget-feasibility result")
            elif any(
                field in comparison
                for field in ("estimated_cost_usd", "available_for_test_usd", "fits_budget")
            ):
                issues.append("proposed comparison reports budget feasibility without a stated cost")
            if "result_date" in test_terms:
                expected_result_date = test_terms["result_date"].isoformat()
                if comparison.get("minimum_sample_per_arm") != test_terms["minimum_sample_per_arm"]:
                    issues.append("proposed comparison has an incorrect minimum sample")
                if comparison.get("delivery_days_per_arm") != test_terms["delivery_days"]:
                    issues.append("proposed comparison has an incorrect delivery duration")
                if comparison.get("reporting_days") != test_terms["reporting_days"]:
                    issues.append("proposed comparison has an incorrect reporting duration")
                if comparison.get("expected_result_date") != expected_result_date:
                    issues.append("proposed comparison has an incorrect result date")
                expected_deadline_result = (
                    test_terms["result_date"]
                    <= agent.stated_test_deadline(request, test_terms["result_date"])
                )
                if comparison.get("fits_deadline") is not expected_deadline_result:
                    issues.append("proposed comparison has an incorrect deadline-feasibility result")
            continue

        comparison_id = comparison.get("comparison_id")
        rows = [
            row for row in tests_by_comparison.get(comparison_id, [])
            if row["reported_on"] <= request["as_of"]
        ]
        if not rows:
            issues.append(f"analyzed comparison has no available design rows: {comparison_id}")
            continue
        if comparison_id not in reference_ids:
            issues.append(f"analyzed comparison is not cited: {comparison_id}")
        delivery_ids = {row["delivery_id"] for row in rows}
        if not delivery_ids.issubset(candidate_deliveries):
            issues.append(f"comparison includes a foreign or future delivery: {comparison_id}")
            continue
        arms: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            arms.setdefault(row["arm_id"], []).append(row)
            if (
                "random" not in row["assignment_method"].lower()
                or "audience" not in row["held_fixed"].lower()
                or "placement" not in row["held_fixed"].lower()
            ):
                issues.append(f"comparison design does not establish a randomized held-fixed test: {comparison_id}")
        if len(arms) < 2 or sorted(arms) != sorted(comparison.get("arms", [])):
            issues.append(f"comparison arms do not match linked records: {comparison_id}")

        dimensions: set[tuple[Any, ...]] = set()
        summaries: dict[str, tuple[Decimal, int, int, int, Decimal, bool]] = {}
        windows: set[int] = set()
        definitions: set[str | None] = set()
        complete = True
        for arm_id, arm_rows in arms.items():
            arm_spend = Decimal("0")
            arm_outcomes = 0
            arm_numerator = 0
            arm_denominator = 0
            arm_net = Decimal("0")
            arm_net_complete = True
            for row in arm_rows:
                delivery_id = row["delivery_id"]
                delivery = candidate_deliveries[delivery_id]
                scope = scopes[delivery["scope_id"]]
                ad = ads[delivery["ad_id"]]
                dimensions.add((scope["audience"], scope["platform"], scope["channel"]))
                outcome_state, usable_outcomes = report_status(
                    [
                        report for report in outcomes_by_delivery.get(delivery_id, [])
                        if report["event"] == request["success_event"]
                        and report["stage"] == "outcome"
                    ],
                    [delivery_id],
                    request["as_of"],
                )
                secondary_state, usable_secondary = report_status(
                    [
                        report for report in secondary_by_delivery.get(delivery_id, [])
                        if report["metric"] == request["secondary_metric"]
                    ],
                    [delivery_id],
                    request["as_of"],
                )
                if (
                    outcome_state != "confirmed" or len(usable_outcomes) != 1
                    or usable_outcomes[0].get("count") is None
                    or secondary_state != "confirmed" or len(usable_secondary) != 1
                    or usable_secondary[0].get("numerator") is None
                    or usable_secondary[0].get("denominator") is None
                ):
                    issues.append(f"comparison arm lacks settled primary or secondary evidence: {delivery_id}")
                    complete = False
                    continue
                outcome = usable_outcomes[0]
                secondary = usable_secondary[0]
                definitions.add(outcome.get("measurement_definition"))
                windows.add(int(secondary["window_days"]))
                outcome_count = int(outcome["count"])
                numerator = int(secondary["numerator"])
                denominator = int(secondary["denominator"])
                spend = Decimal(str(delivery["spend_usd"]))
                arm_spend += spend
                arm_outcomes += outcome_count
                arm_numerator += numerator
                arm_denominator += denominator
                contribution = agent.unit_contribution(
                    request,
                    ad["ad_id"],
                    agent.limit_for_pair(
                        {"tables": tables}, delivery["scope_id"], ad["ad_id"], request["as_of"]
                    ),
                )
                if contribution is None:
                    arm_net_complete = False
                else:
                    incentive = agent.as_decimal(
                        request.get("incentive_cost_usd"), Decimal("0")
                    ) or Decimal("0")
                    arm_net += Decimal(outcome_count) * (contribution - incentive) - spend
            summaries[arm_id] = (
                arm_spend, arm_outcomes, arm_numerator, arm_denominator, arm_net,
                arm_net_complete,
            )
        if len(dimensions) > 1:
            issues.append(f"comparison changes audience or placement across arms: {comparison_id}")
        if len(windows) > 1 or len(definitions) > 1:
            issues.append(f"comparison arms use incompatible measurement windows or definitions: {comparison_id}")
        if not complete:
            continue

        finding = comparison.get("finding")
        if not isinstance(finding, str):
            issues.append(f"analyzed comparison has no finding: {comparison_id}")
            continue
        for delivery_id in delivery_ids:
            if delivery_id not in finding:
                issues.append(f"comparison finding omits delivery {delivery_id}")
        for arm_id, arm_rows in arms.items():
            arm_spend, arm_outcomes, numerator, denominator, arm_net, net_complete = summaries[arm_id]
            if f"spend ${float(arm_spend):.2f}" not in finding:
                issues.append(f"comparison finding has incorrect spend for {comparison_id}/{arm_id}")
            if request["objective"] == "cost_per_outcome":
                expected_primary = (
                    f"cost ${float(arm_spend / arm_outcomes):.2f}/outcome"
                    if arm_outcomes else "cost unavailable (zero outcomes)"
                )
            elif request["objective"] == "max_confirmed_outcomes":
                expected_primary = f"{arm_outcomes} qualifying outcomes"
            else:
                expected_primary = (
                    f"net value ${float(arm_net):.2f}"
                    if net_complete else "net value unavailable"
                )
            if expected_primary not in finding:
                issues.append(f"comparison finding has incorrect primary result for {comparison_id}/{arm_id}")
            rate = 100 * numerator / denominator if denominator else None
            limit_result = (
                agent.compare_to_limit(
                    rate, request["secondary_operator"], float(request["secondary_limit_pct"])
                )
                if rate is not None else None
            )
            if rate is None:
                expected_secondary = f"{numerator}/{denominator}=unknown"
            else:
                result_word = "meets" if limit_result else "misses" if limit_result is False else "unknown"
                expected_secondary = (
                    f"{numerator}/{denominator}={rate:.4f}% ({result_word} "
                    f"{request['secondary_operator']} {request['secondary_limit_pct']}%)"
                )
            if expected_secondary not in finding:
                issues.append(f"comparison finding has incorrect secondary result for {comparison_id}/{arm_id}")
    return issues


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
    deliveries_by_pair: dict[tuple[str, str], list[dict[str, Any]]] = {}
    outcomes_by_delivery: dict[str, list[dict[str, Any]]] = {}
    secondary_by_delivery: dict[str, list[dict[str, Any]]] = {}
    tests_by_comparison: dict[str, list[dict[str, Any]]] = {}
    for row in agent.deduplicate_deliveries(tables["deliveries"]):
        deliveries_by_pair.setdefault((row["scope_id"], row["ad_id"]), []).append(row)
    for row in tables["outcomes"]:
        outcomes_by_delivery.setdefault(row["delivery_id"], []).append(row)
    for row in tables["secondary"]:
        secondary_by_delivery.setdefault(row["delivery_id"], []).append(row)
    for row in tables["tests"]:
        tests_by_comparison.setdefault(row["comparison_id"], []).append(row)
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
        creatives = parsed.get("creative_recommendations_json", [])
        comparisons = parsed.get("comparisons_json", [])
        refs = parsed.get("evidence_refs_json", [])
        budget = Decimal(request["budget_usd"])
        allocated = Decimal("0")
        metric_by_pair: dict[tuple[Any, Any], dict[str, Any]] = {}
        for metric in metrics:
            scope_info = metric.get("scope")
            if not isinstance(scope_info, dict):
                issues.append("decision metric has no valid scope object")
                continue
            metric_by_pair[(scope_info.get("scope_id"), metric.get("ad_variant_id"))] = metric
        issues.extend(audit_metrics(
            request, metrics, tables, deliveries_by_pair, outcomes_by_delivery,
            secondary_by_delivery,
        ))
        for creative in creatives:
            ad_id = creative.get("ad_variant_id")
            if ad_id is not None and ad_id not in indexes["ads"]:
                issues.append(f"creative recommendation cites unknown ad {ad_id}")
            if not isinstance(creative.get("element"), str) or not isinstance(
                creative.get("proposed_change"), str
            ):
                issues.append("creative recommendation is missing its element or proposed change")
            if "reference" in creative and creative["reference"] is not None and not isinstance(
                creative["reference"], str
            ):
                issues.append("creative recommendation reference must be text or null")
        reference_ids = {
            item.get("source_id") for item in refs
            if isinstance(item, dict) and isinstance(item.get("source_id"), str)
        }
        issues.extend(audit_comparisons(
            request, comparisons, tables, deliveries_by_pair, outcomes_by_delivery,
            secondary_by_delivery, indexes["scopes"], indexes["ads"], reference_ids,
            allocations,
        ))

        eligible_scope_ids = {
            row["scope_id"] for row in tables["scopes"]
            if row["case_id"] == case_id and row["eligible"] == 1
        }
        campaign_ad_ids = {
            row["ad_id"] for row in tables["ads"]
            if row["campaign_id"] == request["campaign_id"] and row["ad_source"] == "campaign"
        }
        candidate_delivery_ids = {
            delivery["delivery_id"]
            for (scope_id, ad_id), rows in deliveries_by_pair.items()
            if scope_id in eligible_scope_ids and ad_id in campaign_ad_ids
            for delivery in rows
            if delivery["delivery_date"] <= request["as_of"]
        }
        conditional_zero = re.search(
            r"recommend a follow-up creative test for\s+(ad_\d+)\s+only if "
            r"the current cohort has a settled count of zero",
            request["question"],
            re.I,
        )
        if conditional_zero and any(
            comparison.get("status") == "proposed" for comparison in comparisons
        ):
            target_ad = conditional_zero.group(1)
            target_delivery_ids = [
                delivery["delivery_id"]
                for (scope_id, ad_id), rows in deliveries_by_pair.items()
                if scope_id in eligible_scope_ids and ad_id == target_ad
                for delivery in rows
                if delivery["delivery_date"] <= request["as_of"]
            ]
            target_outcomes = [
                report for delivery_id in target_delivery_ids
                for report in outcomes_by_delivery.get(delivery_id, [])
                if report["event"] == request["success_event"]
                and report["stage"] == "outcome"
            ]
            target_status, settled_target_outcomes = report_status(
                target_outcomes, target_delivery_ids, request["as_of"], ("count",)
            )
            target_count = sum(
                int(report["count"]) for report in settled_target_outcomes
            )
            if target_status != "confirmed" or target_count != 0:
                issues.append(
                    f"follow-up test for {target_ad} violates its settled-zero condition"
                )
        explicit_delivery_ids = {
            delivery_id
            for delivery_id in indexes["deliveries"]
            if delivery_id in request["question"]
        }
        explicit_ad_ids = {
            indexes["deliveries"][delivery_id]["ad_id"]
            for delivery_id in explicit_delivery_ids
        }
        seen_allocations: set[tuple[str, str]] = set()
        for allocation in allocations:
            ad_id = allocation.get("ad_variant_id")
            scope_info = allocation.get("scope")
            scope_id = scope_info.get("scope_id") if isinstance(scope_info, dict) else None
            pair = (scope_id, ad_id)
            amount = allocation.get("allocation_usd")
            scope = indexes["scopes"].get(scope_id)
            ad = indexes["ads"].get(ad_id)
            if isinstance(amount, bool) or not isinstance(amount, (int, float)) or amount <= 0:
                issues.append("allocation has a non-positive or invalid amount")
                continue
            allocated += Decimal(str(amount))
            if pair in seen_allocations:
                issues.append(f"duplicate allocation for {ad_id}/{scope_id}")
            seen_allocations.add(pair)
            if not scope or scope["case_id"] != case_id or scope["eligible"] != 1:
                issues.append(f"allocation uses an ineligible or foreign scope {scope_id}")
            if not ad or ad["campaign_id"] != request["campaign_id"] or ad["ad_source"] != "campaign":
                issues.append(f"allocation uses a peer or foreign ad {ad_id}")
            metric = metric_by_pair.get(pair)
            if not metric:
                issues.append(f"allocation {ad_id}/{scope_id} has no supporting decision metric")
            else:
                if metric.get("primary", {}).get("status") not in ("confirmed", "projected"):
                    issues.append(f"allocation {ad_id}/{scope_id} lacks a supported primary result")
                if metric.get("secondary", {}).get("meets_limit") is not True:
                    issues.append(f"allocation {ad_id}/{scope_id} lacks a passing secondary check")
                if any(
                    check.get("passes") is not True
                    for check in metric.get("safety_checks", [])
                    if isinstance(check, dict)
                ):
                    issues.append(f"allocation {ad_id}/{scope_id} fails a required safety check")
                minimum_outcomes = re.search(
                    r"require at least\s+(\d+)\s+confirmed outcomes before funding an unproven option",
                    request["question"],
                    re.I,
                )
                if minimum_outcomes and (
                    metric.get("primary", {}).get("status") != "confirmed"
                    or metric.get("qualifying_outcomes", -1) < int(minimum_outcomes.group(1))
                ):
                    issues.append(f"allocation {ad_id}/{scope_id} is below the confirmed-outcome floor")
            if scope:
                cap = Decimal(str(scope["max_spend_usd"] or 0))
                active_limits = [
                    row for row in tables["limits"]
                    if row["scope_id"] == scope_id
                    and row["ad_id"] == ad_id
                    and row["effective_on"] <= request["as_of"]
                    and row["reported_on"] <= request["as_of"]
                ]
                active_reason = ""
                if active_limits:
                    latest = max(active_limits, key=lambda row: (row["effective_on"], row["reported_on"], row["limit_id"]))
                    active_reason = latest["reason"]
                    if latest["max_spend_usd"] is None:
                        cap = Decimal("0")
                    else:
                        cap = min(cap, Decimal(str(latest["max_spend_usd"])))
                    if latest["remaining_capacity"] is not None and latest["remaining_capacity"] <= 0:
                        cap = Decimal("0")
                if Decimal(str(amount)) > cap:
                    issues.append(f"allocation exceeds current scope/ad cap for {ad_id}/{scope_id}")
                if ad:
                    pair_delivery_ids = {
                        delivery["delivery_id"]
                        for delivery in deliveries_by_pair.get((scope_id, ad_id), [])
                        if delivery["delivery_date"] <= request["as_of"]
                    }
                    served_segments = [
                        row for row in tables["segments"]
                        if row["delivery_id"] in pair_delivery_ids
                        and row["reported_on"] <= request["as_of"]
                    ]
                    creative_allowed, _ = agent.satisfies_current_creative_constraint(
                        ad, active_reason, request, served_segments
                    )
                    if not creative_allowed:
                        issues.append(f"allocation violates a current creative constraint for {ad_id}/{scope_id}")

        for group in agent.shared_cap_groups(request):
            funded = sum(
                (
                    Decimal(str(allocation["allocation_usd"]))
                    for allocation in allocations
                    if allocation.get("ad_variant_id") in group["ad_ids"]
                    and isinstance(allocation.get("allocation_usd"), (int, float))
                    and not isinstance(allocation.get("allocation_usd"), bool)
                ),
                Decimal("0"),
            )
            cap = group["amount"]
            if cap is None and funded > 0:
                issues.append("allocation uses a shared-cap ad group with no cap available by as_of")
            elif cap is not None and funded > cap:
                issues.append(f"allocations exceed the shared ad cap of ${cap}")

        unallocated = Decimal(str(plan["unallocated_budget_usd"]))
        if allocated > budget or unallocated < 0:
            issues.append("allocation exceeds the request budget or unallocated budget is negative")
        if abs(allocated + unallocated - budget) > Decimal("0.011"):
            issues.append("allocation and unallocated amounts do not reconcile to budget")

        for reference in refs:
            if not isinstance(reference, dict) or not isinstance(reference.get("detail"), str):
                issues.append("evidence reference must have a source ID and descriptive detail")
                continue
            source_id = reference.get("source_id")
            if not isinstance(source_id, str) or not reference["detail"].strip():
                issues.append("evidence reference has an empty or invalid source ID/detail")
                continue
            if source_id not in known_ids:
                issues.append(f"unknown evidence source {source_id}")
                continue
            if source_id in indexes["scopes"]:
                scope = indexes["scopes"][source_id]
                if scope["case_id"] != case_id or scope["eligible"] != 1:
                    issues.append(f"foreign or ineligible scope cited: {source_id}")
            if source_id in indexes["ads"]:
                ad = indexes["ads"][source_id]
                if ad["campaign_id"] != request["campaign_id"] and source_id not in explicit_ad_ids:
                    issues.append(f"unrelated ad cited: {source_id}")
            if source_id in indexes["deliveries"]:
                delivery = indexes["deliveries"][source_id]
                if delivery["delivery_date"] > request["as_of"]:
                    issues.append(f"future delivery cited: {source_id}")
                if (
                    source_id not in candidate_delivery_ids
                    and source_id not in explicit_delivery_ids
                ):
                    issues.append(f"foreign delivery not named by request cited: {source_id}")
            outcome = indexes["outcomes"].get(source_id)
            secondary = indexes["secondary"].get(source_id)
            if outcome and (
                outcome["reported_on"] > request["as_of"]
                or (outcome["settles_on"] and outcome["settles_on"] > request["as_of"])
            ):
                issues.append(f"future or unsettled outcome cited: {source_id}")
            if outcome:
                delivery = indexes["deliveries"].get(outcome["delivery_id"])
                if (
                    outcome["event"] != request["success_event"]
                    or outcome["stage"] != "outcome"
                    or not delivery
                    or delivery["delivery_id"] not in candidate_delivery_ids
                ):
                    issues.append(f"outcome reference is not for this case's qualifying delivery: {source_id}")
            if secondary and (
                secondary["reported_on"] > request["as_of"]
                or (secondary["settles_on"] and secondary["settles_on"] > request["as_of"])
            ):
                issues.append(f"future or unsettled secondary report cited: {source_id}")
            if secondary:
                delivery = indexes["deliveries"].get(secondary["delivery_id"])
                allowed_secondary_metrics = {
                    request["secondary_metric"],
                    *agent.required_zero_metrics(request),
                }
                if (
                    secondary["metric"] not in allowed_secondary_metrics
                    or not delivery
                    or delivery["delivery_id"] not in candidate_delivery_ids
                ):
                    issues.append(f"secondary reference is not for this case's requested metric: {source_id}")
            limit = indexes["limits"].get(source_id)
            if limit:
                ad = indexes["ads"].get(limit["ad_id"])
                scope = indexes["scopes"].get(limit["scope_id"])
                if (
                    limit["effective_on"] > request["as_of"]
                    or limit["reported_on"] > request["as_of"]
                    or not scope or scope["case_id"] != case_id or scope["eligible"] != 1
                    or not ad or ad["campaign_id"] != request["campaign_id"]
                ):
                    issues.append(f"future or unrelated ad limit cited: {source_id}")
            if source_id in indexes["tests"]:
                rows = [
                    row for row in tests_by_comparison.get(source_id, [])
                    if row["reported_on"] <= request["as_of"]
                ]
                if not rows or any(row["delivery_id"] not in candidate_delivery_ids for row in rows):
                    issues.append(f"comparison reference is unavailable or unrelated: {source_id}")
            segment = next(
                (row for row in tables["segments"] if row["segment_report_id"] == source_id),
                None,
            )
            if segment and (
                segment["reported_on"] > request["as_of"]
                or segment["delivery_id"] not in candidate_delivery_ids
            ):
                issues.append(f"future or unrelated video segment cited: {source_id}")

        for allocation in allocations:
            scope_info = allocation.get("scope")
            scope_id = scope_info.get("scope_id") if isinstance(scope_info, dict) else None
            ad_id = allocation.get("ad_variant_id")
            pair_deliveries = agent.deduplicate_deliveries([
                delivery
                for delivery in deliveries_by_pair.get((scope_id, ad_id), [])
                if delivery["delivery_date"] <= request["as_of"]
            ])
            delivery_ids = [delivery["delivery_id"] for delivery in pair_deliveries]
            required_refs = {
                source_id for source_id in (scope_id, ad_id, *delivery_ids)
                if isinstance(source_id, str)
            }
            outcome_rows = [
                report for delivery_id in delivery_ids
                for report in outcomes_by_delivery.get(delivery_id, [])
                if report["event"] == request["success_event"] and report["stage"] == "outcome"
            ]
            secondary_rows = [
                report for delivery_id in delivery_ids
                for report in secondary_by_delivery.get(delivery_id, [])
                if report["metric"] == request["secondary_metric"]
            ]
            _, usable_outcomes = report_status(
                outcome_rows, delivery_ids, request["as_of"], ("count",)
            )
            _, usable_secondary = report_status(
                secondary_rows, delivery_ids, request["as_of"], ("numerator", "denominator")
            )
            required_refs.update(row["report_id"] for row in usable_outcomes)
            required_refs.update(row["report_id"] for row in usable_secondary)
            missing_refs = required_refs - reference_ids
            if missing_refs:
                issues.append(
                    f"allocation {ad_id}/{scope_id} is missing evidence references: "
                    f"{', '.join(sorted(missing_refs))}"
                )

        for creative in creatives:
            ad_id = creative.get("ad_variant_id")
            if ad_id is not None and ad_id not in reference_ids:
                issues.append(f"creative recommendation is missing an evidence reference for {ad_id}")

        if not isinstance(plan.get("rationale"), str) or not plan["rationale"].strip():
            issues.append("rationale is missing or empty")

        for comparison in parsed.get("comparisons_json", []):
            comparison_id = comparison.get("comparison_id")
            if comparison.get("status") == "analyzed" and comparison_id not in indexes["tests"]:
                issues.append(f"analyzed comparison has no linked source records: {comparison_id}")

        if issues:
            counts["REVIEW"] += 1
            verdict = "REVIEW"
            reason = "; ".join(dict.fromkeys(issues))
        else:
            counts["PASS"] += 1
            verdict = "PASS"
            reason = (
                f"{len(allocations)} allocation(s), ${float(allocated):.2f} funded, "
                f"${float(unallocated):.2f} unallocated; metrics, evidence dates/joins, "
                "creative clearances, A/B design/results and proposed test feasibility, "
                "eligibility, caps, budget, and JSON checks pass."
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
            "recomputed primary and secondary metrics, evidence IDs and joins, report availability by "
            "`as_of`, allocation eligibility and caps, current creative clearances, budget reconciliation, "
            "proposed test costs and timing, and completed comparison designs and arm results. It does not "
            "claim independent statistical validation of the campaign strategy or visual judgments.\n\n"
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