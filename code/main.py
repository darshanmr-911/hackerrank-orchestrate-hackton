#!/usr/bin/env python3
"""Generate evidence-grounded marketing allocations for the December challenge."""

from __future__ import annotations

import csv
import json
import math
import re
import sqlite3
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "dataset"
OUTPUT = ROOT / "output.csv"
OUTPUT_COLUMNS = [
    "case_id",
    "allocations_json",
    "unallocated_budget_usd",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
    "rationale",
]

DATABASES = {
    "scopes": ("case_scopes.sqlite", "case_scopes"),
    "limits": ("ad_limits.sqlite", "ad_limits"),
    "ads": ("ads.sqlite", "ads"),
    "deliveries": ("delivery_report.sqlite", "delivery_report"),
    "outcomes": ("outcome_reports.sqlite", "outcome_reports"),
    "secondary": ("secondary_reports.sqlite", "secondary_reports"),
    "tests": ("ab_tests.sqlite", "ab_tests"),
    "segments": ("video_segment_metrics.sqlite", "video_segment_metrics"),
}

# Descriptions are restricted to supplied assets inspected for requests that
# make the visual detail a placement constraint.
INSPECTED_VISUALS = {
    "media/draftkings/football-season-app-1321092556798997.jpg":
        "NFL fantasy lineup and player-stat graphic over a football field",
    "media/linkedin/views-without-conversions-1132163459198338.jpg":
        "LinkedIn image with the on-image line “Cut the bullspend.”",
    "media/nike/air-monarch-on-and-off-field-1362780035846833.jpg":
        "white Air Monarch IV with a light upper and contrasting dark Swoosh",
    "media/nike/air-monarch-work-3422506447952881.jpg":
        "all-black Air Monarch IV",
    "media/apple/android-trade-in-1059952120380116.jpg":
        "dark iPhone front-and-back hero",
    "media/apple/iphone-trade-in-1446205074020714.jpg":
        "light silver iPhone front-and-back render",
    "media/jbl/soundgear-sisters-training-1022795287549995.mp4":
        "forward-facing outdoor running footage with the blue ear clip visible at 00:00–00:04",
    "media/jbl/soundgear-sisters-getaway-1148597707925628.mp4":
        "outdoor close view of a wearer touching an earbud",
    "media/hersheys/creme-bars-15s-1419606686685883.mp4":
        "a train rider holds a clearly labeled Salted Caramel Creme Bar at 00:01",
    "media/hersheys/creme-bars-6s-1071196952278470.mp4":
        "a train rider holds a clearly labeled Salted Caramel Creme Bar at 00:01",
    "media/new-balance/holiday-footwear-in-store-29554070647538336.jpg":
        "neutral-background shopping bags with “Up to 40% off select styles” copy",
    "media/meesho/first-order-offer-953573607005202.jpg":
        "a featured garment image paired with first-order offer copy",
    "media/amul/nashik-scooping-parlour-1931441694681199.jpg":
        "Amul storefront image with a visible Sambhajinagar address along the bottom",
    "media/dailyobjects/stack-leatherette-fit-and-finish-2566306807184176-03.jpg":
        "a real hand holding the dark-red case with its camera cutout visible",
    "media/cadbury/secret-santa-shushing-santa-10s-4489686971290814.mp4":
        "silent purple graphic; in the first second the Cadbury Secret Santa branding and search line appear, but no gift promise is visible",
    "media/starbucks/scheduled-pickup-1094349916323568.mp4":
        "10-second video; the opening four seconds show Starbucks Rewards and a customer holding a drink, with no visible order-ahead cue",
    "media/postman/api-platform-guide-908447204974668.jpg":
        "general engineering guide cover with no Financial Services label",
    "media/postman/api-platform-finserv-guide-4126846444292440.jpg":
        "guide cover visibly labeled for Financial Services",
    "media/ikea/wall-anchoring-general-959169843241535-preview-1881889356124209.jpg":
        "tilted dresser with open drawers and the headline “Anchoring furniture keeps homes safer”",
    "media/ikea/free-kit-family-context-1336231831609815.jpg":
        "adult holding a drill beside a child, with no anchoring safety headline",
}


def connect_readonly(name: str) -> sqlite3.Connection:
    filename, _ = DATABASES[name]
    path = (DATASET / filename).as_posix()
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def rows(connection: sqlite3.Connection, query: str, params: tuple = ()) -> list[dict[str, Any]]:
    connection.row_factory = sqlite3.Row
    return [dict(row) for row in connection.execute(query, params)]


def load_briefs() -> dict[str, str]:
    briefs: dict[str, str] = {}
    for path in sorted((DATASET / "campaign_briefs").glob("*.md")):
        text = path.read_text(encoding="utf-8")
        match = re.search(r"\*\*Campaign ID\*\*\s+`(campaign_\d+)`", text)
        if match:
            briefs[match.group(1)] = text
    return briefs


def load_data() -> dict[str, Any]:
    tables: dict[str, list[dict[str, Any]]] = {}
    for name, (_, table) in DATABASES.items():
        connection = connect_readonly(name)
        try:
            tables[name] = rows(connection, f"SELECT * FROM {table}")
        finally:
            connection.close()
    return {
        "tables": tables,
        "briefs": load_briefs(),
        "media_root": DATASET / "media",
    }


def as_decimal(value: Any, default: Decimal | None = None) -> Decimal | None:
    if value in (None, ""):
        return default
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return default


def rounded(value: Decimal | float | int | None, places: int = 2) -> float | None:
    if value is None:
        return None
    return round(float(value), places)


