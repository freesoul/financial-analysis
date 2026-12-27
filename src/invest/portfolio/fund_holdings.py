"""Milestone 7.2F — free official fund-holdings acquisition for the real portfolio's funds.

The portfolio's 8 funds are all EU UCITS/ETP wrappers. Official fund issuers publish holdings as
downloadable CSV/XLSX behind their fund pages. This module:

* registers each *actually held* fund (issuer, ISIN, product, attempt URLs) — no hardcoded financial
  values, only acquisition metadata;
* fetches and parses CSV (iShares/State Street style) and XLSX (stdlib zip+XML, no extra dependency)
  holdings when the issuer's endpoint is *reachable and permits automated access*;
* writes a ``fund_holdings.json`` in the exact shape ``invest.portfolio.lookthrough.load_provider_holdings``
  consumes, so look-through improves without touching the aggregation logic;
* distinguishes underlying economic exposure from swap collateral / legal holdings (marked on the
  entry) and records publication/effective dates;
* where an issuer bot-gates the download (many EU UCITS sites), records ``holdings_unavailable``
  with the reason — the curated top-holdings snapshot remains the explicit partial fallback. Nothing
  is fabricated, and fund NAV is never double-counted (weights are share-of-fund, residual disclosed).

Physical precious-metal products (WGLD, IGLD) and overnight/money-market instruments (XEON, CEMF,
OM3G) are non-equity exposures: their "holdings" are metal backing / cash & very-short bonds with
counterparty and custodian disclosures, not equity issuers.
"""
# pylint: disable=missing-function-docstring, too-many-arguments, too-many-locals, too-many-branches, line-too-long, import-outside-toplevel

from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree

# Fund registry for the actually held funds (acquisition metadata only, no financial values).
HELD_FUNDS = {
    "OM3G": {"name": "iShares $ Ultrashort Bond UCITS ETF", "issuer": "iShares/BlackRock", "isin": "IE00BGCSB447", "kind": "bond_short_duration", "product_id": "297891"},
    "XEON": {"name": "Xtrackers EUR Overnight Rate Swap UCITS ETF 1C", "issuer": "Xtrackers/DWS", "isin": "LU0290358497", "kind": "money_market_swap", "product_id": None},
    "EXUS": {"name": "Xtrackers MSCI World ex USA UCITS ETF 1C", "issuer": "Xtrackers/DWS", "isin": "IE0006WW1TQ4", "kind": "equity", "product_id": None},
    "SPYL": {"name": "SPDR S&P 500 UCITS ETF Acc", "issuer": "State Street SPDR", "isin": "IE000XZSV718", "kind": "equity", "product_id": None},
    "CBUF": {"name": "iShares MSCI World Health Care Sector ESG UCITS ETF", "issuer": "iShares/BlackRock", "isin": "IE00BJ5JNZ06", "kind": "equity", "product_id": None},
    "CEMF": {"name": "iShares $ Treasury Bond 7-10yr UCITS ETF", "issuer": "iShares/BlackRock", "isin": "IE00B1FZS798", "kind": "bond_treasury", "product_id": None},
    "WGLD": {"name": "WisdomTree Core Physical Gold", "issuer": "WisdomTree", "isin": "JE00BN2CJ301", "kind": "metal_gold", "product_id": None},
    "IGLD": {"name": "iShares Physical Gold EUR Hedged ETC", "issuer": "iShares/BlackRock", "isin": "IE00B4ND3602", "kind": "metal_gold", "product_id": None},
}

NON_EQUITY_KINDS = {"bond_short_duration", "bond_treasury", "money_market_swap", "metal_gold"}


def _clean_number(value: str | None) -> float | None:
    if value is None:
        return None
    text = str(value).strip().replace("%", "").replace(",", "").replace(" ", "")
    if text in ("", "-"):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _normalise_weight(value: float | None) -> float | None:
    if value is None:
        return None
    # Providers publish percent (e.g. 7.31) or fraction (0.0731). Heuristic: >1 => percent.
    return round(value / 100.0, 8) if value > 1.0 else round(value, 8)


