# pylint: disable=line-too-long,too-many-branches
"""Milestone 7.4 WP5 — selective invalidation across shared portfolio evidence consumers.

A change to one input class must invalidate only the derived work that actually depends on it:

* price-only refresh -> market/covariance/stress/optimization caches, never company research or
  management/guidance/thesis/red-flag AI conclusions;
* macro/factor update -> downstream shared-factor and stress consumers (the dependency cache's
  ``invalidate_factor`` closure), not unrelated company analyses;
* company evidence/filing/news change -> only that issuer's research and AI conclusions (plus
  consumers of that issuer's outputs), leaving other issuers' caches reusable;
* FX/corporate-action change -> currency/market/price caches for the affected listings only.

The AI conclusion cache is content-addressed by the effective analytical request (model, role,
prompt version, evidence, controls, cutoff). This module therefore reasons about *which consumers
are affected*; an unaffected consumer's cache key is necessarily unchanged because its evidence
payload is unchanged. The plan never deletes shared caches; it emits affected/unaffected sets and
reasons for the caller, and can mark dependency-cache consumers stale selectively.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ConsumerSpec:
    """Declarative dependency of a derived cache/consumer on portfolio inputs."""

    consumer_key: str
    kinds: frozenset[str]
    scope: str = "portfolio"
    issuer_ids: frozenset[str] | None = None
    factor_ids: frozenset[str] | None = None
    ai_role: bool = False

    @classmethod
    def from_dict(cls, payload: dict) -> "ConsumerSpec":
        """Build a spec from a JSON-serializable declaration."""
        issuers = payload.get("issuer_ids")
        factors = payload.get("factor_ids")
        return cls(
            consumer_key=str(payload.get("consumer_key") or ""),
            kinds=frozenset(str(k).casefold() for k in (payload.get("kinds") or []) if str(k)),
            scope=str(payload.get("scope") or "portfolio"),
            issuer_ids=frozenset(str(i) for i in issuers) if issuers is not None else None,
            factor_ids=frozenset(str(f) for f in factors) if factors is not None else None,
            ai_role=bool(payload.get("ai_role", False)),
        )


def default_consumers() -> list[dict]:
    """Default portfolio consumer catalog connecting input kinds to derived work."""
    return [
        {"consumer_key": "market_price", "kinds": ["price_only", "corporate_action", "fx"], "scope": "market"},
        {"consumer_key": "security_covariance", "kinds": ["price_only", "corporate_action"], "scope": "market"},
        {"consumer_key": "portfolio_risk", "kinds": ["price_only", "corporate_action"], "scope": "market"},
        {"consumer_key": "economic_factor_exposure", "kinds": ["macro_factor", "fx", "corporate_action"], "scope": "factor"},
        {"consumer_key": "integrated_stress", "kinds": ["price_only", "macro_factor", "fx", "corporate_action"], "scope": "factor"},
        {"consumer_key": "company_research", "kinds": ["company_evidence", "corporate_action"], "scope": "issuer"},
        {"consumer_key": "expected_return_company", "kinds": ["price_only", "company_evidence", "corporate_action"], "scope": "issuer"},
        {"consumer_key": "optimization", "kinds": ["price_only", "company_evidence", "corporate_action"], "scope": "issuer"},
        {"consumer_key": "report_render", "kinds": ["price_only", "company_evidence", "macro_factor", "fx", "corporate_action"], "scope": "portfolio"},
        {"consumer_key": "ai_role:thesis", "kinds": ["company_evidence", "corporate_action"], "scope": "issuer", "ai_role": True},
        {"consumer_key": "ai_role:management", "kinds": ["company_evidence"], "scope": "issuer", "ai_role": True},
        {"consumer_key": "ai_role:guidance", "kinds": ["company_evidence"], "scope": "issuer", "ai_role": True},
        {"consumer_key": "ai_role:red_flags", "kinds": ["company_evidence"], "scope": "issuer", "ai_role": True},
        {"consumer_key": "ai_role:adversarial_review", "kinds": ["price_only", "company_evidence", "corporate_action"], "scope": "portfolio", "ai_role": True},
        {"consumer_key": "ai_role:dependency", "kinds": ["macro_factor", "company_evidence"], "scope": "issuer_factor", "ai_role": True},
    ]

SCHEMA = "m7_4_selective_invalidation_v1"

__all__ = [
    "SCHEMA",
    "build_selective_invalidation_plan",
    "default_consumers",
]


def _asset_issuer(asset: str, asset_to_issuer: dict[str, str]) -> str | None:
    text = str(asset or "")
    if text in asset_to_issuer:
        return asset_to_issuer[text]
    if text.startswith("issuer:"):
        return text.split(":", 1)[1]
    if text.startswith("listing:"):
        return asset_to_issuer.get(text.split(":", 1)[1])
    return None


def build_selective_invalidation_plan(
    changes: list[dict] | None,
    *,
    consumers: list[dict] | None = None,
    dependency_cache=None,
    issuers: list[str] | None = None,
    asset_to_issuer: dict[str, str] | None = None,
    base_currency: str | None = None,
) -> dict:
    """Compute affected/unaffected derived consumers for a set of input changes.

    ``changes`` is a list of dicts with at least ``kind`` (``price_only``, ``fx``,
    ``macro_factor``, ``company_evidence``, ``corporate_action``) and optionally
    ``issuer_ids``, ``assets``, ``currencies``, ``factor_ids``. ``consumers`` may override the
    built-in portfolio consumer catalog. ``dependency_cache`` (a ``DependencyResultCache``)
    receives selective factor invalidation for ``macro_factor`` changes.
    """
    asset_map = {str(k): str(v) for k, v in (asset_to_issuer or {}).items()}
    raw_changes = [dict(item) for item in (changes or []) if isinstance(item, dict)]
    resolved: list[dict] = []
    for change in raw_changes:
        kind = str(change.get("kind") or "").strip().casefold()
        if kind in {"filing", "news", "company_news", "company_filing"}:
            kind = "company_evidence"
        issuers_for_change = {str(item) for item in (change.get("issuer_ids") or change.get("issuers") or []) if str(item)}
        for asset in change.get("assets") or []:
            issuer = _asset_issuer(asset, asset_map)
            if issuer:
                issuers_for_change.add(str(issuer))
        factors_for_change = {str(item) for item in (change.get("factor_ids") or ([change.get("factor_id")] if change.get("factor_id") else [])) if str(item)}
        resolved.append(
            {
                "kind": kind,
                "issuer_ids": issuers_for_change,
                "assets": [str(a) for a in (change.get("assets") or [])],
                "currencies": {str(c).upper() for c in (change.get("currencies") or []) if str(c)},
                "factor_ids": factors_for_change,
                "reason": change.get("reason"),
                "source": change.get("source"),
            }
        )

    catalog = consumers if consumers is not None else default_consumers()
    specs = [ConsumerSpec.from_dict(item) for item in catalog if isinstance(item, dict)]

    # Selectively invalidate shared-factor dependency cache consumers, if supplied.
    cache_invalidations: list[dict] = []
    cache_invalidated_keys: set[str] = set()
    if dependency_cache is not None and hasattr(dependency_cache, "invalidate_factor"):
        for change in resolved:
            if change["kind"] != "macro_factor":
                continue
            for factor_id in sorted(change["factor_ids"]):
                invalidated = list(dependency_cache.invalidate_factor(factor_id, reason=change.get("reason") or "macro_factor_updated") or [])
                cache_invalidated_keys.update(str(key) for key in invalidated)
                cache_invalidations.append({"factor_id": factor_id, "invalidated_consumers": invalidated})

    def _issuer_match(spec: ConsumerSpec, change: dict) -> bool:
        if spec.issuer_ids is None:
            return True
        changed = change["issuer_ids"]
        if changed:
            return bool(spec.issuer_ids & changed)
        # A portfolio-wide market refresh without issuer scope affects price-derived consumers.
        return change["kind"] in {"price_only", "corporate_action", "fx"}

    def _factor_match(spec: ConsumerSpec, change: dict) -> bool:
        if spec.factor_ids is None or not change["factor_ids"]:
            return True
        return bool(spec.factor_ids & change["factor_ids"])

    affected: list[dict] = []
    unaffected: list[dict] = []
    for spec in specs:
        reasons: list[str] = []
        matched_change_kinds: list[str] = []
        for change in resolved:
            if change["kind"] not in spec.kinds:
                continue
            if spec.scope == "issuer" and not _issuer_match(spec, change):
                continue
            if spec.scope == "factor" and not _factor_match(spec, change):
                continue
            if spec.scope == "issuer_factor" and change["kind"] == "macro_factor" and not _factor_match(spec, change):
                continue
            matched_change_kinds.append(change["kind"])
            detail = f"{change['kind']} change"
            if change["issuer_ids"]:
                detail += f" for issuer(s) {', '.join(sorted(change['issuer_ids']))}"
            if change["factor_ids"]:
                detail += f" for factor(s) {', '.join(sorted(change['factor_ids']))}"
            if change.get("reason"):
                detail += f" ({change['reason']})"
            reasons.append(detail)
        if spec.consumer_key in cache_invalidated_keys and not reasons:
            reasons.append("dependency_cache factor invalidation")
        affected_issuers = None
        if spec.scope in {"issuer", "issuer_factor"}:
            affected_issuers = set()
            for change in resolved:
                if change["kind"] in spec.kinds and change["issuer_ids"]:
                    affected_issuers.update(change["issuer_ids"])
        entry = {
            "consumer_key": spec.consumer_key,
            "scope": spec.scope,
            "ai_role": spec.ai_role,
            "affected": bool(reasons),
            "matched_change_kinds": sorted(set(matched_change_kinds)),
            "affected_issuer_ids": sorted(affected_issuers) if affected_issuers is not None else None,
            "reasons": reasons,
        }
        (affected if reasons else unaffected).append(entry)

    # Dependency cache consumers not present in the catalog are still reported.
    catalog_keys = {spec.consumer_key for spec in specs}
    for key in sorted(cache_invalidated_keys - catalog_keys):
        affected.append(
            {
                "consumer_key": key,
                "scope": "dependency_cache",
                "ai_role": False,
                "affected": True,
                "matched_change_kinds": ["macro_factor"],
                "reasons": ["dependency_cache transitive factor invalidation"],
            }
        )

    ai_affected = sorted(entry["consumer_key"] for entry in affected if entry.get("ai_role"))
    ai_reusable = sorted(entry["consumer_key"] for entry in unaffected if entry.get("ai_role"))
    ai_by_issuer = {}
    for issuer in issuers or []:
        required = sorted(
            entry["consumer_key"]
            for entry in affected
            if entry.get("ai_role") and (entry.get("affected_issuer_ids") is None or str(issuer) in entry.get("affected_issuer_ids", []))
        )
        all_roles = sorted(entry["consumer_key"] for entry in [*affected, *unaffected] if entry.get("ai_role"))
        ai_by_issuer[str(issuer)] = {
            "reanalysis_required_roles": required,
            "reusable_roles": [role for role in all_roles if role not in required],
        }
    company_change_issuers: set[str] = set()
    for change in resolved:
        if change["kind"] in {"company_evidence", "corporate_action"}:
            company_change_issuers.update(change["issuer_ids"])
    company_research_reuse = {}
    for issuer in issuers or []:
        company_research_reuse[str(issuer)] = str(issuer) not in company_change_issuers
    return {
        "schema": SCHEMA,
        "base_currency": (base_currency or None),
        "changes": [
            {
                **change,
                "issuer_ids": sorted(change["issuer_ids"]),
                "currencies": sorted(change["currencies"]),
                "factor_ids": sorted(change["factor_ids"]),
            }
            for change in resolved
        ],
        "affected_consumers": affected,
        "unaffected_consumers": unaffected,
        "dependency_cache_invalidations": cache_invalidations,
        "ai_cache": {
            "reanalysis_required_roles": ai_affected,
            "reusable_roles": ai_reusable,
            "by_issuer": ai_by_issuer,
            "note": (
                "AI conclusion cache keys are content-addressed by model/role/prompt/evidence/controls/cutoff; "
                "unaffected roles keep identical evidence payloads and therefore reuse cached conclusions without re-analysis."
            ),
        },
        "company_research_reusable_by_issuer": company_research_reuse,
        "unrelated_issuer_research_reusable": all(company_research_reuse.values()) if company_research_reuse else True,
        "never_deletes_shared_caches": True,
        "note": (
            "Selective invalidation reports affected and unaffected consumers; unaffected caches remain reusable. "
            "Price-only and macro-only refreshes do not invalidate unrelated company research or management/guidance/thesis/red-flag AI conclusions."
        ),
    }
