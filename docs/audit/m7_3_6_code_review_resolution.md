# Milestone 7.3.6 — Independent code review and resolution log

Independent `code-reviewer` pass over the uncommitted implementation returned BLOCKER/HIGH/MEDIUM findings. All production fixes below were applied and verified **before** the frozen commit `63ee39c7c7ad9d6f866e91e384558354d4d2901f`; no production code changed after the holdout began.

| # | Severity | Finding | Resolution |
|---:|---|---|---|
| 1 | Blocker | `inline_xbrl.summarize_inline_xbrl_facts` could overwrite annual anchor flows with same-date Q4 flows and alias `accounting_all_periods` by end date only. | Anchor group selection now chooses the longest duration per flow key/end; `all_periods` stores the longest duration for each (key,end); regression test added (annual 100m beats Q4 30m). |
| 2 | High | Orchestrator used unreconciled segment/geography member sums as the consolidated denominator, passing partial groups as 100%. | Inline segment/geography groups are used only when `reconciliation.status == "reconciled"`; reported consolidated reference from the group is preferred over member sum; unreconciled rows are recorded and not used for SOTP/exposure shares. |
| 3 | High | Inline summary fallback could use older-period groups while labeling them current-period aligned. | Removed cross-period fallback; segment/geography groups are filtered to the anchor period; period-aligned flags require matching annual report date; geography rows carry the group's actual period end. |
| 4 | High | Inline `capex_intangible` was set after `capex` was aggregated, violating the decomposition invariant; alternative payment tags could be silently dropped. | Inline intangible capex now updates `capex_tangible`/`capex` consistently when the reported basis is decomposable; ambiguous/conflicting bases record an explicit issue and are not double-counted/addded. Conflicting dual payment tags remain refused with an issue. |
| 5 | High | Software bridge took the R&D-expensed branch before considering cash software payments. | Payment branch now precedes R&D-expensed; R&D-expensed conclusion only when no payment tags are present. |
| 6 | High | Same-day explicit-target refresh could erase previously recorded revisions and rewrite original target. | Added `_original_published`; explicit-target replacement only allowed for the original publication date, preserves revision history and evidence list. |
| 7 | High | Subtotal detection skipped groups >12 members and partial checks >6, leaving a Total row as a segment. | Total check now compares each member to the sum of all others for any group size; subset search capped only for partial subtotals; member-name conflicts are rejected explicitly. |
| 8 | Medium | Peer reinvestment summed `capex` and `capex_intangible`, double-counting when capex already includes intangibles. | Reinvestment now uses `capex + content_production` only. |
| 9 | Medium | `archetype_match` reused `segment_match`. | Computed independently from normalized subject/peer archetype/business-model labels. |
| 10 | Medium | Single segment revenue-growth guidance could be projected onto consolidated revenue with no weights. | Refused with `segment_guidance_coverage_incomplete` unless the segment label is consolidated/total/company-wide. |
| 11 | Medium | Revenue concept matched any tag containing "revenue" (CostOfRevenue, DeferredRevenue, RevenuePerShare...). | Added exclusion tokens for cost/deferred/per-share/growth/percentage/performance/liability concepts while allowing revenue/net sales tags. |
| 12 | Medium | News items ignored `published_at`; primary validation compared company_id case-sensitively; duplicate primary-tier conditions. | Added published_at/available_at fallbacks, case-insensitive company ID, required URL locator, simplified primary-tier gate; regression test for issuer-owned earnings excerpt. |
| 13 | Medium | Segment-scoped `by_metric` keys (`metric#segment`) were not parseable by driver forecast. | `_structured_candidate` splits `#segment` into base metric + segment hint; by_metric duplicates join the corresponding guidance group. |
| 14 | Medium | Partial horizon extrapolation mishandled internal year gaps. | Internal gaps are refused (`forward_path_internal_gap`); trailing years only are extrapolated at the last implied guided growth (documented constant-growth policy). |
| 15 | Medium | Quarterly observability used fixed calendar year/quarter end (failed non-December fiscal years). | Fiscal year-end month is inferred from annual series; fiscal quarter ends are derived for lag/observability checks; quarter actual matching handles fiscal year-end inference and quarter labels. |
| 16 | Medium | Geopolitical counterevidence matched unrelated records; restrictive rule words could be overridden by "benefit" terms. | Counterevidence is scoped to issuer evidence matching the jurisdiction/scope/risk tokens; negative/restrictive direction takes precedence. |
| 17 | Low | Identity-propagation exclusion could trigger when another shock moved the upstream line. | Exclusion requires a nonzero contribution from the specific upstream edge on the cause chain. |

## Remaining reviewed limitations (documented, not silently treated as fixed)

- Numeric transforms `ixt:numcommadecimal` / `ixt:numdotcomma` are not interpreted; foreign filers using those formats remain at risk (holdout TSM did not exhibit them).
- SEC revenue **frames** used for peer ranking are a current snapshot, not historical as-of restatements (documented limitation; not fixed in frozen implementation).
- Guidance `by_metric` still keys segments as `metric#segment`; driver forecast now parses them, but external consumers must use the separate `segment` field (documented).
- Missing/unknown inline availability is now refused for as-of queries; callers that omit availability get no facts rather than assumed availability.
- Inline XBRL support was extended from 10-K to 20-F during review; other foreign forms/6-K interim inline extraction remain limited.
- News primary-evidence validation still requires accessible, attributable, dated, subject-matched, primary-tier documents; it cannot verify an inaccessible headline.
- Holdout/depth evaluation subsequently found separate limitations (REIT `affo_multiple` crash, insurer/airline/energy/semiconductor canonicalization, segment-name matching spacing, ASML ISO country codes, ADBE depth regression); those were discovered after code freeze and are recorded, not patched.
