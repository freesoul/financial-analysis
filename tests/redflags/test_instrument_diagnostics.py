"""7.2E-C3/WP3 tests: instrument-level diagnostic table + root-cause grouping."""
# pylint: disable=missing-class-docstring, missing-function-docstring, import-outside-toplevel, unused-argument

import unittest

from invest.redflags.instrument_diagnostics import build_instrument_diagnostics
from invest.redflags.resolution_outcomes import MISSING_ENTITLEMENT, RESOLVED, ResolutionOutcome


class _FakeResolver:
    def __init__(self, mapping):
        self.mapping = mapping

    def resolve(self, *, key, symbol=None, name=None, isin=None, exchange=None):
        return self.mapping.get(key, ResolutionOutcome(key=key, status=MISSING_ENTITLEMENT, detail="no key"))


def _row(**kw):
    base = {"issuer_id": "X", "symbol": "X", "name": "X", "sector": "Technology", "instrument_type": "STK", "asset_class": "equity", "exchange": "IBIS", "nav": 100.0}
    base.update(kw)
    return base


class DiagnosticsTests(unittest.TestCase):
    def test_resolved_unresolved_and_ineligible_grouped(self):
        rows = [
            _row(issuer_id="NVDA", name="NVIDIA Corporation", exchange="IBIS", nav=200.0),
            _row(issuer_id="MSF", name="MSF", exchange="IBIS", sector="Unknown", nav=100.0),
            _row(issuer_id="XEON", name="XEON", exchange="IBIS", sector="Cash & Money Market", nav=50.0),
        ]
        resolver = _FakeResolver({"NVDA": ResolutionOutcome(key="NVDA", status=RESOLVED, ticker="NVDA", cik="1045810", basis="sec_name_match")})
        diag = build_instrument_diagnostics(rows, resolver=resolver)
        causes = diag["by_root_cause"]
        self.assertEqual(causes.get("resolved"), 1)
        self.assertEqual(causes.get("ineligible"), 1)
        # MSF is on a European venue with unknown sector -> unmapped European venue
        self.assertEqual(causes.get("european_venue_unmapped"), 1)
        # every row has a root cause and pct of eligible nav
        for row in diag["rows"]:
            self.assertIn("root_cause", row)
            self.assertGreaterEqual(row["pct_eligible_nav"], 0.0)

    def test_no_resolver_still_classifies(self):
        rows = [_row(issuer_id="ABEC", name="ABEC", sector="Unknown", exchange="IBIS")]
        diag = build_instrument_diagnostics(rows, resolver=None)
        self.assertEqual(len(diag["rows"]), 1)
        self.assertIsNone(diag["rows"][0]["classified_status"])

    def test_ineligible_excluded_from_eligible_nav(self):
        rows = [_row(issuer_id="A", name="A Inc", nav=100.0), _row(issuer_id="CASHX", name="Cash", sector="Cash & Money Market", nav=900.0)]
        diag = build_instrument_diagnostics(rows, resolver=None)
        self.assertEqual(diag["total_eligible_nav"], 100.0)

    def test_dict_and_object_outcomes(self):
        class _D:
            def resolve(self, *, key, symbol=None, name=None, isin=None, exchange=None):
                return {"status": RESOLVED, "ticker": "ASML", "cik": "937966", "resolved": True}

        diag = build_instrument_diagnostics([_row(issuer_id="ASML", name="ASML Holding NV", exchange="AEB")], resolver=_D())
        self.assertEqual(diag["rows"][0]["resolved_ticker"], "ASML")


if __name__ == "__main__":
    unittest.main()
