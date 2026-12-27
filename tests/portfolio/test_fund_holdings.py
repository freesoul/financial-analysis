"""Milestone 7.2F — free fund-holdings parsers and acquisition (deterministic)."""

import io
import unittest
import zipfile
from typing import ClassVar
from xml.sax.saxutils import escape

from invest.portfolio.fund_holdings import (
    HELD_FUNDS,
    _grid_to_holdings,
    parse_ishares_csv,
    parse_xlsx_holdings,
    resolve_fund_holdings_document,
)

_ISHARES_CSV = """Fund Holdings as of,28/Nov/2026
Ticker,Name,Weight (%),Price,Sector,Country,ISIN
NVDA,NVIDIA Corp,7.31,120.5,Technology,United States,US67066G1040
AAPL,Apple Inc,6.90,210.1,Technology,United States,US0378331005
CASH,Net Other Assets,0.0,,,,
"""


def _make_xlsx(rows):
    """Build a minimal valid XLSX (inline strings) for a single flat sheet."""

    def cell(col, row, text):
        return f'<c r="{col}{row}" t="inlineStr"><is><t>{escape(str(text))}</t></is></c>'

    sheet_rows = []
    for r, row in enumerate(rows, start=1):
        cols = "ABCDEFG"
        cells = "".join(cell(cols[c], r, str(val)) for c, val in enumerate(row))
        sheet_rows.append(f'<row r="{r}">{cells}</row>')
    sheet_xml = f'<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>{"".join(sheet_rows)}</sheetData></worksheet>'
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return buffer.getvalue()


class ISharesCsvTests(unittest.TestCase):
    def test_parses_holdings_and_skips_cash(self):
        result = parse_ishares_csv(_ISHARES_CSV)
        tickers = [h["ticker"] for h in result["holdings"]]
        self.assertEqual(tickers, ["NVDA", "AAPL"])
        self.assertAlmostEqual(result["holdings"][0]["weight"], 0.0731, places=6)
        self.assertEqual(result["holdings"][0]["isin"], "US67066G1040")
        self.assertEqual(result["as_of"], "28/Nov/2026")
        # A CSV without the holdings header is reported, not silently parsed.
        self.assertEqual(parse_ishares_csv("just,some,text\n1,2,3")["parse"], "no_header")


class XlsxTests(unittest.TestCase):
    def test_parses_flat_sheet_holdings(self):
        rows = [
            ["SPDR S&P 500 UCITS ETF", "", ""],
            ["Name", "Ticker", "Weight"],
            ["Apple Inc", "AAPL", "6.9"],
            ["Microsoft Corp", "MSFT", "6.4"],
        ]
        parsed = parse_xlsx_holdings(_make_xlsx(rows))
        self.assertEqual([h["ticker"] for h in parsed["holdings"]], ["AAPL", "MSFT"])
        self.assertAlmostEqual(parsed["holdings"][0]["weight"], 0.069, places=6)
        # Non-zip input is reported as a parse problem, not raised.
        self.assertEqual(parse_xlsx_holdings(b"not a zip")["parse"], "bad_zip")


class GridTests(unittest.TestCase):
    def test_weight_fraction_passthrough(self):
        parsed = _grid_to_holdings([["Name", "Weight"], ["X SA", "0.032"]], "xlsx")
        self.assertAlmostEqual(parsed["holdings"][0]["weight"], 0.032, places=6)


class _HtmlTransport:
    def get(self, url, headers=None):
        class _R:
            status = 200
            headers: ClassVar[dict] = {"Content-Type": "text/html"}
            url = "x"
            body = b"<!doctype html><html>app shell</html>"

        return _R()


class AcquisitionStatusTests(unittest.TestCase):
    def test_bot_gated_html_reports_unavailable(self):
        # OM3G is a registered held fund, so resolution proceeds to acquisition
        # and reports the bot-gated HTML instead of fabricating holdings.
        self.assertIn("OM3G", HELD_FUNDS)
        result = resolve_fund_holdings_document("OM3G", http=_HtmlTransport())
        self.assertEqual(result["status"], "bot_gated_html")
        self.assertEqual(result["holdings"], [])


if __name__ == "__main__":
    unittest.main()
