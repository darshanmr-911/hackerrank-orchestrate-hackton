# Dataset Analysis

## Scope and inventory

This report describes only evidence present in the supplied dataset. It does not generate allocations or forecasts.

| Item | Count / coverage |
|---|---:|
| Scored requests | 500 |
| Unique request IDs (`case_id`) | 500 |
| Campaign briefs / campaign IDs | 30 |
| Ads in `ads.sqlite` | 221: 207 campaign ads and 14 peer ads |
| Ads mapped to campaigns | 30 campaign IDs |
| Creative media files on disk | 88 |
| Ads with a `media_path` | 213 |
| Ads with no `media_path` | 8 |
| Scope rows | 1,239 |
| Scope rows linked to a scored request | 1,066 |
| Scope rows with `case_id = NULL` | 45 |
| Eligible scope rows | 726 |
| Ineligible scope rows | 468 |
| Scope rows with an unknown/null eligibility flag | 45 |
| Ad-limit records | 792 |
| Delivery records | 2,155 |
| Outcome records | 4,571 |
| Secondary-metric records | 2,193 |
| A/B comparison rows | 210 |
| Distinct completed comparisons | 98 |
| Video-segment records | 594 |
| Database records across the eight SQLite files | 11,975 |

The request file has 500 fully populated rows for `case_id`, `campaign_id`, `question`, `as_of`, `decision_deadline`, `budget_usd`, `objective`, `success_event`, `secondary_metric`, `secondary_operator`, and `secondary_limit_pct`. Optional fields are sparse: `outcome_value_usd` is populated on 36 requests and `incentive_cost_usd` on 10.

## Database schemas and joins

The SQLite files have no declared foreign-key constraints. The reliable joins are:

| Database / table | Primary key or key | Relationship |
|---|---|---|
| `case_scopes.sqlite.case_scopes` | `scope_id` | Scoped record for a case/country/region/audience/channel. `case_id` links to the request. |
| `ad_limits.sqlite.ad_limits` | `limit_id` | Links to `scope_id` and optionally `ad_id`; contains `max_spend_usd`, `remaining_capacity`, and effective/report dates. |
| `ads.sqlite.ads` | `ad_id` | Links `campaign_id` to creative copy, CTA, media path, source, and brand. |
| `delivery_report.sqlite.delivery_report` | `delivery_id` | Links `scope_id` and `ad_id`; contains spend and delivery funnel counts. |
| `outcome_reports.sqlite.outcome_reports` | `report_id` | Links `delivery_id`; contains event, stage, count, report date, settle date, and definition. |
| `secondary_reports.sqlite.secondary_reports` | `report_id` | Links `delivery_id`; contains metric, numerator, denominator, window, and dates. |
| `ab_tests.sqlite.ab_tests` | Composite (`comparison_id`, `arm_id`, `delivery_id`) | Links a comparison and arm to delivery IDs plus assignment/design text. |
| `video_segment_metrics.sqlite.video_segment_metrics` | `segment_report_id` | Links a delivery to video-window engagement counts and report date. |

Recommended join order:

1. Start with `marketing_requests.csv.case_id`.
2. Filter `case_scopes` to that case and `eligible = 1`.
3. Filter `delivery_report` by eligible `scope_id`, valid `as_of` evidence, and the campaign's relevant `ad_id`.
4. Join outcomes and secondary reports through `delivery_id`.
5. Join `ads` through `ad_id` for campaign, copy, CTA, and `media_path`.
6. Join `ad_limits` by scope and, when applicable, ad.
7. Join `ab_tests` by delivery ID or comparison ID.
8. Join `video_segment_metrics` only for video deliveries with a segment comparison or creative claim.

No peer ad should be allocated to a client campaign merely because it appears in `ad_source = peer`; it is a benchmark or creative-reference source unless an eligible campaign scope explicitly supports something else.

## Request and campaign findings

There are 418 `cost_per_outcome` requests, 52 `net_value` requests, and 30 `max_confirmed_outcomes` requests. The 500 requests map to 30 success events, 33 secondary metrics, 16 listed limit percentages, 18 budgets, and 133 cutoffs/deadlines. `outcome_value_usd` and `incentive_cost_usd` are request-specific optional fields, not campaign-wide defaults.

