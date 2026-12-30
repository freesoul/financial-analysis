import re
import unittest

from invest.portfolio.investor_visuals import INVESTOR_STYLE, render_investor_exposure


def _position(symbol, amount, *, direction=None, status="qualitative_unresolved"):
    return {"symbol": symbol, "allocated_exposure_base": amount, "direction": direction, "sensitivity_status": status}


def _integrated(rows, nav=100000.0):
    return {"executive_summary": {"nav": nav}, "economic_exposure": {"factors": {"factor_exposure_rows": rows}}}


def _row(factor_id, share, positions, *, label=None, unresolved=True, amount=None):
    return {
        "factor_id": factor_id,
        "label": label or factor_id.title(),
        "allocated_exposure_base": share * 100000.0 if amount is None else amount,
        "allocated_exposure_pct_nav": share,
        "unresolved_risk": unresolved,
        "positions": positions,
    }


class InvestorExposureTests(unittest.TestCase):
    def test_ranked_rows_with_top_contributors_and_no_line_graphics(self):
        rows = [
            _row("inflation", 0.05, [_position("GLD", 5000.0)]),
            _row(
                "consumer_demand",
                0.40,
                [_position("AAA", 20000.0), _position("BBB", 10000.0), _position("AAA", 2000.0), _position("CCC", 5000.0), _position("DDD", 3000.0)],
            ),
        ]
        out = render_investor_exposure(_integrated(rows), "EUR")
        names = re.findall(r'<span class="ix-name"[^>]*>([^<]+)</span>', out)
        self.assertEqual(names, ["Consumer_Demand", "Inflation"])
        self.assertIn("<b>AAA</b> 22.0%", out)  # repeated symbol records are aggregated
        self.assertIn("22,000 EUR", out)
        self.assertIn("+1 more", out)  # DDD beyond the top three contributors
        self.assertIn("40.0%</strong> of NAV", out)
        self.assertNotIn("<svg", out)
        self.assertNotIn("<line", out)

    def test_unknown_signs_are_labelled_not_inferred(self):
        out = render_investor_exposure(_integrated([_row("rates", 0.3, [_position("XEON", 30000.0)])]), "EUR")
        self.assertIn("Sign not established", out)
        self.assertIn("not whether it gains or loses", out)
        self.assertNotIn("Positive financial-line sensitivity", out)
        self.assertNotIn("Negative financial-line sensitivity", out)

    def test_mixed_and_partial_signs_and_evidence_mix(self):
        rows = [
            _row(
                "rates",
                0.3,
                [
                    _position("XEON", 20000.0, direction=-1, status="verified_quantitative"),
                    _position("CASH", 10000.0, direction=1, status="assumption_based"),
                ],
                unresolved=False,
            ),
            _row("energy", 0.1, [_position("OIL", 5000.0, direction="positive"), _position("GAS", 5000.0)]),
        ]
        out = render_investor_exposure(_integrated(rows), "EUR")
        self.assertIn("± Mixed financial-line signs", out)
        self.assertIn("67% verified · 33% assumption-based", out)
        self.assertIn("↑ Positive financial-line sensitivity · 50% unsigned", out)
        self.assertIn("1 channel(s) include holdings whose sensitivity sign is not established", out)

    def test_missing_amounts_and_shares_are_reported_honestly(self):
        rows = [
            _row("crypto", 0.12, [_position("BTC", 9000.0), _position("ETH", None)], label="dynamic:crypto"),
            {"factor_id": "fx", "label": "Foreign exchange", "positions": [_position("USD", None)]},
        ]
        out = render_investor_exposure(_integrated(rows, nav=None), "EUR")
        self.assertIn(">Crypto<", out)
        self.assertIn(">dynamic<", out)
        self.assertIn("amount n/a", out)
        self.assertIn("share n/a", out)
        self.assertIn("ix-sx", out)  # unattributed remainder is hatched, not hidden
        self.assertIn("2 contributor record(s) carry no allocated amount", out)
        self.assertNotIn("ix-mix-bar", out)  # no partition strip when a share is missing

    def test_partition_strip_only_when_shares_fit_within_nav(self):
        fits = render_investor_exposure(_integrated([_row("a", 0.6, [_position("X", 60000.0)]), _row("b", 0.3, [_position("Y", 30000.0)])]), "EUR")
        self.assertIn("ix-mix-bar", fits)
        self.assertIn("90.0% of NAV allocated to channels · 10.0% not allocated", fits)
        overlapping = render_investor_exposure(_integrated([_row("a", 0.8, [_position("X", 80000.0)]), _row("b", 0.5, [_position("Y", 50000.0)])]), "EUR")
        self.assertNotIn("ix-mix-bar", overlapping)

    def test_mapping_rows_truncation_and_escaping(self):
        rows = {f"f{index:02d}": _row(f"f{index:02d}", 0.01 * (index + 1), [_position("S<1>", 100.0)]) for index in range(12)}
        rows["f11"]["label"] = '<script>alert("x")</script>'
        out = render_investor_exposure(_integrated(rows), "EUR")
        self.assertEqual(out.count('<li class="ix-row"'), 10)
        self.assertIn("Showing the top 10 of 12 channels", out)
        self.assertIn("other channels", out.lower())
        self.assertNotIn("<script>", out)
        self.assertIn("&lt;script&gt;", out)
        self.assertNotIn("S<1>", out)
        self.assertIn("S&lt;1&gt;", out)

    def test_empty_or_malformed_input_renders_nothing(self):
        self.assertEqual(render_investor_exposure({}, "EUR"), "")
        self.assertEqual(render_investor_exposure({"economic_exposure": {"factors": {"factor_exposure_rows": "bad"}}}, None), "")
        self.assertEqual(render_investor_exposure(_integrated([{"label": "no id"}]), "EUR"), "")

    def test_style_covers_figure_tables_and_accessibility(self):
        for selector in (".ix-exposure", "td.num", "table.holdings-table", "table.weights-table", ".primary-cell", "prefers-reduced-motion", "@media print"):
            self.assertIn(selector, INVESTOR_STYLE)


if __name__ == "__main__":
    unittest.main()
