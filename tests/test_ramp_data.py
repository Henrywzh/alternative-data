"""Tests for the Ramp vendor-intelligence pipeline.

These focus on the failure modes of the original ``scripts/run_ramp_scraper.py``
that this package replaces: broken RSC unescaping, brace-in-string extraction,
key-order sensitivity, and history-erasing silent writes.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pytest

from dashboard.sections.ramp_tokenomics import activity_pivot

from ramp_data.models import GenericRecord, RunContext, Snapshot
from ramp_data.pipeline import RampPipeline, ValidationError
from ramp_data.schemas import JOBS_IMPACT_DATASET
from ramp_data.sources import rsc
from ramp_data.sources.ai_index import RampAiIndexSource
from ramp_data.sources.jobs_impact import RampJobsImpactSource, _figure_from_caption
from ramp_data.sources.vendors import RampVendorsSource
from ramp_data.storage import StorageManager


def _push(chunk_body: str) -> str:
    """Wrap a raw RSC chunk body the way Ramp's HTML does."""
    return f'<script>self.__next_f.push([1,{json.dumps(chunk_body)}])</script>'


def _context() -> RunContext:
    return RunContext(run_id="test", scraped_at=datetime(2026, 7, 1, tzinfo=timezone.utc))


# ---------------------------------------------------------------- RSC decoding


def test_decode_payload_handles_unicode_escape():
    # The old scraper left literal & in category names; the proper decode
    # turns it back into an ampersand.
    html = _push(r'{"name":"Image & Video AI","pathname":"/vendors/categories/image-video-ai"}')
    payload = rsc.decode_payload(html)
    assert "Image & Video AI" in payload
    assert "u0026" not in payload


def test_objects_containing_is_key_order_independent():
    # cleanDomain appears AFTER a nested object — the old rfind('{') heuristic
    # would have grabbed the nested object and dropped the vendor.
    payload = (
        '{"logo":{"asset":"x"},"keyStats":{"adoptionRateValue":0.5},'
        '"cleanDomain":"cursor.com","name":"Cursor","pathname":"/vendors/cursor"}'
    )
    found = rsc.objects_containing(payload, '"cleanDomain":', {"cleanDomain", "name", "pathname"})
    assert len(found) == 1
    assert found[0]["name"] == "Cursor"
    assert found[0]["keyStats"]["adoptionRateValue"] == 0.5


def test_objects_containing_survives_brace_in_string():
    # A brace inside a string value used to unbalance the manual brace counter.
    payload = '{"cleanDomain":"x.com","name":"Weird } Vendor {","pathname":"/vendors/weird"}'
    found = rsc.objects_containing(payload, '"cleanDomain":', {"cleanDomain", "name", "pathname"})
    assert len(found) == 1
    assert found[0]["name"] == "Weird } Vendor {"


def test_extract_array_after_key():
    payload = '...{"historicalData":[{"spendMonth":"2026-06-01","adoptionRate":{"value":0.5}}],"x":1}'
    arr = rsc.extract_array_after_key(payload, "historicalData")
    assert len(arr) == 1
    assert arr[0]["spendMonth"] == "2026-06-01"


# ------------------------------------------------------------------- extract


def _sample_snapshots() -> list[Snapshot]:
    index = json.dumps([{"name": "Code AI", "pathname": "/vendors/categories/code-ai"}])
    category = json.dumps(
        [
            {
                "cleanDomain": "cursor.com",
                "name": "Cursor",
                "pathname": "/vendors/cursor",
                "keyStats": {"adoptionRateValue": 0.95, "adoptionRateYoyChange": -0.01},
            }
        ]
    )
    vendor = json.dumps(
        [
            {
                "spendMonth": "2026-06-01",
                "adoptionRank": {"value": 1, "momChange": 0},
                "adoptionRate": {"value": 0.95, "yoyChange": -0.01},
                "competitorSwitchRate": 0.4,
                "newAdopterShare": 0.85,
                "dominantFteSegment": "Mid-Market",
                "dominantFteSegmentPct": 0.44,
            }
        ]
    )
    return [
        Snapshot("index", "https://ramp.com/vendors", index),
        Snapshot("category__code-ai", "https://ramp.com/vendors/categories/code-ai", category),
        Snapshot("vendor__cursor", "https://ramp.com/vendors/cursor", vendor),
    ]


def test_extract_produces_both_datasets():
    extracted = RampVendorsSource().extract(_sample_snapshots(), _context())

    cats = extracted["ramp_category_vendors"]
    assert len(cats) == 1
    assert cats[0].category_name == "Code AI"
    assert cats[0].vendor_slug == "cursor"
    assert cats[0].adoption_rate == pytest.approx(0.95)

    monthly = extracted["ramp_vendor_adoption_monthly"]
    assert len(monthly) == 1
    row = monthly[0]
    assert row.vendor_slug == "cursor"
    # Vendor identity is joined in from the category card.
    assert row.vendor_name == "Cursor"
    assert row.spend_month == "2026-06-01"
    assert row.adoption_rank == 1
    assert row.competitor_switch_rate == pytest.approx(0.4)


# ------------------------------------------------------------------- storage


def test_upsert_accumulates_history_and_is_idempotent(tmp_path: Path):
    storage = StorageManager(tmp_path)
    source = RampVendorsSource()

    first = source.extract(_sample_snapshots(), _context())
    storage.upsert_dataset("ramp_vendor_adoption_monthly", first["ramp_vendor_adoption_monthly"])

    parquet = tmp_path / "data" / "normalized" / "ramp" / "ramp_vendor_adoption_monthly.parquet"
    before = parquet.read_bytes()

    # Re-running with identical data must not churn the parquet (provenance preserved).
    storage.upsert_dataset("ramp_vendor_adoption_monthly", first["ramp_vendor_adoption_monthly"])
    assert parquet.read_bytes() == before

    # A new month accumulates rather than replacing.
    vendor2 = json.dumps(
        [{"spendMonth": "2026-07-01", "adoptionRate": {"value": 0.96}, "adoptionRank": {"value": 1}}]
    )
    snaps = _sample_snapshots()[:2] + [Snapshot("vendor__cursor", "https://ramp.com/vendors/cursor", vendor2)]
    second = RampVendorsSource().extract(snaps, _context())
    merged = storage.upsert_dataset("ramp_vendor_adoption_monthly", second["ramp_vendor_adoption_monthly"])
    assert set(merged["spend_month"]) == {"2026-06-01", "2026-07-01"}


