# Campaign allocation solution

## Requirements and reproduction

The solution uses only the Python 3 standard library and the supplied kickoff files. From the repository root, run:

```bash
python3 code/main.py
python3 code/evaluation/main.py
```

The first command reads all scored requests, all campaign briefs, and the supplied SQLite databases, then writes the generated `output.csv` at the repository root. The second command validates the full output and writes one verdict per scored case to `code/evaluation/evaluation.md`.

## Evidence and decision method

For each request, the agent matches its exact `case_id` to scopes, filters to `eligible = 1`, matches campaign ads through `campaign_id` and `ad_source`, and joins delivery records to outcome and secondary reports by `delivery_id`. It only uses the exact requested success event at the `outcome` stage, and applies the request's `as_of` cutoff to report, settlement, delivery, and spend-limit dates. It selects the latest available report per delivery rather than adding together repeated snapshots.

The primary metric is calculated from confirmed qualifying outcomes and delivery spend, confirmed counts, or supplied signed contribution terms. Secondary rates are recalculated from reported numerator and denominator counts and checked with the request's exact operator and limit. Scope caps, current ad-specific caps, remaining capacity, and current creative-approval notes constrain allocations. A requested projection is labeled `projected`; unsupported future performance is not filled in.

Completed comparisons are reported only when both or more arms have mature exact-event and secondary evidence in this case's eligible scopes. The findings include arm spend, qualifying outcomes, secondary counts, and limit status. A proposed comparison is included only when requested, and its cost or timing is calculated only from stated prices, fees, sample sizes, delivery rates, or reporting durations. Peer deliveries are not treated as client outcome evidence.

The evaluator checks output shape, complete case coverage, budget reconciliation, eligible scope and campaign-ad ownership, applicable caps, secondary-limit support, and dates for cited performance records. Its verdicts are deterministic checks, not a claim of independent statistical or multimodal review.

## Reproducibility and model use

The run is deterministic and uses no LLM or external service. Model calls, input/output tokens, and estimated model cost are all zero; see [`evaluation/usage_report.md`](./evaluation/usage_report.md). The evaluator report is generated from the same full run as `output.csv`.

The scored coding-agent traces were not exported as part of this workspace task. No trace files are fabricated or included by this solution.
