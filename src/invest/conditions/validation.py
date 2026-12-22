"""Point-in-time validation for macro vintages and market closes."""

from datetime import UTC, datetime, timedelta

from ..artifacts import iso_utc
from .series import rows_available_as_of


def _vintage_available_at(vintage_date: str) -> datetime:
    parsed = datetime.fromisoformat(vintage_date).date()
    return datetime.combine(parsed + timedelta(days=1), datetime.min.time(), tzinfo=UTC)


def select_vintage_observation(
    vintages_doc: dict,
    series_id: str,
    observation_date: str,
    as_of: datetime,
) -> dict | None:
    """Select the latest ALFRED vintage available at a cutoff for one observation."""
    series = vintages_doc.get("series", {}).get(series_id)
    if not series:
        return None
    eligible = []
    for vintage in series.get("vintages", []):
        available_at = _vintage_available_at(vintage["vintage_date"])
        if available_at > as_of.astimezone(UTC):
            continue
        for observation in vintage.get("observations", []):
            if observation["date"] == observation_date:
                eligible.append(
                    {
                        "vintage_date": vintage["vintage_date"],
                        "available_at": iso_utc(available_at),
                        "value": observation["value"],
                        "source": vintage.get("source", {}),
                    }
                )
    if not eligible:
        return None
    return max(eligible, key=lambda item: (item["vintage_date"], item["available_at"]))


def build_point_in_time_checks(
    vintages_doc: dict,
    cboe_doc: dict,
    as_of: datetime,
) -> dict:
    """Demonstrate macro revision vintages, publication dates and market-close cuts."""
    observation_date = "2026-09-01"
    cutoffs = [
        datetime(2026, 10, 4, 0, 0, tzinfo=UTC),
        datetime(2026, 11, 8, 0, 0, tzinfo=UTC),
        datetime(2026, 12, 10, 0, 0, tzinfo=UTC),
    ]
    vintage_checks = []
    for cutoff in cutoffs:
        selected = select_vintage_observation(vintages_doc, "PAYEMS", observation_date, cutoff)
        vintage_checks.append(
            {
                "cutoff": iso_utc(cutoff),
                "selected": selected,
                "includes_revised_value": selected is not None and selected.get("vintage_date") != "2026-10-02",
            }
        )
    no_data_cutoff = datetime(2026, 9, 10, 0, 0, tzinfo=UTC)
    market_rows = cboe_doc.get("rows", [])
    before_close = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
    after_close = datetime(2026, 12, 22, 10, 35, tzinfo=UTC)
    before_rows = rows_available_as_of(market_rows, before_close, date_field="date")
    after_rows = rows_available_as_of(market_rows, after_close, date_field="date")
    return {
        "as_of": iso_utc(as_of),
        "macro_vintage_series": "PAYEMS",
        "macro_observation_date": observation_date,
        "macro_availability_rule": (
            "ALFRED vintage date is date-only; conservative availability is deferred to next UTC day 00:00"
        ),
        "macro_revision_checks": vintage_checks,
        "macro_not_yet_published_check": {
            "cutoff": iso_utc(no_data_cutoff),
            "selected": select_vintage_observation(vintages_doc, "PAYEMS", observation_date, no_data_cutoff),
        },
        "market_close_checks": {
            "before_close_cutoff": iso_utc(before_close),
            "before_close_latest_observation": before_rows[-1]["date"] if before_rows else None,
            "after_close_cutoff": iso_utc(after_close),
            "after_close_latest_observation": after_rows[-1]["date"] if after_rows else None,
            "market_close_availability_rule": ("daily close dated D becomes available at D+1 00:00 UTC conservatively"),
        },
        "verified": {
            "revisions_differ_across_vintages": len(
                {item["selected"]["value"] for item in vintage_checks if item["selected"] is not None}
            )
            > 1,
            "future_observation_not_visible": select_vintage_observation(
                vintages_doc, "PAYEMS", observation_date, no_data_cutoff
            )
            is None,
            "market_close_not_visible_before_next_utc_day": (
                before_rows[-1]["date"] != after_rows[-1]["date"] if before_rows and after_rows else False
            ),
        },
    }