def test_category_vendors_snapshot_prunes_delisted(tmp_path: Path):
    storage = StorageManager(tmp_path)
    source = RampVendorsSource()
    storage.upsert_dataset("ramp_category_vendors", source.extract(_sample_snapshots(), _context())["ramp_category_vendors"])

    # Next crawl: the category now lists a different vendor. The old one is pruned
    # (REPLACE dataset semantics), not left to linger.
    index = json.dumps([{"name": "Code AI", "pathname": "/vendors/categories/code-ai"}])
    category = json.dumps(
        [{"cleanDomain": "windsurf.com", "name": "Windsurf", "pathname": "/vendors/windsurf",
          "keyStats": {"adoptionRateValue": 0.3}}]
    )
    snaps = [
        Snapshot("index", "https://ramp.com/vendors", index),
        Snapshot("category__code-ai", "https://ramp.com/vendors/categories/code-ai", category),
    ]
    merged = storage.upsert_dataset("ramp_category_vendors", RampVendorsSource().extract(snaps, _context())["ramp_category_vendors"])
    assert set(merged["vendor_slug"]) == {"windsurf"}


# ------------------------------------------------------------------ pipeline


def test_quality_gate_rejects_empty_extraction():
    pipeline = RampPipeline(Path("."))
    # No category pages + no rows -> ValidationError, so a blocked crawl can never
    # be upserted over committed history.
    with pytest.raises(ValidationError):
        pipeline._assert_quality([], {"ramp_category_vendors": [], "ramp_vendor_adoption_monthly": []})


# ------------------------------------------------------------------ AI Index


def test_ai_index_extract_and_upsert(tmp_path: Path):
    # A minimal RSC-style payload: named keys each holding a JSON array. The
    # extractor keys off these names and passes fields through.
    payload = (
        'prefix...'
        '"adoptionOverall":[{"date_month":"2024-01-01","adoption_rate_pct":10.5,"mom_change_pp":0.3,"yoy_change_pp":2.1},'
        '{"date_month":"2024-02-01","adoption_rate_pct":11.0,"mom_change_pp":0.5,"yoy_change_pp":2.4}],'
        '"adoptionVendor":[{"date_month":"2024-01-01","vendor":"OpenAI","adoption_rate_pct":3.2,"mom_change_pp":0.1}],'
        '...suffix'
    )
    snap = [Snapshot("ai_index", "https://ramp.com/data/ai-index", payload)]
    extracted = RampAiIndexSource().extract(snap, _context())

    overall = extracted["ramp_ai_adoption_overall"]
    assert len(overall) == 2
    assert overall[0].payload["adoption_rate_pct"] == 10.5
    assert extracted["ramp_ai_adoption_by_vendor"][0].payload["vendor"] == "OpenAI"

    storage = StorageManager(tmp_path)
    merged = storage.upsert_dataset("ramp_ai_adoption_overall", overall)
    assert list(merged["date_month"]) == ["2024-01-01", "2024-02-01"]
    assert set(merged.columns) >= {"date_month", "adoption_rate_pct", "mom_change_pp", "yoy_change_pp"}

    # Idempotent re-upsert: unchanged payload -> identical parquet.
    parquet = tmp_path / "data" / "normalized" / "ramp" / "ramp_ai_adoption_overall.parquet"
    before = parquet.read_bytes()
    storage.upsert_dataset("ramp_ai_adoption_overall", overall)
    assert parquet.read_bytes() == before


def test_ai_index_gate_rejects_thin_extraction():
    pipeline = RampPipeline(Path("."))
    with pytest.raises(ValidationError):
        pipeline._assert_ai_index_quality([], {dsid: [] for dsid in ("ramp_ai_adoption_overall",)})


def test_retired_ai_index_dataset_does_not_block_its_healthy_siblings():
    """A dataset Ramp stopped embedding must not discard the rest of the run.

    Ramp removed `spendShareCurated` and `spendBreakdown` from the AI Index
    RSC payload between the 2026-08-31 and 2026-09-07 weekly runs while every
    sibling key kept shipping. The all-or-nothing gate therefore failed the
    whole ai-index step -- and, in the workflow, skipped the filter-mode and
    category-charts steps after it -- over data that no longer exists.
    """
    from ramp_data.schemas import AI_INDEX_DATASETS

    retired = [k for k, cfg in AI_INDEX_DATASETS.items() if cfg.get("retired")]
    assert set(retired) == {
        "ramp_ai_spend_share_by_category",
        "ramp_ai_spend_breakdown",
        "ramp_ai_provider_model_share",
        "ramp_ai_model_breakdown",
    }

    # Minimal healthy payloads for every live dataset in the gate.
    extracted = {}
    for dsid, cfg in AI_INDEX_DATASETS.items():
        if cfg.get("retired"):
            # Exactly what the live page now returns for both retired datasets.
            extracted[dsid] = []
            continue
        payload = {field: 1.0 for field in cfg["numeric"]}
        payload["date_month"] = "2026-07-01"
        if "adoption_rate_pct" in cfg["fields"]:
            payload["adoption_rate_pct"] = 12.5
        extracted[dsid] = [
            GenericRecord(
                dataset_id=dsid,
                source_url="https://ramp.com/data/ai-index",
                source_run_id="test",
                scraped_at="2026-09-08T00:00:00Z",
                payload=payload,
            )
            for _ in range(cfg["min_rows"])
        ]

    report = RampPipeline._assert_ai_index_quality([], extracted)
    assert report["ramp_ai_adoption_overall"]["rows"] > 0
    assert report["ramp_ai_spend_share_by_category"]["retired"]
    assert report["ramp_ai_spend_breakdown"]["retired"]
    assert report["ramp_ai_provider_model_share"]["retired"]
    assert report["ramp_ai_model_breakdown"]["retired"]


