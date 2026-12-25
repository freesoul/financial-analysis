# pylint: disable=cell-var-from-loop,consider-using-enumerate,duplicate-code,expression-not-assigned,import-outside-toplevel,line-too-long,missing-function-docstring,redefined-outer-name,too-many-arguments,too-many-branches,too-many-lines,too-many-locals,too-many-return-statements,too-many-statements,unused-argument,use-maxsplit-arg
"""Milestone 7.3B-8 — security-level hard and soft constraints.

Constraints are evaluated on *weights of NAV*.  Hard constraints are mandatory: an infeasible plan
returns ``feasible=False`` with the binding constraints and explanations and is never silently
relaxed.  Soft constraints are reported as utilised or breached but do not make a mandate
infeasible (they penalise/annotate the result).

This module is separate from the asset-class :mod:`invest.portfolio.constraints` engine used by
7.2; both coexist.

Supported (all optional, caller-supplied): no leverage, no short selling, min cash per broker, min
consolidated liquidity, asset-class ranges, individual/sector/regional/economic-dependency/currency
limits, max turnover, min worthwhile transaction size, restricted/non-tradable holdings, investment
eligibility, available capital and funding/settlement constraints.  Manual external assets are
preserved and never a funding source.

Milestone 7.4 WP11 adds an explicit ``constraint_enforcement`` catalog.  Every relevant constraint
is classified ``enforced`` (guaranteed by the solve itself), ``partially_enforced`` (a necessary
pre-solve bound and/or a post-solve hard evaluation, but not a full guarantee on the group total),
``unsupported`` (requested/mandatory but the data or mechanism to enforce it is unavailable) or
``not_applicable`` (not requested / nothing to constrain).  A constraint that is only reported is
never described as enforced.  Mandatory constraints (``mandatory_constraints`` config, plus the
inherent no-leverage hard rule when enabled) require status ``enforced``; anything less blocks an
authoritative recommendation in :mod:`invest.portfolio.optimizer`.
"""

from __future__ import annotations

from .allocation import ASSET_ORDER

DEFAULT_CONSTRAINTS = {
    "long_only": True,
    "no_leverage": True,
    "max_single_position": 0.15,
    "max_issuer_weight": None,
    "min_consolidated_cash": 0.02,
    "min_cash_per_broker": None,
    "max_turnover": 0.30,
    "min_trade_fraction": 0.005,
    "min_trade_value_base": 250.0,
    "max_sector_weight": None,
    "max_region_weight": None,
    "max_currency_weight": None,
    "max_asset_class_weight": None,
    "min_asset_class_weight": None,
    "max_factor_weight": None,
    "min_liquidity_score": None,
    "mandatory_constraints": [],
    "user_specified_constraints": {},
    "tax_lot_preference": None,
    "strategic_equity_lower": None,
    "strategic_equity_upper": None,
    "strategic_soft_target": None,
    "strategic_soft_lower": None,
    "strategic_soft_upper": None,
    "soft_settings": {
        "soft_turnover_penalty": 0.0,
        "soft_max_single_position": None,
        "strategic_soft_penalty": 2.0,
    },
}

# WP11 canonical constraint names.  The catalog always carries exactly these keys.
CANONICAL_CONSTRAINTS = (
    "no_leverage",
    "position_limits",
    "issuer_concentration",
    "sector_concentration",
    "geographic_exposure",
    "currency_exposure",
    "shared_economic_factor_exposure",
    "asset_class_limits",
    "liquidity_requirements",
    "turnover_limits",
    "broker_account_cash_reserves",
    "purchase_restrictions",
    "restricted_holdings",
    "locked_positions",
    "user_specified_constraints",
    "tax_lot_preferences",
)

CONSTRAINT_STATUSES = ("enforced", "partially_enforced", "unsupported", "not_applicable")

_CONSTRAINT_ALIASES = {
    "no_leverage": "no_leverage",
    "no_short_selling": "no_leverage",
    "long_only": "no_leverage",
    "position_limits": "position_limits",
    "max_single_position": "position_limits",
    "single_position_limit": "position_limits",
    "position_limit": "position_limits",
    "issuer_concentration": "issuer_concentration",
    "max_issuer_weight": "issuer_concentration",
    "max_issuer_concentration": "issuer_concentration",
    "sector_concentration": "sector_concentration",
    "max_sector_weight": "sector_concentration",
    "sector": "sector_concentration",
    "geographic_exposure": "geographic_exposure",
    "max_region_weight": "geographic_exposure",
    "max_geographic_weight": "geographic_exposure",
    "max_country_weight": "geographic_exposure",
    "region": "geographic_exposure",
    "geography": "geographic_exposure",
    "currency_exposure": "currency_exposure",
    "max_currency_weight": "currency_exposure",
    "currency": "currency_exposure",
    "shared_economic_factor_exposure": "shared_economic_factor_exposure",
    "max_factor_weight": "shared_economic_factor_exposure",
    "factor_exposure": "shared_economic_factor_exposure",
    "factor": "shared_economic_factor_exposure",
    "asset_class_limits": "asset_class_limits",
    "max_asset_class_weight": "asset_class_limits",
    "min_asset_class_weight": "asset_class_limits",
    "strategic_equity_band": "asset_class_limits",
    "liquidity_requirements": "liquidity_requirements",
    "min_liquidity_score": "liquidity_requirements",
    "min_liquidity": "liquidity_requirements",
    "liquidity": "liquidity_requirements",
    "turnover_limits": "turnover_limits",
    "max_turnover": "turnover_limits",
    "turnover": "turnover_limits",
    "broker_account_cash_reserves": "broker_account_cash_reserves",
    "min_cash_per_broker": "broker_account_cash_reserves",
    "per_broker_cash_reserves": "broker_account_cash_reserves",
    "purchase_restrictions": "purchase_restrictions",
    "purchase_permission": "purchase_restrictions",
    "restricted_holdings": "restricted_holdings",
    "restricted_assets": "restricted_holdings",
    "locked_positions": "locked_positions",
    "locked": "locked_positions",
    "user_specified_constraints": "user_specified_constraints",
    "user_constraints": "user_specified_constraints",
    "custom_constraints": "user_specified_constraints",
    "tax_lot_preferences": "tax_lot_preferences",
    "tax_lot_preference": "tax_lot_preferences",
    "tax_lot": "tax_lot_preferences",
}


