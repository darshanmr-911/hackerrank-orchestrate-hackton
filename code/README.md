# Campaign allocation solution

## Requirements and reproduction

The solution requires Python 3.10 or later and uses only the standard library plus the supplied kickoff files. `code.zip` stores these solution files at the archive root; extract its contents into the checkout's `code/` directory. From the repository root, run:

```bash
python3 code/main.py
python3 code/evaluation/main.py
```

The first command reads all scored requests, all campaign briefs, and the supplied SQLite databases, then writes the generated `output.csv` at the repository root. The second command validates the full output and writes one verdict per scored case to `code/evaluation/evaluation.md`.

## Evidence and decision method

For each request, the agent matches its exact `case_id` to scopes, filters to `eligible = 1`, matches campaign ads through `campaign_id` and `ad_source`, and joins delivery records to outcome and secondary reports by `delivery_id`. It only uses the exact requested success event at the `outcome` stage, and applies the request's `as_of` cutoff to report, settlement, delivery, and spend-limit dates. It selects the latest available report per delivery rather than adding together repeated snapshots.

The primary metric is calculated from confirmed qualifying outcomes and delivery spend, confirmed counts, or supplied signed contribution terms. For `net_value`, the agent subtracts per-outcome incentives and historical media spend from signed contribution; for a requested block projection, it subtracts the quoted block cost. Secondary rates are recalculated from reported numerator and denominator counts and checked with the request's exact operator and limit. Scope caps, current ad-specific caps, remaining capacity, and current creative-approval notes constrain allocations. A requested projection is labeled `projected`; unsupported future performance is not filled in.

Completed comparisons are reported only when both or more arms have mature exact-event and secondary evidence in this case's eligible scopes. The findings include arm spend, qualifying outcomes, secondary counts, and limit status. A proposed comparison is included only when requested, and its cost or timing is calculated only from stated prices, fees, sample sizes, delivery rates, or reporting durations. Peer deliveries are not treated as client outcome evidence.

For requests that ask about delivered video playback windows, the agent cites available `video_segment_metrics` records with original-video timestamps, playback counts, and CTA clicks. These are creative diagnostics only; settled qualifying outcomes and secondary metrics determine funding. Visual validation is limited to curated assets described in the source, and the evaluator does not independently inspect creative media.

The evaluator checks output shape and exact case coverage; recomputes primary and secondary metrics from eligible delivery/report joins; verifies evidence IDs, relationships, and cutoff dates; checks allocation budgets, eligibility, caps, and secondary limits; and validates completed comparison designs and arm calculations. Its verdicts are deterministic checks, not a claim of independent statistical or multimodal creative review.

It also recomputes proposed-test cost, remaining budget, sample and timing fields when those terms are stated. Creative clearance rules are enforced for the inspected, explicitly constrained assets in the supplied cases; this is not a general visual-understanding system, so unrecognized creative requirements remain a limitation.

## Reproducibility and model use

The run is deterministic and uses no LLM or external service. Model calls, input/output tokens, and estimated model cost are all zero; see [`evaluation/usage_report.md`](./evaluation/usage_report.md). The evaluator report is generated from the same full run as `output.csv`.

The original scored coding-agent traces were not available for export. Alternative development evidence, including the development log (log.txt) and Git commit history (git-history.txt), is provided separately. No artificial or fabricated agent traces have been included.