| Campaign | Campaign brief | Success event | Secondary metric(s) | Requested limit(s) |
|---|---|---|---|---|
| `campaign_18` | Amazon · Win the first Amazon Grocery basket | `fulfilled_eligible_first_grocery_order` | `substitution_rate` | 10 |
| `campaign_16` | Amul · Bring people to a new Amul parlour | `verified_eligible_in_store_purchase` | `invalid_campaign_code_rate` | 10 |
| `campaign_08` | Apple · Get more shoppers to trade in a phone | `first_completed_eligible_trade_in_estimate` | `invalid_estimate_rate` | 8 |
| `campaign_06` | AT&T · Switch the whole household | `four_distinct_lines_active_and_ports_complete` | `number_transfer_failure_rate` | 10 |
| `campaign_11` | Barnes & Noble · Sell Calico Critters playsets | `retained_eligible_playset_order` | `late_gift_delivery_rate` | 8 |
| `campaign_26` | Bose · Sell the Bose Coastal Collection | `retained_eligible_coastal_collection_order` | `coastal_collection_return_rate` | 8 |
| `campaign_04` | Cadbury · Secret Santa Postal Service | `confirmed_eligible_gift_claim` | `rejected_eligible_area_claim_rate`; `approved_poster_share_of_qr_entries` | 8 or 85/88 |
| `campaign_22` | CHAGEE · Sell the new tiramisu teas | `fulfilled_paid_featured_tiramisu_drink_order` | `paid_pickup_cancellation_rate` | 8 |
| `campaign_29` | Cursor · Get developers to review a first agent change | `first_submitted_review_of_passing_agent_change` | `first_exercise_test_failure_rate` | 12 |
| `campaign_07` | DailyObjects · Sell the Stack Leatherette case | `retained_eligible_stack_case_order` | `eligible_case_return_rate` | 10 |
| `campaign_14` | DraftKings · First app session | `eligible_attributed_first_app_open` | `install_eligibility_rejection_rate` | 5 |
| `campaign_13` | Fanout · Publish the first cross-post | `first_confirmed_two_channel_cross_post` | `two_channel_publication_failure_rate` | 12 |
| `campaign_19` | Flipkart · Turn an app visit into a first order | `first_paid_delivered_eligible_app_order` | `first_order_delivery_failure_rate` | 10 |
| `campaign_30` | GitHub · Complete a first app workflow | `first_verified_assigned_workflow_after_install` | `workflow_verification_failure_rate`; `correct_practice_org_share_of_workflow_starts` | 12 or 82 |
| `campaign_27` | Hershey’s · Sell Creme Bars | `retained_order_with_featured_creme_bar` | `featured_bar_substitution_rate` | 10 |
| `campaign_01` | IKEA · Get the free wall-anchoring kit | `confirmed_eligible_kit_request` | `kit_eligibility_rejection_rate` | 12 |
| `campaign_25` | JBL · Sell Soundgear Clips | `retained_eligible_soundgear_clips_order` | `eligible_soundgear_clips_return_rate` | 10 |
| `campaign_28` | LinkedIn · Publish a first sandbox campaign | `verified_first_sandbox_campaign_published` | `first_sandbox_publish_failure_rate` | 10 |
| `campaign_24` | Lovable · Publish a first project | `verified_first_published_working_project` | `post_publish_verification_failure_rate` | 10 |
| `campaign_20` | Nike · Sell the Air Monarch IV | `retained_eligible_air_monarch_iv_order` | `eligible_air_monarch_iv_return_rate` | 10 |
| `campaign_10` | NVIDIA · AI factory guide downloads | `unique_confirmed_ai_factory_guide_download` | `failed_guide_delivery_rate` | 8 |
| `campaign_05` | Postman · Guide downloads | `unique_confirmed_intended_guide_download` | `failed_guide_delivery_rate`; `intended_audience_share_of_delivered_guides` | 8 or 80/84 |
| `campaign_21` | PUMA · First app order from new install | `fulfilled_first_app_order_from_new_install` | `seven_day_uninstall_rate` | 10 |
| `campaign_12` | Ramp · Attend a qualified demo | `attended_qualified_token_spend_demo` | `qualified_demo_no_show_rate`; `target_company_share_of_booked_demos` | 20 or 75/80 |
| `campaign_15` | Red Bull · Festive-shop multipack | `fulfilled_featured_multipack_order` | `stock_related_cancellation_rate` | 8 |
| `campaign_17` | Renault · Kangoo test drive | `attended_eligible_kangoo_e_tech_test_drive` | `dealer_no_show_rate` | 18 |
| `campaign_09` | Samsung · Fold8 switcher orders | `retained_eligible_fold8_switcher_order` | `eligible_fold8_return_rate` | 10 |
| `campaign_03` | Starbucks · Fulfilled first app order | `first_fulfilled_attributed_app_order` | `seven_day_uninstall_rate` | 10 |
| `campaign_23` | Stripe · Complete first Payment Link checkout | `first_completed_assigned_test_mode_checkout` | `first_attempt_assigned_test_link_share`; `live_mode_misrouting_rate` | 2 or 94/95 |
| `campaign_02` | Target · Sell featured Apple gifts | `net_fulfilled_featured_apple_unit` | `late_gift_fulfillment_rate` | 6 |

