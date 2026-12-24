"""Offline historical-balance persistence tests (synthetic only)."""

import unittest

from invest.portfolio.accounting import merge_import, new_portfolio


def _batch(total, as_of, currency="USD", import_id="imp1", fetched="2026-12-23T10:00:00+00:00"):
    return {
        "broker": "etoro",
        "accounts": {"E1": {"account_id": "E1", "broker": "etoro", "base_currency": currency}},
        "lots": [],
        "cash_positions": [],
        "pending_orders": [],
        "broker_totals": [],
        "transactions": [],
        "corporate_actions": [],
        "lookthrough_holdings": [],
        "historical_balances": [{"account_id": "E1", "as_of": as_of, "currency": currency, "total_value": total}],
        "import_id": import_id,
        "import_mode": "snapshot",
        "statement_date": as_of,
        "statement_date_source": "explicit",
        "imported_at": fetched,
        "source_sha256": "x" * 64,
        "row_count": 1,
    }


class HB(unittest.TestCase):
    def test_persist_and_idempotent_and_revision(self):
        p = new_portfolio()
        merge_import(p, _batch(100.0, "2026-12-01"))
        self.assertEqual(len(p["historical_balances"]), 1)
        # duplicate batch id -> no change
        merge_import(p, _batch(100.0, "2026-12-01", import_id="imp1"))
        self.assertEqual(len(p["historical_balances"]), 1)
        # new day appended
        merge_import(p, _batch(110.0, "2026-12-02", import_id="imp2", fetched="2026-12-23T11:00:00+00:00"))
        self.assertEqual(len(p["historical_balances"]), 2)
        # correction of an existing day retains revision
        merge_import(p, _batch(105.0, "2026-12-02", import_id="imp3", fetched="2026-12-23T12:00:00+00:00"))
        row = next(r for r in p["historical_balances"] if r["as_of"] == "2026-12-02")
        self.assertEqual(row["total_value"], 105.0)
        self.assertEqual(row["revisions"][0]["total_value"], 110.0)


if __name__ == "__main__":
    unittest.main()
