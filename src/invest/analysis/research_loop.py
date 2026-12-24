# pylint: disable=too-many-lines
"""Autonomous research planning, iterative acquisition and material stopping (Milestone 7.2G R9).

The loop is deliberately provider-agnostic and offline-capable. It consumes a **gap registry** derived
from a research state, ranks gaps by a transparent value-of-information (VOI) heuristic, and executes
bounded acquisition actions through injected **adapters**. No network, AI client or provider import is
required; production wiring supplies adapters backed by the existing evidence/dependency/peer/news
functions.

Public API
----------
``ResearchGap``
    Immutable registry entry (JSON-serialisable through :meth:`ResearchGap.to_dict`).
``ResearchPolicy``
    Immutable research depth/budget policy (JSON-serialisable through :meth:`ResearchPolicy.to_dict`).
``collect_research_gaps(state, *, as_of)``
    Build the deterministic gap registry from an assembled research state.
``score_research_gap(gap, *, state)``
    Return the VOI score, inputs and formula version for one gap.
``run_research_loop(*, state, acquisition, policy, adapters, as_of)``
    Score/select/execute/recompute until a recorded stopping criterion is met.
``research_policy_for_depth(depth, *, budget_overrides=None)``
    Quick/standard/deep policy presets.

Value of information
--------------------
The heuristic is intentionally simple and auditable::

    potential_impact = max(|impact_low|, |impact_high|)      # dimensionless fraction, e.g. 0.05 = 5%
    voi              = potential_impact * uncertainty * resolvability

When both impact bounds are ``None`` the gap has **no quantified impact** (``impact_quantified=False``,
``impact_unknown=True``). Absence of evidence is not evidence of immateriality: a decision blocker or a
core objective-stage gap (see ``CORE_MATERIAL_STAGES``) receives a bounded **materiality prior** instead
of a fabricated point impact. The prior is the fraction of intrinsic value the gap could plausibly move
*if resolved* and is documented per stage in ``STAGE_MATERIALITY_PRIORS`` (2-5% for the core economic
stages). A caller may supply a ``sensitivity`` / break-even fraction on the gap or through
``state["gap_inputs"]``, and may override stage defaults through ``state["materiality_priors"]``. The
score record keeps ``impact_quantified`` and ``impact_prior`` separate, and ``voi`` is computed from the
prior (with uncertainty/resolvability) rather than being ``None``. A non-material unquantified gap keeps
``voi=None`` and no impact is invented.

Decision-blocking gaps receive a separate review priority (``1.0``) so they are always eligible, and
material-prior gaps are eligible regardless of ``min_material_voi`` because the threshold applies to
quantified VOI, not to bounded priors. Known-impact decision blockers receive ``voi + 1.0`` so review
order is: blocking research first, then descending VOI. Ties are broken by ascending ``(stage, gap_id)``.
Selection is fully deterministic.

Research state schema
---------------------
``state`` is a plain dict assembled by the caller per stage. Every key is optional; a domain key being
present means that domain is in scope and a gap registry entry is produced (terminal or open)::

    {
      "company_id": "acme",
      "research_depth": "standard",              # optional; echoed into policy presets by the caller
      "classification": {                        # CompanyClassification.to_dict() + optional status
        "archetype": "...", "confidence": 0.5,
        "ambiguity": {"status": "material_conflict", "competing_archetypes": [...], "evidence_ids": [...]},
        "status": "open" | "in_progress" | "resolved" | "refused" | "unavailable",
      },
      "guidance": {"available": bool, "by_metric": {...}, "commitments": [...],
                    "refused": bool, "status": "..."},
      "peers": {"peer_metrics": {ticker: {"included": bool, "evidence_ids": [...]}},
                 "baskets": {name: {"adequate": bool}}, "refusals": [...]},
      "dependencies": {"dependencies": [...], "coverage": {...}, "material_driver_candidates": [...],
                        "status": "..."},
      "research": {"geopolitical_and_regulatory_exposure": {...},
                    "news_and_material_developments": {...}},   # build_company_research output
      "accounting_bridge": {...},                # assessment bridge output
      "segmentation": {...},                     # profile["segmentation"]
      "operating_drivers": {...} | [...],        # optional explicit drivers state
      "corroboration": {"independent_sources": int, "status": "..."},
      "gap_inputs": {                            # optional materiality/route overrides, keyed by
        "<stage>": {...}, "<gap_id>": {...}      # stage or gap id (gap-id overrides win)
      },
      "materiality_priors": {"<stage>": 0.02},   # optional stage prior overrides (fractions)
    }

Gap override keys: ``question``, ``scope``, ``status``, ``evidence_ids``, ``decision_blocker``,
``impact_low``, ``impact_high``, ``sensitivity``, ``uncertainty``, ``resolvability``, ``action``,
``refusal_reason``. Quantified impact supplied here is how an orchestrator passes valuation-currency
economic impact as a dimensionless fraction; the loop never invents a point impact. ``sensitivity`` is
the caller's optional break-even fraction used only when ``impact_low``/``impact_high`` are absent.
``state["materiality_priors"]`` optionally overrides the documented stage defaults.

Adapter contract
----------------
``adapters`` maps an action type **or** a gap stage to a callable::

    adapter(gap: ResearchGap, state: dict, budget: dict) -> dict

The returned mapping may contain::

    {
      "evidence": [evidence_record, ...],          # requires evidence_id and non-whitespace text
      "new_usable_evidence_count": int,            # advisory only; the loop recounts after dedupe
      "requests": int,                             # HTTP requests consumed
      "document_bytes": int,                       # optional; defaults to UTF-8 bytes of evidence text
      "cache_hit": bool,                           # optional
      "cost_eur": float,                           # AI/provider cost consumed
      "resolved": bool,                            # optional explicit resolution signal for this gap
      "error": str | None,
      "state_updates": dict,                       # shallow top-level update applied to ``state``
    }

``budget`` carries the remaining shared allowance: ``remaining_actions``, ``remaining_http_requests``,
``remaining_document_bytes``, ``remaining_cost_eur`` and ``remaining_gap_actions``. Adapters should stay
within it. Each action record keeps the adapter-reported ``reported_requests`` /
``reported_document_bytes`` / ``reported_cost_eur`` usage separate from the enforced ``charged_*`` usage
applied to the shared budget. Over-reporting sets ``budget_overrun`` (and adds ``budget_exceeded`` to
``stopping_reasons`` when charging the allowance exhausts a global budget); the artifact reports the true
adapter usage and an aggregate ``reported_overrun`` total instead of presenting clipped numbers as what the
adapter did.

A gap is resolved only by an explicit signal: an adapter ``"resolved": True`` for that gap, or
``state_updates`` that make the recomputed gap status ``resolved`` (including a declared ``gap_inputs``
status). New usable evidence alone is progress: it moves the gap to ``in_progress``, which is not terminal,
remains eligible for further actions, and is never counted as resolved in ``gap_yield``. Evidence rows
whose text is missing or whitespace-only are not usable yield.

``acquisition`` is the evidence store: either the orchestrator acquisition dict (``evidence`` and
``evidence_by_id``) or a plain evidence list. New deduplicated evidence is appended in place. ``state`` is
also updated in place via ``state_updates`` so the caller's downstream stages see the acquired context.

Stopping criteria (recorded in ``artifact["stopping_reasons"]``)
----------------------------------------------------------------
``voi_below_materiality``
    No active gap is material: non-blocking gaps without a material prior have VOI ``None`` or a
    quantified VOI below ``policy.min_material_voi``. Material gaps carrying a bounded prior are eligible
    and therefore never stop the loop under this reason, even when their VOI is only a prior.
``zero_yield``
    A selected gap returned no new usable evidence; that gap is suppressed, not the loop.
``budget_exhausted``
    An external-acquisition budget (HTTP/document/cost) is exhausted while eligible gaps remain.
``budget_exceeded``
    An adapter reported usage beyond the remaining allowance and charging that allowance exhausted a
    global acquisition budget.
``depth_objectives_met``
    Every objective-stage gap (or decision blocker when ``"decision_blockers"`` is an objective) is
    terminal (resolved/refused/unavailable).
``action_cap``
    The global or per-gap action cap is reached while material gaps remain.
``safety_limit``
    Deterministic iteration guard (should not fire for well-behaved adapters).
``routes_unavailable``
    One or more selected gaps had no adapter or a failing adapter and no eligible work remains.
``all_gaps_resolved``
    Every registered gap is terminal.

Research agenda
---------------
The artifact records the full agenda rather than only a stop reason: ``agenda`` (material gaps with
their prior/quantified materiality, route and progress), ``attempted`` (actions with route and outcome),
``resolved_questions`` and ``remaining_questions`` (each remaining gap with a reason: ``no_route``,
``budget``, ``action_cap``, ``immaterial``, ``attempt_failed``, ``refused``, ``unavailable`` or
``unresolved``). Progress labels cover the loop-observable lifecycle: ``identified`` -> ``searched``
(prior evidence) -> ``attempted`` -> ``succeeded``/``failed`` -> ``resolved``. Downstream labels such as
extracted/verified/propagated/forecast-affected are outside the loop's evidence and are not fabricated.

Depth presets
-------------
``quick`` (material blockers + discovered peer/news validation), ``standard`` (adds operating-driver,
segment/accounting and dependency gaps) and ``deep`` (adds geopolitical and corroboration gaps) are
policy thresholds, not statistical precision. They bound effort and materiality, never forecast horizon.
Quick may take fewer actions, but unresolved material gaps are always reported in
``remaining_questions`` instead of being declared immaterial.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, fields, replace
from datetime import datetime
from typing import Any

from ..errors import ValidationError

VOI_FORMULA_VERSION = "research_voi_v2"
GAP_STATUSES = ("open", "in_progress", "resolved", "refused", "unavailable")
ACTIVE_STATUSES = frozenset({"open", "in_progress"})
TERMINAL_STATUSES = frozenset({"resolved", "refused", "unavailable"})
DECISION_BLOCKER_OBJECTIVE = "decision_blockers"
DEFAULT_UNCERTAINTY = 0.5
DEFAULT_RESOLVABILITY = 0.5

# Bounded materiality priors: the fraction of intrinsic value that resolving an unquantified gap could
# plausibly move. These are deliberately *not* point forecasts; they answer "if this gap is resolved,
# could it matter by roughly X%?" and preserve the distinction from a caller-supplied quantified impact.
# They are configurable per call through ``state["materiality_priors"]`` and per gap through
# ``sensitivity`` (``gap_inputs`` override or the ``ResearchGap.sensitivity`` field).
DEFAULT_MATERIALITY_PRIOR = 0.02
STAGE_MATERIALITY_PRIORS = {
    "classification": 0.05,  # archetype/method ambiguity can switch the valuation approach
    "guidance": 0.04,  # forward guidance anchors revenue/margin/capex
    "dependencies": 0.04,  # unquantified material dependencies transmit to statements and value
    "operating_drivers": 0.03,  # volume/price/mix/cost drive revenue, margin and cash flow
    "segments": 0.03,  # segment mix and accounting treatment move SOTP and margins
    "geopolitical": 0.02,  # tariffs/sanctions/export controls
    "news": 0.02,  # material developments and event risk
    "corroboration": 0.01,
    "peers": 0.01,
}
# Core objective stages whose unresolved gaps are material even without a quantified coefficient.
CORE_MATERIAL_STAGES = frozenset({"classification", "guidance", "dependencies", "operating_drivers", "segments", "geopolitical", "news"})

Adapter = Callable[[Any, dict, dict], dict]

_GAP_OVERRIDE_KEYS = frozenset(
    {"question", "scope", "status", "evidence_ids", "decision_blocker", "impact_low", "impact_high", "sensitivity", "uncertainty", "resolvability", "action", "refusal_reason"}
)


@dataclass(frozen=True)
class ResearchGap:
    """One research question with status, evidence, materiality and an acquisition route."""

    gap_id: str
    stage: str
    question: str
    scope: str
    status: str = "open"
    evidence_ids: tuple[str, ...] = ()
    decision_blocker: bool = False
    impact_low: float | None = None
    impact_high: float | None = None
    sensitivity: float | None = None
    uncertainty: float = DEFAULT_UNCERTAINTY
    resolvability: float = DEFAULT_RESOLVABILITY
    action: str = "evidence_search"
    refusal_reason: str | None = None

    def to_dict(self) -> dict:
        """Return a JSON-serialisable representation."""
        return {
            "gap_id": self.gap_id,
            "stage": self.stage,
            "question": self.question,
            "scope": self.scope,
            "status": self.status,
            "evidence_ids": list(self.evidence_ids),
            "decision_blocker": self.decision_blocker,
            "impact_low": self.impact_low,
            "impact_high": self.impact_high,
            "sensitivity": self.sensitivity,
            "uncertainty": self.uncertainty,
            "resolvability": self.resolvability,
            "action": self.action,
            "refusal_reason": self.refusal_reason,
        }


@dataclass(frozen=True)
class ResearchPolicy:
    """Depth objectives and shared acquisition budgets.

    ``objectives`` contains gap stage names (or ``"decision_blockers"``; see module docstring). The loop
    stops with ``depth_objectives_met`` when all objective-stage gaps are terminal, even if deeper,
    non-objective gaps remain open. ``depth`` is policy metadata echoed into the artifact.
    """

    objectives: tuple[str, ...]
    min_material_voi: float = 0.01
    max_actions: int = 8
    max_http_requests: int = 20
    max_document_bytes: int = 14_000_000
    max_ai_cost_eur: float = 1.5
    max_actions_per_gap: int = 2
    depth: str = "custom"

    def to_dict(self) -> dict:
        """Return a JSON-serialisable representation."""
        return {
            "objectives": list(self.objectives),
            "min_material_voi": self.min_material_voi,
            "max_actions": self.max_actions,
            "max_http_requests": self.max_http_requests,
            "max_document_bytes": self.max_document_bytes,
            "max_ai_cost_eur": self.max_ai_cost_eur,
            "max_actions_per_gap": self.max_actions_per_gap,
            "depth": self.depth,
        }


def research_policy_for_depth(depth: str, *, budget_overrides: dict | None = None) -> ResearchPolicy:
    """Return the quick/standard/deep policy preset, optionally overriding budget fields.

    Presets differ by objectives, materiality floor, action caps and external budgets. They are policy
    thresholds chosen for bounded, reproducible research effort — not statistical confidence levels or
    claims of precision. Passing ``budget_overrides`` replaces any :class:`ResearchPolicy` field (for
    example ``{"max_http_requests": 10}``) after the preset is built.
    """
    presets = {
        "quick": {
            "objectives": (DECISION_BLOCKER_OBJECTIVE, "peers", "news"),
            "min_material_voi": 0.02,
            "max_actions": 4,
            "max_http_requests": 12,
            "max_document_bytes": 8_000_000,
            "max_ai_cost_eur": 0.75,
            "max_actions_per_gap": 1,
        },
        "standard": {
            "objectives": (DECISION_BLOCKER_OBJECTIVE, "peers", "news", "operating_drivers", "segments", "dependencies"),
            "min_material_voi": 0.01,
            "max_actions": 8,
            "max_http_requests": 20,
            "max_document_bytes": 14_000_000,
            "max_ai_cost_eur": 1.5,
            "max_actions_per_gap": 2,
        },
        "deep": {
            "objectives": (DECISION_BLOCKER_OBJECTIVE, "peers", "news", "operating_drivers", "segments", "dependencies", "geopolitical", "corroboration"),
            "min_material_voi": 0.005,
            "max_actions": 12,
            "max_http_requests": 28,
            "max_document_bytes": 18_000_000,
            "max_ai_cost_eur": 3.0,
            "max_actions_per_gap": 3,
        },
    }
    key = str(depth or "").strip().lower()
    if key not in presets:
        raise ValidationError("research depth must be quick, standard or deep")
    policy = ResearchPolicy(depth=key, **presets[key])
    overrides = dict(budget_overrides or {})
    if not overrides:
        return policy
    allowed = {item.name for item in fields(ResearchPolicy)}
    unknown = sorted(set(overrides) - allowed)
    if unknown:
        raise ValidationError(f"unknown research policy overrides: {', '.join(unknown)}")
    return replace(policy, **overrides)


def _clamp01(value: float) -> float:
    return min(1.0, max(0.0, float(value)))


def _materiality_prior(gap: ResearchGap, overrides: dict, state: dict) -> tuple[float, str]:
    """Return the bounded materiality prior fraction and its provenance for an unquantified gap."""
    sensitivity = overrides.get("sensitivity", gap.sensitivity)
    if sensitivity is not None:
        return max(0.0, abs(float(sensitivity))), "caller_sensitivity"
    configured = state.get("materiality_priors") if isinstance(state, dict) else None
    if isinstance(configured, dict) and configured.get(gap.stage) is not None:
        return max(0.0, abs(float(configured[gap.stage]))), "configured_prior"
    return max(0.0, float(STAGE_MATERIALITY_PRIORS.get(gap.stage, DEFAULT_MATERIALITY_PRIOR))), "stage_prior"


def score_research_gap(gap: ResearchGap, *, state: dict | None = None) -> dict:
    """Score one gap with the transparent VOI heuristic (see module docstring).

    Returns ``{"voi", "impact_quantified", "impact_unknown", "impact_prior", "priority", "inputs",
    "formula_version"}``. Quantified impact bounds stay authoritative. When they are absent, a decision
    blocker or core objective-stage gap receives a bounded materiality prior instead of ``None``:
    ``impact_unknown`` stays ``True`` while ``voi`` becomes the prior times uncertainty and
    resolvability. Non-material unquantified gaps keep ``voi=None`` and no impact is fabricated.
    ``state["gap_inputs"]`` materiality overrides are applied so rescoring after a state update reflects
    tightened/updated inputs.
    """
    state = state or {}
    overrides = _gap_overrides(state, gap.gap_id, gap.stage)
    low = overrides.get("impact_low", gap.impact_low)
    high = overrides.get("impact_high", gap.impact_high)
    quantified = low is not None or high is not None
    impact = None if not quantified else max(abs(float(low)) if low is not None else 0.0, abs(float(high)) if high is not None else 0.0)
    uncertainty = _clamp01(_num(overrides.get("uncertainty"), gap.uncertainty))
    resolvability = _clamp01(_num(overrides.get("resolvability"), gap.resolvability))
    impact_prior: float | None = None
    materiality_basis: str | None = "quantified" if quantified else None
    material = bool(gap.decision_blocker or gap.stage in CORE_MATERIAL_STAGES)
    if quantified:
        voi = impact * uncertainty * resolvability
        priority = voi + (1.0 if gap.decision_blocker else 0.0)
    elif material:
        impact_prior, materiality_basis = _materiality_prior(gap, overrides, state)
        impact = impact_prior
        voi = impact_prior * uncertainty * resolvability
        priority = voi + (1.0 if gap.decision_blocker else 0.0)
    else:
        voi = None
        priority = 0.0
        materiality_basis = "no_material_prior"
    return {
        "voi": voi,
        "impact_quantified": quantified,
        "impact_unknown": not quantified,
        "impact_prior": impact_prior,
        "materiality_basis": materiality_basis,
        "priority": priority,
        "inputs": {
            "impact_low": low,
            "impact_high": high,
            "potential_impact": impact,
            "impact_quantified": quantified,
            "impact_unknown": not quantified,
            "impact_prior": impact_prior,
            "materiality_basis": materiality_basis,
            "decision_blocker": gap.decision_blocker,
            "uncertainty": uncertainty,
            "resolvability": resolvability,
        },
        "formula_version": VOI_FORMULA_VERSION,
    }


# ---------------------------------------------------------------------------
# Gap collection
# ---------------------------------------------------------------------------


def _evidence_ids(*collections) -> tuple[str, ...]:
    """Collect unique non-empty evidence ids from rows or plain id sequences."""
    ids: list[str] = []
    for collection in collections:
        if not collection:
            continue
        if isinstance(collection, (str, dict)):
            collection = [collection]
        for value in collection:
            if isinstance(value, dict):
                value = value.get("evidence_id") or value.get("source_evidence_id")
            if value and str(value) not in ids:
                ids.append(str(value))
    return tuple(ids)


def _gap_overrides(state: dict, gap_id: str, stage: str) -> dict:
    rows = state.get("gap_inputs")
    if not isinstance(rows, dict):
        return {}
    merged: dict = {}
    for key in (stage, gap_id):
        row = rows.get(key)
        if isinstance(row, dict):
            merged.update({name: value for name, value in row.items() if name in _GAP_OVERRIDE_KEYS})
    return merged


def _num(value, default: float) -> float:
    return float(value) if value is not None else default


def _make_gap(
    state: dict,
    *,
    gap_id: str,
    stage: str,
    question: str,
    scope: str,
    status: str,
    evidence_ids: tuple[str, ...] = (),
    decision_blocker: bool = False,
    impact_low: float | None = None,
    impact_high: float | None = None,
    sensitivity: float | None = None,
    uncertainty: float = DEFAULT_UNCERTAINTY,
    resolvability: float = DEFAULT_RESOLVABILITY,
    action: str,
    refusal_reason: str | None = None,
) -> ResearchGap:
    overrides = _gap_overrides(state, gap_id, stage)
    override_evidence = overrides.get("evidence_ids") or evidence_ids
    if isinstance(override_evidence, str):
        override_evidence = (override_evidence,)
    override_sensitivity = overrides.get("sensitivity", sensitivity)
    return ResearchGap(
        gap_id=gap_id,
        stage=stage,
        question=str(overrides.get("question") or question),
        scope=str(overrides.get("scope") or scope),
        status=str(overrides.get("status") or status),
        evidence_ids=tuple(override_evidence),
        decision_blocker=bool(overrides.get("decision_blocker", decision_blocker)),
        impact_low=overrides.get("impact_low", impact_low),
        impact_high=overrides.get("impact_high", impact_high),
        sensitivity=None if override_sensitivity is None else float(override_sensitivity),
        uncertainty=_num(overrides.get("uncertainty"), uncertainty),
        resolvability=_num(overrides.get("resolvability"), resolvability),
        action=str(overrides.get("action") or action),
        refusal_reason=overrides.get("refusal_reason", refusal_reason),
    )


def _declared_status(payload: dict) -> str | None:
    status = str(payload.get("status") or "").strip().lower()
    return status if status in GAP_STATUSES else None


def _classification_gap(state: dict, scope: str) -> ResearchGap | None:
    classification = state.get("classification") or {}
    ambiguity = classification.get("ambiguity") or {}
    competing = [str(value) for value in ambiguity.get("competing_archetypes") or [] if value]
    declared = _declared_status(classification)
    if declared in {"refused", "unavailable"}:
        status = declared
        reason = classification.get("refusal_reason") or f"classification {declared}"
    elif ambiguity and str(ambiguity.get("status") or "").strip().lower() not in {"", "resolved", "none"}:
        status = "open"
        reason = None
    else:
        return None
    question = f"Resolve competing business archetypes ({'/'.join(competing) or 'ambiguous'}) and re-run valuation-method selection."
    return _make_gap(
        state,
        gap_id="classification_ambiguity",
        stage="classification",
        question=question,
        scope=scope,
        status=status,
        evidence_ids=_evidence_ids(ambiguity.get("evidence_ids") or []),
        decision_blocker=True,
        uncertainty=0.9,
        resolvability=0.55,
        action="classification_evidence_search",
        refusal_reason=reason,
    )


def _guidance_gap(state: dict, scope: str) -> ResearchGap | None:
    if "guidance" not in state:
        return None
    guidance = state.get("guidance") or {}
    declared = _declared_status(guidance)
    evidence_ids = _evidence_ids(
        *[(row or {}).get("evidence_ids") or [] for row in (guidance.get("by_metric") or {}).values()],
        *[(row or {}).get("source_evidence_ids") or [] for row in guidance.get("commitments") or []],
    )
    if declared in {"refused", "unavailable"}:
        status = declared
        reason = guidance.get("refusal_reason") or f"management guidance {declared}"
    elif guidance.get("refused"):
        status = "refused"
        reason = "management_guidance_refused"
    elif guidance.get("available"):
        status = "resolved"
        reason = None
    else:
        status = "open"
        reason = None
    return _make_gap(
        state,
        gap_id="guidance",
        stage="guidance",
        question="Acquire forward quantitative management guidance and reconcile it with the forecast.",
        scope=scope,
        status=status,
        evidence_ids=evidence_ids,
        decision_blocker=True,
        uncertainty=0.8,
        resolvability=0.7,
        action="guidance_evidence_search",
        refusal_reason=reason,
    )


def _peers_gap(state: dict, scope: str) -> ResearchGap | None:
    if "peers" not in state:
        return None
    peers = state.get("peers") or {}
    included = sorted(str(ticker) for ticker, row in (peers.get("peer_metrics") or {}).items() if (row or {}).get("included"))
    adequate = sorted(str(name) for name, row in (peers.get("baskets") or {}).items() if (row or {}).get("adequate"))
    refusals = peers.get("refusals") or []
    declared = _declared_status(peers)
    evidence_ids = _evidence_ids(*[(peers.get("peer_metrics") or {}).get(ticker, {}).get("evidence_ids") or [] for ticker in included])
    if declared in {"refused", "unavailable"}:
        status = declared
        reason = peers.get("refusal_reason") or f"peer discovery {declared}"
    elif included or adequate:
        status = "resolved"
        reason = None
    elif refusals:
        status = "refused"
        reason = "; ".join(str(row.get("reason") if isinstance(row, dict) else row) for row in refusals[:3])
    else:
        status = "open"
        reason = None
    return _make_gap(
        state,
        gap_id="peers",
        stage="peers",
        question="Validate economically comparable peers and a credible peer-valuation basket.",
        scope=scope,
        status=status,
        evidence_ids=evidence_ids,
        uncertainty=0.6,
        resolvability=0.8,
        action="peer_validation",
        refusal_reason=reason,
    )


def _dependencies_gap(state: dict, scope: str) -> ResearchGap | None:
    if "dependencies" not in state:
        return None
    dependencies = state.get("dependencies") or {}
    coverage = dependencies.get("coverage") or {}
    rows = dependencies.get("dependencies") or []
    declared = _declared_status(dependencies)
    accepted = int(coverage.get("accepted_edges") or 0)
    quantitative = int(coverage.get("quantitative_edges") or 0)
    unquantified = [row for row in rows if not (row or {}).get("quantified")]
    if declared in {"refused", "unavailable"}:
        status = declared
        reason = dependencies.get("refusal_reason") or f"dependency research {declared}"
    elif accepted > quantitative:
        status = "open"
        reason = None
    elif accepted > 0:
        status = "resolved"
        reason = None
    elif coverage.get("refusals") or dependencies.get("refusals"):
        status = "refused"
        reason = "dependency_research_refused"
    else:
        status = "open"
        reason = None
    blocker = bool(accepted > quantitative and unquantified) or bool(coverage.get("material_dependency_count_ge_1pct"))
    return _make_gap(
        state,
        gap_id="dependencies",
        stage="dependencies",
        question="Quantify material economic dependencies and their transmission to statements and valuation.",
        scope=scope,
        status=status,
        evidence_ids=_evidence_ids(*[(row or {}).get("evidence_ids") or [] for row in (unquantified or rows)]),
        decision_blocker=blocker,
        uncertainty=0.8,
        resolvability=0.5,
        action="dependency_acquisition",
        refusal_reason=reason,
    )


def _operating_drivers_gap(state: dict, scope: str) -> ResearchGap | None:
    explicit = state.get("operating_drivers")
    dependencies = state.get("dependencies") or {}
    coverage = dependencies.get("coverage") or {}
    if explicit is None and "dependencies" not in state:
        return None
    declared = _declared_status(explicit) if isinstance(explicit, dict) else None
    qualitative = [str(item) for item in coverage.get("qualitative_factor_ids") or [] if item]
    additional = [str(item) for item in coverage.get("additional_research_needed") or [] if item]
    quantified = int(coverage.get("quantitative_edges") or 0)
    if declared in {"refused", "unavailable"}:
        status = declared
        reason = (explicit or {}).get("refusal_reason") or f"operating-driver research {declared}"
    elif isinstance(explicit, list):
        status = "resolved" if explicit and all((row or {}).get("quantified") for row in explicit) else "open"
        reason = None
    elif declared:
        status = declared
        reason = (explicit or {}).get("refusal_reason")
    elif quantified > 0 and not qualitative and not additional:
        status = "resolved"
        reason = None
    else:
        status = "open"
        reason = None
    return _make_gap(
        state,
        gap_id="operating_drivers",
        stage="operating_drivers",
        question="Identify and source the operating drivers (volume, price/mix, cost) that transmit to revenue, margin and cash flow.",
        scope=scope,
        status=status,
        evidence_ids=_evidence_ids(*[(row or {}).get("evidence_ids") or [] for row in dependencies.get("dependencies") or []]),
        uncertainty=0.7,
        resolvability=0.6,
        action="operating_driver_search",
        refusal_reason=reason,
    )


def _segments_gap(state: dict, scope: str) -> ResearchGap | None:
    if "segmentation" not in state and "accounting_bridge" not in state:
        return None
    segmentation = state.get("segmentation") or {}
    bridge = state.get("accounting_bridge") or {}
    declared = _declared_status(segmentation) or _declared_status(bridge)
    insufficient = str(segmentation.get("reason") or "") == "insufficient_segment_evidence"
    limitation = bool(bridge.get("limitation"))
    if declared in {"refused", "unavailable"}:
        status = declared
        reason = segmentation.get("refusal_reason") or bridge.get("refusal_reason") or f"segment/accounting research {declared}"
    elif bridge.get("refused") or segmentation.get("refused"):
        status = "refused"
        reason = "segment_or_accounting_research_refused"
    elif insufficient or limitation:
        status = "open"
        reason = None
    elif bridge.get("applies_to_forecast") or segmentation:
        status = "resolved"
        reason = None
    else:
        status = "open"
        reason = None
    return _make_gap(
        state,
        gap_id="segment_accounting",
        stage="segments",
        question="Resolve segment mix and industry accounting treatment (content/software/intangibles) for the forecast and any SOTP.",
        scope=scope,
        status=status,
        evidence_ids=_evidence_ids(segmentation.get("evidence_ids") or [], bridge.get("evidence_ids") or []),
        decision_blocker=insufficient or limitation,
        uncertainty=0.75,
        resolvability=0.5,
        action="segment_evidence_search",
        refusal_reason=reason,
    )


def _geopolitical_gap(state: dict, scope: str) -> ResearchGap | None:
    if "geopolitical" in state:
        payload = state.get("geopolitical") or {}
    elif "research" in state:
        payload = (state.get("research") or {}).get("geopolitical_and_regulatory_exposure")
    else:
        return None
    if payload is None:
        return None
    risk_evidence = payload.get("risk_evidence") or []
    declared = _declared_status(payload)
    if declared in {"refused", "unavailable"}:
        status = declared
        reason = payload.get("refusal_reason") or f"geopolitical research {declared}"
    elif risk_evidence:
        status = "resolved"
        reason = None
    elif payload.get("unavailable"):
        status = "unavailable"
        reason = payload.get("refusal_reason") or "geopolitical_evidence_unavailable"
    elif payload.get("refused"):
        status = "refused"
        reason = payload.get("refusal_reason") or "geopolitical_research_refused"
    else:
        status = "open"
        reason = None
    return _make_gap(
        state,
        gap_id="geopolitical_exposure",
        stage="geopolitical",
        question="Acquire and assess tariff, export-control, sanctions and regulatory exposure by jurisdiction.",
        scope=scope,
        status=status,
        evidence_ids=_evidence_ids(*[(row or {}).get("evidence_id") or [] for row in risk_evidence]),
        decision_blocker=bool(payload.get("decision_blocker") or payload.get("material_exposure")),
        uncertainty=0.7,
        resolvability=0.65,
        action="geopolitical_news_search",
        refusal_reason=reason,
    )


def _news_gap(state: dict, scope: str) -> ResearchGap | None:
    if "news" in state:
        payload = state.get("news") or {}
    elif "research" in state:
        payload = (state.get("research") or {}).get("news_and_material_developments")
    else:
        return None
    if payload is None:
        return None
    items = payload.get("items") or []
    declared = _declared_status(payload)
    if declared in {"refused", "unavailable"}:
        status = declared
        reason = payload.get("refusal_reason") or f"news research {declared}"
    elif items:
        status = "resolved"
        reason = None
    elif payload.get("unavailable"):
        status = "unavailable"
        reason = payload.get("refusal_reason") or "news_evidence_unavailable"
    elif payload.get("refused"):
        status = "refused"
        reason = payload.get("refusal_reason") or "news_research_refused"
    else:
        status = "open"
        reason = None
    return _make_gap(
        state,
        gap_id="news_and_events",
        stage="news",
        question="Acquire recent company-specific material developments and distinguish verified evidence from discovery snippets.",
        scope=scope,
        status=status,
        evidence_ids=_evidence_ids(*[(row or {}).get("evidence_id") or [] for row in items]),
        decision_blocker=bool(payload.get("material_event_unresolved")),
        uncertainty=0.5,
        resolvability=0.75,
        action="news_search",
        refusal_reason=reason,
    )


def _corroboration_gap(state: dict, scope: str) -> ResearchGap | None:
    if "corroboration" not in state:
        return None
    payload = state.get("corroboration") or {}
    declared = _declared_status(payload)
    sources = int(payload.get("independent_sources") or 0)
    if declared in {"refused", "unavailable"}:
        status = declared
        reason = payload.get("refusal_reason") or f"corroboration research {declared}"
    elif sources >= 2:
        status = "resolved"
        reason = None
    elif payload.get("refused"):
        status = "refused"
        reason = payload.get("refusal_reason") or "corroboration_refused"
    else:
        status = "open"
        reason = None
    return _make_gap(
        state,
        gap_id="evidence_corroboration",
        stage="corroboration",
        question="Corroborate material claims with an independent source and record agreement or contradiction.",
        scope=scope,
        status=status,
        evidence_ids=_evidence_ids(payload.get("evidence_ids") or []),
        uncertainty=0.5,
        resolvability=0.7,
        action="corroboration_search",
        refusal_reason=reason,
    )


def collect_research_gaps(state: dict, *, as_of: datetime) -> list[ResearchGap]:
    """Build the deterministic gap registry from an assembled research state.

    ``as_of`` is the point-in-time cutoff of the run; the state is expected to contain evidence already
    filtered to that cutoff by the caller. The result is sorted by ``(stage, gap_id)`` so registry order
    and downstream selection never depend on dict insertion order. Domains absent from ``state`` are
    out of scope and produce no gap; present domains always produce a gap with an explicit status.
    """
    del as_of  # point-in-time filtering belongs to state assembly; recorded by run_research_loop
    state = state or {}
    scope = str(state.get("company_id") or state.get("ticker") or "company")
    gaps: list[ResearchGap] = []
    builders = (
        _classification_gap,
        _guidance_gap,
        _peers_gap,
        _dependencies_gap,
        _operating_drivers_gap,
        _segments_gap,
        _geopolitical_gap,
        _news_gap,
        _corroboration_gap,
    )
    for builder in builders:
        gap = builder(state, scope)
        if gap is not None:
            gaps.append(gap)
    gaps.sort(key=lambda gap: (gap.stage, gap.gap_id))
    return gaps


# ---------------------------------------------------------------------------
# Loop execution
# ---------------------------------------------------------------------------


def _resolve_adapter(adapters: dict, gap: ResearchGap) -> Adapter | None:
    for key in (gap.action, gap.stage):
        adapter = adapters.get(key)
        if callable(adapter):
            return adapter
    return None


def _objective_gaps(gaps: list[ResearchGap], objectives: tuple[str, ...]) -> list[ResearchGap]:
    objective_set = set(objectives)
    blockers = DECISION_BLOCKER_OBJECTIVE in objective_set
    return [gap for gap in gaps if gap.stage in objective_set or (blockers and gap.decision_blocker)]


def _terminalize(gaps: list[ResearchGap], overrides: dict[str, dict]) -> list[ResearchGap]:
    result = []
    for gap in gaps:
        override = overrides.get(gap.gap_id)
        if not override:
            result.append(gap)
            continue
        evidence_ids = tuple(dict.fromkeys([*gap.evidence_ids, *override.get("evidence_ids", ())]))
        result.append(replace(gap, status=override["status"], refusal_reason=override.get("refusal_reason"), evidence_ids=evidence_ids))
    return result


def _add_reason(reasons: list[str], reason: str) -> None:
    if reason not in reasons:
        reasons.append(reason)


def _state_resolves_gap(state: dict, gap_id: str, *, as_of: datetime) -> bool:
    """Whether a state update recomputes the gap as resolved (the explicit resolution signal)."""
    return any(gap.gap_id == gap_id and gap.status == "resolved" for gap in collect_research_gaps(state, as_of=as_of))


def _gap_is_material(gap: ResearchGap, score: dict, policy: ResearchPolicy) -> bool:
    """Whether a gap is material enough to warrant an acquisition action.

    Decision blockers and unquantified core objective-stage gaps with a bounded materiality prior are
    eligible regardless of ``min_material_voi``: the threshold applies to quantified VOI, never to the
    absence of a quantification. Quantified gaps must clear ``min_material_voi``.
    """
    if gap.decision_blocker:
        return True
    if not score["impact_quantified"]:
        return bool(score["impact_prior"])
    return score["voi"] is not None and score["voi"] >= policy.min_material_voi


def _select_gap(gaps: list[ResearchGap], state: dict, policy: ResearchPolicy, actions_per_gap: dict[str, int]) -> tuple[ResearchGap, dict] | None:
    scored = [(gap, score_research_gap(gap, state=state)) for gap in gaps if gap.status in ACTIVE_STATUSES and actions_per_gap.get(gap.gap_id, 0) < policy.max_actions_per_gap]
    eligible = [(gap, score) for gap, score in scored if _gap_is_material(gap, score, policy)]
    if not eligible:
        return None
    eligible.sort(key=lambda item: (-item[1]["priority"], item[0].stage, item[0].gap_id))
    return eligible[0]


def _remaining_budget(policy: ResearchPolicy, used: dict, actions_per_gap: dict, gap_id: str) -> dict:
    return {
        "remaining_actions": max(0, int(policy.max_actions) - int(used["actions"])),
        "remaining_http_requests": max(0, int(policy.max_http_requests) - int(used["http_requests"])),
        "remaining_document_bytes": max(0, int(policy.max_document_bytes) - int(used["document_bytes"])),
        "remaining_cost_eur": max(0.0, float(policy.max_ai_cost_eur) - float(used["cost_eur"])),
        "remaining_gap_actions": max(0, int(policy.max_actions_per_gap) - int(actions_per_gap.get(gap_id, 0))),
    }


def _budget_exhausted(policy: ResearchPolicy, used: dict) -> bool:
    return (
        int(used["http_requests"]) >= int(policy.max_http_requests) or int(used["document_bytes"]) >= int(policy.max_document_bytes) or float(used["cost_eur"]) >= float(policy.max_ai_cost_eur) - 1e-12
    )


def _evidence_rows(acquisition) -> list[dict]:
    if isinstance(acquisition, dict):
        rows = acquisition.get("evidence") or []
    elif isinstance(acquisition, list):
        rows = acquisition
    else:
        return []
    return [row for row in rows if isinstance(row, dict) and row.get("evidence_id")]


def _evidence_digest(record: dict) -> str | None:
    text = str(record.get("text") or "").strip()
    if not text:
        return None
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _known_evidence(acquisition) -> tuple[set[str], set[str]]:
    ids: set[str] = set()
    digests: set[str] = set()
    for row in _evidence_rows(acquisition):
        ids.add(str(row["evidence_id"]))
        digest = _evidence_digest(row)
        if digest:
            digests.add(digest)
    return ids, digests


def _usable_evidence(row: dict) -> bool:
    """Only evidence with non-whitespace text can answer a research question."""
    return bool(str(row.get("text") or "").strip())


def _unique_new_evidence(rows: list[dict], known_ids: set[str], known_digests: set[str]) -> list[dict]:
    """Deduplicate by evidence id and by content digest (same id/content never increases yield)."""
    new_rows: list[dict] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        evidence_id = str(row.get("evidence_id") or "").strip()
        if not evidence_id or evidence_id in known_ids:
            continue
        digest = _evidence_digest(row)
        if digest and digest in known_digests:
            continue
        known_ids.add(evidence_id)
        if digest:
            known_digests.add(digest)
        new_rows.append(row)
    return new_rows


def _append_evidence(acquisition, rows: list[dict]) -> None:
    """Append only evidence ids not already present (planner-backed adapters may append first)."""
    if not rows:
        return
    if isinstance(acquisition, dict):
        target = acquisition.setdefault("evidence", [])
        if isinstance(target, list):
            existing = {str(row.get("evidence_id")) for row in target if isinstance(row, dict)}
            target.extend(row for row in rows if str(row["evidence_id"]) not in existing)
        by_id = acquisition.get("evidence_by_id")
        if isinstance(by_id, dict):
            for row in rows:
                by_id.setdefault(str(row["evidence_id"]), row)
    elif isinstance(acquisition, list):
        existing = {str(row.get("evidence_id")) for row in acquisition if isinstance(row, dict)}
        acquisition.extend(row for row in rows if str(row["evidence_id"]) not in existing)


def _as_int(value, default: int = 0) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return default


def _as_float(value, default: float = 0.0) -> float:
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return default


def _with_error(error: str | None, note: str) -> str:
    return f"{error}; {note}" if error else note


def _attempt_outcome(action: dict) -> str:
    """Loop-observable outcome of one acquisition attempt."""
    status = action.get("status")
    if status == "resolved":
        return "resolved"
    if status == "in_progress":
        return "evidence_acquired"
    if str(action.get("refusal") or "").startswith("no_adapter_for_route"):
        return "no_route"
    return "failed"


def _progress_label(gap: ResearchGap, attempts: list[dict]) -> str:
    """Lifecycle label the loop can defend from evidence and attempt records."""
    if gap.status == "resolved":
        return "resolved"
    if any(row["status"] in {"in_progress", "resolved"} for row in attempts):
        return "succeeded"
    if attempts:
        return "failed"
    return "searched" if gap.evidence_ids else "identified"


def _remaining_reason(gap: ResearchGap, score: dict, policy: ResearchPolicy, used: dict, actions_per_gap: dict[str, int]) -> str:
    """Why a non-resolved gap is still on the agenda."""
    reason = "unresolved"
    if gap.status == "refused":
        reason = "refused"
    elif gap.status == "unavailable":
        refusal = str(gap.refusal_reason or "")
        if refusal.startswith("no_adapter_for_route"):
            reason = "no_route"
        elif refusal == "zero_usable_evidence_yield":
            reason = "attempt_failed"
        else:
            reason = "unavailable"
    elif actions_per_gap.get(gap.gap_id, 0) >= policy.max_actions_per_gap or int(used["actions"]) >= int(policy.max_actions):
        reason = "action_cap"
    elif _budget_exhausted(policy, used):
        reason = "budget"
    elif not _gap_is_material(gap, score, policy):
        reason = "immaterial"
    return reason


def _question_row(gap: ResearchGap, score: dict, *, progress: str) -> dict:
    return {
        "gap_id": gap.gap_id,
        "stage": gap.stage,
        "question": gap.question,
        "scope": gap.scope,
        "route": gap.action,
        "status": gap.status,
        "progress": progress,
        "decision_blocker": gap.decision_blocker,
        "impact_quantified": score["impact_quantified"],
        "impact_unknown": score["impact_unknown"],
        "impact_prior": score["impact_prior"],
        "potential_impact": score["inputs"]["potential_impact"],
        "voi": score["voi"],
        "priority": score["priority"],
        "materiality_basis": score["materiality_basis"],
        "uncertainty": score["inputs"]["uncertainty"],
        "resolvability": score["inputs"]["resolvability"],
        "evidence_ids": list(gap.evidence_ids),
        "refusal_reason": gap.refusal_reason,
    }


def _attempted_row(action: dict) -> dict:
    return {
        "gap_id": action["gap_id"],
        "stage": action["stage"],
        "question": action["question"],
        "route": action["route"],
        "outcome": _attempt_outcome(action),
        "status": action["status"],
        "resolved": action["resolved"],
        "new_usable_evidence_count": action["new_usable_evidence_count"],
        "evidence_ids": list(action["evidence_ids"]),
        "error": action["error"],
        "refusal": action["refusal"],
    }


def _recover_attempted_gaps(initial_gaps: list[ResearchGap], final_gaps: list[ResearchGap], status_overrides: dict[str, dict]) -> list[ResearchGap]:
    """Keep explicitly attempted gaps that a state update removed from the recomputed registry."""
    present = {gap.gap_id for gap in final_gaps}
    recovered = list(final_gaps)
    for gap in initial_gaps:
        override = status_overrides.get(gap.gap_id)
        if gap.gap_id in present or not override:
            continue
        evidence_ids = tuple(dict.fromkeys([*gap.evidence_ids, *override.get("evidence_ids", ())]))
        recovered.append(replace(gap, status=override["status"], refusal_reason=override.get("refusal_reason"), evidence_ids=evidence_ids))
    if len(recovered) == len(final_gaps):
        return final_gaps
    return sorted(recovered, key=lambda gap: (gap.stage, gap.gap_id))


def _build_agenda(final_gaps: list[ResearchGap], actions: list[dict], state: dict, policy: ResearchPolicy, used: dict, actions_per_gap: dict[str, int]) -> dict:
    """Build the agenda/attempted/resolved/remaining artifact sections."""
    attempts_by_gap: dict[str, list[dict]] = {}
    for action in actions:
        attempts_by_gap.setdefault(action["gap_id"], []).append(action)
    agenda: list[dict] = []
    resolved_questions: list[dict] = []
    remaining_questions: list[dict] = []
    for gap in final_gaps:
        score = score_research_gap(gap, state=state)
        attempts = attempts_by_gap.get(gap.gap_id, [])
        material = _gap_is_material(gap, score, policy)
        row = {**_question_row(gap, score, progress=_progress_label(gap, attempts)), "material": material}
        if material:
            agenda.append({**row, "attempted_actions": len(attempts)})
        if gap.status == "resolved":
            resolved_questions.append(row)
        else:
            remaining_questions.append({**row, "reason": _remaining_reason(gap, score, policy, used, actions_per_gap)})
    return {
        "agenda": agenda,
        "attempted": [_attempted_row(action) for action in actions],
        "resolved_questions": resolved_questions,
        "remaining_questions": remaining_questions,
    }


def run_research_loop(  # pylint: disable=too-many-locals,too-many-statements,too-many-branches
    *, state: dict, acquisition, policy: ResearchPolicy, adapters: dict, as_of: datetime
) -> dict:
    """Run the bounded research loop and return a JSON-serialisable artifact.

    ``state`` and ``acquisition`` are updated in place: adapter ``state_updates`` are applied to the
    state and deduplicated evidence is appended to the acquisition store. Identical inputs and
    deterministic adapters produce an identical action sequence, budget accounting and artifact.
    """
    adapters = adapters or {}
    initial_gaps = collect_research_gaps(state, as_of=as_of)
    status_overrides: dict[str, dict] = {}
    actions: list[dict] = []
    stopping_reasons: list[str] = []
    actions_per_gap: dict[str, int] = {}
    gap_yield: dict[str, dict] = {gap.gap_id: {"stage": gap.stage, "question": gap.question, "actions": 0, "new_usable_evidence_count": 0, "evidence_ids": []} for gap in initial_gaps}
    route_failures: list[str] = []
    zero_yield_gaps: list[str] = []
    used = {"actions": 0, "http_requests": 0, "document_bytes": 0, "cost_eur": 0.0}
    reported_overrun = {"http_requests": 0, "document_bytes": 0, "cost_eur": 0.0}
    known_ids, known_digests = _known_evidence(acquisition)
    max_iterations = int(policy.max_actions) + max(1, len(initial_gaps)) * (int(policy.max_actions_per_gap) + 2) + 4
    iterations = 0
    gaps = initial_gaps

    while True:
        iterations += 1
        if iterations > max_iterations:
            _add_reason(stopping_reasons, "safety_limit")
            break
        gaps = _terminalize(collect_research_gaps(state, as_of=as_of), status_overrides)
        active_gaps = [gap for gap in gaps if gap.status in ACTIVE_STATUSES]
        objective_gaps = _objective_gaps(gaps, policy.objectives)
        objectives_met = bool(objective_gaps) and all(gap.status in TERMINAL_STATUSES for gap in objective_gaps)
        if not active_gaps:
            _add_reason(stopping_reasons, "all_gaps_resolved")
            if objectives_met:
                _add_reason(stopping_reasons, "depth_objectives_met")
            break
        if objectives_met:
            _add_reason(stopping_reasons, "depth_objectives_met")
            break
        selected = _select_gap(active_gaps, state, policy, actions_per_gap)
        if selected is None:
            # ``voi_below_materiality`` is only honest when no material gap remains active. A material gap
            # that is still active must be excluded by a cap (or it would have been selected), so the
            # stopping reason is action_cap, never a claim of immateriality.
            material_active = any(_gap_is_material(gap, score_research_gap(gap, state=state), policy) for gap in active_gaps)
            _add_reason(stopping_reasons, "action_cap" if material_active else "voi_below_materiality")
            break
        gap, score = selected
        if int(used["actions"]) >= int(policy.max_actions):
            _add_reason(stopping_reasons, "action_cap")
            break
        if _budget_exhausted(policy, used):
            _add_reason(stopping_reasons, "budget_exhausted")
            break
        adapter = _resolve_adapter(adapters, gap)
        if adapter is None:
            refusal = f"no_adapter_for_route:{gap.action}"
            status_overrides[gap.gap_id] = {"status": "unavailable", "refusal_reason": refusal, "evidence_ids": ()}
            route_failures.append(gap.gap_id)
            actions.append(
                {
                    "gap_id": gap.gap_id,
                    "stage": gap.stage,
                    "question": gap.question,
                    "score_inputs": score["inputs"],
                    "route": gap.action,
                    "status": "unavailable",
                    "resolved": False,
                    "new_usable_evidence_count": 0,
                    "evidence_ids": [],
                    "reported_requests": 0,
                    "reported_document_bytes": 0,
                    "reported_cost_eur": 0.0,
                    "charged_requests": 0,
                    "charged_document_bytes": 0,
                    "charged_cost_eur": 0.0,
                    "budget_overrun": False,
                    "cache_hit": False,
                    "error": None,
                    "refusal": refusal,
                }
            )
            continue
        budget = _remaining_budget(policy, used, actions_per_gap, gap.gap_id)
        try:
            result = adapter(gap, state, budget)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            # Injected adapter failures are recorded as gap refusals, not raised.
            result = {"error": f"{type(exc).__name__}: {exc}"}
        if not isinstance(result, dict):
            result = {"error": f"adapter_returned_{type(result).__name__}"}
        evidence_rows = [row for row in result.get("evidence") or [] if isinstance(row, dict)]
        new_rows = _unique_new_evidence([row for row in evidence_rows if _usable_evidence(row)], known_ids, known_digests)
        new_ids = [str(row["evidence_id"]) for row in new_rows]
        _append_evidence(acquisition, new_rows)
        reported_requests = _as_int(result.get("requests"))
        reported_document_bytes = sum(len(str(row.get("text") or "").encode("utf-8")) for row in evidence_rows) if result.get("document_bytes") is None else _as_int(result.get("document_bytes"))
        reported_cost = _as_float(result.get("cost_eur"))
        charged_requests = min(reported_requests, budget["remaining_http_requests"])
        charged_document_bytes = min(reported_document_bytes, budget["remaining_document_bytes"])
        charged_cost = min(reported_cost, budget["remaining_cost_eur"])
        error = result.get("error")
        if error and not isinstance(error, str):
            error = str(error)
        overrun = reported_requests > charged_requests or reported_document_bytes > charged_document_bytes or reported_cost > charged_cost + 1e-12
        used["actions"] += 1
        used["http_requests"] += charged_requests
        used["document_bytes"] += charged_document_bytes
        used["cost_eur"] += charged_cost
        if overrun:
            error = _with_error(error, "adapter_exceeded_allocated_budget")
            reported_overrun["http_requests"] += reported_requests - charged_requests
            reported_overrun["document_bytes"] += reported_document_bytes - charged_document_bytes
            reported_overrun["cost_eur"] += reported_cost - charged_cost
            if _budget_exhausted(policy, used):
                _add_reason(stopping_reasons, "budget_exceeded")
        actions_per_gap[gap.gap_id] = actions_per_gap.get(gap.gap_id, 0) + 1
        state_updates = result.get("state_updates")
        if isinstance(state_updates, dict) and state_updates:
            state.update(state_updates)
        resolved_signal = result.get("resolved") is True or (isinstance(state_updates, dict) and bool(state_updates) and _state_resolves_gap(state, gap.gap_id, as_of=as_of))
        yield_count = len(new_rows)
        if error:
            status = "unavailable"
            refusal = error
            route_failures.append(gap.gap_id)
        elif resolved_signal:
            status = "resolved"
            refusal = None
        elif yield_count == 0:
            status = "unavailable"
            refusal = "zero_usable_evidence_yield"
            zero_yield_gaps.append(gap.gap_id)
        else:
            status = "in_progress"
            refusal = None
        status_overrides[gap.gap_id] = {"status": status, "refusal_reason": refusal, "evidence_ids": tuple(new_ids)}
        actions.append(
            {
                "gap_id": gap.gap_id,
                "stage": gap.stage,
                "question": gap.question,
                "score_inputs": score["inputs"],
                "route": gap.action,
                "status": status,
                "resolved": status == "resolved",
                "new_usable_evidence_count": yield_count,
                "evidence_ids": new_ids,
                "reported_requests": reported_requests,
                "reported_document_bytes": reported_document_bytes,
                "reported_cost_eur": reported_cost,
                "charged_requests": charged_requests,
                "charged_document_bytes": charged_document_bytes,
                "charged_cost_eur": charged_cost,
                "budget_overrun": overrun,
                "cache_hit": bool(result.get("cache_hit", False)),
                "error": error,
                "refusal": refusal,
            }
        )
        row = gap_yield.setdefault(gap.gap_id, {"stage": gap.stage, "question": gap.question, "actions": 0, "new_usable_evidence_count": 0, "evidence_ids": []})
        row["actions"] += 1
        row["new_usable_evidence_count"] += yield_count
        row["evidence_ids"] = [*row["evidence_ids"], *new_ids]
        row["status"] = status
        row["resolved"] = status == "resolved"
        if status == "unavailable" and refusal == "zero_usable_evidence_yield":
            row["reason"] = "zero_yield"

    final_gaps = _terminalize(collect_research_gaps(state, as_of=as_of), status_overrides)
    final_gaps = _recover_attempted_gaps(initial_gaps, final_gaps, status_overrides)
    material_active_eligible = any(
        gap.status in ACTIVE_STATUSES and actions_per_gap.get(gap.gap_id, 0) < policy.max_actions_per_gap and _gap_is_material(gap, score_research_gap(gap, state=state), policy) for gap in final_gaps
    )
    if route_failures and not material_active_eligible:
        _add_reason(stopping_reasons, "routes_unavailable")
    total_yield = sum(int(row["new_usable_evidence_count"]) for row in gap_yield.values())
    if zero_yield_gaps and total_yield == 0 and not material_active_eligible:
        _add_reason(stopping_reasons, "zero_yield")
    unresolved_material = any(gap.status in TERMINAL_STATUSES and gap.status != "resolved" and _gap_is_material(gap, score_research_gap(gap, state=state), policy) for gap in final_gaps)
    if unresolved_material and any(reason in stopping_reasons for reason in ("routes_unavailable", "zero_yield")):
        # The loop is not stopping because the remaining question is immaterial; material acquisition
        # routes are blocked or yielded nothing. Naming immateriality here would misstate the stop.
        stopping_reasons = [reason for reason in stopping_reasons if reason != "voi_below_materiality"]
    as_of_text = as_of.isoformat() if hasattr(as_of, "isoformat") else str(as_of)
    agenda = _build_agenda(final_gaps, actions, state, policy, used, actions_per_gap)
    unresolved_blockers = sorted(
        (gap.to_dict() for gap in final_gaps if gap.decision_blocker and gap.status != "resolved"),
        key=lambda row: (row["stage"], row["gap_id"]),
    )
    return {
        "initial_gaps": [gap.to_dict() for gap in initial_gaps],
        "final_gaps": [gap.to_dict() for gap in final_gaps],
        "policy": policy.to_dict(),
        **agenda,
        "actions": actions,
        "stopping_reasons": stopping_reasons,
        "unresolved_material_blockers": unresolved_blockers,
        "budget_used": {
            "actions": used["actions"],
            "http_requests": used["http_requests"],
            "document_bytes": used["document_bytes"],
            "cost_eur": used["cost_eur"],
            "reported_overrun": {
                "http_requests": reported_overrun["http_requests"],
                "document_bytes": reported_overrun["document_bytes"],
                "cost_eur": reported_overrun["cost_eur"],
            },
        },
        "depth": policy.depth,
        "gap_yield": gap_yield,
        "as_of": as_of_text,
    }


__all__ = [
    "ACTIVE_STATUSES",
    "CORE_MATERIAL_STAGES",
    "DEFAULT_MATERIALITY_PRIOR",
    "GAP_STATUSES",
    "STAGE_MATERIALITY_PRIORS",
    "TERMINAL_STATUSES",
    "VOI_FORMULA_VERSION",
    "ResearchGap",
    "ResearchPolicy",
    "collect_research_gaps",
    "research_policy_for_depth",
    "run_research_loop",
    "score_research_gap",
]