def canonical_constraint_name(name) -> str:
    key = str(name or "").strip().lower()
    return _CONSTRAINT_ALIASES.get(key, key)


def _num(value):
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def merge_constraints(config: dict | None) -> dict:
    merged = {**DEFAULT_CONSTRAINTS, **(config or {})}
    merged["soft_settings"] = {**DEFAULT_CONSTRAINTS["soft_settings"], **((config or {}).get("soft_settings") or {})}
    # Normalise soft_settings supplied as a non-dict shape defensively.
    if not isinstance(merged.get("soft_settings"), dict):
        merged["soft_settings"] = dict(DEFAULT_CONSTRAINTS["soft_settings"])
    return merged


def _first_num(config: dict, keys) -> float | None:
    for key in keys:
        value = _num(config.get(key))
        if value is not None:
            return value
    return None


def mandatory_constraints_from_config(config: dict | None) -> list[str]:
    """Canonical mandatory constraint names from config.

    Sources: the ``mandatory_constraints`` (or ``mandatory_constraint_names``) list, individual
    ``require_<canonical>_enforced`` flags, and the inherent hard no-leverage rule when enabled.
    Unknown names are preserved (lowercased) so they surface as unsatisfied rather than vanishing.
    """
    cfg = merge_constraints(config)
    mandatory: set[str] = set()
    explicit = cfg.get("mandatory_constraints") or cfg.get("mandatory_constraint_names") or []
    if isinstance(explicit, (str, bytes)):
        explicit = [explicit]
    for item in explicit or []:
        mandatory.add(canonical_constraint_name(item))
    for canonical in CANONICAL_CONSTRAINTS:
        if cfg.get(f"require_{canonical}_enforced") is True:
            mandatory.add(canonical)
    if cfg.get("no_leverage", True) and cfg.get("long_only", True):
        mandatory.add("no_leverage")
    return sorted(mandatory)


def assess_mandatory_constraints(catalog: dict, config: dict | None) -> tuple[bool, list[str]]:
    """Return (satisfied, unsatisfied) — satisfied only when every mandatory constraint is enforced."""
    mandatory = mandatory_constraints_from_config(config)
    unsatisfied = [name for name in mandatory if (catalog.get(name) or {}).get("status") != "enforced"]
    return (not unsatisfied, unsatisfied)


def asset_class_key(asset_class: str | None) -> str:
    value = str(asset_class or "").lower()
    if value in {"equity", "adr", "reit", "equity_etf"}:
        return "equities"
    if value in {"government_bond", "short_duration", "money_market", "overnight_rate_etf"}:
        return "government_bonds"
    if value == "corporate_bond":
        return "corporate_bonds"
    if value == "cash":
        return "cash"
    if value in {"physical_precious_metal", "listed_precious_metal"}:
        return "gold"
    if value == "commodity":
        return "commodities"
    if value == "crypto":
        return "crypto"
    if value == "real_estate":
        return "real_estate"
    return "equities" if value else "other"


def _issuer_of(sid: str, row: dict) -> str:
    issuer = row.get("issuer_id") or row.get("issuer") or ""
    if issuer:
        return str(issuer)
    if str(sid).startswith("issuer:"):
        return str(sid).split(":", 1)[1]
    return str(sid)


def _liquidity_score(row: dict) -> float | None:
    for key in ("liquidity_score", "liquidity", "min_liquidity_score"):
        value = _num(row.get(key))
        if value is not None:
            return value
    return None


def _user_specified(config: dict) -> dict:
    raw = config.get("user_specified_constraints") or config.get("user_constraints") or config.get("custom_constraints") or {}
    return raw if isinstance(raw, dict) else {}


# Recognised user-specified group-limit structures -> (group kind).
_USER_GROUP_KINDS = {
    "max_sector_weight": "sector",
    "sector": "sector",
    "sectors": "sector",
    "max_region_weight": "region",
    "max_geographic_weight": "region",
    "max_country_weight": "region",
    "region": "region",
    "regions": "region",
    "geography": "region",
    "geographic": "region",
    "max_currency_weight": "currency",
    "currency": "currency",
    "currencies": "currency",
    "max_asset_class_weight": "asset_class",
    "min_asset_class_weight": "asset_class_min",
    "asset_class": "asset_class",
    "asset_classes": "asset_class",
    "max_issuer_weight": "issuer",
    "issuer": "issuer",
    "issuers": "issuer",
    "max_factor_weight": "factor",
    "factor": "factor",
    "factors": "factor",
}


def _user_group_limits(config: dict) -> tuple[dict[str, dict[str, float]], list[str]]:
    """Parse user-specified per-group limits into {kind: {group: limit}} plus unknown keys."""
    parsed: dict[str, dict[str, float]] = {}
    unknown: list[str] = []
    for key, value in _user_specified(config).items():
        kind = _USER_GROUP_KINDS.get(str(key).lower())
        if kind is None or not isinstance(value, dict):
            unknown.append(str(key))
            continue
        bucket = parsed.setdefault(kind, {})
        for group, limit in value.items():
            numeric = _num(limit)
            if numeric is not None:
                bucket[str(group)] = numeric
    return parsed, unknown


def _group_value(kind: str, sid: str, row: dict) -> str:
    if kind == "sector":
        return str(row.get("sector") or "Unknown")
    if kind == "region":
        return str(row.get("region") or row.get("geography") or row.get("operating_geography") or row.get("country") or row.get("domicile") or "Unknown")
    if kind == "currency":
        return str(row.get("currency") or row.get("trading_currency") or "Unknown")
    if kind == "asset_class":
        return asset_class_key(row.get("asset_class"))
    if kind == "issuer":
        return _issuer_of(sid, row)
    return "Unknown"


