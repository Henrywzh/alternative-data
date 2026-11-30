"""Units of Ramp Tokenomics weekly activity (``ramp_ai_token_activity``).

Until the 2026-11-24 capture Ramp published ``token_volume`` in tokens and
``token_spend`` in USD. From that capture it publishes both as an index: the
whole history is rescaled so the largest single model-week of each metric is
exactly 100, and the AI Index page itself shows only shares, growth and
prices. Shares and growth within one capture are unchanged by the rescaling;
levels are not comparable with earlier USD or token captures.

Ramp also revises history when a business connects a provider, so no fixed
factor converts the index back to USD: never splice index captures onto
earlier absolute ones.

The rule: within one capture, a metric whose largest value is exactly 100 is
the index; anything else is the absolute unit. A real USD or token week of
exactly 100 at the peak is not plausible for this sample (peaks were ~1e7 USD
and ~1e13 tokens).
"""

from __future__ import annotations

import math
from collections.abc import Iterable

import pandas as pd

INDEX_UNIT = "ramp_index_peak_100"
ABSOLUTE_UNITS = {"token_volume": "tokens", "token_spend": "usd"}
VALUE_UNITS = {INDEX_UNIT, *ABSOLUTE_UNITS.values()}
INDEX_PEAK = 100.0
UNIT_LABELS = {
    INDEX_UNIT: "Ramp index (largest model-week = 100)",
    "tokens": "tokens",
    "usd": "USD",
}


def unit_for(metric_key: str, values: Iterable[float | None]) -> str:
    """The unit of one metric in one capture, from its values."""
    finite = [float(v) for v in values if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)]
    if finite and math.isclose(max(finite), INDEX_PEAK, rel_tol=0.0, abs_tol=1e-6):
        return INDEX_UNIT
    try:
        return ABSOLUTE_UNITS[metric_key]
    except KeyError:
        raise ValueError(f"unexpected token activity metric {metric_key!r}") from None


def with_value_unit(frame: pd.DataFrame) -> pd.DataFrame:
    """Fill ``value_unit`` where a stored row predates the field.

    The unit is decided per capture and metric, exactly as at extraction:
    ``vintage_scraped_at`` (vintage tables) or ``scraped_at`` (current table)
    identifies the capture. Rows that already carry a unit keep it.
    """
    out = frame.copy()
    if "value_unit" not in out.columns:
        out["value_unit"] = pd.NA
    missing = out["value_unit"].isna()
    if not missing.any():
        return out
    capture = "vintage_scraped_at" if "vintage_scraped_at" in out.columns else "scraped_at"
    values = pd.to_numeric(out["metric_value"], errors="coerce")
    # The current table is one capture even when unchanged rows keep an older
    # scraped_at, so without vintages the whole table decides per metric.
    groups = [out["metric_key"]] if capture == "scraped_at" else [out[capture], out["metric_key"]]
    peak = values.groupby(groups).transform("max")
    indexed = (peak - INDEX_PEAK).abs().le(1e-6)
    absolute = out["metric_key"].map(ABSOLUTE_UNITS)
    out.loc[missing, "value_unit"] = absolute.where(~indexed, INDEX_UNIT)[missing]
    return out


def metric_unit(frame: pd.DataFrame, metric_key: str) -> str | None:
    """The single unit of a metric in a current-table frame; None if it has no rows."""
    rows = with_value_unit(frame.loc[frame["metric_key"].eq(metric_key)])
    units = rows["value_unit"].dropna().unique()
    if len(units) == 0:
        return None
    if len(units) > 1:
        raise ValueError(f"{metric_key} mixes units {sorted(units)}: never sum across them")
    return str(units[0])