def test_a_live_ai_index_dataset_still_fails_the_gate_when_empty():
    """Retiring two datasets must not disarm the gate for the live siblings."""
    with pytest.raises(ValidationError, match="ramp_ai_adoption_overall"):
        RampPipeline._assert_ai_index_quality(
            [],
            {
                "ramp_ai_adoption_overall": [],
                "ramp_ai_spend_share_by_category": [],
                "ramp_ai_spend_breakdown": [],
            },
        )


def test_retired_filter_mode_dataset_does_not_block_its_healthy_siblings():
    """Ramp 404'd the filter-mode spendShare endpoint, then modelShare;
    spendPerEmployee keeps shipping and must still be written."""
    from ramp_data.schemas import FILTER_MODE_DATASETS

    retired = [k for k, cfg in FILTER_MODE_DATASETS.items() if cfg.get("retired")]
    assert retired == ["ramp_ai_filter_spend_share", "ramp_ai_filter_model_share"]

    extracted = {}
    for dsid, cfg in FILTER_MODE_DATASETS.items():
        if cfg.get("retired"):
            extracted[dsid] = []
            continue
        payload = {field: 1.0 for field in cfg["numeric"]}
        payload["date_month"] = "2026-07-01"
        extracted[dsid] = [
            GenericRecord(
                dataset_id=dsid,
                source_url="https://ramp.com/data/ai-index/filter-mode-data",
                source_run_id="test",
                scraped_at="2026-09-08T00:00:00Z",
                payload=payload,
            )
            for _ in range(cfg["min_rows"])
        ]

    report = RampPipeline._assert_filter_mode_quality([], extracted)
    assert report["ramp_ai_filter_pepm"]["rows"] > 0
    assert report["ramp_ai_filter_spend_share"]["retired"]
    assert report["ramp_ai_filter_model_share"]["retired"]


def test_a_live_filter_mode_dataset_still_fails_the_gate_when_empty():
    """Retiring spendShare and modelShare must not disarm the gate for pepm."""
    with pytest.raises(ValidationError, match="ramp_ai_filter_pepm"):
        RampPipeline._assert_filter_mode_quality(
            [],
            {
                "ramp_ai_filter_spend_share": [],
                "ramp_ai_filter_model_share": [],
                "ramp_ai_filter_pepm": [],
            },
        )


# --------------------------------------------------------------- Jobs Impact


_JOBS_HEADERS = [
    "Month Relative to Adoption",
    "Effect on High-Intensity Firms (log points × 100)",
    "Low-End Confidence Interval on High-Intensity Firms (log points × 100)",
    "High-End Confidence Interval on High-Intensity Firms (log points × 100)",
    "Effect on Low-Intensity Firms (log points × 100)",
    "Low-End Confidence Interval on Low-Intensity Firms (log points × 100)",
    "High-End Confidence Interval on Low-Intensity Firms (log points × 100)",
]


def test_figure_from_caption():
    cap = "Change in headcount after AI adoption: Total Headcount: estimates and 95% confidence intervals"
    assert _figure_from_caption(cap) == "total_headcount"


def test_jobs_impact_extract_normalizes_table():
    tables = [{
        "caption": "Change in headcount after AI adoption: Total Headcount: estimates and 95% CIs",
        "headers": _JOBS_HEADERS,
        "rows": [
            ["-12", "-2.74", "-7.11", "1.64", "-0.39", "-3.40", "2.63"],
            ["0", "0.00", "-1.00", "1.00", "0.10", "-0.50", "0.70"],
        ],
    }]
    snap = [Snapshot("jobs_impact_tables", "https://ramp.com/data/ai-jobs-impact", json.dumps(tables))]
    records = RampJobsImpactSource().extract(snap, _context())[JOBS_IMPACT_DATASET]
    assert len(records) == 2
    row = records[0].payload
    assert row["figure"] == "total_headcount"
    assert row["month_relative_to_adoption"] == -12
    assert row["high_intensity_effect"] == -2.74
    assert row["high_intensity_ci_low"] == -7.11
    assert row["low_intensity_ci_high"] == 2.63
    assert row["units"] == "log points x 100"


def test_jobs_impact_skips_unrelated_table():
    # A table that isn't the 7-column event study must be ignored, not mis-parsed.
    tables = [{"caption": "Something else", "headers": ["a", "b"], "rows": [["1", "2"]]}]
    snap = [Snapshot("jobs_impact_tables", "https://ramp.com/data/ai-jobs-impact", json.dumps(tables))]
    records = RampJobsImpactSource().extract(snap, _context())[JOBS_IMPACT_DATASET]
    assert records == []


# ------------------------------------------------------------------ Filter mode


def test_filter_mode_version_regex():
    from ramp_data.sources.filter_mode import find_version
    payload = '...,"spend_share":0.6}],"filterModeBundleVersion":"uRvGDPGrpkEmLur3bXIMka","sanity":{...'
    assert find_version(payload) == "uRvGDPGrpkEmLur3bXIMka"
    # Renamed on 2026-10-22.
    assert find_version('..."dataVersion":"YxbS8uBVVLXOqNZieHbPiJ",...') == "YxbS8uBVVLXOqNZieHbPiJ"
    assert find_version('{"adoptionOverall":[]}') is None


