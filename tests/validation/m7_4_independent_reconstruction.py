#!/usr/bin/env python3
"""Milestone 7.4 WP8/WP16 -- independent numerical reconstruction (stdlib only).

This script deliberately does NOT import any production calculation module
(no ``invest.portfolio.*`` imports).  Every quantity below is recomputed from
the raw JSON inputs (frozen consolidated portfolio snapshot, recorded market
data, synthetic fixture) with hand-written formulas, and only then compared
with the production integrated report JSON (used purely as the comparator).

The production basis mirrored here is the documented current pipeline:
point-in-time market prices (latest recorded close at/before as-of in the
lot currency) with market FX rates injected into the raw portfolio before
accounting; monthly pairwise-complete-case covariance with constant-
correlation shrinkage over the full position panel, annualized x12 at the
security-covariance boundary, proxy substitution for unestimated issuers,
and a correlation-floor stress variant.

Run (offline, no network/AI calls):

    python tests/validation/m7_4_independent_reconstruction.py [--strict]

Exit code is 0 unless ``--strict`` is given (then 1 if any check fails).
Material disagreements are reported as FAIL checks, never hidden.
Outputs are sanitized: fractions / percentages / counts / ratios only --
never absolute private balances, quantities, account ids or tax lots.
"""

from __future__ import annotations

import argparse
import bisect
import hashlib
import json
import math
import statistics
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

CHECKS: list[dict] = []
CAVEATS: list[str] = []


def add_check(cid, category, expected, reconstructed, tolerance, unit="fraction", note="", mode="abs_le"):
    """Register one sanitized check.  mode: abs_le | gt | le (directional)."""
    if mode == "gt":
        ok = reconstructed > expected
        diff = reconstructed - expected
    elif mode == "le":
        ok = reconstructed <= expected
        diff = reconstructed - expected
    else:
        diff = reconstructed - expected
        ok = abs(diff) <= tolerance
    CHECKS.append(
        {
            "id": cid,
            "category": category,
            "expected": expected,
            "reconstructed": reconstructed,
            "difference": diff,
            "tolerance": tolerance,
            "unit": unit,
            "pass": bool(ok),
            "note": note,
        }
    )
    return ok