def _metadata_presence(metadata: dict, asset_ids, kind: str) -> tuple[int, int]:
    present = missing = 0
    for sid in asset_ids:
        row = metadata.get(sid) or {}
        if kind == "liquidity":
            ok = _liquidity_score(row) is not None
        elif kind == "issuer":
            ok = bool(row.get("issuer_id") or row.get("issuer") or str(sid).startswith("issuer:"))
        elif kind == "asset_class":
            ok = bool(row.get("asset_class"))
        elif kind == "factor":
            ok = True  # handled via factor_exposure presence, not metadata
        else:
            ok = bool(_group_value(kind, sid, row) != "Unknown")
        if ok:
            present += 1
        else:
            missing += 1
    return present, missing


def _entry(status: str, mechanism: str, evidence, reason: str, *, mandatory: bool, requested: bool) -> dict:
    return {
        "status": status,
        "mechanism": mechanism,
        "evidence": list(evidence) if isinstance(evidence, (list, tuple)) else [str(evidence)],
        "reason": reason,
        "mandatory": bool(mandatory),
        "requested": bool(requested),
    }


def build_constraint_enforcement(
    *,
    constraints: dict | None = None,
    weights: dict[str, float] | None = None,
    current_weights: dict[str, float] | None = None,
    metadata: dict[str, dict] | None = None,
    factor_exposure: dict[str, dict[str, float]] | None = None,
    per_broker_cash: dict[str, float] | None = None,
    restricted_assets: set[str] | None = None,
    tradable: dict[str, bool] | None = None,
    weight_bounds: dict[str, dict] | None = None,
    pre_solve_applied: set[str] | None = None,
    base: dict | None = None,
) -> dict:
    """Build the WP11 enforcement catalog.

    ``pre_solve_applied`` names canonical constraints for which the caller (the optimizer) applied
    a mechanism *inside* the solve (budget projection, per-asset upper bounds, locked bounds).
    Without it this catalog describes post-solve evaluation only and therefore never upgrades a
    group limit to ``enforced``.  Group-sum limits (sector/geo/currency/issuer/factor/asset-class)
    are at best ``partially_enforced`` even with pre-solve tightening, because the projector
    constrains per-asset upper bounds (a necessary condition) plus a post-solve group-total check,
    not the group total itself inside the projection.
    """
    config = merge_constraints(constraints)
    metadata = metadata or (base or {}).get("metadata") or {}
    mandatory = set(mandatory_constraints_from_config(config))
    pre = {canonical_constraint_name(n) for n in (pre_solve_applied or set())}
    asset_ids = list((weights or {}).keys()) or list((base or {}).get("investable_asset_ids") or []) or list(metadata.keys())
    if not asset_ids and base:
        asset_ids = list(base.get("investable_asset_ids") or [])
    catalog: dict[str, dict] = {}

    def add(name, status, mechanism, evidence, reason):
        catalog[name] = _entry(status, mechanism, evidence, reason, mandatory=name in mandatory, requested=status != "not_applicable")

    # --- no_leverage ---------------------------------------------------------------------------
    if config.get("no_leverage", True) and config.get("long_only", True):
        if "no_leverage" in pre:
            add(
                "no_leverage",
                "enforced",
                "pre_solve_long_only_budget_projection_plus_post_solve_total_weight_check",
                ["solver projects onto 0<=w<=upper with sum(w)<=deployable budget<=1; post-solve total checked"],
                "Long-only projection and the deployable-capital budget guarantee total weight cannot exceed 1.",
            )
        else:
            add(
                "no_leverage",
                "partially_enforced",
                "post_solve_total_weight_evaluation_only",
                ["standalone constraint evaluation checks sum(weights)+cash<=1 and non-negativity after the fact"],
                "Checked post-solve only in this context; the optimizer solve is what guarantees it pre-solve.",
            )
    else:
        add("no_leverage", "not_applicable", "none", ["no_leverage/long_only disabled in config"], "No-leverage rule disabled by caller.")

    # --- position_limits -----------------------------------------------------------------------
    max_single = _num(config.get("max_single_position"))
    if max_single is None:
        add("position_limits", "not_applicable", "none", ["max_single_position is None"], "No single-position limit configured.")
    elif "position_limits" in pre:
        add("position_limits", "enforced", "pre_solve_per_asset_upper_bound_in_projection", [f"max_single_position={max_single}"], "Every asset upper bound in the projection is capped at the limit.")
    else:
        add("position_limits", "partially_enforced", "post_solve_evaluation_only", [f"max_single_position={max_single}"], "Checked post-solve only in this context.")

    # --- helper for group limits ---------------------------------------------------------------
    def group_entry(canonical, requested_limit, kind, mechanism_pre, mechanism_post, extra_evidence=None):
        if requested_limit is None:
            add(canonical, "not_applicable", "none", [f"no {canonical} limit configured"], "Limit not configured.")
            return
        present, missing = _metadata_presence(metadata, asset_ids, kind)
        evidence = [*list(extra_evidence or []), f"limit={requested_limit}", f"metadata_present={present}/{present + missing}"]
        if kind == "factor":
            if not factor_exposure:
                add(canonical, "unsupported", "none", [*evidence, "no factor_exposure supplied"], "Factor limit configured but no factor exposure data was supplied; not enforced.")
            else:
                add(
                    canonical,
                    "partially_enforced",
                    mechanism_pre if canonical in pre else mechanism_post,
                    evidence,
                    "Factor total is checked post-solve; any pre-solve per-asset bound (limit/exposure) is necessary, not sufficient, because the factor total itself is not inside the projection.",
                )
            return
        if asset_ids and present == 0:
            add(canonical, "unsupported", "none", evidence, f"No {kind} metadata for any asset; the limit cannot be evaluated or enforced.")
        elif missing:
            add(
                canonical,
                "partially_enforced",
                mechanism_pre if canonical in pre else mechanism_post,
                [*evidence, f"missing_{kind}={missing}"],
                f"Metadata missing for {missing} asset(s) (grouped as Unknown); enforcement is incomplete for those assets.",
            )
        else:
            add(
                canonical,
                "partially_enforced",
                mechanism_pre if canonical in pre else mechanism_post,
                evidence,
                "Group total is checked post-solve; any pre-solve per-asset upper bound is necessary, not sufficient, because the group total itself is not inside the projection.",
            )

    # --- issuer_concentration ------------------------------------------------------------------
    issuer_limit = _first_num(config, ("max_issuer_weight", "max_issuer_concentration"))
    if issuer_limit is None:
        add(
            "issuer_concentration",
            "not_applicable",
            "none",
            ["no separate max_issuer_weight configured; max_single_position is reported under position_limits"],
            "No issuer-concentration limit configured.",
        )
    else:
        group_entry("issuer_concentration", issuer_limit, "issuer", "pre_solve_per_asset_upper_bound_to_issuer_limit_plus_post_solve_issuer_total", "post_solve_issuer_total_evaluation_only")

    # --- sector / geographic / currency --------------------------------------------------------
    group_entry(
        "sector_concentration",
        _num(config.get("max_sector_weight")),
        "sector",
        "pre_solve_per_asset_upper_bound_to_sector_limit_plus_post_solve_sector_total",
        "post_solve_sector_total_evaluation_only",
    )
    geo_limit = _first_num(config, ("max_region_weight", "max_geographic_weight", "max_country_weight"))
    group_entry("geographic_exposure", geo_limit, "region", "pre_solve_per_asset_upper_bound_to_region_limit_plus_post_solve_region_total", "post_solve_region_total_evaluation_only")
    currency_limit = _num(config.get("max_currency_weight"))
    currency_evidence = ["trading_currency_from_metadata"]
    economic_present = sum(1 for row in (metadata or {}).values() if row.get("economic_currency") or row.get("exposure_currency"))
    if economic_present:
        currency_evidence.append(f"economic_currency_metadata_present={economic_present} (preserved separately from trading currency)")
    # Currency entry needs the evidence tweak; build manually via group_entry then amend.
    group_entry(
        "currency_exposure",
        currency_limit,
        "currency",
        "pre_solve_per_asset_upper_bound_to_trading_currency_limit_plus_post_solve_currency_total",
        "post_solve_trading_currency_total_evaluation_only",
        extra_evidence=currency_evidence,
    )

    # --- shared economic factor ----------------------------------------------------------------
    group_entry(
        "shared_economic_factor_exposure",
        _num(config.get("max_factor_weight")),
        "factor",
        "pre_solve_per_asset_upper_bound_to_factor_limit_over_exposure_plus_post_solve_factor_total",
        "post_solve_factor_total_evaluation_only",
    )

    # --- asset_class_limits --------------------------------------------------------------------
    max_class = _num(config.get("max_asset_class_weight"))
    min_class = config.get("min_asset_class_weight") or {}
    strategic_band = _num(config.get("strategic_equity_lower")) is not None or _num(config.get("strategic_equity_upper")) is not None
    if max_class is None and not min_class and not strategic_band:
        add("asset_class_limits", "not_applicable", "none", ["no asset-class min/max or strategic band configured"], "No asset-class limits configured.")
    else:
        present, missing = _metadata_presence(metadata, asset_ids, "asset_class")
        evidence = [
            f"max_asset_class_weight={max_class}",
            f"min_asset_class_weight={min_class}",
            f"strategic_band_present={strategic_band}",
            f"asset_class_metadata_present={present}/{present + missing}",
        ]
        if asset_ids and present == 0:
            add("asset_class_limits", "unsupported", "none", evidence, "Asset-class metadata missing for all assets; limits cannot be enforced.")
        else:
            mechanism = (
                "pre_solve_budget_cap_for_strategic_upper_plus_per_asset_upper_bound_plus_post_solve_class_totals"
                if canonical_is_pre(pre, "asset_class_limits")
                else "post_solve_class_total_evaluation_only"
            )
            add(
                "asset_class_limits",
                "partially_enforced",
                mechanism,
                evidence,
                (
                    "Strategic upper band is enforced via the deployable budget cap pre-solve; class/sector-style totals and any strategic "
                    "lower band are checked post-solve (lower band also via min-total projection in the optimizer when feasible)."
                ),
            )

    # --- liquidity -----------------------------------------------------------------------------
    liq_threshold = _first_num(config, ("min_liquidity_score", "min_liquidity"))
    if liq_threshold is None:
        add("liquidity_requirements", "not_applicable", "none", ["no min_liquidity_score configured"], "No liquidity requirement configured.")
    else:
        present, missing = _metadata_presence(metadata, asset_ids, "liquidity")
        evidence = [f"min_liquidity_score={liq_threshold}", f"liquidity_metadata_present={present}/{present + missing}"]
        if asset_ids and present == 0:
            add("liquidity_requirements", "unsupported", "none", evidence, "Liquidity requirement configured but no liquidity metadata supplied.")
        elif "liquidity_requirements" in pre:
            add(
                "liquidity_requirements",
                "partially_enforced",
                "pre_solve_no_increase_for_below_threshold_assets_plus_post_solve_check",
                evidence,
                "Below-threshold assets cannot be increased in the solve; existing illiquid holdings and portfolio-average liquidity are not guaranteed by the projection.",
            )
        else:
            add(
                "liquidity_requirements",
                "partially_enforced",
                "post_solve_increase_check_only",
                evidence,
                "Post-solve check that illiquid assets were not increased; not prevented inside a standalone evaluation.",
            )

    # --- turnover --------------------------------------------------------------------------------
    max_turnover = _num(config.get("max_turnover"))
    if max_turnover is None:
        add("turnover_limits", "not_applicable", "none", ["max_turnover is None"], "No turnover limit configured.")
    elif "turnover_limits" in pre:
        add(
            "turnover_limits",
            "partially_enforced",
            "pre_solve_necessary_per_asset_delta_bounds_plus_post_solve_l1_check",
            [f"max_turnover={max_turnover}", "per-asset |delta|<=2*max_turnover is necessary, not sufficient"],
            "Pre-solve delta bounds plus the post-solve L1 turnover check; the L1 total itself is not inside the projection.",
        )
    else:
        add(
            "turnover_limits",
            "partially_enforced",
            "post_solve_l1_evaluation_only",
            [f"max_turnover={max_turnover}"],
            "Turnover is measured and flagged post-solve; a standalone evaluation cannot prevent it.",
        )

    # --- broker-account cash reserves ------------------------------------------------------------
    min_per_broker = _num(config.get("min_cash_per_broker"))
    if min_per_broker is None:
        add(
            "broker_account_cash_reserves",
            "not_applicable",
            "none",
            [f"min_consolidated_cash={config.get('min_consolidated_cash')} is enforced via the optimizer budget, not per-broker"],
            "No per-broker cash reserve configured.",
        )
    elif per_broker_cash:
        breaches = {b: v for b, v in per_broker_cash.items() if _num(v) is not None and float(v) < min_per_broker - 1e-9}
        add(
            "broker_account_cash_reserves",
            "partially_enforced",
            "post_solve_per_broker_check_plus_consolidated_budget_floor",
            [f"min_cash_per_broker={min_per_broker}", f"brokers_checked={sorted(per_broker_cash)}", f"breaches={sorted(breaches)}"],
            "Per-broker cash is checked post-solve when data is supplied; the security solve trades consolidated NAV weights and cannot allocate cash per broker.",
        )
    else:
        add(
            "broker_account_cash_reserves",
            "unsupported",
            "none",
            [f"min_cash_per_broker={min_per_broker}", "no per_broker_cash data supplied"],
            "Per-broker reserve configured but no per-broker cash data supplied; not enforced.",
        )

    # --- purchase_restrictions -------------------------------------------------------------------
    bounds = weight_bounds or {}
    bounded_assets = [sid for sid, row in bounds.items() if isinstance(row, dict) and ("upper" in row or row.get("locked"))]
    if bounded_assets and "purchase_restrictions" in pre:
        add(
            "purchase_restrictions",
            "enforced",
            "pre_solve_permission_weight_bounds_in_projection",
            [f"bounded_assets={sorted(bounded_assets)}"],
            "Purchase-blocked upper bounds are inside the projection, so blocked assets cannot rise above current weight.",
        )
    elif bounded_assets:
        add(
            "purchase_restrictions",
            "partially_enforced",
            "post_solve_bounds_check_only",
            [f"bounded_assets={sorted(bounded_assets)}"],
            "Bounds were supplied but this standalone evaluation only checks them after the fact.",
        )
    elif tradable:
        add("purchase_restrictions", "partially_enforced", "post_solve_tradable_check_only", [f"tradable_entries={len(tradable)}"], "Tradability is checked post-solve only in this context.")
    else:
        add(
            "purchase_restrictions",
            "not_applicable",
            "none",
            ["no permission weight_bounds/tradable supplied to the optimizer"],
            "No purchase restrictions supplied; the caller (decision engine) normally supplies permission bounds.",
        )

    # --- restricted_holdings ---------------------------------------------------------------------
    restricted_set = set(restricted_assets or set())
    base_restricted = _base_restricted_ids(base)
    if (restricted_set or base_restricted) and ("restricted_holdings" in pre or base is not None):
        ids = sorted(restricted_set | base_restricted)
        add(
            "restricted_holdings",
            "enforced",
            "excluded_from_investable_universe_and_preserved_in_nav_or_pre_solve_bounds",
            [f"restricted_assets={ids}"],
            "Restricted holdings are held out of the investable universe (or locked by bounds) and preserved in NAV; they cannot fund purchases.",
        )
    elif restricted_set:
        add(
            "restricted_holdings",
            "partially_enforced",
            "post_solve_preservation_check_only",
            [f"restricted_assets={sorted(restricted_set)}"],
            "Preservation is checked post-solve only in this context.",
        )
    else:
        add("restricted_holdings", "not_applicable", "none", ["no restricted holdings present/supplied"], "No restricted holdings to preserve.")

    # --- locked_positions ------------------------------------------------------------------------
    locked_assets = [sid for sid, row in bounds.items() if isinstance(row, dict) and row.get("locked")]
    if locked_assets and "locked_positions" in pre:
        add(
            "locked_positions",
            "enforced",
            "pre_solve_lower_equals_upper_equals_current_in_projection",
            [f"locked_assets={sorted(locked_assets)}"],
            "Locked assets have lower==upper==current inside the projection and cannot move.",
        )
    elif locked_assets:
        add("locked_positions", "partially_enforced", "post_solve_bounds_check_only", [f"locked_assets={sorted(locked_assets)}"], "Locked bounds supplied but only checked post-solve in this context.")
    elif tradable and any(v is False for v in tradable.values()):
        add(
            "locked_positions",
            "partially_enforced",
            "post_solve_nontradable_unchanged_check_only",
            [f"nontradable={sorted(s for s, v in tradable.items() if v is False)}"],
            "Non-tradable positions are checked unchanged post-solve only.",
        )
    else:
        add("locked_positions", "not_applicable", "none", ["no locked bounds/non-tradable positions supplied"], "No locked positions to constrain.")

    # --- user_specified_constraints --------------------------------------------------------------
    user_raw = _user_specified(config)
    parsed_user, unknown_user = _user_group_limits(config)
    if not user_raw:
        add("user_specified_constraints", "not_applicable", "none", ["user_specified_constraints not configured"], "No user-specified constraints configured.")
    elif unknown_user and not parsed_user:
        add("user_specified_constraints", "unsupported", "none", [f"unknown_keys={unknown_user}"], "User-specified constraints use keys this solver does not understand; not enforced.")
    else:
        evidence = [f"recognised={sorted(parsed_user)}"]
        if unknown_user:
            evidence.append(f"unrecognised_keys={unknown_user}")
        usable = True
        for kind in parsed_user:
            map_kind = "factor" if kind == "factor" else kind
            if map_kind == "factor":
                if not factor_exposure:
                    usable = False
            else:
                p, _m = _metadata_presence(metadata, asset_ids, "asset_class" if kind in ("asset_class", "asset_class_min") else kind)
                if asset_ids and p == 0:
                    usable = False
        if not usable:
            add("user_specified_constraints", "unsupported", "none", evidence, "User-specified limits reference metadata/exposure that was not supplied.")
        else:
            mechanism = "pre_solve_per_asset_upper_bound_to_user_group_limit_plus_post_solve_group_total" if "user_specified_constraints" in pre else "post_solve_group_total_evaluation_only"
            add(
                "user_specified_constraints",
                "partially_enforced",
                mechanism,
                evidence,
                "Recognised per-group limits get a necessary per-asset pre-solve bound plus a post-solve group-total check" + ("; unrecognised keys are not enforced." if unknown_user else "."),
            )

    # --- tax_lot_preferences ---------------------------------------------------------------------
    tax_pref = config.get("tax_lot_preference") or config.get("tax_lot_preferences") or config.get("prefer_tax_efficient_lots")
    if tax_pref is None:
        add("tax_lot_preferences", "not_applicable", "none", ["no tax-lot preference configured"], "No tax-lot preference configured.")
    else:
        add(
            "tax_lot_preferences",
            "unsupported",
            "lot_selection_downstream_in_multiaccount_not_in_security_solve",
            [f"tax_lot_preference={tax_pref!r}", "security optimizer solves NAV weights, not lots"],
            "Tax-lot selection happens downstream when trades are built; the security-level weight solve cannot enforce a lot preference. Not enforced here.",
        )

    # Guarantee canonical completeness/order.
    return {name: catalog[name] for name in CANONICAL_CONSTRAINTS}