def test_filter_mode_extract_aliases_date_and_upserts(tmp_path: Path):
    from ramp_data.sources.filter_mode import RampFilterModeSource
    # The endpoint keys the month as ``my_date``; extract must alias it to date_month.
    rows = [
        {"my_date": "2024-01-01", "business_office_state": "ALL", "fte_segment": "ALL",
         "naics_sector": "ALL", "company_financing_status": "VC-backed",
         "is_latest_complete_month": False, "pepm_spend_type": "api", "spend_share": 0.42},
        {"my_date": "2024-01-01", "business_office_state": "ALL", "fte_segment": "ALL",
         "naics_sector": "ALL", "company_financing_status": "VC-backed",
         "is_latest_complete_month": False, "pepm_spend_type": "other_ai", "spend_share": 0.58},
    ]
    snap = [Snapshot("ramp_ai_filter_spend_share",
                     "https://ramp.com/data/ai-index/filter-mode-data/spendShare?version=x",
                     json.dumps(rows))]
    records = RampFilterModeSource().extract(snap, _context())["ramp_ai_filter_spend_share"]
    assert len(records) == 2
    assert records[0].payload["date_month"] == "2024-01-01"
    assert "my_date" not in records[0].payload
    assert records[0].payload["company_financing_status"] == "VC-backed"

    merged = StorageManager(tmp_path).upsert_dataset("ramp_ai_filter_spend_share", records)
    assert set(merged["pepm_spend_type"]) == {"api", "other_ai"}
    assert "date_month" in merged.columns


# ------------------------------------------------------------- Category Charts


def test_category_charts_parse_month_year():
    from ramp_data.sources.category_charts import _parse_month_year
    assert _parse_month_year("Jun 2025") == "2025-06-01"
    assert _parse_month_year("June 2026") == "2026-06-01"
    assert _parse_month_year("2024-07-01") == "2024-07-01"
    assert _parse_month_year("Invalid") is None


def test_category_charts_extract_and_upsert(tmp_path: Path):
    from ramp_data.sources.category_charts import RampCategoryChartsSource

    # 1. Category list
    cat_list = json.dumps({"code-ai": "Code AI"})

    # 2. Monthly adoption CSV
    adoption_csv = (
        "SPEND_MONTH,Cursor,Copilot\n"
        "2026-05-01,45.2,54.8\n"
        "2026-06-01,48.5,51.5\n"
    )

    # 3. Spend share CSV
    spend_csv = (
        "QUARTER,Cursor,Copilot\n"
        "2026Q1,12.3,87.7\n"
        "2026Q2,15.6,84.4\n"
    )

    # 4. YoY CSV
    yoy_csv = (
        "DISPLAY_NAME,Jun 2025,Jun 2026\n"
        "Cursor,10.0,48.5\n"
        "Copilot,80.0,51.5\n"
    )

    snapshots = [
        Snapshot("category_list", "https://ramp.com/vendors", cat_list),
        Snapshot("csv__code-ai__adoption_monthly", "https://datawrapper.dwcdn.net/a/1/dataset.csv", adoption_csv),
        Snapshot("csv__code-ai__spend_share_quarterly", "https://datawrapper.dwcdn.net/b/1/dataset.csv", spend_csv),
        Snapshot("csv__code-ai__adoption_yoy_comparison", "https://datawrapper.dwcdn.net/c/1/dataset.csv", yoy_csv),
    ]

    extracted = RampCategoryChartsSource().extract(snapshots, _context())

    # Check monthly adoption
    monthly = extracted["ramp_category_adoption_monthly"]
    assert len(monthly) == 4
    # Cursor 2026-05-01: 45.2% -> 0.452
    row0 = next(r for r in monthly if r.payload["vendor_name"] == "Cursor" and r.payload["spend_month"] == "2026-05-01")
    assert row0.payload["category_slug"] == "code-ai"
    assert row0.payload["adoption_rate"] == pytest.approx(0.452)

    # Check spend share
    spend = extracted["ramp_category_spend_share_quarterly"]
    assert len(spend) == 4
    row_spend = next(r for r in spend if r.payload["vendor_name"] == "Cursor" and r.payload["quarter"] == "2026Q1")
    assert row_spend.payload["spend_share"] == pytest.approx(0.123)

    # Check YoY comparison
    yoy = extracted["ramp_category_adoption_yoy_comparison"]
    assert len(yoy) == 4
    row_yoy = next(r for r in yoy if r.payload["vendor_name"] == "Cursor" and r.payload["date_month"] == "2025-06-01")
    assert row_yoy.payload["adoption_rate"] == pytest.approx(0.1)

    # Test StorageManager integration
    storage = StorageManager(tmp_path)
    merged_m = storage.upsert_dataset("ramp_category_adoption_monthly", monthly)
    assert len(merged_m) == 4
    assert set(merged_m.columns) >= {"category_slug", "spend_month", "vendor_name", "adoption_rate"}


def test_rsc_undefined_sentinel_becomes_null():
    # React has no JSON `undefined`, so a missing value arrives as the literal
    # string "$undefined". It used to be stored verbatim: `is_publishable` on
    # every ramp_ai_pepm_spend row read as a non-empty -- therefore truthy --
    # string, so filtering on it kept everything.
    payload = (
        '{"spendPerEmployee":[{"date_month":"2026-07-01","median_pepm":11.95,'
        '"raw_weighted_pepm":"$undefined","is_publishable":"$undefined"}]}'
    )
    rows = rsc.extract_array_after_key(payload, "spendPerEmployee")
    assert rows[0]["is_publishable"] is None
    assert rows[0]["raw_weighted_pepm"] is None
    assert rows[0]["median_pepm"] == 11.95
    assert rows[0]["date_month"] == "2026-07-01"