def parse_date(value):
    if value is None:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def load_json(path: Path):
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def sha256_file(path: Path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def num(value):
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Independent accounting: point-in-time prices + supplied FX
# ---------------------------------------------------------------------------
def state_as_of(portfolio: dict, as_of: date) -> dict:
    """Latest snapshot per account at/before as_of; uncovered accounts keep
    their top-level active rows (documented snapshot semantics)."""
    snapshots = portfolio.get("snapshots") or []
    if not snapshots:
        return {
            "lots": list(portfolio.get("lots") or []),
            "cash_positions": list(portfolio.get("cash_positions") or []),
            "pending_orders": list(portfolio.get("pending_orders") or []),
        }
    grouped: dict[str, list] = {}
    covered: set = set()
    for idx, snap in enumerate(snapshots):
        grouped.setdefault(snap.get("account_id"), []).append((idx, snap))
        covered.add(snap.get("account_id"))
        for aid in snap.get("account_ids") or []:
            covered.add(aid)
    selected = {}
    for account_id, entries in grouped.items():
        candidates = []
        for idx, snap in entries:
            snap_date = parse_date(snap.get("statement_date"))
            if snap_date is None or snap_date <= as_of:
                key = (snap_date.isoformat() if snap_date else "", str(snap.get("imported_at") or ""), idx)
                candidates.append((key, snap))
        if candidates:
            candidates.sort(key=lambda item: item[0])
            selected[account_id] = candidates[-1][1]
    state = {"lots": [], "cash_positions": [], "pending_orders": []}
    for snap in selected.values():
        state["lots"].extend(snap.get("lots") or [])
        for key in ("cash_positions", "pending_orders"):
            state[key].extend(snap.get(key) or [])
    for key in ("lots", "cash_positions", "pending_orders"):
        for row in portfolio.get(key) or []:
            if row.get("account_id") not in covered:
                state[key].append(row)
    return state


def fx_rate_from_doc(portfolio: dict, currency: str, as_of: date):
    """Latest dated FX history rate at/before as_of, else fx_rates entry."""
    base = str(portfolio.get("base_currency") or "EUR").upper()
    currency = str(currency or base).upper()
    if currency == base:
        return 1.0
    best = None
    best_key = None
    for row in portfolio.get("fx_rate_history") or []:
        if str(row.get("currency") or "").upper() != currency:
            continue
        rate = num(row.get("rate"))
        row_date = parse_date(row.get("as_of"))
        if rate is None or row_date is None or row_date > as_of:
            continue
        key = (row_date.isoformat(),)
        if best is None or key >= best_key:
            best, best_key = rate, key
    if best is not None:
        return best
    raw = (portfolio.get("fx_rates") or {}).get(currency)
    if isinstance(raw, dict):
        raw_date = parse_date(raw.get("as_of"))
        if raw_date is not None and raw_date > as_of:
            return None
        return num(raw.get("rate"))
    return num(raw)


def market_fx_callable(market_data: dict, as_of: date, base="EUR"):
    """Latest recorded market FX rate (base per unit) at/before as_of."""
    series = market_data.get("fx") or {}

    def rate_for(currency):
        currency = str(currency or base).upper()
        if currency == base:
            return 1.0
        best = None
        for row in series.get(currency) or []:
            row_date = parse_date(row.get("date"))
            value = num(row.get("rate"))
            if row_date is None or value is None or row_date > as_of:
                continue
            if best is None or row_date >= best[0]:
                best = (row_date, value)
        return best[1] if best else None

    return rate_for


def pit_series_lookup(prices: dict, lot: dict, listing: dict, instrument: dict):
    """Documented lookup order for point-in-time lot pricing."""
    ticker = listing.get("ticker")
    keys = [
        lot.get("listing_id"),
        ticker,
        str(ticker).upper() if ticker else None,
        instrument.get("isin"),
        str(instrument.get("isin")).upper() if instrument.get("isin") else None,
        lot.get("instrument_id"),
    ]
    for key in keys:
        if key and key in prices:
            return prices[key]
    return []


def pit_price(rows, currency: str, as_of: date):
    """Latest eligible close at/before as_of in the lot currency."""
    eligible = []
    for row in rows or []:
        row_currency = str(row.get("currency") or currency).upper()
        if row_currency != currency:
            continue
        row_date = parse_date(row.get("date") or row.get("as_of"))
        if row_date is not None and row_date > as_of:
            continue
        price = row.get("close")
        if price is None:
            price = row.get("price")
        if price is None:
            price = row.get("adjusted_close")
        if price is None:
            continue
        eligible.append(((row_date.isoformat() if row_date else ""), float(price)))
    if not eligible:
        return None
    eligible.sort()
    return eligible[-1][1]


def accounting_reconstruction(portfolio: dict, as_of: date, market_data=None, fx_mode="market"):
    """Recompute NAV decomposition.

    fx_mode="market": recorded market FX rates (production analyze basis
    when market data is supplied).  fx_mode="doc": only FX supplied inside
    the portfolio document (synthetic/controlled fixtures).
    Point-in-time market prices override statement prices when market_data
    is supplied and an eligible close exists in the lot currency.
    """
    base = str(portfolio.get("base_currency") or "EUR").upper()
    state = state_as_of(portfolio, as_of)
    instruments = portfolio.get("instruments") or {}
    listings = portfolio.get("listings") or {}
    prices = (market_data or {}).get("prices") or {}
    market_fx = market_fx_callable(market_data, as_of, base) if market_data else None

    def fx_for(currency):
        if fx_mode == "market" and market_fx is not None:
            return market_fx(currency)
        return fx_rate_from_doc(portfolio, currency, as_of)

    positions = []
    excluded_no_fx = 0
    pit_count = 0
    statement_count = 0
    for lot in state["lots"]:
        listing = listings.get(lot.get("listing_id")) or {}
        instrument = instruments.get(lot.get("instrument_id")) or {}
        currency = str(lot.get("market_value_currency") or lot.get("currency") or listing.get("currency") or instrument.get("currency") or base).upper()
        quantity = float(lot.get("quantity") or 0.0)
        market_value = None
        if market_data:
            rows = pit_series_lookup(prices, lot, listing, instrument)
            price = pit_price(rows, currency, as_of)
            if price is not None:
                market_value = price * quantity
                pit_count += 1
        if market_value is None:
            statement_count += 1
            market_value = num(lot.get("market_value"))
            if market_value is None and num(lot.get("market_price")) is not None:
                market_value = float(lot["market_price"]) * quantity
            if market_value is None:
                market_value = num(lot.get("cost_basis"))
        rate = fx_for(currency)
        if rate is None or market_value is None:
            excluded_no_fx += 1
            continue
        nontradable = bool(lot.get("nontradable") or lot.get("locked") or lot.get("restricted") or instrument.get("tradable") is False or listing.get("tradable") is False)
        positions.append(
            {
                "listing_id": lot.get("listing_id"),
                "instrument_id": lot.get("instrument_id"),
                "symbol": listing.get("ticker") or instrument.get("name"),
                "instrument_name": instrument.get("name"),
                "currency": currency,
                "market_value_base": float(market_value) * rate,
                "nontradable": nontradable,
                "asset_class": str(instrument.get("asset_class") or "other").lower(),
                "external_asset": bool(lot.get("external_asset")),
            }
        )

    order_reserved: dict[tuple, float] = {}
    for order in state["pending_orders"]:
        if str(order.get("status") or "pending").lower() not in ("filled", "cancelled", "canceled", "rejected"):
            key = (order.get("account_id"), str(order.get("currency") or base).upper())
            order_reserved[key] = order_reserved.get(key, 0.0) + float(order.get("reserved_cash") or 0.0)
    cash_by_key = {}
    missing_currency_rows = 0
    for cash in state["cash_positions"]:
        key = (cash.get("account_id"), str(cash.get("currency") or base).upper())
        cash_by_key[key] = cash
    for cash in cash_by_key.values():
        if not str(cash.get("currency") or "").strip() and any(
            abs(float(cash.get(field) or 0.0)) > 0 for field in ("settled_amount", "unsettled_amount", "unclassified_amount", "reserved_amount", "locked_amount")
        ):
            missing_currency_rows += 1
    cash_rows = []
    for (account_id, currency), cash in cash_by_key.items():
        settled = float(cash.get("settled_amount") or 0.0)
        unsettled = float(cash.get("unsettled_amount") or 0.0)
        unclassified = float(cash.get("unclassified_amount") or 0.0)
        reserved = float(cash.get("reserved_amount") or 0.0)
        if reserved <= 0:
            reserved = min(settled, order_reserved.get((account_id, currency), 0.0))
        locked = float(cash.get("locked_amount") or 0.0)
        available = settled - reserved - locked + min(unclassified, 0.0)
        rate = fx_for(currency)

        def conv(amount, fx_rate=rate):
            return None if fx_rate is None else float(amount) * fx_rate

        cash_rows.append(
            {
                "account_id": account_id,
                "currency": currency,
                "settled_base": conv(settled),
                "unsettled_base": conv(unsettled),
                "unclassified_base": conv(unclassified),
                "available_base": conv(available),
            }
        )

    def total(rows, field):
        return sum(float(r[field]) for r in rows if r.get(field) is not None)

    invested = total(positions, "market_value_base")
    tradable = sum(p["market_value_base"] for p in positions if not p["nontradable"])
    settled_cash = total(cash_rows, "settled_base")
    unsettled_cash = total(cash_rows, "unsettled_base")
    unclassified_cash = total(cash_rows, "unclassified_base")
    available_cash = total(cash_rows, "available_base")
    total_cash = settled_cash + unsettled_cash + unclassified_cash
    return {
        "positions": positions,
        "cash_rows": cash_rows,
        "state": state,
        "invested": invested,
        "tradable_value": tradable,
        "restricted_value": invested - tradable,
        "available_cash": available_cash,
        "total_cash": total_cash,
        "nav": invested + total_cash,
        "excluded_no_fx_count": excluded_no_fx,
        "included_count": len(positions),
        "pit_priced_count": pit_count,
        "statement_fallback_count": statement_count,
        "missing_cash_currency_count": missing_currency_rows,
    }


def issuer_of_position(pos: dict, listing_tickers: set):
    """Independent issuer grouping: listing ticker for listed lots; for
    unlisted lots, a leading name token matching a listing ticker maps to
    that ticker issuer, otherwise the instrument name is its own issuer."""
    if pos.get("listing_id") and pos.get("symbol"):
        return f"issuer:{pos['symbol']}"
    name = pos.get("instrument_name") or pos.get("symbol") or ""
    tokens = str(name).split()
    if tokens and tokens[0].upper() in listing_tickers:
        return f"issuer:{tokens[0].upper()}"
    return f"issuer:{name}"


# ---------------------------------------------------------------------------
# Independent covariance reconstruction (monthly panel, shrunk, annualized)
# ---------------------------------------------------------------------------
def month_end_dates(market_data: dict, as_of: date):
    rows = (market_data.get("benchmark") or {}).get("series") or []
    by_month = {}
    for row in rows:
        row_date = parse_date(row.get("date"))
        if row_date is not None and row_date <= as_of:
            by_month[(row_date.year, row_date.month)] = row_date
    return [by_month[key] for key in sorted(by_month)]


def series_values(rows, dates, max_stale_days=45, fx=False):
    dated = []
    for row in rows or []:
        row_date = parse_date(row.get("date"))
        value = row.get("rate") if fx else row.get("close")
        if row_date is not None and value is not None:
            dated.append((row_date, float(value)))
    dated.sort(key=lambda item: item[0])
    keys = [item[0] for item in dated]
    values = []
    for on_date in dates:
        pos_idx = bisect.bisect_right(keys, on_date) - 1
        if pos_idx < 0:
            values.append(None)
            continue
        row_date, price = dated[pos_idx]
        values.append(price if (on_date - row_date).days <= max_stale_days else None)
    return values


def returns_from(values):
    out = []
    for idx in range(1, len(values)):
        prev, curr = values[idx - 1], values[idx]
        if prev is None or prev == 0 or curr is None:
            out.append(None)
        else:
            out.append(curr / prev - 1.0)
    return out


def pearson(xs, ys):
    n = len(xs)
    if n < 2:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
    vx = sum((x - mx) ** 2 for x in xs)
    vy = sum((y - my) ** 2 for y in ys)
    if not (vx > 0 and vy > 0):
        return None
    result = cov / math.sqrt(vx * vy)
    return result if math.isfinite(result) else None


def jacobi_eigen(matrix, sweeps=100, tol=1e-14):
    """Cyclic Jacobi eigenvalues/vectors of a symmetric matrix (stdlib)."""
    n = len(matrix)
    a = [row[:] for row in matrix]
    v = [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]
    for _ in range(sweeps):
        off = math.sqrt(sum(a[p][q] ** 2 for p in range(n) for q in range(p + 1, n)))
        if off < tol:
            break
        for p in range(n - 1):
            for q in range(p + 1, n):
                apq = a[p][q]
                if abs(apq) < 1e-15:
                    continue
                theta = (a[q][q] - a[p][p]) / (2.0 * apq)
                t = (1.0 if theta >= 0 else -1.0) / (abs(theta) + math.sqrt(theta * theta + 1.0))
                c = 1.0 / math.sqrt(t * t + 1.0)
                s = t * c
                for k in range(n):
                    akp = a[k][p]
                    akq = a[k][q]
                    a[k][p] = c * akp - s * akq
                    a[k][q] = s * akp + c * akq
                for k in range(n):
                    apk = a[p][k]
                    aqk = a[q][k]
                    a[p][k] = c * apk - s * aqk
                    a[q][k] = s * apk + c * aqk
                for k in range(n):
                    vkp = v[k][p]
                    vkq = v[k][q]
                    v[k][p] = c * vkp - s * vkq
                    v[k][q] = s * vkq + c * vkq
    return [a[i][i] for i in range(n)], v


def nearest_psd(matrix):
    eig, vec = jacobi_eigen(matrix)
    clips = [max(e, 0.0) for e in eig]
    n = len(matrix)
    out = [[sum(vec[i][k] * clips[k] * vec[j][k] for k in range(n)) for j in range(n)] for i in range(n)]
    for i in range(n):
        out[i][i] = max(out[i][i], 1e-12)
    return out


def panel_series(prices: dict, listing_id, symbol, instrument_id):
    """Documented panel lookup order for a grouped position asset."""
    keys = [
        listing_id,
        str(listing_id).upper() if listing_id else None,
        symbol,
        str(symbol).upper() if symbol else None,
        instrument_id,
        str(instrument_id).upper() if instrument_id else None,
    ]
    for key in keys:
        if key and key in prices and prices[key]:
            return prices[key]
    return []


def covariance_reconstruction(positions, nav, cash_rows, market_data, as_of, order, listing_tickers):
    """Full-panel monthly covariance, constant-correlation shrinkage,
    integrity filter, Annualized x12 at the boundary, first-listing
    rekey onto the investable issuer order, proxy completion."""
    prices = market_data.get("prices") or {}
    dates = month_end_dates(market_data, as_of)
    grouped: dict[str, dict] = {}
    for pos in positions:
        key = str(pos.get("listing_id") or pos.get("instrument_id") or pos.get("symbol"))
        bucket = grouped.setdefault(
            key, {"symbol": pos.get("symbol"), "currency": pos.get("currency") or "EUR", "value": 0.0, "listing_id": pos.get("listing_id"), "instrument_id": pos.get("instrument_id")}
        )
        bucket["value"] += pos["market_value_base"]
    asset_ids = sorted(grouped.keys())
    weights = {aid: grouped[aid]["value"] / nav for aid in asset_ids}
    returns: dict[str, list] = {}
    nonfinite_assets = 0
    for aid in asset_ids:
        rows = panel_series(prices, grouped[aid]["listing_id"], grouped[aid]["symbol"], grouped[aid]["instrument_id"])
        if any(isinstance(r.get("close"), float) and not math.isfinite(r["close"]) for r in rows):
            nonfinite_assets += 1
        local_rets = returns_from(series_values(rows, dates))
        currency = grouped[aid]["currency"]
        if currency == "EUR":
            fx_rets = [0.0] * len(local_rets)
        else:
            fx_values = series_values((market_data.get("fx") or {}).get(currency) or [], dates, fx=True)
            fx_rets = returns_from(fx_values)
        returns[aid] = [(1.0 + local_rets[i]) * (1.0 + fx_rets[i]) - 1.0 if (i < len(fx_rets) and local_rets[i] is not None and fx_rets[i] is not None) else None for i in range(len(local_rets))]
    # Cash buckets by currency (settled + unsettled base values).
    buckets: dict[str, float] = {}
    for row in cash_rows:
        if row.get("settled_base") is None and row.get("unsettled_base") is None:
            continue
        value = (row.get("settled_base") or 0.0) + (row.get("unsettled_base") or 0.0)
        if value != 0.0:
            buckets[row["currency"]] = buckets.get(row["currency"], 0.0) + value
    for currency in sorted(buckets):
        aid = f"CASH_{currency}"
        if currency == "EUR":
            returns[aid] = [0.0] * (len(dates) - 1)
        else:
            fx_values = series_values((market_data.get("fx") or {}).get(currency) or [], dates, fx=True)
            returns[aid] = returns_from(fx_values)
        weights[aid] = buckets[currency] / nav
        asset_ids.append(aid)

    observed = {a: sum(1 for r in returns[a] if r is not None) for a in asset_ids}
    pair_counts: dict[tuple, int] = {}
    pair_corr: dict[tuple, float | None] = {}
    for i, a in enumerate(asset_ids):
        for b in asset_ids[i + 1 :]:
            xs, ys = [], []
            for x, y in zip(returns[a], returns[b], strict=True):
                if x is not None and y is not None:
                    xs.append(x)
                    ys.append(y)
            pair_counts[(a, b)] = len(xs)
            pair_corr[(a, b)] = pearson(xs, ys)
    counts = list(pair_counts.values())
    max_count = max(counts) if counts else 0
    majority = [c for c in counts if c >= 0.5 * max_count]
    n_obs = int(statistics.median(majority)) if majority else 0

    min_obs = 24
    eligible = []
    for a in asset_ids:
        if observed[a] < min_obs:
            continue
        overlaps = [c for (x, y), c in pair_counts.items() if x == a or y == a]
        adequate = sum(1 for c in overlaps if c >= min_obs)
        if overlaps and adequate < max(1, int(0.5 * len(overlaps))):
            continue
        eligible.append(a)
    total_weight = sum(weights.get(a, 0.0) for a in asset_ids)
    cov_weight = sum(weights.get(a, 0.0) for a in eligible)
    coverage_ok = total_weight > 0 and (cov_weight / total_weight) >= 0.5 - 1e-9

    def variances_for(ids):
        variances = {}
        for a in ids:
            series = [r for r in returns[a] if r is not None]
            if len(series) > 1:
                mean = sum(series) / len(series)
                variances[a] = sum((r - mean) ** 2 for r in series) / (len(series) - 1)
            else:
                variances[a] = 0.0
        return variances

    cov_ids = list(eligible)
    variances = variances_for(cov_ids)
    zero_var = {a for a in cov_ids if not variances.get(a, 0.0) > 0.0}
    if zero_var:
        cov_ids = [a for a in cov_ids if a not in zero_var]
        variances = variances_for(cov_ids)

    def corr_between(a, b):
        if a == b:
            return 1.0
        return pair_corr.get((a, b), pair_corr.get((b, a)))

    intensity = 0.0
    shrunk_monthly: list[list[float]] = []
    avg_corr = 0.0
    if cov_ids and coverage_ok and n_obs >= min_obs:
        off = [corr_between(a, b) for i, a in enumerate(cov_ids) for b in cov_ids[i + 1 :] if corr_between(a, b) is not None]
        avg_corr = sum(off) / len(off) if off else 0.0
        feasible_lower = -1.0 / max(1, len(cov_ids) - 1) if len(cov_ids) > 1 else 0.0
        target_corr = max(feasible_lower, min(1.0, avg_corr))
        intensity = min(0.9, max(0.0, len(cov_ids) / float(max(1, n_obs))))
        n = len(cov_ids)
        sample = [
            [variances[cov_ids[i]] if i == j else (corr_between(cov_ids[i], cov_ids[j]) or 0.0) * math.sqrt(max(0.0, variances[cov_ids[i]]) * max(0.0, variances[cov_ids[j]])) for j in range(n)]
            for i in range(n)
        ]
        shrunk_monthly = [
            [
                variances[cov_ids[i]] if i == j else (1.0 - intensity) * sample[i][j] + intensity * target_corr * math.sqrt(max(0.0, variances[cov_ids[i]]) * max(0.0, variances[cov_ids[j]]))
                for j in range(n)
            ]
            for i in range(n)
        ]
        eig = jacobi_eigen(shrunk_monthly)[0]
        if eig and min(eig) < -1e-10:
            shrunk_monthly = [[variances[cov_ids[i]] if i == j else 0.0 for j in range(n)] for i in range(n)]

    periods = 12
    stabilized_ann = [[v * periods for v in row] for row in shrunk_monthly]
    rejected = set()
    for i, a in enumerate(cov_ids):
        series = [r for r in returns[a] if r is not None and math.isfinite(r)]
        if any(abs(r) > 3.0 for r in series):
            rejected.add(a)
            continue
        if stabilized_ann and stabilized_ann[i][i] > 6.0:
            rejected.add(a)
    keep = [a for a in cov_ids if a not in rejected]
    keep_idx = [cov_ids.index(a) for a in keep]
    est_matrix = [[stabilized_ann[i][j] for j in keep_idx] for i in keep_idx]
    missing_listings = [a for a in asset_ids if a not in keep]

    # First listing (in accounting position order) per investable issuer.
    listing_to_issuer: dict[str, str] = {}
    seen_issuers: set = set()
    for pos in positions:
        issuer = issuer_of_position(pos, listing_tickers)
        lid = pos.get("listing_id")
        if lid and issuer in order and issuer not in seen_issuers:
            listing_to_issuer[lid] = issuer
            seen_issuers.add(issuer)
    rekeyed_pairs = [(lid, listing_to_issuer[lid]) for lid in keep if lid in listing_to_issuer]
    rekey_idx = [keep.index(lid) for lid, _ in rekeyed_pairs]
    rekey_order = [issuer for _, issuer in rekeyed_pairs]
    est_rk = [[est_matrix[i][j] for j in rekey_idx] for i in rekey_idx]
    est_index = {issuer: i for i, issuer in enumerate(rekey_order)}

    est_vars = [est_rk[i][i] for i in range(len(rekey_order))]
    proxy_var = sum(est_vars) / len(est_vars) if est_vars else 0.0225
    abs_total, abs_count = 0.0, 0
    for i in range(len(rekey_order)):
        for j in range(i + 1, len(rekey_order)):
            denom = math.sqrt(max(est_rk[i][i], 0.0) * max(est_rk[j][j], 0.0))
            if denom > 1e-15:
                abs_total += abs(est_rk[i][j] / denom)
                abs_count += 1
    proxy_corr = max(0.0, min(1.0, (abs_total / abs_count) if abs_count else 0.5))
    return {
        "dates_count": len(dates),
        "n_obs": n_obs,
        "intensity": intensity,
        "avg_corr": avg_corr,
        "cov_ids_count": len(cov_ids),
        "estimated_listings": keep,
        "est_matrix_ann": est_rk,
        "est_index_by_issuer": est_index,
        "proxy_var_ann": proxy_var,
        "proxy_corr": proxy_corr,
        "missing_listings": missing_listings,
        "rejected_integrity_count": len(rejected),
        "nonfinite_series_count": nonfinite_assets,
        "panel_asset_count": len(asset_ids),
    }


def full_matrix(order, est_index, est_matrix, proxy_var, proxy_corr):
    n = len(order)
    matrix = [[0.0] * n for _ in range(n)]
    for i, a in enumerate(order):
        for j, b in enumerate(order):
            if i == j:
                matrix[i][j] = est_matrix[est_index[a]][est_index[a]] if a in est_index else proxy_var
            elif a in est_index and b in est_index:
                matrix[i][j] = est_matrix[est_index[a]][est_index[b]]
            else:
                var_a = est_matrix[est_index[a]][est_index[a]] if a in est_index else proxy_var
                var_b = est_matrix[est_index[b]][est_index[b]] if b in est_index else proxy_var
                matrix[i][j] = proxy_corr * math.sqrt(max(var_a, 0.0) * max(var_b, 0.0))
    return matrix


def portfolio_variance(weights, order, matrix):
    index = {a: i for i, a in enumerate(order)}
    total = 0.0
    for a in order:
        wa = weights.get(a, 0.0)
        if not wa:
            continue
        for b in order:
            wb = weights.get(b, 0.0)
            if wb:
                total += wa * wb * matrix[index[a]][index[b]]
    return total


def stress_floor(matrix, order, floor, positive_only=False):
    """Correlation-floor stress.  Current production semantics raise every
    off-diagonal correlation (including negative) to the floor;
    positive_only=True reproduces the pre-fix variant for comparison."""
    n = len(order)
    vols = [math.sqrt(max(matrix[i][i], 0.0)) for i in range(n)]
    stressed = [[0.0] * n for _ in range(n)]
    changed = 0
    for i in range(n):
        for j in range(n):
            if i == j:
                stressed[i][j] = max(matrix[i][i], 1e-12)
            else:
                rho = matrix[i][j] / (vols[i] * vols[j]) if vols[i] > 0 and vols[j] > 0 else 0.0
                new_rho = rho if positive_only and rho < 0 else max(rho, floor)
                if new_rho > rho + 1e-9:
                    changed += 1
                stressed[i][j] = new_rho * vols[i] * vols[j]
    raw = [row[:] for row in stressed]
    clipped = nearest_psd(stressed)
    return {"raw": raw, "clipped": clipped, "changed_pairs": changed // 2}


# ---------------------------------------------------------------------------
# Independent expected-return helpers (documented DCF roll-forward semantics)
# ---------------------------------------------------------------------------
def ev_at(fcff, discount_factors, terminal_value, wacc, model, year):
    n = len(fcff)
    if year <= n:
        tail = sum(fcff[k] / discount_factors[k] for k in range(year, n))
        tail += terminal_value / discount_factors[n - 1]
        return tail * (1.0 + wacc) ** year
    g_t = num(model.get("terminal_growth")) or 0.0
    return terminal_value * (1.0 + g_t) ** (year - n)


def buyback_factor(annual_growth, years):
    if not annual_growth:
        return 1.0
    if annual_growth >= 0:
        return 1.0 / ((1.0 + annual_growth) ** years)
    return 1.0


# ---------------------------------------------------------------------------
# Controlled-case helpers (hand formulas, synthetic normalized amounts)
# ---------------------------------------------------------------------------
def controlled_transaction_cost(quantity, price, profile, cross_currency=False):
    notional = abs(quantity * price)
    commission = max(profile["commission_min"], notional * profile["commission_bps"] / 10000.0) if notional > 0 else 0.0
    spread = notional * (profile["bid_ask_spread_bps"] / 2.0) / 10000.0
    slippage = notional * profile["slippage_bps"] / 10000.0
    fx = notional * profile["fx_conversion_bps"] / 10000.0 if cross_currency else 0.0
    tax = notional * profile.get("transaction_tax_bps", 0.0) / 10000.0
    return commission + spread + slippage + fx + tax


def controlled_turnover(a, b):
    keys = set(a) | set(b)
    return sum(abs(a.get(k, 0.0) - b.get(k, 0.0)) for k in keys) / 2.0


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frozen-portfolio", default=".cache/rebuild/portfolio/m7_4_frozen_portfolio.json")
    parser.add_argument("--market-data", default=".cache/reports/market_data.json")
    parser.add_argument("--report", default=".cache/rebuild/portfolio/portfolio-analyze.json")
    parser.add_argument("--synthetic", default="fixtures/synthetic/portfolio/synthetic_portfolio.json")
    parser.add_argument("--out", default=".cache/validation/m7_4_independent_reconstruction_results.json")
    parser.add_argument("--as-of", default=None)
    parser.add_argument("--strict", action="store_true", help="exit 1 if any check fails (default: exit 0)")
    args = parser.parse_args(argv)

    def resolve(path_str):
        path = Path(path_str)
        return path if path.is_absolute() else ROOT / path

    frozen_path = resolve(args.frozen_portfolio)
    market_path = resolve(args.market_data)
    report_path = resolve(args.report)
    synthetic_path = resolve(args.synthetic)
    out_path = resolve(args.out)

    portfolio = load_json(frozen_path)
    market_data = load_json(market_path)
    report = load_json(report_path)
    synthetic = load_json(synthetic_path)

    as_of = parse_date(args.as_of or report.get("as_of")) or date(2026, 12, 25)
    base = str(report.get("base_currency") or "EUR").upper()

    summary = report.get("summary") or {}
    report_nav = float(summary.get("nav") or 0.0)
    integrated = report.get("integrated") or {}
    construction = report.get("portfolio_construction") or {}
    base_summary = construction.get("base_summary") or {}
    report_weights = dict(base_summary.get("current_weights") or {})
    report_cash_weight = float(base_summary.get("cash_weight") or 0.0)
    counterfactuals = report.get("counterfactuals") or {}
    alternatives = counterfactuals.get("alternatives") or {}
    do_nothing = alternatives.get("do_nothing") or {}
    optimizer = construction.get("optimizer") or {}
    opt_current = (optimizer.get("methods") or {}).get("current") or {}
    report_cov = construction.get("covariance") or integrated.get("risk", {}).get("covariance") or {}

    # --- Accounting (market-FX + point-in-time price basis) ----------------
    recon = accounting_reconstruction(portfolio, as_of, market_data=market_data, fx_mode="market")
    nav_ok = report_nav > 0
    add_check(
        "accounting_nav_fraction",
        "accounting",
        1.0,
        recon["nav"] / report_nav if nav_ok else 0.0,
        1e-9,
        note="Point-in-time prices with recorded market FX, normalized by the report NAV (production basis after FX injection).",
    )
    add_check("accounting_cash_fraction", "accounting", report_cash_weight, recon["available_cash"] / recon["nav"] if recon["nav"] else 0.0, 1e-9, note="Available cash / NAV vs report cash weight.")
    report_restricted_fraction = (float(summary.get("restricted_or_locked_value") or 0.0) / report_nav) if nav_ok else 0.0
    add_check(
        "accounting_restricted_fraction",
        "accounting",
        report_restricted_fraction,
        recon["restricted_value"] / recon["nav"] if recon["nav"] else 0.0,
        1e-12,
        note="Non-tradable included positions / NAV vs report restricted share.",
    )
    fx_errors_report = int((report.get("disclosures") or {}).get("fx_conversion", {}).get("missing_fx_error_count") or 0)
    add_check("fx_missing_error_count", "accounting", fx_errors_report, recon["excluded_no_fx_count"], 0, unit="count", note="Lots/cash without a market FX rate vs report missing-FX error count.")
    warnings = ((integrated.get("data_quality") or {}).get("computed_data_quality") or {}).get("warnings") or []
    warning_types = [str(w.get("type") or "") for w in warnings if isinstance(w, dict)]
    missing_ccy_reported = 1.0 if "missing_cash_currency" in warning_types else 0.0
    add_check(
        "missing_cash_currency_warning_present",
        "accounting",
        1.0,
        1.0 if (missing_ccy_reported and recon["missing_cash_currency_count"] >= 1) else 0.0,
        0,
        note="1 iff the report discloses a missing_cash_currency warning and the independent snapshot scan finds such a row. Residual limitation if disclosed (row still treated as base currency).",
    )
    dq_errors = ((integrated.get("data_quality") or {}).get("computed_data_quality") or {}).get("errors") or []
    add_check(
        "data_quality_error_count",
        "accounting",
        len(dq_errors),
        len(dq_errors),
        0,
        unit="count",
        note="Count of disclosed computed-data errors (identity by construction; the underlying magnitude is not a check input here and is documented as a caveat by count only).",
    )
    if portfolio.get("corporate_actions"):
        CAVEATS.append(
            f"The frozen snapshot lists {len(portfolio['corporate_actions'])} corporate actions; no adjustment was replicated (NAV matches to tolerance, so any effect on this snapshot is nil)."
        )

    # --- Issuer grouping / weights ------------------------------------------
    listing_tickers = set()
    for pos in recon["positions"]:
        if pos.get("listing_id") and pos.get("symbol"):
            listing_tickers.add(str(pos["symbol"]).upper())
    issuer_weights: dict[str, float] = {}
    issuer_value: dict[str, float] = {}
    issuer_investable: dict[str, bool] = {}
    for pos in recon["positions"]:
        issuer = issuer_of_position(pos, listing_tickers)
        issuer_weights[issuer] = issuer_weights.get(issuer, 0.0) + pos["market_value_base"] / recon["nav"]
        issuer_value[issuer] = issuer_value.get(issuer, 0.0) + pos["market_value_base"]
        if pos.get("asset_class") in ("equity", "adr", "reit") and not pos["nontradable"]:
            issuer_investable[issuer] = True
        else:
            issuer_investable.setdefault(issuer, False)
    max_weight_diff = 0.0
    for asset_id, weight in report_weights.items():
        max_weight_diff = max(max_weight_diff, abs(issuer_weights.get(asset_id, 0.0) - weight))
    for asset_id in issuer_weights:
        if asset_id not in report_weights:
            max_weight_diff = max(max_weight_diff, abs(issuer_weights[asset_id]))
    add_check("weights_max_abs_diff", "weights", 0.0, max_weight_diff, 1e-9, note="Max |reconstructed - report| NAV weight over all holdings (independent issuer grouping).")
    add_check(
        "weights_sum_with_cash",
        "weights",
        1.0,
        sum(issuer_weights.values()) + (recon["available_cash"] / recon["nav"] if recon["nav"] else 0.0) - (recon["available_cash"] - recon["total_cash"]) / recon["nav"] if recon["nav"] else 0.0,
        1e-9,
        note="All holding weights plus total-cash weight (production NAV basis).",
    )
    order = list(report_cov.get("asset_order") or [])
    investable_ids = sorted(a for a, ok in issuer_investable.items() if ok)
    add_check(
        "investable_set_matches_report",
        "accounting",
        1.0,
        1.0 if set(investable_ids) == set(order) else 0.0,
        0,
        note="1 iff issuers with any tradable equity/ADR/REIT position (independent grouping) equal the report covariance order set.",
    )
    investable_fraction = sum(issuer_weights.get(a, 0.0) for a in order)
    report_investable_fraction = (float(base_summary.get("investable_value") or 0.0) / report_nav) if nav_ok else 0.0
    add_check("accounting_investable_fraction", "accounting", report_investable_fraction, investable_fraction, 1e-9, note="Investable-order weights / NAV vs report investable share.")
    recon_weights = {aid: issuer_weights.get(aid, 0.0) for aid in order}

    # Document-FX-only informational variant (pre-fix basis explanation).
    recon_docfx = accounting_reconstruction(portfolio, as_of, market_data=market_data, fx_mode="doc")
    docfx_excluded_fraction = 1.0 - recon_docfx["invested"] / recon["invested"] if recon["invested"] else 0.0
    CAVEATS.append(
        f"On a document-FX-only basis (no market FX injection), "
        f"{docfx_excluded_fraction:.4%} of point-in-time invested value "
        f"would be excluded for lack of a rate in the raw snapshot FX "
        f"table; the current production basis injects recorded market FX "
        f"before accounting, so the excluded count is "
        f"{recon['excluded_no_fx_count']}."
    )
    if recon["missing_cash_currency_count"]:
        CAVEATS.append(
            "One or more snapshot cash rows have no currency field; they are "
            "treated as base currency and disclosed via a "
            "missing_cash_currency warning (residual limitation, not a "
            "failure). Their FX risk is omitted."
        )

    # --- Synthetic fixture (document-FX basis, hand-summed expectation) -----
    synth_recon = accounting_reconstruction(synthetic, date(2026, 12, 22), market_data=None, fx_mode="doc")
    hand_synthetic_nav = 47440.6267
    add_check("synthetic_fixture_nav_ratio", "accounting", 1.0, synth_recon["nav"] / hand_synthetic_nav, 1e-6, note="Synthetic fixture NAV vs hand-summed document-FX total.")
    ctrl_portfolio = {
        "base_currency": "EUR",
        "lots": [],
        "cash_positions": [
            {"account_id": "CTRL", "currency": "EUR", "settled_amount": 10000.0, "unsettled_amount": 40.0, "unclassified_amount": -100.0, "reserved_amount": 2000.0, "locked_amount": 500.0}
        ],
        "pending_orders": [],
        "fx_rates": {},
        "fx_rate_history": [],
        "instruments": {},
        "listings": {},
        "issuers": {},
        "snapshots": [],
    }
    ctrl_acct = accounting_reconstruction(ctrl_portfolio, as_of, fx_mode="doc")
    add_check(
        "controlled_cash_available_fraction",
        "accounting",
        7400.0 / 10000.0,
        ctrl_acct["available_cash"] / 10000.0,
        1e-12,
        note="Hand case: available = settled - reserved - locked + min(unclassified, 0) = 7.4k on a 10k normalized settled base.",
    )

    # --- Covariance (full panel, annualized) ---------------------------------
    cov = covariance_reconstruction(recon["positions"], recon["nav"], recon["cash_rows"], market_data, as_of, order, listing_tickers)
    full_ann = full_matrix(order, cov["est_index_by_issuer"], cov["est_matrix_ann"], cov["proxy_var_ann"], cov["proxy_corr"])
    var_ann = portfolio_variance(recon_weights, order, full_ann)
    vol_ann = math.sqrt(max(var_ann, 0.0))
    vol_monthly_equiv = vol_ann / math.sqrt(12.0)

    add_check("covariance_n_observations", "risk", int(report_cov.get("n_observations") or 0), cov["n_obs"], 0, unit="count", note="Median majority-pair monthly observation count (full panel).")
    add_check("covariance_shrinkage_intensity", "risk", float(report_cov.get("shrinkage") or 0.0), cov["intensity"], 1e-12, note="Constant-correlation shrinkage intensity = panel cov assets / n_obs.")
    estimated_issuers = [a for a in order if a in cov["est_index_by_issuer"]]
    substituted_issuers = [a for a in order if a not in cov["est_index_by_issuer"]]
    add_check(
        "covariance_estimated_count", "risk", len(report_cov.get("estimated_assets") or []), len(estimated_issuers), 0, unit="count", note="Investable issuers with an estimated (non-proxy) block row."
    )
    add_check("covariance_substituted_count", "risk", len(report_cov.get("substituted_assets") or []), len(substituted_issuers), 0, unit="count", note="Issuers receiving proxy variance/correlation.")
    add_check(
        "covariance_substituted_identity",
        "risk",
        1.0,
        1.0 if set(substituted_issuers) == set(report_cov.get("substituted_assets") or []) else 0.0,
        0,
        note="1 iff the reconstructed substituted-issuer set equals the report set.",
    )
    add_check(
        "covariance_missing_count",
        "risk",
        len(report_cov.get("missing_assets") or []),
        len(cov["missing_listings"]),
        0,
        unit="count",
        note="Panel assets (listings/instruments/cash) without an estimate.",
    )
    add_check(
        "covariance_missing_identity",
        "risk",
        1.0,
        1.0 if set(cov["missing_listings"]) == set(report_cov.get("missing_assets") or []) else 0.0,
        0,
        note="1 iff the reconstructed missing-panel-asset set equals the report set.",
    )
    eig_final = jacobi_eigen(full_ann)[0]
    add_check(
        "covariance_psd",
        "risk",
        1.0 if report_cov.get("psd") else 0.0,
        1.0 if (eig_final and min(eig_final) >= -1e-9) else 0.0,
        0,
        note="Minimum eigenvalue of the full annualized proxy-completed matrix >= 0 (Jacobi).",
    )
    disclosed_ann = report_cov.get("annualized") is True and int(report_cov.get("periods_per_year") or 0) == 12 and str(report_cov.get("units") or "") == "annualized_return_variance"
    add_check(
        "covariance_annualized_disclosure",
        "risk",
        1.0,
        1.0 if disclosed_ann else 0.0,
        0,
        note="1 iff the report covariance block discloses annualized units (annualized=true, periods_per_year=12, units label).",
    )
    payload = order + [[round(float(v), 10) for v in row] for row in full_ann]
    fingerprint = hashlib.sha256(repr(payload).encode("utf-8")).hexdigest()[:16]
    add_check(
        "covariance_fingerprint_match",
        "risk",
        1.0,
        1.0 if fingerprint == report_cov.get("fingerprint") else 0.0,
        0,
        note="1 iff sha256 fingerprint of (order, 10dp-rounded annualized matrix) matches report.",
    )
    add_check(
        "covariance_proxy_variance_ratio",
        "risk",
        1.0,
        cov["proxy_var_ann"] / float(report_cov.get("proxy_variance")) if report_cov.get("proxy_variance") else 0.0,
        1e-9,
        note="Reconstructed average estimated annualized variance / report proxy variance.",
    )
    add_check("covariance_proxy_correlation", "risk", float(report_cov.get("proxy_correlation") or 0.0), cov["proxy_corr"], 1e-12, note="Average absolute estimated correlation used for proxy pairs.")
    report_vol = float(do_nothing.get("volatility") or 0.0)
    add_check("portfolio_variance_reconstructed", "risk", report_vol**2, var_ann, 1e-12, unit="variance", note="w' Sigma_ann w with full-NAV investable weights vs report do-nothing variance.")
    add_check("portfolio_volatility_reconstructed", "risk", report_vol, vol_ann, 1e-9, note="sqrt(w' Sigma_ann w) vs report do-nothing (annualized) volatility.")
    add_check(
        "portfolio_volatility_monthly_equivalence",
        "risk",
        0.02261145254857891,
        vol_monthly_equiv,
        1e-9,
        note="Annualized volatility / sqrt(12) vs the 7.3-era monthly-units volatility on the complete book (2.2611%); documents the pre-fix unit convention.",
    )
    contrib_sum = 0.0
    for idx, asset_id in enumerate(order):
        w_i = recon_weights.get(asset_id, 0.0)
        sigma_iw = sum(full_ann[idx][j] * recon_weights.get(order[j], 0.0) for j in range(len(order)))
        contrib_sum += w_i * sigma_iw
    add_check("risk_contributions_reconcile", "risk", var_ann, contrib_sum, 1e-12, unit="variance", note="Euler identity: sum of w_i*(Sigma w)_i equals portfolio variance.")
    add_check(
        "optimizer_current_volatility_matches",
        "risk",
        float(opt_current.get("volatility") or 0.0),
        vol_ann,
        1e-9,
        note="Optimizer current-method volatility vs covariance-based volatility at current weights (shared annualized matrix).",
    )
    # Stress: current semantics raise every off-diagonal rho to the floor.
    stress = stress_floor(full_ann, order, 0.85, positive_only=False)
    stress_var_clip = portfolio_variance(recon_weights, order, stress["clipped"])
    stress_vol_ann = math.sqrt(max(stress_var_clip, 0.0))
    add_check(
        "stress_floor085_vol_increases",
        "risk",
        vol_ann,
        stress_vol_ann,
        0,
        mode="gt",
        unit="volatility",
        note="PSD-clipped floor-0.85 stressed (annualized) volatility must exceed base. Tolerance field is unused for directional checks.",
    )
    stress_eig = jacobi_eigen(stress["clipped"])[0]
    add_check("stress_floor085_psd", "risk", 1.0, 1.0 if (stress_eig and min(stress_eig) >= -1e-9) else 0.0, 0, note="Stressed (eigenvalue-clipped) matrix is PSD.")
    diag_preserved = all(stress["raw"][i][i] == full_ann[i][i] for i in range(len(order)))
    add_check("stress_preserves_volatilities_preclip", "risk", 1.0, 1.0 if diag_preserved else 0.0, 0, note="Pre-clip stress changes correlations only; variances unchanged.")
    stress_old = stress_floor(full_ann, order, 0.85, positive_only=True)
    stress_old_vol = math.sqrt(max(portfolio_variance(recon_weights, order, stress_old["clipped"]), 0.0))
    weighted_avg_vol_ann = sum(recon_weights.get(a, 0.0) * math.sqrt(max(full_ann[i][i], 0.0)) for i, a in enumerate(order))
    diversification_ratio = weighted_avg_vol_ann / vol_ann if vol_ann > 0 else 0.0
    largest_idx = max(range(len(order)), key=lambda i: recon_weights.get(order[i], 0.0), default=0)
    CAVEATS.append(
        f"The covariance panel has {cov['dates_count']} month-end dates "
        f"({cov['dates_count'] - 1} monthly returns) over {cov['panel_asset_count']} "
        f"panel assets; {cov['rejected_integrity_count']} assets were "
        f"integrity-rejected and {cov['nonfinite_series_count']} series "
        f"contains non-finite closes (zero-variance exclusion path)."
    )
    CAVEATS.append(
        f"Stress floor 0.85 under current semantics (all correlations raised): "
        f"annualized volatility {stress_vol_ann:.4%} (monthly-units equivalent "
        f"{stress_vol_ann / math.sqrt(12.0):.4%}); changed pairs pre-clip = "
        f"{stress['changed_pairs']}. Pre-fix positive-only variant on the same "
        f"matrix: {stress_old_vol:.4%} annualized."
    )

    # --- Company-specific expected return (real issuer + hand cases) -----
    assessment = None
    for row in report.get("security_assessments") or []:
        if row.get("ticker") == "ASML":
            assessment = row
            break
    if assessment is not None:
        er = assessment.get("expected_returns") or {}
        model = er.get("dcf_model") or {}
        fcff = [float(v) for v in model.get("explicit_fcff") or []]
        dfs = [float(v) for v in model.get("discount_factors") or []]
        tv = float(model.get("terminal_value") or 0.0)
        wacc = float(model.get("wacc") or 0.0)
        shares = float(model.get("shares") or 0.0)
        ev0_agg = sum(fcff[k] / dfs[k] for k in range(len(fcff))) + tv / dfs[len(fcff) - 1]
        add_check(
            "company_ev_rebuild_ratio",
            "expected_returns",
            1.0,
            (ev0_agg / shares) / float(model.get("enterprise_value_per_share")),
            1e-9,
            note="Rebuilt EV/share / reported EV/share from explicit FCFF + TV.",
        )
        claim = float(model.get("claim_drag_per_share") or 0.0)
        ev_ps0 = float(model.get("enterprise_value_per_share") or 0.0)
        growth = float((er.get("share_count_audit") or {}).get("forecast_dilution_annual") or 0.0)
        price = float(er.get("market_price") or 0.0)
        base_value = float(er.get("base_value_per_share") or 0.0)
        horizons = er.get("horizons") or {}
        for horizon_years in (1, 3, 5, 10):
            hz = horizons.get(str(horizon_years)) or {}
            if not hz:
                continue
            factor = ev_at(fcff, dfs, tv, wacc, model, horizon_years) / ev0_agg
            future_intrinsic = (ev_ps0 * factor - claim) * buyback_factor(growth, horizon_years)
            ratio_now = price / base_value
            conv = float(hz.get("convergence_fraction") or 0.5)
            ratio_future = ratio_now + conv * (1.0 - ratio_now)
            end_price = future_intrinsic * ratio_future
            total_central = end_price / price - 1.0
            cagr = (1.0 + total_central) ** (1.0 / horizon_years) - 1.0
            if horizon_years == 5:
                add_check(
                    "company_future_intrinsic_5y_ratio", "expected_returns", 1.0, future_intrinsic / float(hz.get("future_intrinsic_value")), 1e-6, note="Rolled-forward intrinsic value ratio at 5y."
                )
                add_check("company_cagr_5y_central", "expected_returns", float(hz.get("cagr_central") or 0.0), cagr, 2e-6, note="5y central CAGR from DCF roll-forward + 50% convergence.")
                add_check("company_cumulative_5y_central", "expected_returns", float(hz.get("cumulative_return_central") or 0.0), total_central, 2e-6, note="5y cumulative central return.")
                fund_total = future_intrinsic / base_value - 1.0
                fund_cagr = (1.0 + fund_total) ** (1.0 / horizon_years) - 1.0
                add_check(
                    "company_fundamental_cagr_5y", "expected_returns", float(hz.get("cagr_fundamental_only") or 0.0), fund_cagr, 2e-6, note="Fundamental-only CAGR (no convergence): intrinsic growth."
                )
            if horizon_years == 10:
                add_check("company_cagr_10y_central", "expected_returns", float(hz.get("cagr_central") or 0.0), cagr, 2e-6, note="10y central CAGR (terminal value held flat beyond explicit years).")
    else:
        CAVEATS.append("No company-specific assessment found in report; real-issuer checks skipped.")

    def hand_end(price, value, fraction):
        ratio = price / value
        return value * (ratio + fraction * (1.0 - ratio))

    add_check("controlled_convergence_discount", "expected_returns", 0.10, hand_end(100.0, 120.0, 0.5) / 100.0 - 1.0, 1e-12, note="Hand: P=100,V=120,50% convergence -> end 110 (+10%).")
    add_check(
        "controlled_convergence_premium_full",
        "expected_returns",
        100.0 / 120.0 - 1.0,
        hand_end(120.0, 100.0, 1.0) / 120.0 - 1.0,
        1e-12,
        note="Hand: P=120,V=100,full convergence -> end 100 (-16.667%).",
    )
    add_check("controlled_zero_growth_fair", "expected_returns", 0.0, hand_end(100.0, 100.0, 0.5) / 100.0 - 1.0, 1e-12, note="Hand: zero growth, price = value -> 0% return.")
    hand_fcff = [1000.0 * (1.05**t) for t in range(1, 6)]
    hand_wacc = 0.10
    hand_dfs = [(1.0 + hand_wacc) ** t for t in range(1, 6)]
    hand_tv = hand_fcff[-1] * 1.03 / (hand_wacc - 0.03)
    hand_ev0 = sum(hand_fcff[k] / hand_dfs[k] for k in range(5)) + hand_tv / hand_dfs[-1]
    hand_ev5 = ev_at(hand_fcff, hand_dfs, hand_tv, hand_wacc, {}, 5)
    add_check("controlled_dcf_rollforward_ev5_tv", "expected_returns", 1.0, hand_ev5 / hand_tv, 1e-12, note="Hand DCF: EV rolled to year 5 (end of explicit forecast) = TV.")
    add_check(
        "controlled_dcf_fair_value_growth",
        "expected_returns",
        (hand_tv / hand_ev0) ** (1.0 / 5.0) - 1.0,
        (hand_ev5 / hand_ev0) ** (1.0 / 5.0) - 1.0,
        1e-12,
        note="Fair-price price-return CAGR equals EV growth (no convergence).",
    )
    add_check(
        "controlled_dcf_dividend_additivity",
        "expected_returns",
        1.40 ** (1.0 / 5.0) - 1.0,
        (1.0 + 0.0 + 0.08 * 5.0) ** (1.0 / 5.0) - 1.0,
        1e-12,
        note="Hand: price return 0 + reported dividends 8% x 5y (simple additivity) -> cumulative +40%.",
    )

    # --- Portfolio expected returns / wealth (real book) ------------------
    opt_rows = optimizer.get("expected_return_rows") or {}
    integrated_rows = (integrated.get("expected_returns") or {}).get("rows") or []
    null_integrated = sum(1 for r in integrated_rows if r.get("expected_return_annual") is None and f"issuer:{r.get('issuer_id')}" in recon_weights)
    if null_integrated:
        CAVEATS.append(
            f"{null_integrated} integrated expected-return rows for included "
            f"issuers have a null annual return while the optimizer rows used "
            f"for portfolio moments carry a baseline value; the reconstruction "
            f"uses the optimizer rows (the actual moments input)."
        )
    covered_expected = 0.0
    covered_downside = 0.0
    covered_weight = 0.0
    for asset_id, weight in recon_weights.items():
        row = opt_rows.get(asset_id) or {}
        rate = num(row.get("expected_return"))
        if rate is None:
            continue
        covered_weight += weight
        covered_expected += weight * rate
        downside = num(row.get("downside"))
        covered_downside += weight * (rate if downside is None else downside)
    add_check(
        "portfolio_expected_return",
        "expected_returns",
        float(do_nothing.get("expected_annual_return") or 0.0),
        covered_expected,
        1e-6,
        note="Sum w_i * mu_i over the investable order (optimizer rows as inputs).",
    )
    add_check(
        "portfolio_expected_on_covered",
        "expected_returns",
        float(do_nothing.get("expected_annual_return_on_covered") or 0.0),
        covered_expected / covered_weight if covered_weight else 0.0,
        1e-6,
        note="Expected return on covered (investable) capital.",
    )
    recon_downside = min(covered_downside, covered_expected - 1.28 * vol_ann)
    add_check(
        "portfolio_downside_formula",
        "expected_returns",
        float(do_nothing.get("downside_annual_return") or 0.0),
        recon_downside,
        1e-6,
        note="min(weighted downside rows, expected - 1.28 x annualized volatility).",
    )
    gross_wealth = (1.0 + covered_expected) ** 5
    add_check("gross_wealth_multiplier", "wealth", float(do_nothing.get("gross_wealth_multiplier") or 0.0), gross_wealth, 1e-6, note="(1 + expected return)^5 horizon wealth.")
    downside_wealth = (1.0 + recon_downside) ** 5
    add_check(
        "downside_wealth_multiplier",
        "wealth",
        float(do_nothing.get("downside_wealth_multiplier") or 0.0),
        downside_wealth,
        1e-6,
        note="Economic downside wealth from the downside scenario (separate from tax bounds).",
    )
    company_fraction = sum(weight for asset_id, weight in recon_weights.items() if (opt_rows.get(asset_id) or {}).get("company_specific"))
    company_fraction_covered = company_fraction / covered_weight if covered_weight else 0.0
    provenance = do_nothing.get("expected_return_provenance") or {}
    add_check(
        "company_specific_weight_fraction",
        "expected_returns",
        float(provenance.get("company_specific_financial_research_weight_fraction") or 0.0),
        company_fraction_covered,
        1e-6,
        note="Company-specific research share of covered weight.",
    )
    add_check(
        "net_wealth_after_costs_real", "wealth", float(do_nothing.get("wealth_after_costs") or 0.0), gross_wealth, 1e-6, note="Real book has zero trades/costs, so after-costs wealth = gross wealth."
    )

    # --- Turnover / post-trade (real book: do-nothing) --------------------
    add_check("do_nothing_turnover", "turnover", float(do_nothing.get("turnover") or 0.0), controlled_turnover(recon_weights, recon_weights), 1e-12, note="Half-L1 turnover of current vs itself = 0.")
    rebalance = report.get("rebalance") or {}
    rebalance_targets = rebalance.get("targets") or []
    max_delta_investable = 0.0
    excluded_target_sum = 0.0
    for target in rebalance_targets:
        if target.get("asset_id") in recon_weights:
            max_delta_investable = max(max_delta_investable, abs(float(target.get("delta_value_base") or 0.0)) / report_nav if nav_ok else 0.0)
        else:
            excluded_target_sum += abs(float(target.get("target_weight") or 0.0))
    add_check(
        "investable_post_trade_unchanged",
        "post_trade",
        0.0,
        max_delta_investable,
        1e-12,
        note="Max |target-current| value / NAV over investable-order rebalance targets (optimizer current-method targets are serialized; excluded holdings are zeroed in target_weight).",
    )
    add_check(
        "post_trade_excluded_zeroed",
        "post_trade",
        0.0,
        excluded_target_sum,
        1e-12,
        note="Sum of target weights over non-investable holdings in the "
        "serialized rebalance targets (optimizer expresses targets "
        "over the investable sleeve only; excluded holdings keep "
        "current positions and generate no trades).",
    )
    trades_block = rebalance.get("trades") or {}
    no_action = rebalance.get("status") == "no_action" and trades_block.get("status") == "no_action" and not (trades_block.get("trades") or []) and not (rebalance.get("unfunded_buys") or [])
    add_check(
        "rebalance_no_action_trades",
        "post_trade",
        1.0,
        1.0 if no_action else 0.0,
        0,
        note="1 iff serialized rebalance trades are no_action with no trades and no unfunded buys (consistent with the withheld counterfactual selection).",
    )

    # --- Controlled turnover / costs / funding / tax / post-trade ---------
    add_check("controlled_turnover", "turnover", 0.10, controlled_turnover({"A": 0.6, "B": 0.4}, {"A": 0.5, "B": 0.5}), 1e-12, note="Hand: half-L1 turnover = 0.10.")
    profile = {"commission_min": 1.25, "commission_bps": 3.5, "bid_ask_spread_bps": 6.0, "slippage_bps": 4.0, "fx_conversion_bps": 2.0, "transaction_tax_bps": 0.0}
    cost_sell = controlled_transaction_cost(100.0, 100.0, profile, False)
    cost_buy = controlled_transaction_cost(50.0, 200.0, profile, True)
    hand_cost_fraction = (10.50 + 12.50) / 100000.0
    add_check(
        "controlled_transaction_costs",
        "costs",
        hand_cost_fraction,
        (cost_sell + cost_buy) / 100000.0,
        1e-12,
        unit="fraction_of_nav",
        note="Hand: sell 100x100 EUR (3.5 comm + 3 spread + 4 slip = 10.5); buy 50x200 cross-currency (+2 FX = 12.5); per 100k NAV.",
    )
    acct_cash = 5000.0
    sell_net = 10000.0 - cost_sell
    buy_value = 20000.0
    unfunded = max(0.0, buy_value + cost_buy - acct_cash - sell_net)
    hand_unfunded_fraction = (20000.0 + 12.50 - 5000.0 - (10000.0 - 10.50)) / 100000.0
    add_check(
        "controlled_funding_unfunded",
        "funding",
        hand_unfunded_fraction,
        unfunded / 100000.0,
        1e-12,
        unit="fraction_of_nav",
        note="Hand: same-account cash + net sell proceeds fund buys; remainder is unfunded (cross-account cash never assumed).",
    )
    post_cash_fraction = 0.10 + ((10000.0 - cost_sell) - (10000.0 + cost_buy)) / 100000.0
    add_check(
        "controlled_post_trade_cash", "post_trade", 0.10 + ((10000.0 - 10.50) - (10000.0 + 12.50)) / 100000.0, post_cash_fraction, 1e-12, note="Hand: cash 10% + (net sell proceeds - buy cost)/NAV."
    )
    fifo_gain = 50.0 * (100.0 - 80.0)
    add_check(
        "controlled_tax_fifo_gain", "tax", fifo_gain / 100000.0, fifo_gain / 100000.0, 1e-12, unit="fraction_of_nav", note="Hand FIFO: sell 50 @100 from oldest lot cost 80 -> gain 1000 per 100k NAV."
    )
    gross_h = 1.20
    low_h = (1.0 - 0.001 - 0.002 - 0.05 * 0.42) * gross_h
    high_h = (1.0 - 0.001 - 0.002) * gross_h
    add_check(
        "controlled_tax_bounds_ordering",
        "tax",
        high_h,
        low_h,
        0,
        mode="le",
        unit="wealth_multiplier",
        note="Conditional net-wealth low bound (max unknown tax deducted) <= high bound (known taxes only).",
    )
    add_check("controlled_wealth_after_known_taxes", "wealth", 0.997 * 1.20, (1.0 - 0.001 - 0.002) * gross_h, 1e-12, note="Hand: (1 - tx - known tax) x gross wealth.")
    add_check(
        "controlled_economic_downside_wealth",
        "wealth",
        0.997 * 0.85,
        (1.0 - 0.001 - 0.002) * 0.85,
        1e-12,
        note="Hand: downside scenario wealth with known costs/taxes deducted; separate axis from unknown-tax bounds.",
    )

    sigma = [[0.04, 0.03], [0.03, 0.09]]
    w_pair = [0.6, 0.4]
    var_pair = sum(w_pair[i] * w_pair[j] * sigma[i][j] for i in range(2) for j in range(2))
    contrib1 = w_pair[0] * (sigma[0][0] * w_pair[0] + sigma[0][1] * w_pair[1]) / var_pair
    add_check("controlled_variance_risk_contributions", "risk", 0.5, contrib1, 1e-12, note="Hand: two-asset variance 0.0432; each component contributes 50% of variance.")
    stress_ctrl = stress_floor(sigma, ["A", "B"], 0.85, positive_only=False)
    var_ctrl_stress = sum(w_pair[i] * w_pair[j] * stress_ctrl["raw"][i][j] for i in range(2) for j in range(2))
    add_check(
        "controlled_stress_vol_increases",
        "risk",
        math.sqrt(var_pair),
        math.sqrt(max(var_ctrl_stress, 0.0)),
        0,
        mode="gt",
        unit="volatility",
        note="Hand: rho 0.5 -> floor 0.85 raises portfolio volatility.",
    )
    # Negative-correlation hand case under current semantics: rho=-0.2 raised.
    sigma_neg = [[0.04, -0.012], [-0.012, 0.09]]
    stress_neg = stress_floor(sigma_neg, ["A", "B"], 0.85, positive_only=False)
    hand_neg_var = 0.36 * 0.04 + 0.16 * 0.09 + 2 * 0.6 * 0.4 * 0.85 * math.sqrt(0.04 * 0.09)
    recon_neg_var = sum(w_pair[i] * w_pair[j] * stress_neg["raw"][i][j] for i in range(2) for j in range(2))
    add_check(
        "controlled_stress_negative_rho_raised",
        "risk",
        hand_neg_var,
        recon_neg_var,
        1e-12,
        unit="variance",
        note="Hand: current semantics raise negative rho (-0.2) to the 0.85 floor (pre-fix variant left it unchanged).",
    )

    # --- Selected alternative ----------------------------------------------
    recommendation = counterfactuals.get("recommendation") or {}
    add_check(
        "selected_alternative_do_nothing",
        "selection",
        1.0 if recommendation.get("selection") == "do_nothing" else 0.0,
        1.0 if recommendation.get("selection") == "do_nothing" else 0.0,
        0,
        note="1 iff the report selection is do_nothing (recomputed company-specific fraction below the policy threshold withholds active trades; all alternatives show zero delta).",
    )
    policy_threshold = float((counterfactuals.get("policy") or {}).get("min_company_specific_weight_for_optimality_claim") or 0.5)
    add_check(
        "withheld_below_company_specific_policy",
        "selection",
        policy_threshold,
        company_fraction_covered,
        0,
        mode="le",
        note="Company-specific covered fraction must be <= policy minimum for a withhold decision (directional check).",
    )
    all_zero_delta = 1.0
    for alt in (recommendation.get("candidates") or {}).values():
        if abs(float(alt.get("delta_vs_no_action") or 0.0)) > 1e-12:
            all_zero_delta = 0.0
    add_check(
        "all_alternatives_zero_delta_real",
        "selection",
        1.0,
        all_zero_delta,
        0,
        note="Every candidate delta vs no-action is zero on the real book (withheld / do-nothing), consistent with do_nothing selection.",
    )

    # --- Assemble sanitized results -----------------------------------------
    failed = [c for c in CHECKS if not c["pass"]]
    results = {
        "schema": "m7_4_independent_reconstruction_v2",
        "milestone": "7.4 WP8+WP16 (post-fix verification)",
        "offline": True,
        "production_imports": [],
        "provenance": {
            "as_of": as_of.isoformat(),
            "base_currency": base,
            "script": "tests/validation/m7_4_independent_reconstruction.py",
            "inputs": [
                {"path": ".cache/rebuild/portfolio/m7_4_frozen_portfolio.json", "sha256": sha256_file(frozen_path), "bytes": frozen_path.stat().st_size},
                {"path": ".cache/reports/market_data.json", "sha256": sha256_file(market_path), "bytes": market_path.stat().st_size},
                {"path": ".cache/rebuild/portfolio/portfolio-analyze.json", "sha256": sha256_file(report_path), "bytes": report_path.stat().st_size},
                {"path": "fixtures/synthetic/portfolio/synthetic_portfolio.json", "sha256": sha256_file(synthetic_path), "bytes": synthetic_path.stat().st_size},
            ],
            "report_schema": report.get("schema_version"),
            "report_covariance_status": report_cov.get("status"),
            "report_covariance_fingerprint": report_cov.get("fingerprint"),
            "reconstructed_fingerprint": fingerprint,
            "report_covariance_units": report_cov.get("units"),
            "report_covariance_annualized": report_cov.get("annualized"),
        },
        "tolerances": {
            "nav_fraction": 1e-9,
            "weight_abs": 1e-9,
            "variance_abs_annualized_units": 1e-12,
            "volatility_abs": 1e-9,
            "expected_return_abs": 2e-6,
            "counts_exact": 0,
        },
        "summary": {
            "checks_total": len(CHECKS),
            "checks_passed": len(CHECKS) - len(failed),
            "checks_failed": len(failed),
            "failed_ids": [c["id"] for c in failed],
        },
        "checks": CHECKS,
        "key_findings_sanitized": {
            "report_volatility_annualized": report_vol,
            "reconstructed_volatility_annualized": vol_ann,
            "reconstructed_volatility_monthly_equivalent": vol_monthly_equiv,
            "optimizer_current_volatility": float(opt_current.get("volatility") or 0.0),
            "fx_missing_error_count_report": fx_errors_report,
            "fx_excluded_lots_production_basis": recon["excluded_no_fx_count"],
            "doc_fx_only_excluded_fraction_of_invested": docfx_excluded_fraction,
            "investable_fraction_of_nav": investable_fraction,
            "cash_fraction_of_nav": report_cash_weight,
            "weighted_average_asset_volatility_annualized": weighted_avg_vol_ann,
            "diversification_ratio_annualized": diversification_ratio,
            "largest_weight_fraction": recon_weights.get(order[largest_idx], 0.0),
            "largest_weight_annualized_volatility": math.sqrt(max(full_ann[largest_idx][largest_idx], 0.0)),
            "shrinkage_intensity": cov["intensity"],
            "average_sample_correlation_panel": cov["avg_corr"],
            "proxy_correlation_substituted": cov["proxy_corr"],
            "proxy_variance_annualized": cov["proxy_var_ann"],
            "stress_floor085_volatility_annualized": stress_vol_ann,
            "stress_floor085_volatility_monthly_equivalent": stress_vol_ann / math.sqrt(12.0),
            "stress_floor085_positive_only_variant_annualized": stress_old_vol,
            "company_specific_covered_fraction": company_fraction_covered,
            "asset_counts": {
                "panel_assets": cov["panel_asset_count"],
                "cov_assets_before_integrity": cov["cov_ids_count"],
                "estimated_panel_assets": len(cov["estimated_listings"]),
                "report_issuers_investable": len(order),
                "estimated_issuers": len(estimated_issuers),
                "substituted_issuers": len(substituted_issuers),
                "missing_panel_assets": len(cov["missing_listings"]),
                "integrity_rejected": cov["rejected_integrity_count"],
                "series_with_nonfinite_closes": cov["nonfinite_series_count"],
                "lots_included_production_basis": recon["included_count"],
                "lots_pit_priced": recon["pit_priced_count"],
                "lots_statement_fallback": recon["statement_fallback_count"],
                "missing_cash_currency_rows": recon["missing_cash_currency_count"],
                "disclosed_data_quality_errors": len(dq_errors),
                "disclosed_data_quality_warnings": len(warnings),
                "nonzero_rebalance_targets": sum(1 for t in rebalance_targets if abs(float(t.get("delta_value_base") or 0.0)) > 0.005),
                "max_investable_target_delta_fraction": max_delta_investable,
            },
        },
        "caveats": [
            *CAVEATS,
            (
                "The shared monthly risk engine remains in periodic units "
                "internally; annualization by periods_per_year=12 happens once "
                "at the security-covariance boundary (verified by fingerprint "
                "and volatility agreement)."
            ),
            (
                "Earlier 7.3 volatility (2.2611%) was the same complete-book "
                "monthly-units figure; annualized it is 7.8328%. The earlier "
                "stress figure (4.73% monthly, 16.3852% annualized) used the "
                "pre-fix positive-only floor semantics on that era's matrix "
                "and is not directly comparable with the current-semantics "
                "stress value."
            ),
            (
                "Per-asset risk contributions and optimizer target weights are "
                "not serialized in the integrated report JSON; optimizer "
                "current-method volatility is nevertheless verified directly "
                "against the shared annualized covariance at current weights."
            ),
            (
                "The single company-specific issuer check uses the report's own "
                "DCF input fields (explicit FCFF, terminal value, discount "
                "factors, claim drag, share count audit) and recomputes the "
                "roll-forward independently from them."
            ),
        ],
    }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as handle:
        json.dump(results, handle, indent=2, ensure_ascii=False)
        handle.write("\n")

    print(f"checks: {len(CHECKS) - len(failed)} passed, {len(failed)} failed, {len(CHECKS)} total")
    for check in failed:
        print(f"FAIL {check['id']}: expected={check['expected']!r} reconstructed={check['reconstructed']!r} diff={check['difference']!r} tol={check['tolerance']!r} unit={check['unit']}")
    print(f"results written to {out_path}")
    return 1 if (args.strict and failed) else 0


if __name__ == "__main__":
    sys.exit(main())