def canonical_is_pre(pre: set[str], name: str) -> bool:
    return name in pre


def _base_restricted_ids(base: dict | None) -> set[str]:
    if not base:
        return set()
    ids: set[str] = set()
    for holding in (base.get("holdings") or {}).values():
        reasons = holding.get("reasons") or []
        if holding.get("investable") is False and ("non_tradable_or_restricted" in reasons or holding.get("restricted")):
            ids.add(str(holding.get("asset_id") or ""))
    for row in base.get("excluded_holdings") or []:
        if "non_tradable_or_restricted" in (row.get("reasons") or []):
            ids.add(str(row.get("asset_id") or ""))
    ids.discard("")
    return ids


def evaluate_constraints(
    weights: dict[str, float],
    *,
    constraints: dict | None = None,
    current_weights: dict[str, float] | None = None,
    metadata: dict[str, dict] | None = None,
    factor_exposure: dict[str, dict[str, float]] | None = None,
    cash_weight: float | None = None,
    per_broker_cash: dict[str, float] | None = None,
    restricted_assets: set[str] | None = None,
    tradable: dict[str, bool] | None = None,
    weight_bounds: dict[str, dict] | None = None,
    base: dict | None = None,
) -> dict:
    """Evaluate hard and soft constraints on target weights.

    ``weights`` maps security id -> NAV weight. ``metadata[sid]`` may carry
    ``asset_class``, ``sector``, ``region``, ``currency`` (trading), ``economic_currency``,
    ``issuer_id`` and ``liquidity_score``. ``factor_exposure`` maps
    security id -> {factor_id: exposure weight} (gross economic exposure per factor).

    The returned ``constraint_enforcement`` catalog describes this standalone evaluation
    (post-solve checks); the optimizer replaces it with the pre-solve-aware catalog.
    """
    config = merge_constraints(constraints)
    metadata = metadata or {}
    current_weights = current_weights or {}
    tradable = tradable or {}
    restricted_assets = restricted_assets or set()
    violations = []
    soft_breaches = []
    binding = []

    def hard(name: str, detail: dict) -> None:
        violations.append({"constraint": name, "severity": "hard", **detail})
        binding.append(name)

    total = sum(weights.values()) + (cash_weight if cash_weight is not None else 0.0)
    negatives = {sid: w for sid, w in weights.items() if w < -1e-9}
    if config.get("long_only", True) and negatives:
        hard("no_short_selling", {"weights": negatives})
    if config.get("no_leverage", True) and total > 1.0 + 1e-6:
        hard("no_leverage", {"total_weight": total})
    max_single = _num(config.get("max_single_position"))
    if max_single is not None:
        over = {sid: w for sid, w in weights.items() if w > max_single + 1e-9}
        if over:
            hard("max_single_position", {"limit": max_single, "violations": over})
    issuer_limit = _first_num(config, ("max_issuer_weight", "max_issuer_concentration"))
    if issuer_limit is not None:
        totals = _group_totals(weights, metadata, "issuer")
        over = {group: value for group, value in totals.items() if value > issuer_limit + 1e-9}
        if over:
            hard("max_issuer_weight", {"limit": issuer_limit, "groups": over})
    for sid, weight in weights.items():
        if sid in restricted_assets and weight < (current_weights.get(sid, 0.0) - 1e-9):
            hard("restricted_holding_preserved", {"security": sid, "target": weight, "current": current_weights.get(sid, 0.0)})
        if tradable.get(sid) is False and abs(weight - current_weights.get(sid, weight)) > 1e-9:
            hard("non_tradable_unchanged", {"security": sid})
    min_cash = _num(config.get("min_consolidated_cash"))
    effective_cash = cash_weight if cash_weight is not None else max(0.0, 1.0 - sum(weights.values()))
    if min_cash is not None and effective_cash < min_cash - 1e-9:
        hard("min_consolidated_cash", {"required": min_cash, "actual": effective_cash})
    if per_broker_cash:
        floor = _num(config.get("min_cash_per_broker")) or 0.0
        breaches = {broker: value for broker, value in per_broker_cash.items() if _num(value) is not None and float(value) < floor - 1e-9}
        if breaches:
            hard("min_cash_per_broker", {"required": floor, "violations": breaches})
    max_turnover = _num(config.get("max_turnover"))
    if max_turnover is not None and current_weights:
        turnover = turnover_of(weights, current_weights)
        if turnover is not None and turnover > max_turnover + 1e-9:
            hard("max_turnover", {"limit": max_turnover, "turnover": turnover})
    for group_key, limit_key in (
        ("sector", "max_sector_weight"),
        ("region", "max_region_weight"),
        ("currency", "max_currency_weight"),
        ("asset_class", "max_asset_class_weight"),
    ):
        limit = _num(config.get(limit_key))
        if limit is None:
            continue
        totals = _group_totals(weights, metadata, group_key)
        over = {group: value for group, value in totals.items() if value > limit + 1e-9}
        if over:
            hard(limit_key, {"limit": limit, "groups": over})
    # Geographic aliases share the region totals.
    geo_limit = _first_num(config, ("max_geographic_weight", "max_country_weight"))
    if geo_limit is not None and _num(config.get("max_region_weight")) is None:
        totals = _group_totals(weights, metadata, "region")
        over = {group: value for group, value in totals.items() if value > geo_limit + 1e-9}
        if over:
            hard("max_geographic_weight", {"limit": geo_limit, "groups": over})
    minima = config.get("min_asset_class_weight") or {}
    if minima:
        class_totals = _class_totals(weights, metadata)
        for asset_class, minimum in minima.items() if isinstance(minima, dict) else []:
            if class_totals.get(asset_class, 0.0) < float(minimum) - 1e-9:
                hard("min_asset_class_weight", {"asset_class": asset_class, "required": float(minimum), "actual": class_totals.get(asset_class, 0.0)})
    factor_limit = _num(config.get("max_factor_weight"))
    if factor_limit is not None and factor_exposure:
        factor_totals: dict[str, float] = {}
        for sid, weight in weights.items():
            for factor, exposure in (factor_exposure.get(sid) or {}).items():
                factor_totals[factor] = factor_totals.get(factor, 0.0) + weight * float(exposure)
        over = {factor: value for factor, value in factor_totals.items() if value > factor_limit + 1e-9}
        if over:
            hard("max_factor_weight", {"limit": factor_limit, "factors": over})
    # User-specified per-group limits (post-solve hard evaluation).
    parsed_user, _unknown_user = _user_group_limits(config)
    for kind, limits in parsed_user.items():
        if kind == "factor":
            if factor_exposure:
                factor_totals = {}
                for sid, weight in weights.items():
                    for factor, exposure in (factor_exposure.get(sid) or {}).items():
                        factor_totals[factor] = factor_totals.get(factor, 0.0) + weight * float(exposure)
                over = {g: v for g, v in factor_totals.items() if g in limits and v > limits[g] + 1e-9}
                if over:
                    hard("user_specified:max_factor_weight", {"limits": limits, "groups": over})
            continue
        totals = _group_totals(weights, metadata, "asset_class" if kind in ("asset_class", "asset_class_min") else kind)
        if kind == "asset_class_min":
            under = {g: v for g, v in totals.items() if g in limits and v < limits[g] - 1e-9}
            missing = {g: 0.0 for g in limits if g not in totals}
            under.update(missing)
            if under:
                hard("user_specified:min_asset_class_weight", {"limits": limits, "groups": under})
        else:
            over = {g: v for g, v in totals.items() if g in limits and v > limits[g] + 1e-9}
            if over:
                hard(f"user_specified:{kind}", {"limits": limits, "groups": over})
    # Liquidity: an increase in a below-threshold asset is a hard breach when data exists.
    liq_threshold = _first_num(config, ("min_liquidity_score", "min_liquidity"))
    if liq_threshold is not None and current_weights:
        illiquid_increases = {
            sid: w
            for sid, w in weights.items()
            if w > current_weights.get(sid, 0.0) + 1e-9 and (_liquidity_score(metadata.get(sid) or {}) is not None and _liquidity_score(metadata.get(sid) or {}) < liq_threshold - 1e-12)
        }
        if illiquid_increases:
            hard("min_liquidity_for_increases", {"limit": liq_threshold, "violations": illiquid_increases})
    # Strategic equity band on the investable weight sum (optimizer passes band already
    # adjusted for fixed/non-investable equity weight).
    investable_total = sum(weights.values())
    strat_lower = _num(config.get("strategic_equity_lower"))
    strat_upper = _num(config.get("strategic_equity_upper"))
    if strat_lower is not None and investable_total < strat_lower - 1e-9:
        hard("strategic_equity_lower", {"required": strat_lower, "actual": investable_total})
    if strat_upper is not None and investable_total > strat_upper + 1e-9:
        hard("strategic_equity_upper", {"limit": strat_upper, "actual": investable_total})
    soft_max_single = _num((config.get("soft_settings") or {}).get("soft_max_single_position"))
    if soft_max_single is not None:
        for sid, weight in weights.items():
            if weight > soft_max_single + 1e-9:
                soft_breaches.append({"constraint": "soft_max_single_position", "security": sid, "weight": weight, "target": soft_max_single})
    soft_target = _first_num(config, ("strategic_soft_target", "soft_equity_target"))
    soft_lower = _first_num(config, ("strategic_soft_lower", "soft_equity_lower"))
    soft_upper = _first_num(config, ("strategic_soft_upper", "soft_equity_upper"))
    if soft_target is not None or soft_lower is not None or soft_upper is not None:
        outside = (soft_lower is not None and investable_total < soft_lower - 1e-9) or (soft_upper is not None and investable_total > soft_upper + 1e-9)
        if outside:
            soft_breaches.append({"constraint": "strategic_soft_preference", "target": soft_target, "lower": soft_lower, "upper": soft_upper, "actual": investable_total})
    catalog = build_constraint_enforcement(
        constraints=config,
        weights=weights,
        current_weights=current_weights,
        metadata=metadata,
        factor_exposure=factor_exposure,
        per_broker_cash=per_broker_cash,
        restricted_assets=restricted_assets,
        tradable=tradable,
        weight_bounds=weight_bounds,
        base=base,
    )
    mandatory_satisfied, unsatisfied = assess_mandatory_constraints(catalog, config)
    feasible = not violations
    return {
        "feasible": feasible,
        "hard_violations": violations,
        "soft_breaches": soft_breaches,
        "binding_constraints": sorted(set(binding)),
        "cash_weight": effective_cash,
        "total_weight": total,
        "turnover": turnover_of(weights, current_weights),
        "constraint_enforcement": catalog,
        "mandatory_constraints": mandatory_constraints_from_config(config),
        "mandatory_constraints_satisfied": mandatory_satisfied,
        "unsatisfied_mandatory_constraints": unsatisfied,
        "authoritative_recommendation_eligible": bool(mandatory_satisfied and feasible),
        "note": (
            "Hard constraints are mandatory; an infeasible plan is returned with binding constraints rather than silently relaxed. "
            "constraint_enforcement describes this post-solve evaluation; the optimizer supplies the pre-solve-aware catalog."
        ),
    }