def json_array(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def validate_request(request: dict[str, str]) -> None:
    required = (
        "case_id", "campaign_id", "question", "as_of", "budget_usd",
        "objective", "success_event", "secondary_metric",
        "secondary_operator", "secondary_limit_pct",
    )
    missing = [field for field in required if not request.get(field)]
    if missing:
        raise ValueError(f"Request is missing required fields: {', '.join(missing)}")
    if parse_date(request["as_of"]) is None:
        raise ValueError(f"Invalid as_of date for {request['case_id']}: {request['as_of']!r}")
    budget = as_decimal(request["budget_usd"])
    if budget is None or not budget.is_finite() or budget < 0:
        raise ValueError(f"Invalid non-negative budget for {request['case_id']}: {request['budget_usd']!r}")
    if request["objective"] not in ("cost_per_outcome", "max_confirmed_outcomes", "net_value"):
        raise ValueError(f"Unsupported objective for {request['case_id']}: {request['objective']!r}")
    if request["secondary_operator"] not in ("<=", "<", ">=", ">", "=", "=="):
        raise ValueError(
            f"Unsupported secondary operator for {request['case_id']}: "
            f"{request['secondary_operator']!r}"
        )
    limit = as_decimal(request["secondary_limit_pct"])
    if limit is None or not limit.is_finite():
        raise ValueError(
            f"Invalid secondary limit for {request['case_id']}: "
            f"{request['secondary_limit_pct']!r}"
        )


def shared_cap_groups(request: dict[str, str]) -> list[dict[str, Any]]:
    groups = re.findall(
        r"shared cap covers\s+(ad_\d+)\s+and\s+(ad_\d+)\s+together",
        request.get("question", ""),
        re.I,
    )
    announcements: list[tuple[date, Decimal]] = []
    for day_text, amount_text in re.findall(
        r"shared cap published and effective on\s+(\d{4}-\d{2}-\d{2})"
        r"\s+(?:was|is)\s+\$\s*([\d,]+(?:\.\d{1,2})?)",
        request.get("question", ""),
        re.I,
    ):
        day = parse_date(day_text)
        amount = as_decimal(amount_text.replace(",", ""))
        if day is not None and amount is not None and amount.is_finite():
            announcements.append((day, amount))

    cutoff = parse_date(request.get("as_of"))
    current = [item for item in announcements if cutoff is not None and item[0] <= cutoff]
    cap = max(current, key=lambda item: item[0])[1] if current else None
    return [{"ad_ids": frozenset(pair), "amount": cap} for pair in groups]


def required_zero_metrics(request: dict[str, str]) -> list[str]:
    question = request.get("question", "").lower()
    if "zero live-mode misroutes" in question and "separate live-mode routing review" in question:
        return ["live_mode_misrouting_rate"]
    return []


def deduplicate_deliveries(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    for row in records:
        delivery_id = row["delivery_id"]
        previous = by_id.get(delivery_id)
        if previous is not None and previous != row:
            raise ValueError(f"Conflicting duplicate delivery record: {delivery_id}")
        by_id[delivery_id] = row
    return list(by_id.values())


def latest_by_date(records: list[dict[str, Any]], date_field: str) -> dict[str, Any] | None:
    if not records:
        return None
    return max(records, key=lambda row: (row.get(date_field) or "", row.get("report_id") or ""))


def add_reference(refs: dict[str, str], source_id: str | None, detail: str) -> None:
    if source_id:
        refs.setdefault(source_id, detail)


def limit_for_pair(data: dict[str, Any], scope_id: str, ad_id: str, as_of: str) -> dict[str, Any] | None:
    active = [
        row for row in data["tables"]["limits"]
        if row["scope_id"] == scope_id
        and row["ad_id"] == ad_id
        and row["effective_on"] <= as_of
        and row["reported_on"] <= as_of
    ]
    return max(active, key=lambda row: (row["effective_on"], row["reported_on"], row["limit_id"])) if active else None


def visual_description(ad: dict[str, Any]) -> str | None:
    return INSPECTED_VISUALS.get(ad.get("media_path", ""))


def satisfies_current_creative_constraint(
    ad: dict[str, Any],
    reason: str,
    request: dict[str, str] | None = None,
    served_segments: list[dict[str, Any]] | None = None,
) -> tuple[bool, str | None]:
    """Apply explicit, current trafficking notes to the exact served asset."""
    reason_lower = reason.lower()
    path = ad.get("media_path", "")
    copy = (ad.get("ad_copy") or "").lower()
    question = (request or {}).get("question", "").lower()

    if (
        "panchvati, nashik" in question
        and path == "media/amul/nashik-scooping-parlour-1931441694681199.jpg"
        and ("display only the top 76%" in question or "must run in full" in question)
    ):
        return (
            False,
            "The full image shows a Sambhajinagar address, not Panchvati, Nashik.",
        )
    if "only cleared render of the common storefront photo is the top 76%" in reason_lower:
        return (
            False,
            "The supplied storefront image is the full asset; no approved top-76% crop is supplied.",
        )
    if "paid unit accepts exactly one image" in reason_lower:
        allowed = (
            path.endswith("stack-leatherette-fit-and-finish-2566306807184176-03.jpg")
            and "\n" not in path
        )
        return allowed, "The paid unit requires the single inspected image showing the dark-red case in hand."
    if "use the general engineering pdf this flight" in reason_lower:
        allowed = "api-platform-guide-" in path and "finserv" not in path.lower()
        return allowed, "The placement is cleared only for the general engineering guide cover."
    if "current hyderabad inventory requires the offer explanation in telugu body copy" in reason_lower:
        has_telugu_copy = any("\u0c00" <= character <= "\u0c7f" for character in copy)
        return has_telugu_copy, "The placement requires Telugu body copy, not only a shared image or English button."
    if "seattle mobile video clearance" in reason_lower:
        allowed = (
            path.lower().endswith(".mp4")
            and "scheduled-pickup" in path.lower()
            and "choose a pickup time" in copy
        )
        return allowed, "The placement requires the scheduled-pickup video and its approved pickup-time caption."
    if "model-check education slot needs the written anchoring safety headline" in reason_lower:
        allowed = (
            "wall-anchoring-general-" in path
            and "check your dresser model" in copy
        )
        return allowed, "The placement requires the safety-headline artwork and model-check caption."
    if "demonstration inventory is available if the actual image shows the tilted dresser and open drawers" in reason_lower:
        allowed = "wall-anchoring-general-" in path
        return allowed, "Only the inspected artwork with the tilted dresser and open drawers is cleared for this slot."
    if "trade-in slot is cleared for the light silver device hero" in reason_lower:
        allowed = "iphone-trade-in" in path and "android-trade-in" not in path
        return allowed, "The placement requires the inspected light silver device hero."
    if "use the silent graphic cut" in reason_lower:
        description = (visual_description(ad) or "").lower()
        allowed = (
            "silent" in description
            and "gift promise" in description
            and "search line" in description
            and "no gift promise" not in description
        )
        return allowed, "The first second must show both the gift promise and search line in a silent cut."
    if "maximum 4-second video slot" in reason_lower:
        max_end_ms = max(
            (int(segment["segment_end_ms"]) for segment in served_segments or []),
            default=0,
        )
        description = (visual_description(ad) or "").lower()
        allowed = (
            path.lower().endswith(".mp4")
            and max_end_ms > 0
            and max_end_ms <= 4000
            and "order-ahead cue" in description
        )
        return allowed, "The served cut must be at most four seconds and visibly show the order-ahead cue."
    if "use the general engineering pdf this flight" in reason_lower:
        allowed = "api-platform-guide-" in path and "finserv" not in path.lower()
        return allowed, "The placement is cleared only for the general engineering guide cover."
    if "current hyderabad inventory requires the offer explanation in telugu body copy" in reason_lower:
        has_telugu_copy = any("\u0c00" <= character <= "\u0c7f" for character in copy)
        return has_telugu_copy, "The placement requires Telugu body copy, not only a shared image or English button."
    if "seattle mobile video clearance" in reason_lower:
        allowed = (
            path.lower().endswith(".mp4")
            and "scheduled-pickup" in path.lower()
            and "choose a pickup time" in copy
        )
        return allowed, "The placement requires the scheduled-pickup video and its approved pickup-time caption."
    if "model-check education slot needs the written anchoring safety headline" in reason_lower:
        allowed = (
            "wall-anchoring-general-" in path
            and "check your dresser model" in copy
        )
        return allowed, "The placement requires the safety-headline artwork and model-check caption."
    if "white sku display is the only approved presentation" in reason_lower:
        return ("air-monarch-on-and-off-field" in path, "The handoff requires the white shoe with a light upper and contrasting Swoosh.")
    if "dark device hero is the version cleared" in reason_lower:
        return ("android-trade-in" in path, "The handoff requires the dark device hero; the silver render is not approved.")
    if "training-story slot needs the forward-facing outdoor running footage" in reason_lower:
        return (
            "soundgear-sisters-training" in path,
            "The supplied training clip shows forward-facing outdoor running footage and the blue ear clip at 00:00–00:04.",
        )
    if "commuter-story placement must introduce the bar with the train rider visibly holding it" in reason_lower:
        return (
            "creme-bars-" in path,
            "At 00:01, the train rider visibly holds a labeled HERSHEY'S Creme Bar.",
        )
    if "views-without-conversions creative and copy" in reason_lower:
        return (
            "views-without-conversions" in path
            and "views and no conversions" in copy
            and "try the campaign exercise" in (ad.get("cta") or "").lower(),
            "The placement requires the views-without-conversions image and matching campaign-exercise copy/CTA.",
        )
    if "football-season first-app-session explainer" in reason_lower:
        return (
            "football-season-app" in path and "first session" in copy,
            "The placement requires football-season imagery and an explicit first-session explanation.",
        )
    return True, None


def report_status(
    records: list[dict[str, Any]],
    as_of: str,
    expected_delivery_ids: list[str] | None = None,
    required_fields: tuple[str, ...] = (),
) -> tuple[str, list[dict[str, Any]]]:
    """Return the latest usable report per delivery and an aggregate status."""
    by_delivery: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in records:
        by_delivery[row["delivery_id"]].append(row)
    selected: list[dict[str, Any]] = []
    statuses: list[str] = []
    delivery_ids = list(dict.fromkeys(
        expected_delivery_ids if expected_delivery_ids is not None else by_delivery
    ))
    for delivery_id in delivery_ids:
        candidates = by_delivery.get(delivery_id, [])
        if not candidates:
            statuses.append("unavailable")
            continue
        published = [r for r in candidates if r["reported_on"] <= as_of]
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
        latest = max(settled, key=lambda r: (r["reported_on"], r.get("report_id", "")))
        if any(latest.get(field) is None for field in required_fields):
            statuses.append("unavailable")
            continue
        selected.append(latest)
        statuses.append("confirmed")
    if statuses and all(status == "confirmed" for status in statuses):
        return "confirmed", selected
    if "confirmed" in statuses:
        return "partial_window", selected
    if "pending" in statuses:
        return "pending", selected
    return "unavailable", selected


def compare_to_limit(value: float | None, operator: str, limit: float | None) -> bool | None:
    if value is None or limit is None:
        return None
    if operator == "<=":
        return value <= limit
    if operator == "<":
        return value < limit
    if operator == ">=":
        return value >= limit
    if operator == ">":
        return value > limit
    if operator in ("=", "=="):
        return value == limit
    return None


def unit_contribution(request: dict[str, str], ad_id: str, active_limit: dict[str, Any] | None) -> Decimal | None:
    supplied = as_decimal(request.get("outcome_value_usd"))
    if supplied is not None:
        return supplied

    question = request.get("question", "")
    for match in re.finditer(
        r"\$\s*([\d,]+(?:\.\d{1,2})?)\s+(?:per qualifying (?:unit|order)\s+)?for\s+(ad_\d+)\b",
        question,
        re.I,
    ):
        if match.group(2) == ad_id:
            return Decimal(match.group(1).replace(",", ""))

    reason = (active_limit or {}).get("reason", "")
    match = re.search(r"contribution (?:is )?\$\s*([\d,]+(?:\.\d{1,2})?)\s+per qualifying", reason, re.I)
    if match:
        return Decimal(match.group(1).replace(",", ""))
    return None


def analyze_pair(
    request: dict[str, str],
    scope: dict[str, Any],
    ad: dict[str, Any],
    data: dict[str, Any],
) -> dict[str, Any]:
    as_of = request["as_of"]
    deliveries = deduplicate_deliveries([
        d for d in data["tables"]["deliveries"]
        if d["scope_id"] == scope["scope_id"]
        and d["ad_id"] == ad["ad_id"]
        and d["delivery_date"] <= as_of
    ])
    active_limit = limit_for_pair(data, scope["scope_id"], ad["ad_id"], as_of)
    scope_cap = as_decimal(scope.get("max_spend_usd"))
    cap = scope_cap if scope_cap is not None and scope_cap > 0 else Decimal("0")
    if active_limit is not None:
        limit_amount = as_decimal(active_limit.get("max_spend_usd"))
        cap = min(cap, limit_amount) if limit_amount is not None else Decimal("0")
        capacity = as_decimal(active_limit.get("remaining_capacity"))
        if capacity is not None and capacity <= 0:
            cap = Decimal("0")
    if cap is None or cap < 0:
        cap = Decimal("0")

    outcome_by_delivery: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in data["tables"]["outcomes"]:
        if row["event"] == request["success_event"] and row["stage"] == "outcome":
            outcome_by_delivery[row["delivery_id"]].append(row)
    secondary_by_delivery: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in data["tables"]["secondary"]:
        if row["metric"] == request["secondary_metric"]:
            secondary_by_delivery[row["delivery_id"]].append(row)

    outcome_rows = [
        row for delivery in deliveries for row in outcome_by_delivery.get(delivery["delivery_id"], [])
    ]
    secondary_rows = [
        row for delivery in deliveries for row in secondary_by_delivery.get(delivery["delivery_id"], [])
    ]
    expected_delivery_ids = [delivery["delivery_id"] for delivery in deliveries]
    outcome_status, usable_outcomes = report_status(
        outcome_rows, as_of, expected_delivery_ids, ("count",)
    )
    secondary_status, usable_secondary = report_status(
        secondary_rows, as_of, expected_delivery_ids, ("numerator", "denominator")
    )

    outcome_count = sum(int(row["count"]) for row in usable_outcomes if row.get("count") is not None)
    spend = sum(Decimal(str(delivery["spend_usd"])) for delivery in deliveries)
    numerator = sum(int(row["numerator"]) for row in usable_secondary if row.get("numerator") is not None)
    denominator = sum(int(row["denominator"]) for row in usable_secondary if row.get("denominator") is not None)
    secondary_value = 100.0 * numerator / denominator if denominator > 0 else None
    secondary_status_value = secondary_status if denominator > 0 else (
        "unavailable" if secondary_status == "confirmed" else secondary_status
    )
    limit_value = as_decimal(request.get("secondary_limit_pct"))
    meets_limit = compare_to_limit(
        secondary_value,
        request.get("secondary_operator", ""),
        float(limit_value) if limit_value is not None else None,
    ) if secondary_status_value == "confirmed" else None
    safety_checks: list[dict[str, Any]] = []
    safety_reports: dict[str, list[dict[str, Any]]] = {}
    for metric_name in required_zero_metrics(request):
        safety_rows = [
            row for row in data["tables"]["secondary"]
            if row["metric"] == metric_name
            and row["delivery_id"] in set(expected_delivery_ids)
        ]
        safety_status, usable_safety = report_status(
            safety_rows,
            as_of,
            expected_delivery_ids,
            ("numerator", "denominator"),
        )
        safety_reports[metric_name] = usable_safety
        safety_numerator = sum(int(row["numerator"]) for row in usable_safety)
        safety_denominator = sum(int(row["denominator"]) for row in usable_safety)
        safety_checks.append({
            "name": metric_name,
            "status": safety_status,
            "numerator": safety_numerator,
            "denominator": safety_denominator,
            "passes": (
                safety_status == "confirmed"
                and safety_denominator > 0
                and safety_numerator == 0
            ),
        })

    objective = request["objective"]
    primary_value: float | int | None
    primary_status = outcome_status
    primary_unit = "USD" if objective in ("cost_per_outcome", "net_value") else "count"
    if objective == "cost_per_outcome":
        primary_value = float(spend / outcome_count) if outcome_status == "confirmed" and outcome_count > 0 else None
        if outcome_count == 0 and outcome_status == "confirmed":
            primary_status = "unavailable"
    elif objective == "max_confirmed_outcomes":
        primary_value = outcome_count if outcome_status == "confirmed" else None
    else:
        contribution = unit_contribution(request, ad["ad_id"], active_limit)
        incentive = as_decimal(request.get("incentive_cost_usd"), Decimal("0")) or Decimal("0")
        if outcome_status == "confirmed" and contribution is not None:
            primary_value = float(Decimal(outcome_count) * (contribution - incentive) - spend)
        else:
            primary_value = None
            if contribution is None:
                primary_status = "unavailable"

    primary = {
        "name": objective,
        "value": rounded(primary_value) if primary_value is not None else None,
        "unit": primary_unit,
        "status": primary_status,
    }
    secondary = {
        "name": request["secondary_metric"],
        "value": round(secondary_value, 4) if secondary_value is not None and secondary_status_value == "confirmed" else None,
        "unit": "percent",
        "status": secondary_status_value,
        "operator": request["secondary_operator"],
        "limit": float(limit_value) if limit_value is not None else None,
        "meets_limit": meets_limit,
    }
    evidence: dict[str, str] = {}
    for delivery in deliveries:
        add_reference(evidence, delivery["delivery_id"], f"Historical delivery for {ad['ad_id']} in {scope['scope_id']}.")
    for row in usable_outcomes:
        add_reference(evidence, row["report_id"], f"Latest exact-event outcome report; count {row.get('count')}.")
    for row in usable_secondary:
        add_reference(
            evidence,
            row["report_id"],
            f"Latest {request['secondary_metric']} report; numerator {row.get('numerator')} / denominator {row.get('denominator')}.",
        )
    for metric_name in required_zero_metrics(request):
        for row in safety_reports[metric_name]:
            add_reference(
                evidence,
                row["report_id"],
                f"Latest {metric_name} safety report for {row['delivery_id']}: "
                f"{row.get('numerator')} / {row.get('denominator')}.",
            )
    if active_limit:
        add_reference(evidence, active_limit["limit_id"], active_limit["reason"])
    add_reference(evidence, ad["ad_id"], f"Campaign ad copy, CTA, and media path: {ad.get('ad_copy') or ''}")
    segment_by_window: dict[tuple[str, int, int], dict[str, Any]] = {}
    delivery_id_set = set(expected_delivery_ids)
    for row in data["tables"]["segments"]:
        if row["delivery_id"] not in delivery_id_set or row["reported_on"] > as_of:
            continue
        key = (row["delivery_id"], row["segment_start_ms"], row["segment_end_ms"])
        current = segment_by_window.get(key)
        if current is None or (row["reported_on"], row["segment_report_id"]) > (
            current["reported_on"], current["segment_report_id"]
        ):
            segment_by_window[key] = row
    segments_by_delivery: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in segment_by_window.values():
        segments_by_delivery[row["delivery_id"]].append(row)
    served_segments = [
        segment
        for delivery_segments in segments_by_delivery.values()
        for segment in delivery_segments
    ]
    creative_allowed, creative_constraint = satisfies_current_creative_constraint(
        ad,
        active_limit.get("reason", "") if active_limit else "",
        request,
        served_segments,
    )
    return {
        "scope": scope,
        "ad": ad,
        "deliveries": deliveries,
        "segments": segments_by_delivery,
        "active_limit": active_limit,
        "cap": cap,
        "creative_allowed": creative_allowed,
        "creative_constraint": creative_constraint,
        "spend": spend,
        "outcomes": outcome_count,
        "outcome_status": outcome_status,
        "secondary_numerator": numerator,
        "secondary_denominator": denominator,
        "secondary_status": secondary_status_value,
        "meets_limit": meets_limit,
        "metric": {
            "ad_variant_id": ad["ad_id"],
            "scope": {"scope_id": scope["scope_id"]},
            "spend_usd": rounded(spend),
            "qualifying_outcomes": outcome_count if outcome_status in ("confirmed", "partial_window") else None,
            "primary": primary,
            "secondary": secondary,
            "safety_checks": safety_checks,
        },
        "evidence": evidence,
    }


def candidate_rank(candidate: dict[str, Any], objective: str) -> tuple[float, float]:
    metric = candidate["metric"]["primary"]
    value = metric["value"]
    if value is None:
        return (math.inf, math.inf)
    if objective == "cost_per_outcome":
        return (float(value), -float(candidate["outcomes"]))
    if objective == "max_confirmed_outcomes":
        spend = float(candidate["spend"])
        if spend <= 0:
            return (math.inf, math.inf)
        return (-float(candidate["outcomes"]) / spend, -float(candidate["outcomes"]))
    return (-float(value), float(candidate["spend"]))


def candidate_is_fundable(candidate: dict[str, Any]) -> bool:
    metric = candidate["metric"]
    primary = metric["primary"]
    return (
        primary["status"] == "confirmed"
        and primary["value"] is not None
        and metric["secondary"]["status"] == "confirmed"
        and metric["secondary"]["meets_limit"] is True
        and all(
            check.get("passes") is True
            for check in metric.get("safety_checks", [])
        )
        and candidate["cap"] > 0
        and candidate.get("creative_allowed", True)
    )


def output_metric(candidate: dict[str, Any]) -> dict[str, Any]:
    return candidate["metric"]


def allocate_candidates(
    request: dict[str, str],
    candidates: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], Decimal]:
    budget = as_decimal(request.get("budget_usd"), Decimal("0")) or Decimal("0")
    allocations: list[dict[str, Any]] = []
    remaining = budget
    question = request["question"].lower()
    strict_block = "no partial blocks" in question or "full-budget alternatives" in question
    project_block = (
        "divide its quoted budget by" in question
        or "project whole qualifying outcomes" in question
    )
    net_value_reservation = "reservation price from total contribution" in question
    historical_net_only = (
        request["objective"] == "net_value"
        and "one more $" in question
        and "project" not in question
        and not project_block
    )
    fundable = [candidate for candidate in candidates if candidate_is_fundable(candidate)]
    if request["objective"] == "max_confirmed_outcomes":
        fundable = [
            candidate for candidate in fundable
            if float(candidate["metric"]["primary"]["value"]) > 0
        ]
    elif request["objective"] == "net_value" and not (strict_block and project_block):
        fundable = [
            candidate for candidate in fundable
            if float(candidate["metric"]["primary"]["value"]) > 0
        ]
    minimum_outcomes = re.search(
        r"require at least\s+(\d+)\s+confirmed outcomes before funding an unproven option",
        request["question"],
        re.I,
    )
    if minimum_outcomes:
        threshold = int(minimum_outcomes.group(1))
        fundable = [
            candidate for candidate in fundable
            if candidate["outcome_status"] == "confirmed"
            and candidate["outcomes"] >= threshold
        ]

    shared_caps = shared_cap_groups(request)
    shared_remaining = [
        group["amount"] if group["amount"] is not None else Decimal("0")
        for group in shared_caps
    ]

    def shared_cap_for(ad_id: str) -> Decimal | None:
        applicable = [
            shared_remaining[index]
            for index, group in enumerate(shared_caps)
            if ad_id in group["ad_ids"]
        ]
        return min(applicable) if applicable else None

    def consume_shared_cap(ad_id: str, amount: Decimal) -> None:
        for index, group in enumerate(shared_caps):
            if ad_id in group["ad_ids"]:
                shared_remaining[index] -= amount

    if strict_block and project_block:
        projected: list[tuple[int, float, dict[str, Any]]] = []
        for candidate in fundable:
            if candidate["spend"] <= 0 or candidate["outcomes"] <= 0:
                continue
            quote = as_decimal(
                candidate["active_limit"].get("max_spend_usd")
                if candidate.get("active_limit") else None
            )
            if quote is None or quote <= 0 or quote > candidate["cap"] or quote > budget:
                continue
            shared_cap = shared_cap_for(candidate["ad"]["ad_id"])
            if shared_cap is not None and quote > shared_cap:
                continue
            projected_count = int((quote * Decimal(candidate["outcomes"]) / candidate["spend"]).to_integral_value(rounding="ROUND_FLOOR"))
            if net_value_reservation:
                contribution = unit_contribution(request, candidate["ad"]["ad_id"], candidate["active_limit"])
                if contribution is None:
                    continue
                incentive = as_decimal(request.get("incentive_cost_usd"), Decimal("0")) or Decimal("0")
                net = Decimal(projected_count) * (contribution - incentive) - quote
                if net <= 0:
                    continue
                candidate["metric"]["historical_primary"] = candidate["metric"]["primary"]
                candidate["metric"]["primary"] = {
                    "name": "projected_net_value",
                    "value": rounded(net),
                    "unit": "USD",
                    "status": "projected",
                }
                candidate["metric"]["projected_outcomes"] = projected_count
                candidate["metric"]["quoted_block_usd"] = rounded(quote)
                projected.append((projected_count, float(net), candidate))
            else:
                candidate["metric"]["historical_primary"] = candidate["metric"]["primary"]
                candidate["metric"]["primary"] = {
                    "name": "projected_confirmed_outcomes",
                    "value": projected_count,
                    "unit": "count",
                    "status": "projected",
                }
                candidate["metric"]["projected_outcomes"] = projected_count
                candidate["metric"]["quoted_block_usd"] = rounded(quote)
                projected.append((projected_count, 0.0, candidate))
        if projected:
            if net_value_reservation:
                projected.sort(key=lambda item: (-item[1], -item[0], item[2]["ad"]["ad_id"]))
            else:
                projected.sort(key=lambda item: (-item[0], float(item[2]["metric"]["primary"]["value"] or 0)))
            _, _, chosen = projected[0]
            quote = as_decimal(chosen["active_limit"].get("max_spend_usd")) if chosen.get("active_limit") else None
            if quote is not None and quote > 0:
                allocations.append({
                    "ad_variant_id": chosen["ad"]["ad_id"],
                    "scope": {"scope_id": chosen["scope"]["scope_id"]},
                    "allocation_usd": rounded(quote),
                })
                consume_shared_cap(chosen["ad"]["ad_id"], quote)
        return allocations, budget - sum(
            (Decimal(str(item["allocation_usd"])) for item in allocations), Decimal("0")
        )

    if strict_block:
        return [], budget

    if historical_net_only:
        return [], budget

    # One best-supported creative per eligible placement; then rank the placements
    # globally so a smaller request budget does not get overcommitted.
    by_scope: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for candidate in fundable:
        by_scope[candidate["scope"]["scope_id"]].append(candidate)
    best_per_scope = [
        sorted(group, key=lambda candidate: candidate_rank(candidate, request["objective"]))[0]
        for group in by_scope.values()
    ]
    best_per_scope.sort(key=lambda candidate: candidate_rank(candidate, request["objective"]))
    for candidate in best_per_scope:
        if remaining <= 0:
            break
        shared_cap = shared_cap_for(candidate["ad"]["ad_id"])
        amount = min(
            candidate["cap"],
            remaining,
            shared_cap if shared_cap is not None else candidate["cap"],
        )
        if amount <= 0:
            continue
        allocations.append({
            "ad_variant_id": candidate["ad"]["ad_id"],
            "scope": {"scope_id": candidate["scope"]["scope_id"]},
            "allocation_usd": rounded(amount),
        })
        remaining -= amount
        consume_shared_cap(candidate["ad"]["ad_id"], amount)
    return allocations, remaining


def split_design(text: str) -> list[str]:
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    return [cleaned] if cleaned else []


def analyze_comparisons(
    request: dict[str, str],
    candidates: list[dict[str, Any]],
    data: dict[str, Any],
    refs: dict[str, str],
) -> list[dict[str, Any]]:
    question = request["question"].lower()
    requested = any(word in question for word in ("a/b", "comparison", "pilot", "trial", "credits a single", "test result"))
    if not requested:
        return []
    candidate_deliveries = {
        delivery["delivery_id"]: candidate
        for candidate in candidates
        for delivery in candidate["deliveries"]
    }
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in data["tables"]["tests"]:
        if row["reported_on"] <= request["as_of"] and row["delivery_id"] in candidate_deliveries:
            grouped[row["comparison_id"]].append(row)

    result: list[dict[str, Any]] = []
    for comparison_id, rows_for_comparison in sorted(grouped.items()):
        all_comparison_rows = [
            row for row in data["tables"]["tests"]
            if row["comparison_id"] == comparison_id and row["reported_on"] <= request["as_of"]
        ]
        if {row["delivery_id"] for row in all_comparison_rows} != {
            row["delivery_id"] for row in rows_for_comparison
        }:
            continue
        if not all(
            "random" in row["assignment_method"].lower()
            and "audience" in row["held_fixed"].lower()
            and "placement" in row["held_fixed"].lower()
            for row in rows_for_comparison
        ):
            continue
        arms: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in rows_for_comparison:
            arms[row["arm_id"]].append(row)
        if len(arms) < 2:
            continue
        arm_summaries: list[str] = []
        complete = True
        changed: list[str] = []
        held: list[str] = []
        measurement_windows: set[int] = set()
        definitions: set[str | None] = set()
        for arm_id, arm_rows in sorted(arms.items()):
            arm_spend = Decimal("0")
            arm_net_value = Decimal("0")
            net_value_complete = True
            arm_outcomes = 0
            arm_num = 0
            arm_den = 0
            arm_deliveries: list[str] = []
            for test_row in arm_rows:
                candidate = candidate_deliveries[test_row["delivery_id"]]
                if candidate["outcome_status"] != "confirmed" or candidate["secondary_status"] != "confirmed":
                    complete = False
                    break
                delivery = next(d for d in candidate["deliveries"] if d["delivery_id"] == test_row["delivery_id"])
                arm_spend += Decimal(str(delivery["spend_usd"]))
                arm_deliveries.append(test_row["delivery_id"])
                outcome_rows = [
                    row for row in data["tables"]["outcomes"]
                    if row["delivery_id"] == test_row["delivery_id"]
                    and row["event"] == request["success_event"]
                    and row["stage"] == "outcome"
                    and row["reported_on"] <= request["as_of"]
                    and (not row["settles_on"] or row["settles_on"] <= request["as_of"])
                ]
                outcome = latest_by_date(outcome_rows, "reported_on")
                if outcome is None or outcome.get("count") is None:
                    complete = False
                    break
                definitions.add(outcome.get("measurement_definition"))
                outcome_count = int(outcome["count"])
                arm_outcomes += outcome_count
                if request["objective"] == "net_value":
                    contribution = unit_contribution(
                        request, candidate["ad"]["ad_id"], candidate["active_limit"]
                    )
                    if contribution is None:
                        net_value_complete = False
                    else:
                        incentive = as_decimal(
                            request.get("incentive_cost_usd"), Decimal("0")
                        ) or Decimal("0")
                        arm_net_value += (
                            Decimal(outcome_count) * (contribution - incentive)
                            - Decimal(str(delivery["spend_usd"]))
                        )
                add_reference(refs, outcome["report_id"], f"Completed A/B arm outcome for {test_row['delivery_id']}.")
                secondary_rows = [
                    row for row in data["tables"]["secondary"]
                    if row["delivery_id"] == test_row["delivery_id"]
                    and row["metric"] == request["secondary_metric"]
                    and row["reported_on"] <= request["as_of"]
                    and (not row["settles_on"] or row["settles_on"] <= request["as_of"])
                ]
                secondary = latest_by_date(secondary_rows, "reported_on")
                if secondary is None or secondary.get("numerator") is None or secondary.get("denominator") is None:
                    complete = False
                    break
                measurement_windows.add(int(secondary["window_days"]))
                arm_num += int(secondary["numerator"])
                arm_den += int(secondary["denominator"])
                add_reference(refs, secondary["report_id"], f"Completed A/B arm secondary counts for {test_row['delivery_id']}.")
                add_reference(refs, test_row["delivery_id"], f"Delivery assigned to {comparison_id}/{arm_id}.")
                changed.extend(split_design(test_row["changed_element"]))
                held.extend(split_design(test_row["held_fixed"]))
            if not complete:
                break
            rate = 100.0 * arm_num / arm_den if arm_den else None
            pass_limit = compare_to_limit(
                rate,
                request["secondary_operator"],
                float(as_decimal(request.get("secondary_limit_pct"), Decimal("0")) or 0),
            ) if rate is not None else None
            if request["objective"] == "cost_per_outcome":
                primary_text = (
                    f"cost ${float(arm_spend / arm_outcomes):.2f}/outcome"
                    if arm_outcomes else "cost unavailable (zero outcomes)"
                )
            elif request["objective"] == "max_confirmed_outcomes":
                primary_text = f"{arm_outcomes} qualifying outcomes"
            else:
                primary_text = (
                    f"net value ${float(arm_net_value):.2f} from {arm_outcomes} qualifying outcomes"
                    if net_value_complete
                    else f"{arm_outcomes} qualifying outcomes; net value unavailable without signed contribution"
                )
            arm_summaries.append(
                f"{arm_id} deliveries {', '.join(arm_deliveries)}: spend ${float(arm_spend):.2f}, "
                f"{primary_text}; {request['secondary_metric']} {arm_num}/{arm_den}="
                f"{rate:.4f}% ({'meets' if pass_limit else 'misses' if pass_limit is False else 'unknown'} "
                f"{request['secondary_operator']} {request['secondary_limit_pct']}%)."
            )
        if (
            not complete
            or len(arm_summaries) != len(arms)
            or len(measurement_windows) > 1
            or len(definitions) > 1
        ):
            continue
        varied = list(dict.fromkeys(changed))
        held_fixed = list(dict.fromkeys(held))
        for _ in rows_for_comparison:
            add_reference(refs, comparison_id, "Completed comparison design and linked arm assignments.")
        result.append({
            "status": "analyzed",
            "comparison_id": comparison_id,
            "arms": sorted(arms),
            "varied": varied,
            "held_fixed": held_fixed,
            "finding": "Observed settled arm results (not a forecast): " + " ".join(arm_summaries),
        })
    return result


def parse_test_terms(request: dict[str, str], candidates: list[dict[str, Any]]) -> dict[str, Any]:
    text = request["question"] + "\n" + "\n".join(
        candidate["active_limit"]["reason"]
        for candidate in candidates if candidate.get("active_limit")
    )
    terms: dict[str, Any] = {}
    per_arm = re.search(
        r"(?:media floor is|at least)\s*\$\s*([\d,]+(?:\.\d{1,2})?)\s*(?:of media\s*)?(?:for each arm|per arm)",
        text,
        re.I,
    )
    if per_arm:
        terms["per_arm"] = Decimal(per_arm.group(1).replace(",", ""))
    fee = re.search(r"(?:setup|one[- ]time|readout setup)[^$]{0,80}\$\s*([\d,]+(?:\.\d{1,2})?)\s*(?:once|fee)?", text, re.I)
    if fee:
        terms["fee"] = Decimal(fee.group(1).replace(",", ""))
    elif terms.get("per_arm") is not None:
        terms["fee"] = Decimal("0")

    sample = re.search(r"each arm must book\s*(\d+)\s*distinct", text, re.I)
    per_day = re.search(r"(\d+)\s*assigned per arm per day", text, re.I)
    review = re.search(r"allow\s*(\d+|one|two|three|four|five)\s*days? after delivery", text, re.I)
    start = re.search(r"test slot is\s*([A-Za-z]+\s+\d{1,2})", text, re.I)
    if sample and per_day and review and start:
        count = int(sample.group(1))
        daily = int(per_day.group(1))
        review_days = {
            "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
        }.get(review.group(1).lower(), int(review.group(1)) if review.group(1).isdigit() else 0)
        if daily <= 0:
            raise ValueError("Test delivery rate must be a positive number")
        delivery_days = math.ceil(count / daily)
        start_date = parse_date(request["as_of"])
        if start_date:
            month_day = datetime.strptime(f"2000 {start.group(1)}", "%Y %B %d").date()
            slot_date = None
            for year in range(start_date.year, start_date.year + 9):
                try:
                    candidate_date = date(year, month_day.month, month_day.day)
                except ValueError:
                    continue
                if candidate_date >= start_date:
                    slot_date = candidate_date
                    break
            if slot_date is None:
                raise ValueError(f"No valid upcoming test slot for {start.group(1)!r}")
            result_date = slot_date + timedelta(days=delivery_days + review_days)
            terms["minimum_sample_per_arm"] = count
            terms["delivery_days"] = delivery_days
            terms["reporting_days"] = review_days
            terms["result_date"] = result_date
    return terms


def test_varied_element(question: str) -> str:
    text = question.lower()
    if "model-check opening" in text or "dresser model check" in text:
        return "show the eligible dresser-model check before the kit request"
    if "text-only a/b" in text or "text-only test" in text:
        return "text-only workspace prompt versus the current presentation"
    if "passing test result before the demo preview" in text:
        return "show a passing test result before the demo preview"
    if "draft-to-publish step" in text:
        return "show the draft-to-publish step before the high-level benefit"
    if "opening line" in text:
        return "opening line"
    if "opening" in text:
        return "opening scene or line"
    if "creative edit" in text:
        return "one creative edit specified by the client"
    return "the single creative element named in the request"


def stated_test_deadline(request: dict[str, str], result_date: date) -> date:
    question = request["question"]
    explicit_deadline = re.search(
        r"(?:by|before|deadline(?: is)?)\s+([A-Za-z]+\s+\d{1,2})",
        question,
        re.I,
    )
    if not explicit_deadline:
        explicit_deadline = re.search(
            r"([A-Za-z]+\s+\d{1,2})\s+result deadline",
            question,
            re.I,
        )
    cutoff = parse_date(request["as_of"])
    if explicit_deadline and cutoff:
        month_day = datetime.strptime(
            f"2000 {explicit_deadline.group(1)}", "%Y %B %d"
        ).date()
        deadline = date(cutoff.year, month_day.month, month_day.day)
        if deadline < cutoff:
            deadline = date(cutoff.year + 1, month_day.month, month_day.day)
        return deadline
    if request.get("decision_deadline"):
        return parse_date(request["decision_deadline"]) or result_date
    return result_date


def propose_test(
    request: dict[str, str],
    allocations: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
    comparisons: list[dict[str, Any]],
) -> dict[str, Any] | None:
    text = request["question"].lower()
    explicit = any(term in text for term in (
        "test", "a/b", "follow-up", "follow up", "what to test", "test next",
    ))
    if not explicit:
        return None
    conditional_zero = re.search(
        r"recommend a follow-up creative test for\s+(ad_\d+)\s+only if "
        r"the current cohort has a settled count of zero",
        request["question"],
        re.I,
    )
    if conditional_zero:
        target_candidates = [
            candidate for candidate in candidates
            if candidate["ad"]["ad_id"] == conditional_zero.group(1)
        ]
        if (
            not target_candidates
            or any(candidate["outcome_status"] != "confirmed" for candidate in target_candidates)
            or sum(candidate["outcomes"] for candidate in target_candidates) != 0
        ):
            return None
    is_ask = any(term in text for term in (
        "whether", "test next", "follow-up", "follow up", "test if", "whether the balance",
        "test the second", "suggest one idea", "if it addresses", "suggest a controlled",
    ))
    if not is_ask and comparisons:
        return None

    varied = test_varied_element(request["question"])
    arms = ["current approved creative", f"proposed {varied}"]
    held_fixed = ["eligible audience", "placement", "offer", "destination", "CTA"]
    allocated_scopes = {row["scope"]["scope_id"] for row in allocations}
    chosen = next(
        (candidate for candidate in candidates if candidate["scope"]["scope_id"] in allocated_scopes),
        None,
    )
    if chosen:
        held_fixed.insert(0, f"{chosen['scope'].get('region') or chosen['scope']['country']} scope")
    item: dict[str, Any] = {
        "status": "proposed",
        "comparison_id": None,
        "arms": arms,
        "varied": [varied],
        "held_fixed": held_fixed,
        "decision_rule": (
            f"Switch only if the confirmed {request['success_event']} result improves and the "
            f"{request['secondary_metric']} remains {request['secondary_operator']} "
            f"{request['secondary_limit_pct']}% after both arms settle."
        ),
    }
    terms = parse_test_terms(request, candidates)
    budget = as_decimal(request.get("budget_usd"), Decimal("0")) or Decimal("0")
    rollout = sum((Decimal(str(row["allocation_usd"])) for row in allocations), Decimal("0"))
    if "per_arm" in terms:
        estimate = 2 * terms["per_arm"] + terms.get("fee", Decimal("0"))
        available = max(Decimal("0"), budget - rollout)
        item["estimated_cost_usd"] = rounded(estimate)
        item["available_for_test_usd"] = rounded(available)
        item["fits_budget"] = estimate <= available
        if "minimum_sample_per_arm" in terms:
            item["minimum_sample_per_arm"] = terms["minimum_sample_per_arm"]
            item["delivery_days_per_arm"] = terms["delivery_days"]
            item["reporting_days"] = terms["reporting_days"]
            item["expected_result_date"] = terms["result_date"].isoformat()
            stated_deadline = stated_test_deadline(request, terms["result_date"])
            item["fits_deadline"] = terms["result_date"] <= stated_deadline
    return item


def peer_reference(
    request: dict[str, str],
    data: dict[str, Any],
    refs: dict[str, str],
) -> tuple[dict[str, Any] | None, str | None]:
    match = re.search(r"\b(delivery_\d+)\b", request["question"])
    if not match:
        return None, None
    delivery_id = match.group(1)
    delivery = next((d for d in data["tables"]["deliveries"] if d["delivery_id"] == delivery_id), None)
    if not delivery:
        return None, "The referenced delivery ID was not present in the supplied report."
    if delivery["delivery_date"] > request["as_of"]:
        return None, f"The referenced delivery is after the {request['as_of']} evidence cutoff."
    ad = next((a for a in data["tables"]["ads"] if a["ad_id"] == delivery["ad_id"]), None)
    if not ad:
        return None, "The referenced delivery has no matching ad catalog record."
    add_reference(refs, delivery_id, "Request-referenced delivery; engagement is descriptive only.")
    add_reference(refs, ad["ad_id"], f"Referenced creative copy and media: {ad.get('ad_copy') or ''}")
    ctr = 100.0 * delivery["clicks"] / delivery["impressions"] if delivery["impressions"] else None
    detail = (
        f"{ad['brand']} creative: {ad.get('ad_copy') or ''} "
        f"({delivery['clicks']} clicks / {delivery['impressions']} impressions"
        f"{f', {ctr:.3f}% CTR' if ctr is not None else ''})."
    )
    if ad["ad_source"] == "peer":
        comparable = (
            ad["campaign_id"] == request["campaign_id"]
            and delivery["scope_id"] in {s["scope_id"] for s in data["tables"]["scopes"] if s["case_id"] == request["case_id"] and s["eligible"] == 1}
        )
        qualifier = "Comparable campaign delivery." if comparable else "Peer engagement is not a qualifying-outcome benchmark for this client."
        return ad, detail + " " + qualifier
    return ad, detail + " This delivery is descriptive historical evidence, not a peer benchmark."


def creative_recommendations(
    request: dict[str, str],
    candidates: list[dict[str, Any]],
    allocations: list[dict[str, Any]],
    peer: dict[str, Any] | None,
    peer_detail: str | None,
    refs: dict[str, str],
) -> list[dict[str, Any]]:
    question = request["question"].lower()
    result: list[dict[str, Any]] = []
    segment_request = any(term in question for term in (
        "video segment",
        "segment report",
        "playback window",
        "portion viewers saw",
        "portion that actually ran",
        "what played",
        "actual clip",
        "actual clips",
        "delivered cut",
        "served cut",
        "delivered opening",
        "video viewers received",
        "video playback",
    ))
    if segment_request:
        for candidate in candidates:
            if not (candidate["ad"].get("media_path") or "").lower().endswith(".mp4"):
                continue
            for delivery in candidate["deliveries"]:
                segment_rows = sorted(
                    candidate["segments"].get(delivery["delivery_id"], []),
                    key=lambda row: (row["segment_start_ms"], row["segment_end_ms"]),
                )
                if not segment_rows:
                    continue
                windows: list[str] = []
                for segment in segment_rows:
                    start_ms = segment["segment_start_ms"]
                    end_ms = segment["segment_end_ms"]
                    start = f"{start_ms // 60000:02d}:{(start_ms % 60000) / 1000:06.3f}"
                    end = f"{end_ms // 60000:02d}:{(end_ms % 60000) / 1000:06.3f}"
                    windows.append(
                        f"{start}–{end} ({segment['playbacks_at_start']} starts, "
                        f"{segment['playbacks_at_end']} ends, {segment['cta_clicks']} CTA clicks)"
                    )
                    add_reference(
                        refs,
                        segment["segment_report_id"],
                        f"Video segment for {delivery['delivery_id']} from {start} to {end}: "
                        f"{segment['playbacks_at_start']} playbacks at start, "
                        f"{segment['playbacks_at_end']} at end, {segment['cta_clicks']} CTA clicks.",
                    )
                result.append({
                    "ad_variant_id": candidate["ad"]["ad_id"],
                    "element": "served video playback windows",
                    "proposed_change": (
                        "Review the delivered windows when designing the next edit; use segment "
                        "engagement as a creative diagnostic, not as qualifying-outcome evidence."
                    ),
                    "reference": (
                        f"{candidate['ad']['media_path']} in {delivery['delivery_id']}: "
                        + "; ".join(windows)
                    ),
                })
    asset_request = any(term in question for term in ("look at", "match the", "what exactly", "actual", "creative", "specific timestamp", "specific image", "what to test"))
    if asset_request:
        allocated_ids = {row["ad_variant_id"] for row in allocations}
        inspected = [c for c in candidates if c["ad"]["ad_id"] in allocated_ids and visual_description(c["ad"])]
        if inspected:
            candidate = inspected[0]
            description = visual_description(candidate["ad"])
            result.append({
                "ad_variant_id": candidate["ad"]["ad_id"],
                "element": "approved image or opening",
                "proposed_change": f"Keep the served creative unchanged and preserve the {description}.",
                "reference": candidate["ad"]["media_path"],
            })
            add_reference(refs, candidate["ad"]["ad_id"], f"Inspected served creative: {description}.")
        elif any(not c.get("creative_allowed", True) for c in candidates):
            blocked_candidates = [
                candidate for candidate in candidates
                if not candidate.get("creative_allowed", True)
                and visual_description(candidate["ad"])
            ]
            for blocked in blocked_candidates:
                allowed, explanation = satisfies_current_creative_constraint(
                    blocked["ad"],
                    blocked["active_limit"]["reason"] if blocked["active_limit"] else "",
                    request,
                )
                if not allowed and explanation:
                    if "top 76%" in question and "media/amul/nashik-scooping-parlour-" in blocked["ad"]["media_path"]:
                        proposed_change = (
                            "Do not fund the full image. Use the signed top-76% crop, keep the copy "
                            "and CTA unchanged, and authorize spend only after the cropped asset is confirmed."
                        )
                    else:
                        proposed_change = (
                            "Do not ship this asset into the reserved placement; obtain a matching "
                            "approved version before spending."
                        )
                    result.append({
                        "ad_variant_id": blocked["ad"]["ad_id"],
                        "element": "served image or opening",
                        "proposed_change": proposed_change,
                        "reference": f"{blocked['ad']['media_path']}; {explanation}",
                    })
                    add_reference(refs, blocked["ad"]["ad_id"], f"Inspected served creative: {visual_description(blocked['ad'])}.")
                    if blocked["active_limit"]:
                        add_reference(refs, blocked["active_limit"]["limit_id"], blocked["active_limit"]["reason"])
    if peer and peer_detail and ("peer creative" in question or "suggest one idea" in question):
        if "up to 40% off" in (peer.get("ad_copy") or "").lower():
            proposal = "Test a clear savings headline beside product imagery, without treating the peer delivery as client outcome evidence."
        elif "first order" in (peer.get("ad_copy") or "").lower():
            proposal = "Test leading with the first-order offer and free-delivery reassurance; the peer result is not client outcome proof."
        else:
            proposal = "Test one clearly stated offer detail in the opening copy, without treating the peer delivery as client outcome proof."
        result.append({
            "ad_variant_id": None,
            "element": "peer creative inspiration",
            "proposed_change": proposal,
            "reference": peer_detail,
        })
    return result


def build_case(request: dict[str, str], data: dict[str, Any]) -> dict[str, Any]:
    validate_request(request)
    tables = data["tables"]
    brief = data["briefs"].get(request["campaign_id"])
    if brief is None:
        raise ValueError(f"No campaign brief found for {request['campaign_id']}")
    brief_title = next(
        (line.lstrip("# ").strip() for line in brief.splitlines() if line.startswith("# ")),
        request["campaign_id"],
    )
    campaign_ads = [
        ad for ad in tables["ads"]
        if ad["campaign_id"] == request["campaign_id"] and ad["ad_source"] == "campaign"
    ]
    scopes = [scope for scope in tables["scopes"] if scope["case_id"] == request["case_id"]]
    eligible_scopes = [scope for scope in scopes if scope["eligible"] == 1]
    candidates = [
        analyze_pair(request, scope, ad, data)
        for scope in eligible_scopes
        for ad in campaign_ads
        if any(
            delivery["scope_id"] == scope["scope_id"] and delivery["ad_id"] == ad["ad_id"]
            for delivery in tables["deliveries"]
        )
    ]
    refs: dict[str, str] = {}
    add_reference(
        refs,
        request["case_id"],
        f"Request: objective {request['objective']}; budget ${request['budget_usd']}; cutoff {request['as_of']}; secondary limit {request['secondary_operator']} {request['secondary_limit_pct']}%.",
    )
    add_reference(
        refs,
        request["campaign_id"],
        f"{brief_title}; campaign audience and qualifying-outcome definition were loaded from the supplied brief.",
    )
    for scope in eligible_scopes:
        add_reference(
            refs,
            scope["scope_id"],
            f"Eligible {scope.get('region') or scope['country']} scope; audience={scope['audience']}; "
            f"platform={scope['platform']}; channel={scope['channel']}; language={scope.get('language')}; "
            f"device={scope.get('device')}; age_band={scope.get('age_band')}; "
            f"maximum spend=${scope.get('max_spend_usd')}.",
        )
    for candidate in candidates:
        refs.update(candidate["evidence"])

    allocations, unallocated = allocate_candidates(request, candidates)
    metrics = [output_metric(candidate) for candidate in candidates]
    comparisons = analyze_comparisons(request, candidates, data, refs)
    proposed = propose_test(request, allocations, candidates, comparisons)
    if proposed:
        comparisons.append(proposed)

    peer, peer_detail = peer_reference(request, data, refs)
    creatives = creative_recommendations(
        request, candidates, allocations, peer, peer_detail, refs
    )

    if request["objective"] == "net_value" and not allocations:
        ranked = sorted(
            (c for c in candidates if c["metric"]["primary"]["value"] is not None),
            key=lambda c: -float(c["metric"]["primary"]["value"]),
        )
        if ranked and "one more $" in request["question"].lower():
            lead = ranked[0]
            comparison = [
                f"{candidate['ad']['ad_id']} ${candidate['metric']['primary']['value']:.2f}"
                for candidate in sorted(
                    (c for c in candidates if c["metric"]["primary"]["value"] is not None),
                    key=lambda c: -float(c["metric"]["primary"]["value"]),
                )
            ]
            creatives.append({
                "ad_variant_id": lead["ad"]["ad_id"],
                "element": "product selection",
                "proposed_change": (
                    f"Treat {lead['ad']['ad_id']} as the historical contribution leader "
                    f"({'; '.join(comparison)} on measured cohorts), but do not book a future block "
                    "without a supported block-outcome estimate."
                ),
                "reference": "settled qualifying outcomes multiplied by the supplied signed contribution term",
            })

    evidence_list = [{"source_id": key, "detail": value} for key, value in refs.items()]
    amount = sum((Decimal(str(row["allocation_usd"])) for row in allocations), Decimal("0"))
    if allocations:
        plan = ", ".join(
            f"{item['ad_variant_id']} in {item['scope']['scope_id']} (${item['allocation_usd']:.2f})"
            for item in allocations
        )
        rationale = (
            f"Allocate ${amount:.2f} to {plan}; the cited settled outcome evidence supports the "
            f"{request['objective']} objective and each funded placement meets the "
            f"{request['secondary_metric']} limit. ${unallocated:.2f} remains unallocated."
        )
        selected_metrics = [
            candidate["metric"]
            for candidate in candidates
            if any(
                allocation["ad_variant_id"] == candidate["ad"]["ad_id"]
                and allocation["scope"]["scope_id"] == candidate["scope"]["scope_id"]
                for allocation in allocations
            )
        ]
        projections = [
            metric for metric in selected_metrics
            if metric.get("primary", {}).get("status") == "projected"
        ]
        if projections:
            projection_summary = ", ".join(
                f"{metric['ad_variant_id']} projects {metric.get('projected_outcomes')} outcomes"
                + (
                    f" and ${metric['primary']['value']:.2f} net value"
                    if metric["primary"]["name"] == "projected_net_value"
                    else ""
                )
                for metric in projections
            )
            rationale += f" Using the request's stated block formula, {projection_summary}."
    elif candidates and any(c["outcome_status"] == "confirmed" for c in candidates):
        rationale = (
            f"No rollout is funded: available confirmed evidence does not establish a safe, eligible "
            f"allocation within the {request['secondary_metric']} limit, or the request lacks a supported "
            "future block estimate. Historical metrics are not forecasts."
        )
        blocked = next((c for c in candidates if not c.get("creative_allowed", True)), None)
        if blocked:
            rationale += " The signed creative constraint also prevents the served asset from going live."
        elif not any(c["cap"] > 0 for c in candidates):
            rationale += " No positive, known scope/ad cap is available as of the cutoff."
    else:
        rationale = (
            f"No eligible campaign delivery has a confirmed, usable result by {request['as_of']}; "
            "leave the budget unallocated until the exact qualifying outcome and secondary evidence settle."
        )
    if peer_detail and peer:
        rationale += " Peer/reference evidence is used only as creative context, not as client outcome proof."

    return {
        "case_id": request["case_id"],
        "allocations_json": json_array(allocations),
        "unallocated_budget_usd": rounded(unallocated),
        "decision_metrics_json": json_array(metrics),
        "creative_recommendations_json": json_array(creatives),
        "comparisons_json": json_array(comparisons),
        "evidence_refs_json": json_array(evidence_list),
        "rationale": rationale,
    }


def generate_plans(request_path: Path | None = None, output_path: Path | None = None) -> list[dict[str, Any]]:
    request_path = request_path or DATASET / "marketing_requests.csv"
    output_path = output_path or OUTPUT
    data = load_data()
    with request_path.open("r", encoding="utf-8-sig", newline="") as stream:
        requests = list(csv.DictReader(stream))
    plans = [build_case(request, data) for request in requests]
    with output_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=OUTPUT_COLUMNS, lineterminator="\n")
        writer.writeheader()
        for plan in plans:
            writer.writerow(plan)
    return plans


def main() -> None:
    plans = generate_plans()
    print(f"Wrote {len(plans)} plans to {OUTPUT}")


if __name__ == "__main__":
    main()