Several secondary names are share metrics with operators such as `>=` or `=`, rather than rate ceilings. For every request, use the request's exact `secondary_metric`, `secondary_operator`, and `secondary_limit_pct`; do not assume every metric is a percentage maximum.

## Metric calculation and evidence status

### Primary metrics

- `cost_per_outcome`: `delivery spend / confirmed qualifying outcomes`.
- `max_confirmed_outcomes`: sum of confirmed counts for the exact request success event and eligible deliveries.
- `net_value`: sum qualifying units at the request or effective published signed contribution, less per-outcome incentive cost and media spend. If counts have cancellations/returns, use the net count or explicit net outcome record, not gross outcomes. For a future quoted block, subtract the quote rather than reusing historical spend.
- Click-through rate: `clicks / impressions`, only if specifically required.
- CTR/interaction/starts are funnel context, not success unless the brief names them as the qualifying event.

### Secondary metrics

- When `numerator` and `denominator` are supplied: `100 * numerator / denominator`.
- Otherwise use the report's explicit metric definition only.
- Apply the exact operator and limit:
  - `<=`: pass only if value <= limit.
  - `>=`: pass only if value >= limit.
  - `=` / equality operators: pass only if the value equals the stated limit.
- If the denominator is zero, the value and limit result are `unavailable`, not zero.
- Do not infer a secondary value from a pending report or a future settle date.

### Status rules

- `confirmed`: usable, settled evidence is available by `as_of`.
- `pending`: a report exists or is described as expected later, but it is not settled/usable by `as_of`.
- `partial_window`: the available count covers only part of the required window.
- `unavailable`: no usable report, no usable denominator, or no eligible evidence.
- `projected`: only when the request expressly requires a forecast or block projection.

Use `settles_on` and `reported_on` against `as_of`; do not treat a later report as available. For funnel and outcome rows, use the exact `event`, stage, and `measurement_definition`.

## Budget, eligibility, and allocation rules

- The request budget is the maximum rollout spend: calculate `unallocated_budget_usd = request budget - sum(rollout allocations)` only.
- Do not include proposed test spend in `unallocated_budget_usd`.
- A scored scope is usable only if `eligible = 1`, and never above `scope.max_spend_usd`.
- Ad-specific limits come from `ad_limits.sqlite`; respect `max_spend_usd`, `remaining_capacity`, and `effective_on`.
- A `$0` or exhausted limit means no allocation.
- Incomplete, missing, or contradictory eligibility takes precedence over a favorable performance result.
- `scope_id`, `ad_id`, and spend must agree in each allocation record.
- The allocation amount should remain a complete placement or block when the request specifies block-only or signed-quote rules.
- Test cost, if requested, includes both arms plus any one-time fee and is compared with budget left after rollout.
- Test timing must include delivery and reporting time before `decision_deadline`.

## A/B tests and creative evidence

There are 98 distinct comparisons and 210 linked arm/delivery rows. Each row contains `comparison_id`, `arm_id`, `delivery_id`, `assignment_method`, `changed_element`, `held_fixed`, and `reported_on`.

Observed comparison patterns include opening-line additions, presentation changes, language changes, CTA or destination differences, and specific named lines such as:

- Starbucks: “Choose a pickup time in the Starbucks app before you leave.”
- Amul: “Visit the Panchvati parlour in Nashik for this campaign.”
- Samsung: “See what happens to your group chats when you switch to the Fold8.”
- Cursor: “Verify the assigned workflow result before finishing the exercise.”
- LinkedIn: “Create a draft in the sandbox, then publish your first test campaign.”
- Nike: “Check available Air Monarch IV sizes before ordering.”
- Target: an added opening line, “Check holiday pickup availability for this Apple Watch before you order.”