def test_rsc_undefined_sentinel_is_normalized_when_nested():
    payload = (
        '{"cleanDomain":"cursor.com","name":"Cursor","pathname":"/vendors/cursor",'
        '"keyStats":{"adoptionRateValue":"$undefined","tiers":["a","$undefined"]}}'
    )
    found = rsc.objects_containing(payload, '"cleanDomain":', {"cleanDomain", "name", "pathname"})
    assert found[0]["keyStats"]["adoptionRateValue"] is None
    assert found[0]["keyStats"]["tiers"] == ["a", None]
    assert found[0]["name"] == "Cursor"


def test_retired_category_dataset_does_not_block_its_healthy_siblings():
    """A dataset Ramp stopped publishing must not discard the rest of the run.

    Ramp removed the two optional secondary charts from every category page in
    Aug 2026. The gate is all-or-nothing by design, so their unreachable
    min_rows floor failed the whole batch and threw away 33 healthy adoption
    CSVs on every run -- silently, because the step carried continue-on-error.
    """
    from ramp_data.schemas import CATEGORY_CHARTS_DATASETS

    retired = [k for k, cfg in CATEGORY_CHARTS_DATASETS.items() if cfg.get("retired")]
    assert set(retired) == {
        "ramp_category_spend_share_quarterly",
        "ramp_category_adoption_yoy_comparison",
    }

    extracted = {
        "ramp_category_adoption_monthly": [
            GenericRecord(
                dataset_id="ramp_category_adoption_monthly",
                source_url="https://datawrapper.dwcdn.net/a/1/dataset.csv",
                source_run_id="test",
                scraped_at="2026-08-30T00:00:00Z",
                payload={
                    "category_slug": "code-ai",
                    "spend_month": "2026-07-01",
                    "vendor_name": f"vendor-{i}",
                    "adoption_rate": 0.5,
                },
            )
            for i in range(CATEGORY_CHARTS_DATASETS["ramp_category_adoption_monthly"]["min_rows"])
        ],
        # Exactly what the live site now returns for both retired datasets.
        "ramp_category_spend_share_quarterly": [],
        "ramp_category_adoption_yoy_comparison": [],
    }

    report = RampPipeline._assert_category_charts_quality([], extracted)
    assert report["ramp_category_adoption_monthly"]["rows"] > 0
    assert report["ramp_category_spend_share_quarterly"]["retired"]


def test_a_live_category_dataset_still_fails_the_gate_when_empty():
    """Retiring two datasets must not disarm the gate for the one that remains."""
    with pytest.raises(ValidationError, match="ramp_category_adoption_monthly"):
        RampPipeline._assert_category_charts_quality(
            [],
            {
                "ramp_category_adoption_monthly": [],
                "ramp_category_spend_share_quarterly": [],
                "ramp_category_adoption_yoy_comparison": [],
            },
        )


def _pepm_record(run_id: str, scraped_at: str, date_month: str, median: float, top1: float) -> GenericRecord:
    return GenericRecord(
        dataset_id="ramp_ai_pepm_spend",
        source_url="https://ramp.com/data/ai-index",
        source_run_id=run_id,
        scraped_at=scraped_at,
        payload={
            "date_month": date_month,
            "median_pepm": median,
            "p90_pepm": 100.0,
            "p99_pepm": 1000.0,
            "p99_winsorized_weighted_pepm": 10.0,
            "raw_weighted_pepm": None,
            "top_10_percent_median_pepm": 200.0,
            "top_1_percent_median_pepm": top1,
            "business_count": None,
            "spend_usd": None,
            "total_fte_denominator": None,
            "is_publishable": None,
        },
    )


def test_pepm_upsert_keeps_latest_print_and_appends_revised_vintages(tmp_path: Path):
    storage = StorageManager(tmp_path)
    first = [
        _pepm_record("run-a", "2026-08-31T00:00:00Z", "2026-07-01", 11.95, 7400.50),
    ]
    current = storage.upsert_dataset("ramp_ai_pepm_spend", first)
    vintages = storage.append_vintages("ramp_ai_pepm_spend", current)
    assert list(current["top_1_percent_median_pepm"]) == [7400.50]
    assert vintages is not None
    assert len(vintages) == 1

    unchanged = storage.upsert_dataset("ramp_ai_pepm_spend", first)
    again = storage.append_vintages("ramp_ai_pepm_spend", unchanged)
    assert len(again) == 1

    revised = [
        _pepm_record("run-b", "2026-09-10T00:00:00Z", "2026-07-01", 11.88, 7975.84),
        _pepm_record("run-b", "2026-09-10T00:00:00Z", "2026-08-01", 12.50, 7205.13),
    ]
    current = storage.upsert_dataset("ramp_ai_pepm_spend", revised)
    vintages = storage.append_vintages("ramp_ai_pepm_spend", current)
    assert set(current["date_month"]) == {"2026-07-01", "2026-08-01"}
    july = current.loc[current["date_month"] == "2026-07-01"].iloc[0]
    assert float(july["top_1_percent_median_pepm"]) == 7975.84
    july_prints = vintages.loc[vintages["date_month"] == "2026-07-01"].sort_values("vintage_scraped_at")
    assert list(july_prints["top_1_percent_median_pepm"].astype(float)) == [7400.50, 7975.84]
    assert len(vintages.loc[vintages["date_month"] == "2026-08-01"]) == 1

def _filter_pepm_record(run_id: str, scraped_at: str, date_month: str, median: float, latest: bool) -> GenericRecord:
    return GenericRecord(
        dataset_id="ramp_ai_filter_pepm",
        source_url="https://ramp.com/data/ai-index",
        source_run_id=run_id,
        scraped_at=scraped_at,
        payload={
            "business_office_state": "ALL",
            "fte_segment": "ALL",
            "naics_sector": "ALL",
            "company_financing_status": "ALL",
            "date_month": date_month,
            "is_latest_complete_month": latest,
            "median_pepm": median,
            "p90_pepm": 100.0,
            "p99_pepm": 1000.0,
            "top_10_percent_median_pepm": 200.0,
            "top_1_percent_median_pepm": 7000.0,
        },
    )


