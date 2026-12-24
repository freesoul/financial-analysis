# 7.2E-C3 — provider entitlement & cost assessment (quantified)

Read-only. No subscriptions purchased. Budget ceiling: €50/month project, €4 cumulative AI.

This complements the detailed live-probe audit at
`docs/audit/provider_entitlement_and_cost_benefit_audit_2026-12-24.md`. It records only the
conclusion needed for the acceptance decision.

## Which provider unlocks which issuers

| Route | Cost | Issuers unlocked (of 55 research-eligible) | Notes |
|---|---|---|---|
| SEC EDGAR (10-K/20-F) | €0 | 53 | Workhorse; works for US + foreign private issuers (ASML, Ferrari, Novo, TSMC ADR, …). |
| Finnhub `/search` (identity) | €0 (free tier) | resolves the German WKN lines → maps to the SEC filer above | Identity, not statements; the key that turns WKN codes into resolvable issuers. |
| OpenFIGI (ISIN/FIGI) | €0 (anon) | corroborates identity when an ISIN/FIGI is present | Broker snapshot currently stores no ISIN. |
| ESEF / filings.xbrl.org | €0 | +2 (Rheinmetall, Rolls-Royce ≈ 2.4% of NAV) | Policy exists, **not integrated** (a code task). |
| FMP Starter ($19/mo) | ~€17 | +0 | US-only; cannot key German WKN; no increment. |
| FMP Premium ($49/mo) | ~€45 | +1 (~0.1% NAV) | US/UK/CA only. |
| FMP Ultimate ($99/mo) | ~€91 | +2 (~2.4% NAV) | Global, but exceeds budget (>180% of €50). |
| EODHD Fundamentals ($59.99/mo) | ~€55 | +2 (~2.4% NAV) | Best value among paid, still closes only what free ESEF closes. |

## Conclusion

- The remaining coverage gap is **2 non-SEC EU/UK issuers (~2.4% of research-eligible NAV)** plus
  funds/ETC/cash (~28% of total NAV, correctly *ineligible* as not single operating companies).
- **No paid tier within the €50/month budget adds material incremental equity coverage.** FMP cannot
  resolve German WKN codes; the identity fix is Finnhub `/search` (free) + OpenFIGI (free).
- The single budget-fitting consolidation is EODHD EOD-Historical (~€18)/FMP Starter (~€17) for
  *prices*, not the requested fundamentals; neither increases assessed issuer coverage.
- **Do not purchase.** Integrate ESEF (code) to close the last ~2.4% of NAV at €0.