These are supplied comparison descriptions, not evidence that a change improved outcomes. The result for each pattern must come from its actual comparison, arm delivery, outcome, and secondary records. The most common held-fixed descriptions preserve the offer and CTA, randomized audience, placement, delivery dates, and qualifying cohort; 56 rows explicitly describe that control. Do not assign credit to a headline, image, or opening when the held-fixed record also reports a CTA, destination, language, or media change.

For a completed comparison:

- Pool deliveries only when the arms and records support the same audience, placement, offer, and measurement window.
- Report combined primary and secondary results from the arm deliveries.
- Use both arms; do not credit an element unless it is the only isolated change.
- Set `status = "analyzed"` and use actual IDs.
- Include arm-specific spend and qualifying outcomes or the numerator/denominator for the secondary rate.

For a proposed test:

- Set `status = "proposed"` and `comparison_id = null`.
- Name both arms, varied element(s), held-fixed elements, and a primary/secondary decision rule.
- Include test prices and timing only when the request provides them.

Creative claims must come from `ads.sqlite`, the matching media, video segment records, or a completed comparison. A timestamped segment should cite original-video bounds, not segment-relative bounds. Peer ads are benchmarks only when the goal, audience, and measurement window are comparable.

The campaign catalog contains 88 physical media files. Some sample ad rows contain multiline media paths (for example DailyObjects and CHAGEE image sequences), but all 88 unique listed paths resolve to files on disk. Eight ad records have no media path.

## Special and unusual cases

- Scope coverage is broader than the scored 500: `case_scopes.sqlite` contains 537 distinct case IDs and 1,239 unique scopes, of which 173 scope rows are outside the 500 scored case IDs.
- The 500 request IDs are covered by 1,066 of the 1,239 scope rows; the remaining 173 rows are sample/extra or other-case records and must not be mixed into scored plans.
- 45 scope rows have no `case_id` and 45 have unknown eligibility. These rows are not enough evidence for funding.
- 622 scope/ad or scope-limit values are zero/negative, and 593 have null max spend values. These require explicit filtering and must not be interpreted as capacity.
- `outcome_reports` has 4,509 rows with `settles_on = NULL`; `secondary_reports` has 2,116 with `settles_on = NULL`. A null settle date does not itself prove confirmed/pending status; compare the report with `reported_on`, `as_of`, and the request wording.
- Outcome report dates run from 2025-02-19 to 2026-12-22. Secondary report dates run from 2025-02-21 to 2026-12-25.
- Some secondary limits are expressed as positive shares (`>=`) instead of failure-rate ceilings. Read the request operator rather than the metric name alone.
- Optional `outcome_value_usd` and `incentive_cost_usd` fields must be used only when the request explicitly populates them.
- The largest report row is not necessarily the qualifying event; always match `event`, `stage`, and `measurement_definition`.
- Historical spends in the delivery table may differ from future rollout quote/block amounts. Do not reuse historical spend as a budget unless explicitly required.

## Case 36 — Target

`case_36` belongs to `campaign_02` and asks for the next `$125` block for Target. It is as of `2026-12-16`, due `2026-12-19`, with:

- Objective: `net_value`
- Success event: `net_fulfilled_featured_apple_unit`
- Secondary metric: `late_gift_fulfillment_rate`
- Operator/limit: `<= 6%`
- Budget: `$125`

Actual records:

| Evidence | ID / value |
|---|---|
| Scope | `scope_1379`: US, Twin Cities, iOS, Instagram feed, mobile, English, audience “Holiday shoppers browsing Apple gifts at Target”, eligible = 1, max spend = $125 |
| Ad 09 | Apple Watch Series 12 creative, copy/CTA and media `media/target/apple-watch-series-12-1413050974101019.jpg` |
| Ad 11 | AirPods Max 2 creative, copy/CTA and media `media/target/airpods-max-sound-waves-3648227128660176.jpg` |
| Ad 09 delivery | `delivery_2372`: 103,491 impressions, 3,537 clicks, 4,683 interactions, $1,340.64 spend, delivered 2026-12-01 |
| Ad 11 delivery | `delivery_2373`: 82,667 impressions, 1,967 clicks, 2,739 interactions, $1,340.64 spend, delivered 2026-12-01 |
| Ad 09 net outcome | `outcome-report_4980`: 280 net fulfilled featured Apple units, reported 2026-12-06 |
| Ad 11 net outcome | `outcome-report_4982`: 224 net fulfilled featured Apple units, reported 2026-12-06 |
| Ad 09 gross funnel | `outcome-report_4979`: 1,162 featured units ordered |
| Ad 11 gross funnel | `outcome-report_4981`: 728 featured units ordered |
| Ad 09 secondary | `secondary-report_2383`: 42 late / 1,162, rate 3.6154%, reported 2026-12-04 |
| Ad 11 secondary | `secondary-report_2384`: 28 late / 728, rate 3.8462%, reported 2026-12-05 |

The signed contribution values published and effective `2026-12-15` are:

- `ad_09`: `$22` per qualifying unit
- `ad_11`: `$25` per qualifying unit

Historical signed contribution before media spend, and net value after media spend:

- `ad_09`: `280 * $22 = $6,160` gross contribution; `$6,160 - $1,340.64 = $4,819.36` net value
- `ad_11`: `224 * $25 = $5,600` gross contribution; `$5,600 - $1,340.64 = $4,259.36` net value

Both historical late-gift rates are below 6%: ad 09 is 3.6154% and ad 11 is 3.8462%. Ad 09 has the higher historical net value by $560 because the two historical media spends are equal. It is not evidence of a future $125 allocation: the outcome and secondary records are historical, and no completed A/B comparison is linked to `delivery_2372` or `delivery_2373`. No matching `ad_limits` row was found for `scope_1379` plus ad 09 or ad 11. The scope itself authorizes up to $125.

Creative differences to preserve or test:

- `ad_09` leads with Apple Watch product still imagery.
- `ad_11` leads with AirPods Max sound-waves imagery and the line “Listening. Remastered.”
- No Target ad-09/ad-11 A/B comparison or video segment is present in the supplied records, so an element-level creative claim would be unsupported.

Pending/unavailable items:

- There is no settlement date in the retrieved Target outcome or secondary records.
- No future contribution per unit for an allocated block is established beyond the supplied published signed terms.
- No completed A/B result changes the case 36 evidence.
- No test price, one-time fee, or test design is supplied for this case.

## Common implementation mistakes

1. Counting gross funnel events instead of the named success event.
2. Using a delivery outside the case scope or outside `eligible = 1`.
3. Mixing peer ads and client campaign ads.
4. Exceeding the scope or ad limit.
5. Counting a pending result as confirmed or using a report published after `as_of`.
6. Dropping cancellations/returns for net or retained outcomes.
7. Dividing by zero or converting a zero denominator into 0%.
8. Using the wrong `secondary_operator` or assuming every share metric is a maximum.
9. Pooling arm deliveries without matching fixed variables.
10. Crediting a changed element for a test that changed copy, CTA, audience, placement, offer, or spend too.
11. Counting historical spend as unallocated budget or treating test spend as rollout spend.
12. Treating ad-limit `remaining_capacity` as an allocation without checking effective dates.
13. Crediting a peer benchmark as campaign evidence.
14. Using ad `media_path` values that do not correspond to the exact delivery or ad.
15. Rounding before checking the secondary limit or pooling rates.

## Recommended implementation approach

1. Load the request row and all 30 briefs.
2. Resolve the request's exact scope rows, eligible filter, and request budget.
3. Resolve all campaign-ad IDs and peer-ad exclusions.
4. Query delivery records only for eligible scope/ad pairs.
5. Fetch exact success-event and secondary records by delivery ID.
6. Apply cutoff/status logic using `as_of`, `reported_on`, and `settles_on`.
7. Calculate the primary metric and secondary rate/count from raw records.
8. Apply scope/ad limits and signed block/quote rules.
9. Use only completed A/B results linked to the eligible deliveries.
10. Inspect creative and video details only for cases that contain a relevant claim or test.
11. Generate one allocation record per request and set remaining budget from rollout allocations only.
12. Emit arrays of objects exactly as described by `dataset/output_json.md`.
13. Attach only source IDs actually retrieved for each claim.
14. Leave unsupported decisions unallocated and explain which record or report would change the plan.