def test_filter_pepm_vintages_ignore_latest_complete_month_flag(tmp_path: Path):
    storage = StorageManager(tmp_path)
    first = [_filter_pepm_record("run-a", "2026-08-31T00:00:00Z", "2026-07-01", 11.95, True)]
    current = storage.upsert_dataset("ramp_ai_filter_pepm", first)
    vintages = storage.append_vintages("ramp_ai_filter_pepm", current)
    assert vintages is not None and len(vintages) == 1

    rolled = [_filter_pepm_record("run-b", "2026-09-10T00:00:00Z", "2026-07-01", 11.95, False)]
    current = storage.upsert_dataset("ramp_ai_filter_pepm", rolled)
    vintages = storage.append_vintages("ramp_ai_filter_pepm", current)
    assert len(vintages) == 1
    assert str(current.iloc[0]["is_latest_complete_month"]).lower() == "false"


# ------------------------------------------------------------------ Tokenomics


def _token_rows(start: str, weeks: int, makers=("anthropic", "openai"), models=1) -> list[dict]:
    """Weekly token rows from ``start`` (a period_start date), seven-day weeks."""
    from datetime import date, timedelta
    first = date.fromisoformat(start)
    rows = []
    for w in range(weeks):
        s, e = first + timedelta(days=7 * w), first + timedelta(days=7 * w + 6)
        for maker in makers:
            for m in range(models):
                for metric, value in (("token_spend", 100.0 + w), ("token_volume", 1e9 + w)):
                    rows.append({"period_grain": "weekly", "period_start": s.isoformat(), "period_end": e.isoformat(),
                                 "metric_key": metric, "dimension_type": "model", "series_key": f"{maker}-m{m}",
                                 "series_label": f"{maker} m{m}", "model_maker": maker, "metric_value": value})
    return rows


def _price_rows(end: str, days: int) -> list[dict]:
    from datetime import date, timedelta
    last = date.fromisoformat(end)
    return [{"usage_date": (last - timedelta(days=d)).isoformat(), "token_type": tt, "model_maker": maker,
             "token_cost_usd_7d": 10.0, "token_count_7d": 1e7}
            for d in range(days) for maker in ("anthropic", "openai") for tt in ("all_tokens", "uncached_input", "output")]


def _token_snapshots(activity: list[dict], prices: list[dict]) -> list[Snapshot]:
    base = "https://ramp.com/data/ai-index/token-data"
    return [Snapshot("ramp_ai_token_activity", f"{base}/tokenVolumes", json.dumps(activity)),
            Snapshot("ramp_ai_token_prices", f"{base}/tokenPrices", json.dumps(prices))]


def _recent_saturday() -> str:
    from datetime import timedelta
    today = datetime.now(timezone.utc).date()
    # The latest complete Saturday-Friday week, a few days back.
    return (today - timedelta(days=(today.weekday() - 5) % 7 + 7)).isoformat()


def test_tokenomics_extracts_chart_data_json_and_passes_the_gate():
    """Since 2026-10-22 the series are JSON endpoints, in Saturday-Friday weeks."""
    from datetime import date, timedelta
    from ramp_data.sources.tokenomics import RampTokenomicsSource
    last_start = date.fromisoformat(_recent_saturday())
    activity = _token_rows((last_start - timedelta(weeks=79)).isoformat(), 80, models=20)
    prices = _price_rows((last_start + timedelta(days=6)).isoformat(), 30)
    extracted = RampTokenomicsSource().extract(_token_snapshots(activity, prices), _context())
    assert len(extracted["ramp_ai_token_activity"]) == len(activity) >= 5000
    assert extracted["ramp_ai_token_activity"][0].payload["period_start"] == activity[0]["period_start"]
    report = RampPipeline._assert_tokenomics_quality([], extracted)
    assert report["ramp_ai_token_activity"]["latest_observation"] == (last_start + timedelta(days=6)).isoformat()


def test_tokenomics_fetches_the_folders_the_page_uses(monkeypatch):
    """Ramp renamed both endpoint folders in December 2026; the old ones 404."""
    from types import SimpleNamespace
    from ramp_data.sources.filter_mode import RampFilterModeSource
    from ramp_data.sources.tokenomics import RampTokenomicsSource
    page = 'self.__next_f.push([1,"{\\"dataVersion\\":\\"v1\\"}"])'
    for source, expected in (
        (RampTokenomicsSource(), {"token-data/tokenVolumes?version=v1", "token-data/tokenPrices?version=v1"}),
        (RampFilterModeSource(), {"filter-mode-data/spendPerEmployee?version=v1"}),
    ):
        monkeypatch.setattr(source, "_get", lambda url: SimpleNamespace(
            text=f"<script>{page}</script>" if url.endswith("/ai-index") else "[]"))
        urls = {s.source_url.removeprefix("https://ramp.com/data/ai-index/") for s in source.fetch_snapshots()}
        assert urls == expected


def test_tokenomics_drops_maker_totals_and_keeps_model_rows():
    from datetime import date, timedelta
    from ramp_data.sources.tokenomics import RampTokenomicsSource
    start = (date.fromisoformat(_recent_saturday()) - timedelta(weeks=39)).isoformat()
    models = _indexed(_token_rows(start, 40, models=40))
    makers = [{**r, "dimension_type": "maker", "series_key": r["model_maker"]}
              for r in _indexed(_token_rows(start, 40))]
    extracted = RampTokenomicsSource().extract(
        _token_snapshots(makers + models, _price_rows(_recent_saturday(), 30)), _context())
    rows = [r.payload for r in extracted["ramp_ai_token_activity"]]
    assert len(rows) == len(models) and {r["dimension_type"] for r in rows} == {"model"}
    RampPipeline._assert_tokenomics_quality([], extracted)