def _header_column(header: list[str], *names: str) -> int | None:
    for name in names:
        if name in header:
            return header.index(name)
    return None


def parse_ishares_csv(text: str) -> dict:
    """Parse an iShares/State Street holdings CSV into ``{holdings, as_of, source}``.

    iShares CSVs carry a few preamble lines then a header row with ``Ticker``/``Name``/``Weight (%)``
    (and often ``ISIN``/``Sector``/``Country``/``Market Value``). Pure row parsing; no network.
    """
    rows = list(csv.reader(io.StringIO(text)))
    header_index = None
    header = None
    for index, row in enumerate(rows):
        lowered = [cell.strip().lower() for cell in row]
        if any(cell in ("weight (%)", "weight", "market weight", "market value") for cell in lowered) and any(cell in ("ticker", "name", "isin", "holding name") for cell in lowered):
            header_index = index
            header = lowered
            break
    if header_index is None or header is None:
        return {"holdings": [], "as_of": None, "source": "ishares_csv", "parse": "no_header"}

    c_ticker, c_name, c_isin = _header_column(header, "ticker"), _header_column(header, "name", "holding name"), _header_column(header, "isin")
    c_weight = _header_column(header, "market weight", "weight (%)", "weight")
    c_country, c_sector = _header_column(header, "country"), _header_column(header, "sector")
    as_of = None
    for row in rows[:header_index]:
        joined = " ".join(row)
        match = re.search(r"(as of|eff(ective)? date)[^0-9]*(\d{4}-\d{2}-\d{2}|\d{1,2}/[A-Za-z]{3}/\d{2,4}|\d{2}[/-]\d{2}[/-]\d{2,4}|[A-Z][a-z]{2} \d{1,2}, \d{4})", joined, re.IGNORECASE)
        if match:
            as_of = match.group(3)
            break
    holdings = []
    for row in rows[header_index + 1 :]:
        if not row or all(not cell.strip() for cell in row):
            continue
        ticker = row[c_ticker].strip() if c_ticker is not None and c_ticker < len(row) else ""
        name = row[c_name].strip() if c_name is not None and c_name < len(row) else ""
        weight = _normalise_weight(_clean_number(row[c_weight])) if c_weight is not None and c_weight < len(row) else None
        isin = row[c_isin].strip() if c_isin is not None and c_isin < len(row) else None
        if not name and not ticker:
            continue
        # Skip cash/futures pseudo-rows that iShares appends (no weight or named CASH).
        if (name or "").upper() in ("CASH", "NET OTHER ASSETS") or weight is None:
            continue
        entry = {"ticker": ticker or None, "name": name, "weight": weight}
        if isin:
            entry["isin"] = isin
        if c_country is not None and c_country < len(row) and row[c_country].strip():
            entry["country"] = row[c_country].strip()
        if c_sector is not None and c_sector < len(row) and row[c_sector].strip():
            entry["sector"] = row[c_sector].strip()
        holdings.append(entry)
    return {"holdings": holdings, "as_of": as_of, "source": "ishares_csv"}