def turnover_of(weights: dict[str, float], current: dict[str, float] | None) -> float | None:
    if not current:
        return None
    keys = set(weights) | set(current)
    return sum(abs(weights.get(k, 0.0) - current.get(k, 0.0)) for k in keys) / 2.0


def _group_totals(weights: dict[str, float], metadata: dict[str, dict], key: str) -> dict[str, float]:
    totals: dict[str, float] = {}
    for sid, weight in weights.items():
        if key == "issuer":
            group = _issuer_of(sid, metadata.get(sid) or {})
        elif key == "asset_class":
            group = asset_class_key((metadata.get(sid) or {}).get("asset_class"))
        else:
            group = _group_value(key, sid, metadata.get(sid) or {})
        totals[group] = totals.get(group, 0.0) + weight
    return totals


def _class_totals(weights: dict[str, float], metadata: dict[str, dict]) -> dict[str, float]:
    totals: dict[str, float] = {name: 0.0 for name in ASSET_ORDER}
    for sid, weight in weights.items():
        key = asset_class_key((metadata.get(sid) or {}).get("asset_class"))
        totals[key] = totals.get(key, 0.0) + weight
    return totals


def pre_solve_group_upper_bounds(
    order,
    metadata: dict[str, dict] | None,
    config: dict | None,
    factor_exposure: dict[str, dict[str, float]] | None = None,
) -> dict[str, float]:
    """Necessary per-asset upper bounds from group limits, for tightening inside the solve.

    For an asset in a limited group, ``w_i <= group_limit`` is necessary (all weights are
    non-negative) but not sufficient for the group total; the optimizer therefore reports these
    constraints as ``partially_enforced``.  Factor limits give ``w_i <= limit/exposure``.
    Assets without the relevant metadata get no bound from that limit (the catalog reports the
    gap instead of inventing a group).
    """
    cfg = merge_constraints(config)
    metadata = metadata or {}
    parsed_user, _unknown = _user_group_limits(cfg)
    issuer_limit = _first_num(cfg, ("max_issuer_weight", "max_issuer_concentration"))
    sector_limit = _num(cfg.get("max_sector_weight"))
    geo_limit = _first_num(cfg, ("max_region_weight", "max_geographic_weight", "max_country_weight"))
    currency_limit = _num(cfg.get("max_currency_weight"))
    class_limit = _num(cfg.get("max_asset_class_weight"))
    factor_limit = _num(cfg.get("max_factor_weight"))
    out: dict[str, float] = {}
    for sid in order:
        row = metadata.get(sid) or {}
        candidates: list[float] = []

        def specific(kind, group):
            return (parsed_user.get(kind) or {}).get(group)

        if issuer_limit is not None and (row.get("issuer_id") or row.get("issuer") or str(sid).startswith("issuer:")):
            candidates.append(issuer_limit)
        got = specific("issuer", _issuer_of(sid, row))
        if got is not None:
            candidates.append(got)
        sector = row.get("sector")
        if sector_limit is not None and sector:
            candidates.append(sector_limit)
        got = specific("sector", str(sector)) if sector else None
        if got is not None:
            candidates.append(got)
        region = row.get("region") or row.get("geography") or row.get("operating_geography") or row.get("country") or row.get("domicile")
        if geo_limit is not None and region:
            candidates.append(geo_limit)
        got = specific("region", str(region)) if region else None
        if got is not None:
            candidates.append(got)
        currency = row.get("currency") or row.get("trading_currency")
        if currency_limit is not None and currency:
            candidates.append(currency_limit)
        got = specific("currency", str(currency)) if currency else None
        if got is not None:
            candidates.append(got)
        klass = asset_class_key(row.get("asset_class")) if row.get("asset_class") else None
        if class_limit is not None and klass:
            candidates.append(class_limit)
        got = specific("asset_class", klass) if klass else None
        if got is not None:
            candidates.append(got)
        if factor_exposure:
            for factor, exposure in (factor_exposure.get(sid) or {}).items():
                exp = _num(exposure) or 0.0
                if exp <= 1e-12:
                    continue
                limits = []
                if factor_limit is not None:
                    limits.append(factor_limit)
                user_factor = specific("factor", str(factor))
                if user_factor is not None:
                    limits.append(user_factor)
                for lim in limits:
                    candidates.append(lim / exp)
        if candidates:
            out[sid] = min(candidates)
    return out


def minimum_trade_ok(delta_value: float, nav: float, constraints: dict | None = None) -> bool:
    """Reject economically immaterial trades (min fraction and min absolute size)."""
    config = merge_constraints(constraints)
    min_fraction = _num(config.get("min_trade_fraction")) or 0.0
    min_value = _num(config.get("min_trade_value_base")) or 0.0
    if nav <= 0:
        return True
    return abs(delta_value) >= max(min_value, min_fraction * nav) - 1e-9


__all__ = [
    "CANONICAL_CONSTRAINTS",
    "CONSTRAINT_STATUSES",
    "DEFAULT_CONSTRAINTS",
    "assess_mandatory_constraints",
    "asset_class_key",
    "build_constraint_enforcement",
    "canonical_constraint_name",
    "evaluate_constraints",
    "mandatory_constraints_from_config",
    "merge_constraints",
    "minimum_trade_ok",
    "pre_solve_group_upper_bounds",
    "turnover_of",
]