def test_tokenomics_gate_rejects_mixed_week_conventions():
    from datetime import date, timedelta
    from ramp_data.sources.tokenomics import RampTokenomicsSource
    saturday = date.fromisoformat(_recent_saturday())
    activity = _token_rows((saturday - timedelta(weeks=39)).isoformat(), 40, models=40)
    activity += _token_rows((saturday - timedelta(weeks=79, days=5)).isoformat(), 2, models=40)  # Mondays
    prices = _price_rows((saturday + timedelta(days=6)).isoformat(), 30)
    extracted = RampTokenomicsSource().extract(_token_snapshots(activity, prices), _context())
    with pytest.raises(ValidationError, match="more than one weekday"):
        RampPipeline._assert_tokenomics_quality([], extracted)


def test_tokenomics_gate_rejects_a_truncated_activity_feed():
    """The activity table is replaced each run, so a short feed must not pass."""
    from ramp_data.sources.tokenomics import RampTokenomicsSource
    activity = _token_rows(_recent_saturday(), 1)
    extracted = RampTokenomicsSource().extract(_token_snapshots(activity, _price_rows(_recent_saturday(), 30)), _context())
    with pytest.raises(ValidationError, match="ramp_ai_token_activity: only"):
        RampPipeline._assert_tokenomics_quality([], extracted)


def test_token_activity_republish_replaces_current_and_keeps_old_weeks_as_vintages(tmp_path: Path):
    """Ramp re-cut the history from Monday-Sunday to Saturday-Friday weeks.

    The current table must hold one convention (the latest publication); the
    superseded Monday-Sunday prints survive in the vintages twin.
    """
    from ramp_data.sources.tokenomics import RampTokenomicsSource
    storage = StorageManager(tmp_path)
    source = RampTokenomicsSource()

    def write(rows):
        records = source.extract(_token_snapshots(rows, []), _context())["ramp_ai_token_activity"]
        current = storage.upsert_dataset("ramp_ai_token_activity", records)
        storage.append_vintages("ramp_ai_token_activity", current)
        return current

    write(_token_rows("2026-09-07", 4))        # Mondays
    current = write(_token_rows("2026-09-05", 4))  # Saturdays
    starts = {datetime.fromisoformat(d).strftime("%A") for d in current["period_start"]}
    assert starts == {"Saturday"}
    vintages = storage.load_dataset("ramp_ai_token_activity_vintages")
    assert {datetime.fromisoformat(d).strftime("%A") for d in vintages["period_start"]} == {"Monday", "Saturday"}


def test_weekly_chart_does_not_mix_overlapping_reporting_calendars():
    frame = pd.DataFrame([
        {'period_end': '2026-10-18', 'metric_key': 'token_spend', 'metric_value': 10, 'model_maker': 'openai', 'series_key': 'a'},
        {'period_end': '2026-10-23', 'metric_key': 'token_spend', 'metric_value': 15, 'model_maker': 'openai', 'series_key': 'a'},
        {'period_end': '2026-10-09', 'metric_key': 'token_spend', 'metric_value': 12, 'model_maker': 'openai', 'series_key': 'a'},
    ])
    pivot = activity_pivot(frame, 'token_spend', 'By model maker')
    assert list(pivot.index.strftime('%Y-%m-%d')) == ['2026-10-09', '2026-10-16', '2026-10-23']
    assert pd.isna(pivot.iloc[1, 0])
    assert pivot.iloc[-1, 0] == 15


def _published_price_rows(end: str, days: int) -> list[dict]:
    rows = []
    for row in _price_rows(end, days):
        rows.append({"usage_date": row["usage_date"], "token_type": row["token_type"],
                     "series_key": row["model_maker"], "price_per_million": 0.5})
        if row["model_maker"] == "openai":
            rows.append({**rows[-1], "series_key": "blend", "price_per_million": 0.4})
    return rows


def test_tokenomics_migrates_to_direct_prices_and_preserves_legacy_vintages(tmp_path, monkeypatch):
    from datetime import date, timedelta
    from ramp_data.prices import effective_token_prices

    pipeline = RampPipeline(tmp_path)
    start = date.fromisoformat(_recent_saturday())
    activity = _token_rows((start - timedelta(weeks=39)).isoformat(), 40, models=40)
    end = (start + timedelta(days=6)).isoformat()
    prices = _price_rows(end, 30)
    monkeypatch.setattr(pipeline.tokenomics_source, "fetch_snapshots", lambda: _token_snapshots(activity, prices))
    pipeline.run_tokenomics()

    prices = _published_price_rows(end, 30)
    pipeline.run_tokenomics()
    current = pipeline.storage.load_dataset("ramp_ai_token_prices")
    assert set(current["model_maker"]) == {"openai", "anthropic", "blend"}
    assert current[["token_cost_usd_7d", "token_count_7d"]].isna().all().all()
    assert set(current["price_per_million"]) == {0.5, 0.4}
    history = pipeline.storage.load_dataset("ramp_ai_token_prices_vintages")
    assert history["token_count_7d"].notna().sum() == len(_price_rows(end, 30))
    blend = effective_token_prices(current).query('model_maker == "blend"')
    assert set(blend["price_per_million"]) == {0.4}