def parse_xlsx_holdings(data: bytes) -> dict:
    """Parse a flat XLSX holdings sheet using only the standard library (zip + XML).

    Handles the common State Street/SPDR layout: a few preamble rows (with an as-of date) then a
    header row containing Name/Ticker/Weight. Shared strings and inline strings are both supported.
    """
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return {"holdings": [], "as_of": None, "source": "xlsx", "parse": "bad_zip"}
    shared: list[str] = []
    if "xl/sharedStrings.xml" in archive.namelist():
        root = ElementTree.fromstring(archive.read("xl/sharedStrings.xml"))
        ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
        for si in root.findall(f"{ns}si"):
            shared.append("".join(node.text or "" for node in si.iter(f"{ns}t")))
    sheet_name = next((n for n in archive.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")), None)
    if sheet_name is None:
        return {"holdings": [], "as_of": None, "source": "xlsx", "parse": "no_sheet"}
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    root = ElementTree.fromstring(archive.read(sheet_name))
    grid: list[list[str]] = []
    for row in root.iter(f"{ns}row"):
        values: dict[int, str] = {}
        for cell in row.findall(f"{ns}c"):
            ref = cell.get("r") or ""
            col_letters = re.match(r"([A-Z]+)", ref)
            col_index = _column_index(col_letters.group(1)) if col_letters else 0
            cell_type = cell.get("t")
            value_node = cell.find(f"{ns}v")
            text = value_node.text if value_node is not None and value_node.text is not None else ""
            if cell_type == "s" and text:
                text = shared[int(text)] if int(text) < len(shared) else ""
            elif cell_type == "inlineStr":
                is_node = cell.find(f"{ns}is")
                text = "".join(node.text or "" for node in is_node.iter(f"{ns}t")) if is_node is not None else ""
            values[col_index] = text
        if values:
            width = max(values) + 1
            grid.append([values.get(i, "") for i in range(width)])
    return _grid_to_holdings(grid, "xlsx")


def _column_index(letters: str) -> int:
    index = 0
    for char in letters:
        index = index * 26 + (ord(char) - 64)
    return index - 1


def _grid_to_holdings(grid: list[list[str]], source: str) -> dict:
    header_index = None
    header = None
    for index, row in enumerate(grid):
        lowered = [cell.strip().lower() for cell in row]
        if any(cell in ("weight", "weight (%)", "market weight", "market value") for cell in lowered) and any(cell in ("name", "ticker", "holding name", "security") for cell in lowered):
            header_index = index
            header = lowered
            break
    if header_index is None or header is None:
        return {"holdings": [], "as_of": None, "source": source, "parse": "no_header"}

    c_name, c_ticker = _header_column(header, "name", "holding name", "security"), _header_column(header, "ticker")
    c_weight = _header_column(header, "market weight", "weight", "weight (%)", "market value (%)")
    holdings = []
    for row in grid[header_index + 1 :]:
        name = row[c_name].strip() if c_name is not None and c_name < len(row) else ""
        ticker = row[c_ticker].strip() if c_ticker is not None and c_ticker < len(row) else ""
        weight = _normalise_weight(_clean_number(row[c_weight])) if c_weight is not None and c_weight < len(row) else None
        if (not name and not ticker) or weight is None:
            continue
        holdings.append({"ticker": ticker or None, "name": name, "weight": weight})
    return {"holdings": holdings, "as_of": None, "source": source}


def _mark_swap_or_metal(entry: dict, kind: str) -> dict:
    """Annotate economic-vs-legal exposure for non-equity funds."""
    if kind == "metal_gold":
        entry["exposure_kind"] = "physical_metal_backing"
        entry["note"] = "Backed by allocated physical gold; issuer/custodian exposure, not an equity issuer."
    elif kind in ("money_market_swap", "bond_short_duration"):
        entry["exposure_kind"] = "cash_and_swap_counterparty"
        entry["note"] = "Overnight/ultrashort exposure via cash and swap counterparties; not a single equity issuer."
    return entry


def resolve_fund_holdings_document(fund_ticker: str, *, http, as_of=None) -> dict:
    """Attempt to fetch official holdings for one held fund; return a fund_holdings.json entry.

    Tries the issuer's documented holdings endpoint. On any block/parse failure returns a record with
    ``holdings: []`` and a ``status`` reason so the look-through keeps its disclosed partial fallback.
    """
    ticker = fund_ticker.split(".")[0].upper()
    meta = HELD_FUNDS.get(ticker)
    if meta is None:
        return {"status": "unknown_fund", "holdings": []}
    kind = meta.get("kind")
    result = {"ticker": ticker, "fund_name": meta["name"], "issuer": meta["issuer"], "isin": meta.get("isin"), "kind": kind, "holdings": [], "status": "unavailable"}
    # Attempt iShares CSV when a product id is known and the issuer is iShares.
    attempts = _issuer_attempt_urls(meta)
    for url, parser in attempts:
        try:
            response = http.get(url, headers={"Accept": "text/csv,application/vnd.ms-excel,*/*", "User-Agent": "Mozilla/5.0"})
        except Exception as exc:  # pylint: disable=broad-except
            result["status"] = f"fetch_error:{type(exc).__name__}"
            continue
        if response.status != 200:
            result["status"] = f"http_{response.status}"
            continue
        content_type = (response.headers or {}).get("Content-Type", "") if hasattr(response, "headers") else ""
        body = response.body or b""
        if isinstance(body, str):
            body = body.encode()
        if "html" in content_type.lower() or body[:15].lower().lstrip().startswith((b"<!doctype", b"<html")):
            result["status"] = "bot_gated_html"
            continue
        parsed = parser(body.decode("utf-8", "replace")) if parser is parse_ishares_csv else parser(body)
        holdings = parsed.get("holdings") or []
        if holdings:
            if kind in NON_EQUITY_KINDS:
                holdings = [_mark_swap_or_metal(h, kind) for h in holdings]
            result.update({"holdings": holdings, "as_of": parsed.get("as_of") or as_of, "source": parsed.get("source"), "status": "ok", "is_top_holdings_only": False})
            result["effective_date"] = parsed.get("as_of")
            return result
        result["status"] = parsed.get("parse", "empty")
    return result


def _issuer_attempt_urls(meta: dict) -> list:
    """Documented holdings-download endpoints to try for a fund (issuer-specific)."""
    issuer = (meta.get("issuer") or "").lower()
    attempts = []
    product_id = meta.get("product_id")
    if "ishares" in issuer and product_id:
        base = f"https://www.ishares.com/uk/individual/en/products/{product_id}"
        attempts.append((f"{base}/latest-holdings.csv", parse_ishares_csv))
    return attempts


def acquire_fund_holdings(*, funds: list[dict], http, as_of=None, cache_dir: Path | None = None) -> dict:
    """Acquire holdings for all held funds and persist them to ``fund_holdings.json``.

    ``funds`` is a list of ``{ticker, ...}`` (fund positions). Writes the provider cache file that
    ``lookthrough.load_provider_holdings`` reads; funds that cannot be fetched are recorded with a
    status and left for the curated partial fallback. Never fabricates holdings.
    """
    entries: dict[str, dict] = {}
    summary = {"funds": 0, "fetched": 0, "unavailable": 0, "statuses": {}}
    for fund in funds:
        ticker = str(fund.get("ticker") or "").split(".")[0].upper()
        if not ticker:
            continue
        summary["funds"] += 1
        entry = resolve_fund_holdings_document(ticker, http=http, as_of=as_of)
        entries[ticker] = entry
        status = entry.get("status")
        summary["statuses"][status] = summary["statuses"].get(status, 0) + 1
        if entry.get("holdings"):
            summary["fetched"] += 1
        else:
            summary["unavailable"] += 1
    if cache_dir is not None:
        target = Path(cache_dir) / "fund_holdings.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        existing = {}
        if target.is_file():
            try:
                existing = json.loads(target.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                existing = {}
        # Keep previously fetched entries; overwrite with fresh successful ones.
        for ticker, entry in entries.items():
            if entry.get("holdings"):
                existing[ticker] = entry
        target.write_text(json.dumps(existing, indent=2, ensure_ascii=False), encoding="utf-8")
    return {"entries": entries, "summary": summary}


__all__ = [
    "HELD_FUNDS",
    "NON_EQUITY_KINDS",
    "acquire_fund_holdings",
    "parse_ishares_csv",
    "parse_xlsx_holdings",
    "resolve_fund_holdings_document",
]
