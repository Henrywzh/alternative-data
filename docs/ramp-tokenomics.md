# Ramp Tokenomics

## Collection and publication

The existing `.github/workflows/ramp-monthly.yml` workflow checks Ramp at
**05:00 UTC Monday and Thursday**. The filename is retained to preserve its
Actions history. GitHub scheduled runs may start late.

```sh
python -m ramp_data.cli --base-dir . tokenomics
```

The collector reads `tokenVolumes` and `tokenPrices` as JSON from
`https://ramp.com/data/ai-index/token-data/<name>`, the endpoints the public
AI Index page loads them from, passing the page's `dataVersion` token when it
is published. It does not need a browser or API key. (Until 2026-10-22 both
arrays were embedded in the page's server-rendered payload; that change broke
collection from 2026-10-22 to 2026-11-02, see below.) Its workflow step runs even if an
earlier monthly-index or filter-mode step failed. Activity and prices pass
separate quality checks before writing. If either is rejected, the other can
still publish, the manifest records the reason, and the workflow reports
the failure.

Normalized Parquet files live under `data/normalized/ramp/` on `main`.
The Streamlit **Ramp → Tokenomics** tab uses the existing runtime GitHub data
loader and remote data SHA cache key. Code deployment continues through
`streamlit-deploy`; no extra application or data publication branch is needed.

## Dataset contracts

| Dataset | Observation grain | Values and units |
| --- | --- | --- |
| `ramp_ai_token_activity` | Source-defined week × metric × maker × raw model series | `value_unit` per row: `tokens` / `usd` until the 2026-11-24 capture, `ramp_index_peak_100` from it (see below) |
| `ramp_ai_token_prices` | Daily window-end date × series × token type | `price_per_million`: Ramp's published effective price in USD per million tokens; legacy captures expose rolling seven-day cost and count |
| `ramp_ai_token_activity_vintages` | Activity natural key × capture timestamp | Captured versions of activity values and labels |
| `ramp_ai_token_prices_vintages` | Price natural key × capture timestamp | Captured published price or legacy numerator and denominator versions |

The exact fields and natural keys are defined in `src/ramp_data/schemas.py`.
Each row carries source URL, run ID and capture time.

`ramp_ai_token_prices` is upserted: existing observation keys are revised and
observations absent from a later payload are retained, so it is accumulated
history. `ramp_ai_token_activity` is replaced by each run's payload, because
Ramp republishes the whole weekly history every time and on 2026-10-22 re-cut
it from Monday–Sunday into Saturday–Friday weeks. The November publication
uses Monday–Sunday again. Accumulating would leave overlapping week conventions
in one table. The current table is therefore
the latest publication in a single convention; every earlier print, including
the Friday-ending prints, stays in `ramp_ai_token_activity_vintages`. The
activity gate checks the row floor and that the latest observation for each
metric does not move backwards.

Vintages start with our first capture on **2026-10-15**. Earlier observation
dates are backfilled source history, not proof that those values were
available at the time. Changed values append a new version; unchanged
values keep their original provenance and do not add versions.

## Interpretation and coverage