@pytest.mark.parametrize("bad_dataset", ["ramp_ai_token_prices", "ramp_ai_token_activity"])
def test_tokenomics_updates_healthy_sibling_when_other_feed_fails(tmp_path, monkeypatch, bad_dataset):
    from datetime import date, timedelta

    pipeline = RampPipeline(tmp_path)
    start = date.fromisoformat(_recent_saturday()) - timedelta(weeks=1)
    old_activity = _token_rows((start - timedelta(weeks=39)).isoformat(), 40, models=40)
    old_prices = _price_rows((start + timedelta(days=6)).isoformat(), 30)
    snapshots = _token_snapshots(old_activity, old_prices)
    monkeypatch.setattr(pipeline.tokenomics_source, "fetch_snapshots", lambda: snapshots)
    pipeline.run_tokenomics()
    old_file = pipeline.storage.normalized_root / f"{bad_dataset}.parquet"
    previous = old_file.read_bytes()

    activity = _token_rows((start - timedelta(weeks=39)).isoformat(), 41, models=40)
    prices = _published_price_rows((start + timedelta(days=7)).isoformat(), 30)
    if bad_dataset == "ramp_ai_token_prices":
        prices[0]["series_key"] = []  # malformed dimension must not block valid spend
    else:
        activity[0]["metric_value"] = -1
    snapshots = _token_snapshots(activity, prices)
    with pytest.raises(ValidationError, match=bad_dataset):
        pipeline.run_tokenomics()
    assert old_file.read_bytes() == previous

    manifests = sorted(pipeline.storage.raw_root.glob("*/manifest.json"))
    manifest = next(m for p in manifests if (m := json.loads(p.read_text()))["status"] == "partial")
    assert {row["status"] for row in manifest["datasets"]} == {"ok", "rejected"}
    if bad_dataset == "ramp_ai_token_prices":
        current = pipeline.storage.load_dataset("ramp_ai_token_activity")
        assert current["period_end"].max() == (start + timedelta(days=13)).isoformat()
    else:
        current = pipeline.storage.load_dataset("ramp_ai_token_prices")
        assert current["usage_date"].max() == (start + timedelta(days=7)).isoformat()


def _indexed(rows: list[dict]) -> list[dict]:
    """Ramp's 2026-11-24 republication: each metric rescaled so its largest model-week is 100."""
    peaks = {}
    for row in rows:
        peaks[row["metric_key"]] = max(peaks.get(row["metric_key"], 0.0), row["metric_value"])
    return [{**row, "metric_value": row["metric_value"] / peaks[row["metric_key"]] * 100} for row in rows]


def test_tokenomics_labels_each_metric_with_its_unit_per_capture():
    from datetime import date, timedelta
    from ramp_data.sources.tokenomics import RampTokenomicsSource
    from ramp_data.units import INDEX_UNIT

    start = (date.fromisoformat(_recent_saturday()) - timedelta(weeks=39)).isoformat()
    absolute = _token_rows(start, 40, models=40)
    prices = _price_rows(_recent_saturday(), 30)
    source = RampTokenomicsSource()

    rows = source.extract(_token_snapshots(absolute, prices), _context())["ramp_ai_token_activity"]
    assert {(r.payload["metric_key"], r.payload["value_unit"]) for r in rows} == {
        ("token_spend", "usd"), ("token_volume", "tokens")}

    extracted = source.extract(_token_snapshots(_indexed(absolute), prices), _context())
    assert {r.payload["value_unit"] for r in extracted["ramp_ai_token_activity"]} == {INDEX_UNIT}
    report = RampPipeline._assert_tokenomics_quality([], extracted)
    assert report["ramp_ai_token_activity"]["value_unit_by_metric"] == {
        "token_spend": INDEX_UNIT, "token_volume": INDEX_UNIT}


def test_tokenomics_gate_rejects_an_activity_row_without_a_known_unit():
    from datetime import date, timedelta
    from ramp_data.sources.tokenomics import RampTokenomicsSource

    start = (date.fromisoformat(_recent_saturday()) - timedelta(weeks=39)).isoformat()
    extracted = RampTokenomicsSource().extract(
        _token_snapshots(_token_rows(start, 40, models=40), _price_rows(_recent_saturday(), 30)), _context())
    extracted["ramp_ai_token_activity"][0].payload["value_unit"] = "gbp"
    with pytest.raises(ValidationError, match="no single known value_unit"):
        RampPipeline._assert_tokenomics_quality([], extracted)


def test_switch_to_ramp_index_is_recorded_and_older_prints_keep_their_unit(tmp_path, monkeypatch):
    from datetime import date, timedelta
    from ramp_data.units import INDEX_UNIT, metric_unit, with_value_unit

    pipeline = RampPipeline(tmp_path)
    start = (date.fromisoformat(_recent_saturday()) - timedelta(weeks=39)).isoformat()
    absolute = _token_rows(start, 40, models=40)
    prices = _price_rows(_recent_saturday(), 30)
    feed = {"activity": absolute}
    monkeypatch.setattr(pipeline.tokenomics_source, "fetch_snapshots",
                        lambda: _token_snapshots(feed["activity"], prices))
    pipeline.run_tokenomics()
    # A table written before value_unit existed: drop the column, as on main today.
    path = pipeline.storage.normalized_root / "ramp_ai_token_activity.parquet"
    pd.read_parquet(path).drop(columns="value_unit").to_parquet(path, index=False)

    feed["activity"] = _indexed(absolute)
    pipeline.run_tokenomics()
    current = pipeline.storage.load_dataset("ramp_ai_token_activity")
    assert metric_unit(current, "token_spend") == INDEX_UNIT
    # Run ids in the same second sort by a random suffix, so find the entry rather than the last file.
    entries = [d for p in pipeline.storage.raw_root.glob("*/manifest.json")
               for d in json.loads(p.read_text())["datasets"] if d["dataset_id"] == "ramp_ai_token_activity"]
    changes = [d["unit_change"] for d in entries if "unit_change" in d]
    assert changes == [{"token_spend": f"usd -> {INDEX_UNIT}", "token_volume": f"tokens -> {INDEX_UNIT}"}]

    vintages = with_value_unit(pipeline.storage.load_dataset("ramp_ai_token_activity_vintages"))
    by_capture = vintages.groupby(["vintage_scraped_at", "metric_key"])["value_unit"].agg(set)
    assert sorted(map(tuple, by_capture.tolist())) == sorted(
        [("usd",), ("tokens",), (INDEX_UNIT,), (INDEX_UNIT,)])

    # The same index publication again adds no vintage rows: the unit is not a revision.
    count = len(vintages)
    pipeline.run_tokenomics()
    assert len(pipeline.storage.load_dataset("ramp_ai_token_activity_vintages")) == count
