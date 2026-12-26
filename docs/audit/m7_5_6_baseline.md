# Milestone 7.5.6 — Verified baseline

**Analytical cutoff:** 2026-12-26T19:20:00Z (inherited from the frozen 7.5.5 snapshot).
**Machine-readable record:** `docs/audit/m7_5_6_baseline.json`.
**Frozen private copy:** `.cache/rebuild/portfolio/m7_5_6/baseline/` (gitignored; snapshot
sha256 `52eeaa1f588c4e52795f906ebc5c644b717a101336e8ecd14c5ce8e4071f76d5`,
manifest sha256 `45708a4031fd9feb26b403ad39393fd59d84e1a27a2efe4856c01c96663d45e7`,
checkpoint-A report sha256 `086381b794d7f6e9ba116331cee0b9a22d3a4d11648c03335ce1053b6b2b4990`).

## How this baseline was verified

The frozen 7.5.5 checkpoint-A report was **not** trusted from its summary alone. It was rebuilt
from the frozen snapshot and cached market data with the current production code:

```bash
INVEST_OFFLINE=1 python -m invest portfolio analyze \
  --portfolio .cache/rebuild/portfolio/m7_5_5/inputs/portfolio_snapshot.json \
  --market-data .cache/reports/market_data.json \
  --offline --as-of 2026-12-26 --out-dir <tmp> --format text
```

The offline rebuild (≈20.4 s, 0 AI calls) reproduced the frozen checkpoint-A summary exactly:
47 research-eligible issuers, 10 full-research / 34 statements-only / 3 missing documents,
5 publishable valuations (23.10% of research-eligible NAV), 0 allocation-eligible, identical
root-cause counts, and the same 4 classification issues (absolute NAV is retained only in the
gitignored private snapshot/report).
The rebuilt report was then copied into the frozen 7.5.6 baseline directory with SHA-256 hashes.

## Verified baseline capability table

| Capability | Issuers | Share of research-eligible issuers | Share of research-eligible NAV |
|---|---:|---:|---:|
| Research-eligible operating issuers | 47 | 100.0% | 100.0% |
| Usable financial statements | 41 | 87.2% | 88.6% |
| Interim or TTM usable | 34 | 72.3% | 82.8% |
| Full company research documents | 10 | 21.3% | 46.3% |
| Statements-only documents | 34 | 72.3% | — |
| Missing documents | 3 | 6.4% | 5.5% |
| Business model present | 10 | 21.3% | 46.3% |
| Management / governance evidence | 10 | 21.3% | 46.3% |
| Guidance evidence (with 7.5.5 free SEC acquisition) | 11 | 23.4% | 30.5% |
| Independent forecast | 10 | 21.3% | 46.3% |
| Peer comparison | 10 | 21.3% | 46.3% |
| Independent valuation present | 10 | 21.3% | 46.3% |
| **Publishable valuation** | **5** | **10.6%** | **23.1%** |
| Company-specific expected return | 5 | 10.6% | 23.1% |
| **Allocation eligible** | **0** | **0.0%** | **0.0%** |
| Purchase eligible | 0 | 0.0% | 0.0% |
| Quantified economic dependencies | 10 | 21.3% | 46.3% |

The 11-issuer guidance figure includes the six statements-only issuers whose guidance was
recovered at 7.5.5 checkpoint B (24 primary disclosures, 41 structured commitments) and cached;
checkpoint A without that acquisition records 5. The frozen baseline therefore matches the
7.5.5 acceptance capability table.

**Primary root causes (one per issuer, sums to 47):** insufficient management evidence 34;
unresolved claims 5; unsupported specialised methodology 4; missing company research 3;
unavailable external provider 1.

**Other verified baseline facts**

- Macro status `ok_with_stale` at 2026-12-24T16:38:00Z; sector view is a price-only cached
  ETF proxy view (operating/valuation cycle views absent).
- Reconciliation: `statement_reconciled` true for 4/47 issuers; balance-sheet reconciliation
  grade D for 38, E for 1, none recorded for 8.
- Weakest capital claims across 47 issuers: minority interest missing/unresolved 25/47;
  preferred equity missing/unresolved 21/47.
- All 5 publishable valuations are withheld from allocation by manual review and flags
  (high-severity adversarial challenges 5/5, high model uncertainty 2/5, insufficient
  red-flag coverage 2/5, inadequate peer sample 1/5).
- All 5 publishable expected returns are price-only (`distribution_available=false`,
  `unavailable_no_reported_distribution`).
- **Expected-return bound inconsistency:** the 5-year price-only conditional expected return
  for Netflix (`NFC`) is **-3.6979%** while its reported upside bound is **-5.5526%**
  (downside -5.8045%), so `central > upper` even though all three are negative. `NFC` is
  publishable; allocation eligibility remains 0 so no automated action consumed it.
- **Withheld full-research valuations (5):** ASML, MSF/Microsoft, AMZ/Amazon, 1YD/Broadcom,
  FB2A/Meta. All carry `point_estimate_refused_unbounded_claims`,
  `conditional_claim_bridge` and `claim_bounds_validation_incomplete`. In the cached documents,
  peer-derived bounds are present as conditional sensitivity only and are not accepted as
  publishable bounds (7.5.3 safeguard); unresolved issuer-specific items are minority
  interest, preferred stock, short-term investments / lease claim depending on issuer.

## Incorrect business classifications verified in code and cached documents

The four 7.5.5 classification issues are confirmed, and the root cause is broader than the
display label. The cached full-research documents were produced by the legacy
`company/analysis.py` path, whose `_tag_text` concatenates **all** evidence, including the
shared Section 232 "automobile and parts tariffs" condition event present in every issuer's
evidence pack. That shared-condition event contains "automobile", which matches the
`automotive` keyword, and `BUSINESS_MODEL_RULES` gives `{automotive}` precedence over
semiconductor, software, media, technology and internet rules. Micron additionally matches
`"shipments"` (bit shipments). The resulting labels:

| Cached document | Stored business-model label | Stated sector |
|---|---|---|
| ASML | automotive manufacturer | Technology |
| NVIDIA (NVD) | automotive manufacturer | Technology |
| Meta (FB2A) | automotive manufacturer | Communication Services |
| Micron | automotive manufacturer | Technology |
| Amazon (AMZ) | luxury automotive manufacturer with brand-led pricing and controlled volumes | Industrials (legacy sector also wrong) |
| Alphabet (ABEC) | subscription enterprise cloud software platform | Communication Services |
| Broadcom (1YD) | subscription enterprise cloud software platform | Technology |
| Microsoft (MSF) | subscription enterprise cloud software platform | Technology |

The unified `invest analyze` path (`analysis/classification.py` + `analysis/research.py`)
recomputes a scoped classification and canonical archetype; valuation, peers, red flags and
operating drivers consume the canonical archetype in the unified path, so the wrong legacy
string has not driven the carried-forward valuation methodology. It does leak into reporting
and is a fallback input to the accounting bridge when canonical fields are missing. The
generic repair is therefore to fix the legacy/scoped tag source and rule precedence, emit
canonical fields from `research.business_model`, reconcile conflicting cached labels instead
of trusting them, and add a spaced-evidence revalidation path (details in
`docs/audit/m7_5_6_classification_repair.md`).

## Frozen baseline purpose

All 7.5.6 checkpoints compare against these figures and the frozen private report. This
document intentionally contains only aggregate counts, percentages and public issuer names.
No holdings, weights, balances, tax lots or account identifiers were copied into tracked
files.