[Ramp's source and methodology](https://ramp.com/data/ai-index?metric=token-spend&detail=maker&mode=volume)
describe connected-provider usage and billing among businesses using Ramp
Token Spend Management (TSM). This differs from the monthly adoption-index
cohort. It is not representative of total Ramp AI spend and cannot be used as
provider revenue or ARR.

At initial collection, activity spans weeks ending 2025-01-12 through
2026-10-11: 19,156 observations, 14 makers, 809 raw model identifiers. After
the 2026-10-22 republication it spans Saturday–Friday weeks ending 2025-01-10
through 2026-10-23: 20,321 observations, 824 raw model identifiers.
Identifiers include aliases and zero rows; 809 is **not** a count of unique
underlying models. The dashboard retains maker plus raw series key for model
selection and sums the reported model rows for maker views. It does not
deduplicate aliases by display name.

Spend and volume have different row coverage. Their weekly tables must not
be divided to invent model prices. The dedicated price table initially has
3,894 observations from 2025-01-01 through 2026-10-11, covering OpenAI and
Anthropic for `all_tokens`, `uncached_input` and `output`. It does not publish
model-level prices.

In the November payload, Ramp reports `price_per_million` and names the
series with `series_key` (OpenAI, Anthropic, and Ramp's combined `blend`).
The collector stores this value directly and leaves the unavailable cost and
count null. Legacy observations remain readable from their cost/count pairs,
with overlapping old captures retained in vintages. For those captures,
effective USD per million tokens is:

`sum(token_cost_usd_7d) / sum(token_count_7d) * 1_000_000`

Each date is the end of its own overlapping seven-day window; never sum
daily anchors to produce monthly spend. A zero denominator yields missing
price. All-token prices also reflect the mix of cached input, uncached input
and output, so a movement need not imply a list-price change.

## Quality and display

Every activity row carries `value_unit`. Ramp publishes no unit, so the
collector decides it per metric over the whole capture
(`ramp_data.units`): a metric whose largest value is exactly 100 is
`ramp_index_peak_100`, anything else `tokens` or `usd`. Rows stored before the
field existed get the same rule from `ramp_data.units.with_value_unit`, per
capture. `value_unit` is left out of vintage change detection, so adding it
does not create new versions of unchanged rows.

The pre-write gate rejects missing dimensions, activity rows without a single
known `value_unit` per metric, duplicate natural keys,
non-finite or negative values, future observations, weekly windows that are
not seven days or that start on more than one weekday within a payload,
unexpected metrics/token types, incomplete price token-type coverage per
maker, and positive cost with a zero denominator. Minimum row counts are
5,000 activity (the replaced table's history guard) and 100 price
observations. Both activity metrics and each
maker/token-type price group must have observations within 21 days, allowing
for source latency and one missed poll. The run manifest records dates per
breakdown. A fresh fetch never changes observation dates.

Charts preserve missing values as gaps and reported zeros as zero. Shares
use the full reported sample before chart-series selection. Latest tables
show missing latest-period values rather than carrying older numbers
forward. Capture time is labelled separately from observation date.

## December 2026 source change

Between the 2026-12-04 and 2026-12-07 runs Ramp renamed the endpoint folders
(`chart-data` to `token-data`, `filter-mode` to `filter-mode-data`). The old
paths return 404, so every run from 2026-12-07 to 2026-12-31 failed for
Tokenomics and filter mode and the tables stayed at the 2026-11-30 capture.
Each payload carries full history, so the first run after the fix backfills it.

The payload seen on 2027-01-01 also differs in content:

- Weeks are Saturday-Friday again, ending 2025-01-10 through 2026-12-25.
- Activity carries `dimension_type = maker` totals beside the `model` rows, each
  scaled to its own peak of 100. In every week the model rows sum to the maker
  totals times one constant (1.669 volume, 1.687 spend), so the collector drops
  the maker rows: keeping both would double count.
- Small models are folded into one `<maker>:other` series per maker, so raw
  model identifiers fall from about 1,840 to 175. Maker totals are unaffected;
  the earlier long tail stays in the vintages.

## 2026-11-24 source change: volume and spend become an index

From the 2026-11-24 capture Ramp publishes `token_volume` and `token_spend`
as an index, not tokens or USD: the whole history (from the week ending
2025-01-12, Monday–Sunday weeks) is rescaled so that the largest single
model-week of each metric is exactly 100. The AI Index page itself now shows
only shares, growth and prices. Within one capture the rescaling preserves
shares and growth: from the 2026-11-24 capture, spend in the week ending
2026-11-15 is +12.0% and volume +27.2% against the week ending 2026-10-18, and
Anthropic takes 58.7% of spend, the same figures Ramp's page prints.

Levels cannot be converted back to USD. Dividing the last USD capture
(2026-11-03, through the week ending 2026-10-23) by the index over the
overlapping months gives USD per index point that drifts from about 55k
(early 2025) to about 130k (October 2026), with per-maker factors moving
differently. Ramp's methodology explains why: when a business connects a
provider, Ramp imports its past spend and revises history. Never splice index
captures onto earlier USD or token captures, and never sum across units.
`token_volume`/`token_spend` levels are index points; prices
(`ramp_ai_token_prices`) remain USD per million tokens.

The run that first saw the index records `unit_change` in its manifest entry
(`usd -> ramp_index_peak_100`, `tokens -> ramp_index_peak_100`). A unit change
is recorded, not rejected: Ramp republishes the full history in the new unit,
so rejecting it would only freeze the table. The Streamlit tab and the AI
usage page label index levels as index points and never print them as
dollars; shares and month-on-month changes are shown as before.

## 2026-10-22 source change

Ramp moved both series to the `chart-data` JSON endpoints, renamed the version
token `filterModeBundleVersion` to `dataVersion`, re-cut weekly activity into
Saturday–Friday weeks, and removed the AI Index model-share charts
(`modelShareCurated`, `modelBreakdown`, filter-mode `modelShare`, now HTTP 404).
The three model-share datasets are marked retired in `schemas.py`; their
history through 2026-09 stays committed. Every Ramp workflow run from
2026-10-22 to 2026-11-02 failed and wrote no AI Index, filter-mode or
Tokenomics data; the first run after the fix backfills it, since each payload
carries full history. Consumers that join weeks across the two conventions,
such as Market Recap's adapter, should key on `period_end` and expect it to
move from Sundays to Fridays.

No new fields are added to `investment_feed.v1` by this change. Market Recap
can consume the committed Parquet tables through its existing alternative-data
adapter after its own consumer changes; it does not acquire Tokenomics
automatically from this producer update.
