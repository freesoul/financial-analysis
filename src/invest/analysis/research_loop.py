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

WP5 typed gap resolution: every attempt and remaining question also carries ``resolution_kind`` so a
stop is never collapsed into a generic failure. The WP5 kinds are ``no_route`` (no adapter/callback —
always zero reported and charged spend), ``provider_quota``, ``not_disclosed``,
``insufficient_evidence`` and ``budget_deferred``; legacy kinds (``source_unavailable``,
``known_disclosure_limitation``, ``provider_restriction``, ``deferred_no_route``, ``action_cap``,
``immaterial`` …) are preserved in ``limitation_kind``/``reason``. Deterministic-first resolution for
the dependencies gap is :func:`make_deterministic_dependencies_callback`, which installs a graph-contract
coefficient (unit/sign confirmed against the edge, stated in the source text) instead of merely flipping a
flag. Bounded AI extraction is only available through :func:`make_validated_extraction_adapter`, which
fails closed: candidate facts must validate against the PIT evidence registry, model-returned
``state_updates``/``resolved`` keys are ignored, and only a trusted injected projector operating on the
verified facts may write declared ``state_keys`` updates citing those facts. The guidance/operating-KPI
fallback (ai_optimization.md §3.2) is layered on that gate by :func:`make_guidance_extraction_adapter`
and :func:`make_operating_driver_extraction_adapter`: depth/budget/primary-support gates spend
nothing until deterministic extraction has missed a figure in acquired subject-owned primary text,
facts are independently re-verified against exact quotes, and trusted projectors merge them through
the existing ledger/driver validators as comparator-only evidence (deterministic rows preserved,
revisions appended, conflicts recorded — never forecast adoption).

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

import copy
import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass, fields, replace
from datetime import datetime
from typing import Any

from ..artifacts import sha256_text
from ..coercion import clamp01, float_or_default
from ..errors import ValidationError
from ..resources import data_json
from .support import evidence_ids as _collect_evidence_ids

VOI_FORMULA_VERSION = "research_voi_v3"

# WP-D1 adapter stopping-signal taxonomy. Existing stopping reasons
# (``all_gaps_resolved``/``depth_objectives_met`` = resolved question,
# ``routes_unavailable`` = source unavailable, ``voi_below_materiality`` = low expected
# incremental value, ``budget_exceeded``/``action_cap``/``safety_limit`` = budget and
# recursion/time limits) are preserved; adapters may additionally signal
# ``corroborated_evidence``, ``source_unavailable``, ``known_disclosure_limitation``,
# ``unresolved_contradiction``, ``low_expected_incremental_value``,
# ``provider_restriction`` or ``recursion_limit`` explicitly.
_RESEARCH_LOOP_RULES = data_json("analysis/research_loop_rules.json")
STOPPING_REASONS = tuple(_RESEARCH_LOOP_RULES["stopping_reasons"])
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
STAGE_MATERIALITY_PRIORS = _RESEARCH_LOOP_RULES["stage_materiality_priors"]
# Core objective stages whose unresolved gaps are material even without a quantified coefficient.
CORE_MATERIAL_STAGES = frozenset({"classification", "guidance", "dependencies", "operating_drivers", "segments", "geopolitical", "news"})

# WP5 typed gap-resolution kinds. ``no_route`` must never imply spend (the loop charges
# zero for a missing/not-allowed adapter); the other four distinguish *why* a concrete
# gap could not be resolved so reporting never collapses them into a generic failure.
GAP_RESOLUTION_KINDS = (
    "resolved",
    "no_route",
    "provider_quota",
    "not_disclosed",
    "insufficient_evidence",
    "budget_deferred",
    "in_progress",
)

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
    # WP-D1 VOI inputs: contradiction (0..1) boosts priority of conflicting-evidence
    # gaps; probability (when set) is the resolver-success probability and otherwise
    # falls back to ``resolvability``; expected cost discounts VOI by 1/(1+cost).
    contradiction: float = 0.0
    probability: float | None = None
    expected_cost_eur: float | None = None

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
            "contradiction": self.contradiction,
            "probability": self.probability,
            "expected_cost_eur": self.expected_cost_eur,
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
    # WP-D1 adapter controls (deterministic orchestrator-owned): empty
    # ``allowed_operations`` means every gap action is allowed (legacy behaviour);
    # otherwise only the listed gap actions/stages/adapter keys may run.
    # ``allow_paid_providers`` is passed to adapters in their budget — the loop itself
    # assumes no paid provider and records reported cost regardless.
    # ``recursion_limit`` of 0 keeps the derived safety bound.
    allowed_operations: tuple[str, ...] = ()
    allow_paid_providers: bool = False
    recursion_limit: int = 0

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
            "allowed_operations": list(self.allowed_operations),
            "allow_paid_providers": self.allow_paid_providers,
            "recursion_limit": self.recursion_limit,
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
            "max_document_bytes": 32_000_000,
            "max_ai_cost_eur": 0.75,
            "max_actions_per_gap": 1,
        },
        "standard": {
            "objectives": (DECISION_BLOCKER_OBJECTIVE, "peers", "news", "operating_drivers", "segments", "dependencies"),
            "min_material_voi": 0.01,
            "max_actions": 8,
            "max_http_requests": 20,
            "max_document_bytes": 40_000_000,
            "max_ai_cost_eur": 1.5,
            "max_actions_per_gap": 2,
        },
        "deep": {
            "objectives": (DECISION_BLOCKER_OBJECTIVE, "peers", "news", "operating_drivers", "segments", "dependencies", "geopolitical", "corroboration"),
            "min_material_voi": 0.005,
            "max_actions": 12,
            "max_http_requests": 28,
            "max_document_bytes": 48_000_000,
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
    uncertainty = clamp01(float_or_default(overrides.get("uncertainty"), gap.uncertainty))
    resolvability = clamp01(float_or_default(overrides.get("resolvability"), gap.resolvability))
    # WP-D1: prioritisation also uses contradiction, success probability and cost.
    # Defaults are neutral (no contradiction, probability=resolvability, no known
    # cost), so legacy gaps score exactly as before. Absence of evidence is never
    # treated as immaterial: unquantified core/blocker gaps above keep their prior.
    contradiction = clamp01(float_or_default(overrides.get("contradiction"), gap.contradiction))
    probability_raw = overrides.get("probability", gap.probability)
    probability = clamp01(float(probability_raw)) if probability_raw is not None else resolvability
    expected_cost_raw = overrides.get("expected_cost_eur", gap.expected_cost_eur)
    expected_cost_eur = max(0.0, float(expected_cost_raw)) if expected_cost_raw is not None else None
    contradiction_factor = 1.0 + contradiction
    cost_factor = 1.0 / (1.0 + expected_cost_eur) if expected_cost_eur else 1.0

    def _voi_for(value: float) -> float:
        return value * uncertainty * probability * contradiction_factor * cost_factor

    impact_prior: float | None = None
    materiality_basis: str | None = "quantified" if quantified else None
    material = bool(gap.decision_blocker or gap.stage in CORE_MATERIAL_STAGES)
    if quantified:
        voi = _voi_for(impact)
        priority = voi + (1.0 if gap.decision_blocker else 0.0)
    elif material:
        impact_prior, materiality_basis = _materiality_prior(gap, overrides, state)
        impact = impact_prior
        voi = _voi_for(impact_prior)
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
            "contradiction": contradiction,
            "probability": probability,
            "expected_cost_eur": expected_cost_eur,
            "contradiction_factor": contradiction_factor,
            "cost_factor": cost_factor,
        },
        "formula_version": VOI_FORMULA_VERSION,
    }


# ---------------------------------------------------------------------------
# Gap collection
# ---------------------------------------------------------------------------


def _evidence_ids(*collections) -> tuple[str, ...]:
    """Collect unique non-empty evidence ids from rows or plain id sequences."""
    return tuple(_collect_evidence_ids(*collections))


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
    contradiction: float = 0.0,
    probability: float | None = None,
    expected_cost_eur: float | None = None,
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
        uncertainty=float_or_default(overrides.get("uncertainty"), uncertainty),
        resolvability=float_or_default(overrides.get("resolvability"), resolvability),
        action=str(overrides.get("action") or action),
        refusal_reason=overrides.get("refusal_reason", refusal_reason),
        contradiction=float_or_default(overrides.get("contradiction"), contradiction),
        probability=overrides.get("probability", probability),
        expected_cost_eur=overrides.get("expected_cost_eur", expected_cost_eur),
    )


def _declared_status(payload: dict) -> str | None:
    status = str(payload.get("status") or "").strip().lower()
    return status if status in GAP_STATUSES else None


def _resolve_status(payload, branches=(), *, terminal_label: str, default_status: str | None = "open", default_reason=None):
    """Resolve ``(status, reason)``: declared refused/unavailable wins, else ordered branches."""
    rows = (payload,) if isinstance(payload, dict) else tuple(payload or ())
    declared = next((s for r in rows if isinstance(r, dict) for s in (_declared_status(r),) if s is not None), None)
    if declared in {"refused", "unavailable"}:
        reason = next((r.get("refusal_reason") for r in rows if isinstance(r, dict) and r.get("refusal_reason")), None) or f"{terminal_label} {declared}"
        return declared, reason
    for pred, status, reason in branches:
        if pred():
            return (status() if callable(status) else status), (reason() if callable(reason) else reason)
    return default_status, default_reason


def _classification_gap(state: dict, scope: str) -> ResearchGap | None:
    classification = state.get("classification") or {}
    ambiguity = classification.get("ambiguity") or {}
    competing = [str(value) for value in ambiguity.get("competing_archetypes") or [] if value]
    status, reason = _resolve_status(
        classification,
        [(lambda: bool(ambiguity) and str(ambiguity.get("status") or "").strip().lower() not in {"", "resolved", "none"}, "open", None)],
        terminal_label="classification",
        default_status=None,
    )
    if status is None:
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
        contradiction=1.0 if str(ambiguity.get("status") or "").strip().lower() == "material_conflict" else 0.6,
    )


def _guidance_gap(state: dict, scope: str) -> ResearchGap | None:
    if "guidance" not in state:
        return None
    guidance = state.get("guidance") or {}
    evidence_ids = _evidence_ids(
        *[(row or {}).get("evidence_ids") or [] for row in (guidance.get("by_metric") or {}).values()],
        *[(row or {}).get("source_evidence_ids") or [] for row in guidance.get("commitments") or []],
    )
    # Presence of one guidance document (often only the annual filing) does not establish
    # complete guidance coverage; keep the gap open so the bounded earnings-release adapter runs.
    status, reason = _resolve_status(
        guidance,
        [
            (lambda: bool(guidance.get("refused")), "refused", "management_guidance_refused"),
            (
                lambda: bool(guidance.get("available")) and guidance.get("coverage_complete") is False,
                "open",
                "guidance_presence_does_not_establish_complete_coverage",
            ),
            (lambda: bool(guidance.get("available")), "resolved", None),
        ],
        terminal_label="management guidance",
    )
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
    evidence_ids = _evidence_ids(*[(peers.get("peer_metrics") or {}).get(ticker, {}).get("evidence_ids") or [] for ticker in included])
    status, reason = _resolve_status(
        peers,
        [
            (lambda: bool(included or adequate), "resolved", None),
            (lambda: bool(refusals), "refused", lambda: "; ".join(str(row.get("reason") if isinstance(row, dict) else row) for row in refusals[:3])),
        ],
        terminal_label="peer discovery",
    )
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
    accepted = int(coverage.get("accepted_edges") or 0)
    quantitative = int(coverage.get("quantitative_edges") or 0)
    unquantified = [row for row in rows if not (row or {}).get("quantified")]
    status, reason = _resolve_status(
        dependencies,
        [
            (lambda: accepted > quantitative, "open", None),
            (lambda: accepted > 0, "resolved", None),
            (lambda: bool(coverage.get("refusals") or dependencies.get("refusals")), "refused", "dependency_research_refused"),
        ],
        terminal_label="dependency research",
    )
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
        contradiction=0.3 if unquantified else 0.0,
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
    status, reason = _resolve_status(
        explicit if isinstance(explicit, dict) else {},
        [
            (
                lambda: isinstance(explicit, list),
                lambda: "resolved" if explicit and all((row or {}).get("quantified") for row in explicit) else "open",
                None,
            ),
            (lambda: declared is not None, lambda: declared, lambda: (explicit or {}).get("refusal_reason") if isinstance(explicit, dict) else None),
            (lambda: quantified > 0 and not qualitative and not additional, "resolved", None),
        ],
        terminal_label="operating-driver research",
    )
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
    insufficient = str(segmentation.get("reason") or "") == "insufficient_segment_evidence"
    limitation = bool(bridge.get("limitation"))
    status, reason = _resolve_status(
        (segmentation, bridge),
        [
            (lambda: bool(bridge.get("refused") or segmentation.get("refused")), "refused", "segment_or_accounting_research_refused"),
            (lambda: bool(insufficient or limitation), "open", None),
            (lambda: bool(bridge.get("applies_to_forecast") or segmentation), "resolved", None),
        ],
        terminal_label="segment/accounting research",
    )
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
        contradiction=0.4 if (insufficient or limitation) else 0.0,
    )


def _research_payload(state: dict, direct_key: str, research_key: str):
    """State payload under ``direct_key``, else ``state["research"][research_key]``."""
    if direct_key in state:
        return state.get(direct_key) or {}
    if "research" in state:
        return (state.get("research") or {}).get(research_key)
    return None


def _research_payload_gap(
    state: dict,
    scope: str,
    *,
    direct_key: str,
    research_key: str,
    evidence_key: str,
    gap_id: str,
    stage: str,
    question: str,
    action: str,
    uncertainty: float,
    resolvability: float,
    blocker_keys: tuple[str, ...],
    research_label: str,
    unavailable_reason: str,
    refused_reason: str,
) -> ResearchGap | None:
    """Shared gap builder for research payloads keyed directly or under ``state["research"]``."""
    payload = _research_payload(state, direct_key, research_key)
    if payload is None:
        return None
    evidence_rows = payload.get(evidence_key) or []
    status, reason = _resolve_status(
        payload,
        [
            (lambda: bool(evidence_rows), "resolved", None),
            (lambda: bool(payload.get("unavailable")), "unavailable", lambda: payload.get("refusal_reason") or unavailable_reason),
            (lambda: bool(payload.get("refused")), "refused", lambda: payload.get("refusal_reason") or refused_reason),
        ],
        terminal_label=f"{research_label} research",
    )
    return _make_gap(
        state,
        gap_id=gap_id,
        stage=stage,
        question=question,
        scope=scope,
        status=status,
        evidence_ids=_evidence_ids(*[(row or {}).get("evidence_id") or [] for row in evidence_rows]),
        decision_blocker=bool(any(payload.get(key) for key in blocker_keys)),
        uncertainty=uncertainty,
        resolvability=resolvability,
        action=action,
        refusal_reason=reason,
    )


def _geopolitical_gap(state: dict, scope: str) -> ResearchGap | None:
    return _research_payload_gap(
        state,
        scope,
        direct_key="geopolitical",
        research_key="geopolitical_and_regulatory_exposure",
        evidence_key="risk_evidence",
        gap_id="geopolitical_exposure",
        stage="geopolitical",
        question="Acquire and assess tariff, export-control, sanctions and regulatory exposure by jurisdiction.",
        action="geopolitical_news_search",
        uncertainty=0.7,
        resolvability=0.65,
        blocker_keys=("decision_blocker", "material_exposure"),
        research_label="geopolitical",
        unavailable_reason="geopolitical_evidence_unavailable",
        refused_reason="geopolitical_research_refused",
    )


def _news_gap(state: dict, scope: str) -> ResearchGap | None:
    return _research_payload_gap(
        state,
        scope,
        direct_key="news",
        research_key="news_and_material_developments",
        evidence_key="items",
        gap_id="news_and_events",
        stage="news",
        question="Acquire recent company-specific material developments and distinguish verified evidence from discovery snippets.",
        action="news_search",
        uncertainty=0.5,
        resolvability=0.75,
        blocker_keys=("material_event_unresolved",),
        research_label="news",
        unavailable_reason="news_evidence_unavailable",
        refused_reason="news_research_refused",
    )


def _corroboration_gap(state: dict, scope: str) -> ResearchGap | None:
    if "corroboration" not in state:
        return None
    payload = state.get("corroboration") or {}
    sources = int(payload.get("independent_sources") or 0)
    status, reason = _resolve_status(
        payload,
        [
            (lambda: sources >= 2, "resolved", None),
            (lambda: bool(payload.get("refused")), "refused", lambda: payload.get("refusal_reason") or "corroboration_refused"),
        ],
        terminal_label="corroboration research",
    )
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


def _resolve_adapter_with_key(adapters, gap: ResearchGap) -> tuple[str | None, Adapter | None]:
    if callable(adapters):
        return "__callable__", adapters
    if not isinstance(adapters, dict):
        return None, None
    for key in (gap.action, gap.stage):
        adapter = adapters.get(key)
        if callable(adapter):
            return str(key), adapter
    return None, None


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


def _remaining_budget(policy: ResearchPolicy, used: dict, actions_per_gap: dict, gap_id: str, *, as_of: str | None = None) -> dict:
    """Budget/controls handed to an adapter.

    The deterministic caller (orchestrator/loop) owns every limit: remaining actions,
    HTTP requests, document bytes and cost, the point-in-time ``as_of``, the allowed
    operations, whether any paid provider may be assumed (default: free only), the
    existing-cache-only policy and the requirement that results carry provenance.
    """
    return {
        "remaining_actions": max(0, int(policy.max_actions) - int(used["actions"])),
        "remaining_http_requests": max(0, int(policy.max_http_requests) - int(used["http_requests"])),
        "remaining_document_bytes": max(0, int(policy.max_document_bytes) - int(used["document_bytes"])),
        "remaining_cost_eur": max(0.0, float(policy.max_ai_cost_eur) - float(used["cost_eur"])),
        "remaining_gap_actions": max(0, int(policy.max_actions_per_gap) - int(actions_per_gap.get(gap_id, 0))),
        "as_of": as_of,
        "allowed_operations": list(policy.allowed_operations),
        "allow_paid_providers": bool(policy.allow_paid_providers),
        "provider_access": "paid_allowed" if policy.allow_paid_providers else "free_only",
        "cache_policy": "existing_http_cache_only",
        "provenance_required": True,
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
    return sha256_text(text)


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


def _action_resolution_kind(action: dict) -> str:
    """Typed WP5 resolution kind for one recorded attempt (spend fields stay separate)."""
    if action.get("status") == "resolved":
        return "resolved"
    if str(action.get("refusal") or "").startswith("no_adapter_for_route"):
        return "no_route"
    kind = _LIMITATION_REASON_BY_KIND.get(str(action.get("limitation_kind") or ""))
    if kind:
        return "no_route" if kind == "deferred_no_route" else kind
    typed = _limitation_from_text(str(action.get("error") or action.get("refusal") or ""))
    if typed in GAP_RESOLUTION_KINDS:
        return typed
    if action.get("status") == "in_progress":
        return "in_progress"
    return str(action.get("status") or "unresolved")


def _progress_label(gap: ResearchGap, attempts: list[dict]) -> str:
    """Lifecycle label the loop can defend from evidence and attempt records."""
    if gap.status == "resolved":
        return "resolved"
    if any(row["status"] in {"in_progress", "resolved"} for row in attempts):
        return "succeeded"
    if attempts:
        return "failed"
    return "searched" if gap.evidence_ids else "identified"


SUGGESTED_NEXT_SOURCES = _RESEARCH_LOOP_RULES["suggested_next_sources"]
_LIMITATION_REASON_BY_KIND = _RESEARCH_LOOP_RULES["limitation_reason_by_kind"]


def _limitation_from_text(text: str) -> str | None:
    lowered = str(text or "").strip().lower()
    for prefix, reason in (
        ("provider_restriction", "provider_restriction"),
        ("source_unavailable", "source_unavailable"),
        ("disclosure_limitation", "known_disclosure_limitation"),
        ("known_disclosure_limitation", "known_disclosure_limitation"),
        ("unresolved_contradiction", "unresolved_contradiction"),
        ("low_expected_incremental_value", "low_expected_incremental_value"),
        # WP5 typed kinds (prefix match so "provider_quota: ..." style errors classify).
        ("provider_quota", "provider_quota"),
        ("quota_exceeded", "provider_quota"),
        ("not_disclosed", "not_disclosed"),
        ("insufficient_evidence", "insufficient_evidence"),
        ("budget_deferred", "budget_deferred"),
        ("no_route", "no_route"),
    ):
        if lowered.startswith(prefix):
            return reason
    if "deferred" in lowered and "dependency" in lowered:
        return "deferred_no_route"
    # Free-text WP5 signals (deliberately narrow; legacy texts keep legacy handling).
    if "quota" in lowered and ("exceed" in lowered or "rate limit" in lowered or "provider" in lowered):
        return "provider_quota"
    if "not disclosed" in lowered or "undisclosed" in lowered:
        return "not_disclosed"
    return None


def _resolution_kind_for(gap: ResearchGap, attempts: list[dict] | None = None, reason: str | None = None) -> str:
    """Typed WP5 resolution kind for one gap (legacy ``reason`` stays available alongside)."""
    if gap.status == "resolved":
        return "resolved"
    for attempt in reversed(attempts or []):
        kind = _LIMITATION_REASON_BY_KIND.get(str(attempt.get("limitation_kind") or ""))
        if kind:
            return "no_route" if kind == "deferred_no_route" else kind
        refusal = str(attempt.get("refusal") or "")
        if refusal.startswith("no_adapter_for_route") or str(attempt.get("outcome") or "") == "no_route":
            return "no_route"
        typed = _limitation_from_text(refusal or str(attempt.get("error") or ""))
        if typed in GAP_RESOLUTION_KINDS:
            return typed
    refusal = str(gap.refusal_reason or "")
    if refusal.startswith("no_adapter_for_route"):
        return "no_route"
    typed = _limitation_from_text(refusal)
    if typed in GAP_RESOLUTION_KINDS:
        return typed
    if reason == "budget":
        return "budget_deferred"
    if reason == "deferred_no_route":
        return "no_route"
    if reason:
        return reason
    if gap.status in ACTIVE_STATUSES:
        return "in_progress"
    return gap.status


def _suggested_next_source_by_stage(stage: str, action: str | None = None) -> str:
    return SUGGESTED_NEXT_SOURCES.get(str(stage or ""), str(action or "evidence_search"))


def _suggested_next_source(gap: ResearchGap, attempts: list[dict] | None = None) -> str:
    """Next source to try for a remaining question (WP-D1: reason + suggested source)."""
    for attempt in reversed(attempts or []):
        suggested = attempt.get("suggested_next_source")
        if suggested:
            return str(suggested)
    refusal_reason = _limitation_from_text(gap.refusal_reason or "")
    if refusal_reason == "provider_restriction":
        return SUGGESTED_NEXT_SOURCES.get(gap.stage, gap.action)
    return SUGGESTED_NEXT_SOURCES.get(gap.stage, gap.action)


def _remaining_reason(gap: ResearchGap, score: dict, policy: ResearchPolicy, used: dict, actions_per_gap: dict[str, int], attempts: list[dict] | None = None) -> str:
    """Why a non-resolved gap is still on the agenda."""
    for attempt in reversed(attempts or []):
        kind = _LIMITATION_REASON_BY_KIND.get(str(attempt.get("limitation_kind") or ""))
        if kind:
            return kind
    explicit = _limitation_from_text(gap.refusal_reason or "")
    if explicit:
        return explicit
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


def _question_row(gap: ResearchGap, score: dict, *, progress: str, attempts: list[dict] | None = None) -> dict:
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
        "contradiction": score["inputs"].get("contradiction", gap.contradiction),
        "probability": score["inputs"].get("probability"),
        "expected_cost_eur": score["inputs"].get("expected_cost_eur"),
        "suggested_next_source": _suggested_next_source(gap, attempts),
        "resolution_kind": _resolution_kind_for(gap, attempts),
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
        "limitation_kind": action.get("limitation_kind"),
        "resolution_kind": action.get("resolution_kind") or _action_resolution_kind(action),
        "reported_requests": action.get("reported_requests", 0),
        "reported_cost_eur": action.get("reported_cost_eur", 0.0),
        "charged_requests": action.get("charged_requests", 0),
        "charged_cost_eur": action.get("charged_cost_eur", 0.0),
        "corroborated": bool(action.get("corroborated")),
        "suggested_next_source": action.get("suggested_next_source") or _suggested_next_source_by_stage(action["stage"], action["route"]),
        "provenance": action.get("provenance"),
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
        row = {**_question_row(gap, score, progress=_progress_label(gap, attempts), attempts=attempts), "material": material}
        reason = None if gap.status == "resolved" else _remaining_reason(gap, score, policy, used, actions_per_gap, attempts)
        if reason is not None:
            row["resolution_kind"] = _resolution_kind_for(gap, attempts, reason)
        if material:
            agenda.append({**row, "attempted_actions": len(attempts)})
        if gap.status == "resolved":
            resolved_questions.append(row)
        else:
            remaining_questions.append({**row, "reason": reason})
    return {
        "agenda": agenda,
        "attempted": [_attempted_row(action) for action in actions],
        "resolved_questions": resolved_questions,
        "remaining_questions": remaining_questions,
    }


def _adapter_signals(result: dict, gap: ResearchGap) -> dict:
    """Normalise explicit WP-D1 adapter signals into stopping reasons + action fields."""
    reasons: list[str] = []
    corroborated = result.get("corroborated") is True
    if corroborated:
        reasons.append("corroborated_evidence")
    kind = None
    raw_kind = result.get("limitation_kind")
    if isinstance(raw_kind, str) and raw_kind in _LIMITATION_REASON_BY_KIND:
        kind = raw_kind
        mapped = _LIMITATION_REASON_BY_KIND[raw_kind]
        if mapped != "deferred_no_route":
            reasons.append(mapped)
    checks = (
        (result.get("source_unavailable"), "source_unavailable"),
        (result.get("disclosure_limitation") or result.get("known_disclosure_limitation"), "known_disclosure_limitation"),
        (result.get("provider_restricted") or result.get("provider_restriction"), "provider_restriction"),
        (result.get("unresolved_contradiction"), "unresolved_contradiction"),
        (result.get("low_expected_incremental_value"), "low_expected_incremental_value"),
    )
    for value, reason in checks:
        if value:
            if reason not in reasons:
                reasons.append(reason)
            if kind is None:
                kind = reason
    if kind is None:
        # WP5 only: classify explicit typed error text so a quota/not-disclosed/
        # insufficient/budget adapter that omits limitation_kind is still typed.
        typed = _limitation_from_text(str(result.get("error") or ""))
        if typed in {"provider_quota", "not_disclosed", "insufficient_evidence", "budget_deferred", "no_route"}:
            kind = typed
            if typed not in reasons:
                reasons.append(typed)
    explicit = result.get("stopping_reason")
    if isinstance(explicit, str) and explicit in STOPPING_REASONS and explicit not in reasons:
        reasons.append(explicit)
    suggested = result.get("suggested_next_source") or _suggested_next_source_by_stage(gap.stage, gap.action)
    return {
        "reasons": reasons,
        "limitation_kind": kind,
        "corroborated": corroborated,
        "suggested_next_source": str(suggested),
        "provenance": result.get("provenance") if isinstance(result.get("provenance"), dict) else None,
    }


def run_research_loop(  # pylint: disable=too-many-locals,too-many-statements,too-many-branches
    *, state: dict, acquisition, policy: ResearchPolicy, adapters, as_of: datetime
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
    derived_max_iterations = int(policy.max_actions) + max(1, len(initial_gaps)) * (int(policy.max_actions_per_gap) + 2) + 4
    max_iterations = min(derived_max_iterations, int(policy.recursion_limit)) if int(policy.recursion_limit or 0) > 0 else derived_max_iterations
    iterations = 0
    gaps = initial_gaps

    while True:
        iterations += 1
        if iterations > max_iterations:
            _add_reason(stopping_reasons, "safety_limit")
            _add_reason(stopping_reasons, "recursion_limit")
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
        adapter_key, adapter = _resolve_adapter_with_key(adapters, gap)
        allowed_operations = set(policy.allowed_operations or ())
        operation_allowed = not allowed_operations or gap.action in allowed_operations or gap.stage in allowed_operations or adapter_key in allowed_operations
        if adapter is not None and not operation_allowed:
            refusal = f"provider_restriction:operation_not_allowed:{gap.action}"
            _add_reason(stopping_reasons, "provider_restriction")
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
                    "limitation_kind": "provider_restriction",
                    "corroborated": False,
                    "suggested_next_source": _suggested_next_source_by_stage(gap.stage, gap.action),
                    "provenance": None,
                }
            )
            continue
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
                    "limitation_kind": None,
                    "corroborated": False,
                    "suggested_next_source": _suggested_next_source_by_stage(gap.stage, gap.action),
                    "provenance": None,
                }
            )
            continue
        budget = _remaining_budget(policy, used, actions_per_gap, gap.gap_id, as_of=as_of.isoformat() if hasattr(as_of, "isoformat") else str(as_of))
        try:
            result = adapter(gap, state, budget)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            # Injected adapter failures are recorded as gap refusals, not raised.
            result = {"error": f"{type(exc).__name__}: {exc}"}
        if not isinstance(result, dict):
            result = {"error": f"adapter_returned_{type(result).__name__}"}
        signals = _adapter_signals(result, gap)
        for signal_reason in signals["reasons"]:
            _add_reason(stopping_reasons, signal_reason)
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
                "limitation_kind": signals["limitation_kind"],
                "corroborated": signals["corroborated"],
                "suggested_next_source": signals["suggested_next_source"],
                "provenance": signals["provenance"],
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
    for action in actions:
        action.setdefault("resolution_kind", _action_resolution_kind(action))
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


# --- WP-D1 free-source adapter factories ----------------------------------------------------
# Factories build the adapter callables injected into ``run_research_loop``. The loop
# owns every limit (actions/HTTP/bytes/cost, point-in-time ``as_of``, allowed
# operations, provider access, cache policy); factories only perform the bounded
# acquisition/extraction they are configured with and report usage honestly. No
# factory assumes a paid provider: the guidance and news factories default to the
# free SEC/news-verification helpers, and every other factory runs an injected
# deterministic callback over evidence the caller already acquired.


def _evidence_source_rows(source, state: dict) -> list[dict]:
    if source is None:
        return []
    rows = source(state) if callable(source) else source
    return [row for row in rows or [] if isinstance(row, dict)]


def _pit_filter_evidence(rows: list[dict], as_of) -> tuple[list[dict], int]:
    """Drop evidence timestamped after ``as_of`` (defence in depth; adapters should be PIT)."""
    if not as_of:
        return list(rows), 0
    cutoff = str(as_of)[:10]
    kept: list[dict] = []
    rejected = 0
    for row in rows or []:
        stamp = str(row.get("available_at") or row.get("published_at") or row.get("published") or row.get("date") or row.get("filed") or "")[:10]
        if len(stamp) == 10 and stamp > cutoff:
            rejected += 1
            continue
        kept.append(row)
    return kept, rejected


def _adapter_error(error: str, limitation_kind: str, *, requests: int = 0, cost_eur: float = 0.0, **extra) -> dict:
    """Standard adapter limitation payload: error/limitation_kind/requests/cost_eur (+ extras)."""
    return {"error": error, "limitation_kind": limitation_kind, "requests": requests, "cost_eur": cost_eur, **extra}


def _normalise_adapter_result(raw, gap: ResearchGap, *, as_of, state_keys: tuple[str, ...] = (), pit_rejected_extra: int = 0) -> dict:
    """Normalise a callback return into the standard adapter-result shape."""
    if raw is None:
        return _adapter_error("extraction_callback_returned_none", "source_unavailable")
    if not isinstance(raw, dict):
        return _adapter_error(f"extraction_callback_returned_{type(raw).__name__}", "source_unavailable")
    result = dict(raw)
    updates = result.get("state_updates")
    if not isinstance(updates, dict):
        updates = {}
        for key in state_keys:
            if key in result:
                updates[key] = result[key]
        if updates:
            result["state_updates"] = updates
    evidence, rejected = _pit_filter_evidence([row for row in result.get("evidence") or [] if isinstance(row, dict)], as_of)
    result["evidence"] = evidence
    result.setdefault("requests", 0)
    result.setdefault("cost_eur", 0.0)
    provenance = result.get("provenance") if isinstance(result.get("provenance"), dict) else {}
    provenance = {**provenance, "stage": gap.stage, "route": gap.action, "pit_rejected_count": rejected + int(pit_rejected_extra or 0), "as_of": str(as_of or "")}
    result["provenance"] = provenance
    return result


def make_refusal_adapter(reason: str, *, limitation_kind: str | None = None, suggested_next_source: str | None = None) -> Adapter:
    """Return an adapter that always refuses explicitly (no silent no-route)."""

    def _adapter(gap: ResearchGap, state: dict, budget: dict) -> dict:
        result: dict = {"error": reason, "requests": 0, "cost_eur": 0.0}
        if limitation_kind:
            result["limitation_kind"] = limitation_kind
        if suggested_next_source:
            result["suggested_next_source"] = suggested_next_source
        return result

    return _adapter


def make_guidance_adapter(
    *,
    cik=None,
    http_client=None,
    acquire=None,
    build_guidance=None,
    evidence_source=None,
    financial_package: dict | None = None,
    metrics_series: dict | None = None,
    currency: str | None = None,
    subject_id: str | None = None,
    company_id: str | None = None,
    cache_dir=None,
    max_documents: int = 16,
    max_releases: int = 12,
    include_quarters: bool = True,
) -> Adapter:
    """Guidance adapter: bounded SEC earnings-release acquisition per gap attempt.

    ``acquire`` defaults to ``promise_ledger.acquire_guidance_evidence``; inject a fake
    in tests. ``build_guidance`` defaults to ``analysis.guidance.build_structured_guidance``.
    Acquired commitments are handed to the builder directly (no duplicate extraction);
    when acquisition returned evidence without commitments the builder extracts from the
    merged evidence. ``http_client`` is the caller's cached SEC client (free source).
    """

    def _adapter(gap: ResearchGap, state: dict, budget: dict) -> dict:
        as_of = budget.get("as_of")
        if not as_of:
            return _adapter_error("source_unavailable:missing_as_of_for_guidance_acquisition", "source_unavailable")
        acquire_fn = acquire
        if acquire_fn is None:
            from ..redflags.promise_ledger import acquire_guidance_evidence

            acquire_fn = acquire_guidance_evidence
        owner = subject_id or company_id or state.get("company_id")
        remaining_http = budget.get("remaining_http_requests")
        effective_docs = max_documents
        effective_releases = max_releases
        if isinstance(remaining_http, (int, float)):
            remaining = int(remaining_http)
            if remaining <= 1:
                return _adapter_error("budget_exhausted:no_remaining_http_requests_for_guidance_acquisition", "budget_exhausted")
            effective_docs = min(max_documents, max(1, remaining - 1))
            effective_releases = min(max_releases, max(1, remaining - 2))
        try:
            acquired = acquire_fn(
                cik,
                http_client,
                as_of=as_of,
                cache_dir=cache_dir,
                max_documents=effective_docs,
                max_releases=effective_releases,
                subject_id=owner,
                metrics_series=metrics_series,
                currency=currency,
                include_quarters=include_quarters,
            )
        except Exception as exc:  # pylint: disable=broad-except
            return _adapter_error(f"source_unavailable:{type(exc).__name__}", "source_unavailable")
        if not isinstance(acquired, dict):
            return _adapter_error("source_unavailable:guidance_acquisition_returned_non_dict", "source_unavailable")
        diagnostics = acquired.get("diagnostics") or {}
        evidence, rejected = _pit_filter_evidence([row for row in acquired.get("evidence") or [] if isinstance(row, dict)], as_of)
        commitments = acquired.get("commitments") or []
        requests = _as_int(diagnostics.get("requests_used"))
        provenance = {"source": "sec_earnings_release", "cik": str(cik or ""), "documents_fetched": diagnostics.get("documents_fetched"), "pit_rejected_count": rejected, "diagnostics": diagnostics}
        if not evidence and not commitments:
            reason = "source_unavailable:no_guidance_evidence_acquired"
            if diagnostics.get("source_unavailable"):
                reason = "source_unavailable:sec_guidance_acquisition_unavailable"
            return _adapter_error(reason, "source_unavailable", requests=requests, provenance=provenance)
        existing = _evidence_source_rows(evidence_source, state)
        known = {row.get("evidence_id") for row in existing}
        merged = [*existing, *[row for row in evidence if row.get("evidence_id") not in known]]
        build_fn = build_guidance
        if build_fn is None:
            from .guidance import build_structured_guidance

            build_fn = build_structured_guidance
        analysis_stub = {"evidence": merged, "financial_package": financial_package or {}}
        try:
            if commitments:
                structured = build_fn(analysis_stub, as_of=str(as_of), currency=currency, commitments=commitments, subject_id=owner)
            else:
                structured = build_fn(analysis_stub, as_of=str(as_of), currency=currency, subject_id=owner)
        except Exception as exc:  # pylint: disable=broad-except
            structured = {"available": bool(commitments), "commitments": commitments, "by_metric": {}, "limitations": [f"structured guidance build failed: {type(exc).__name__}"]}
        result: dict = {
            "evidence": evidence,
            "requests": requests,
            "cost_eur": 0.0,
            "resolved": bool(structured.get("available")),
            "state_updates": {"guidance": structured, "guidance_evidence": evidence, "guidance_disclosures": acquired.get("disclosures") or []},
            "provenance": provenance,
        }
        if diagnostics.get("truncated"):
            result["disclosure_limitation"] = "guidance_acquisition_bounded_truncation"
        return result

    return _adapter


def make_extraction_adapter(*, callback=None, evidence_source=None, state_keys: tuple[str, ...] = (), resolved_predicate=None) -> Adapter:
    """Generic re-extraction adapter over refreshed evidence.

    ``callback(gap, state, evidence, budget)`` receives point-in-time-filtered evidence
    (from ``evidence_source``: a list or a ``source(state)`` callable) and returns either
    an adapter-shaped dict (``evidence``/``state_updates``/``resolved``/``requests``/
    ``error``/signals) or a payload dict containing any of ``state_keys``, which is
    wrapped into ``state_updates``. With no callback the adapter refuses explicitly as
    ``deferred_no_callback`` — used for bounded extraction routes (e.g. dependencies)
    that must stay deferred until the orchestrator injects a real callback.
    """
    if callback is None:
        return make_refusal_adapter("extraction_deferred:no_injected_callback", limitation_kind="deferred_no_callback")

    def _adapter(gap: ResearchGap, state: dict, budget: dict) -> dict:
        evidence, source_rejected = _pit_filter_evidence(_evidence_source_rows(evidence_source, state), budget.get("as_of"))
        try:
            raw = callback(gap, state, evidence, budget)
        except Exception as exc:  # pylint: disable=broad-except
            return _adapter_error(f"extraction_callback_failed:{type(exc).__name__}", "source_unavailable")
        result = _normalise_adapter_result(raw, gap, as_of=budget.get("as_of"), state_keys=state_keys, pit_rejected_extra=source_rejected)
        if resolved_predicate is not None and "resolved" not in result:
            try:
                result["resolved"] = bool(resolved_predicate(result))
            except Exception:  # pylint: disable=broad-except
                result["resolved"] = False
        return result

    return _adapter


def make_segment_adapter(*, extract_segments=None, evidence_source=None) -> Adapter:
    """Segments adapter: re-run segment/geography extraction over refreshed evidence.

    ``extract_segments(evidence, state, budget)`` returns a payload with
    ``segmentation`` and/or ``accounting_bridge`` keys (optionally ``resolved`` and
    ``evidence``), or an adapter-shaped dict.
    """
    if extract_segments is None:
        return make_refusal_adapter("segment_extraction_deferred:no_injected_callback", limitation_kind="deferred_no_callback")

    def _callback(gap, state, evidence, budget):  # pylint: disable=missing-function-docstring
        return extract_segments(evidence, state, budget)

    def _resolved(result: dict) -> bool:
        if result.get("resolved") is True:
            return True
        updates = result.get("state_updates") or {}
        segmentation = updates.get("segmentation") or {}
        bridge = updates.get("accounting_bridge") or {}
        if segmentation.get("reason") in {"insufficient_segment_evidence", "insufficient_segment_data"}:
            return False
        return bool(segmentation or bridge.get("applies_to_forecast"))

    return make_extraction_adapter(callback=_callback, evidence_source=evidence_source, state_keys=("segmentation", "accounting_bridge"), resolved_predicate=_resolved)


def make_operating_drivers_adapter(*, extract_drivers=None, evidence_source=None) -> Adapter:
    """Operating-drivers adapter: re-run extraction over refreshed evidence/KPIs.

    ``extract_drivers(evidence, state, budget)`` returns an ``operating_drivers``
    payload (or adapter-shaped dict). Resolution is decided by gap recomputation
    (quantified coverage) unless the callback sets ``resolved`` explicitly.
    """
    if extract_drivers is None:
        return make_refusal_adapter("operating_driver_extraction_deferred:no_injected_callback", limitation_kind="deferred_no_callback")

    def _callback(gap, state, evidence, budget):  # pylint: disable=missing-function-docstring
        return extract_drivers(evidence, state, budget)

    return make_extraction_adapter(callback=_callback, evidence_source=evidence_source, state_keys=("operating_drivers",))


def make_geopolitical_adapter(*, assess=None, evidence_source=None) -> Adapter:
    """Geopolitical adapter: re-assess over refreshed evidence / validated rules.

    ``assess(evidence, state, budget)`` returns a ``geopolitical`` payload whose
    ``risk_evidence`` resolves the gap when non-empty.
    """
    if assess is None:
        return make_refusal_adapter("geopolitical_assessment_deferred:no_injected_callback", limitation_kind="deferred_no_callback")

    def _callback(gap, state, evidence, budget):  # pylint: disable=missing-function-docstring
        return assess(evidence, state, budget)

    def _resolved(result: dict) -> bool:
        payload = (result.get("state_updates") or {}).get("geopolitical") or {}
        if payload.get("risk_evidence"):
            return True
        block = payload.get("assessment") if isinstance(payload.get("assessment"), dict) else payload
        links = (block or {}).get("narrative_links") or {}
        return bool(links.get("risk_evidence")) if isinstance(links, dict) else False

    return make_extraction_adapter(callback=_callback, evidence_source=evidence_source, state_keys=("geopolitical",), resolved_predicate=_resolved)


def make_dependencies_adapter(*, extract_dependencies=None, evidence_source=None) -> Adapter:
    """Dependencies adapter: bounded extraction over refreshed evidence.

    With no injected callback this is the explicit deferred refusal (the loop keeps
    the gap unavailable with reason ``deferred_no_route`` and a suggested next source).
    ``extract_dependencies(evidence, state, budget)`` otherwise returns a
    ``dependencies`` payload (or adapter-shaped dict); gap recomputation decides
    resolution from quantified coverage.
    """
    if extract_dependencies is None:
        return make_refusal_adapter(
            "dependency_acquisition_deferred:no_injected_callback",
            limitation_kind="deferred_no_callback",
            suggested_next_source=SUGGESTED_NEXT_SOURCES["dependencies"],
        )

    def _callback(gap, state, evidence, budget):  # pylint: disable=missing-function-docstring
        return extract_dependencies(evidence, state, budget)

    return make_extraction_adapter(callback=_callback, evidence_source=evidence_source, state_keys=("dependencies",))


# --- WP5 deterministic dependencies callback + validated (bounded) extraction -------------


def _dependency_edge_keys(edge: dict) -> set[str]:
    return {str(edge.get(field)).strip() for field in ("edge_id", "factor_id", "factor", "cause_id", "node_id", "driver_id", "id") if str(edge.get(field) or "").strip()}


def _evidence_factor_keys(row: dict) -> set[str]:
    keys: set[str] = set()
    metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    for source in (row, metadata):
        for field in ("edge_id", "factor_id", "factor", "cause_id", "node_id", "driver_id", "dependency_id"):
            value = source.get(field)
            if value is not None and str(value).strip():
                keys.add(str(value).strip())
    return keys


def _parse_coefficient_number(value) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and re.fullmatch(r"-?\d[\d,]*(\.\d+)?", value.strip()):
        return float(value.strip().replace(",", ""))
    return None


def _declared_edge_direction(edge: dict) -> int | None:
    """Declared transmission sign from the existing dependency-graph contract (fail closed if absent)."""
    for field in ("direction", "reported_direction"):
        value = edge.get(field)
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)) and float(value) in (-1.0, 1.0):
            return int(value)
        if isinstance(value, str):
            text = value.strip().casefold()
            if text in {"1", "positive", "increase", "increases", "up"}:
                return 1
            if text in {"-1", "negative", "decrease", "decreases", "down"}:
                return -1
    status = str(edge.get("direction_status") or "").casefold()
    if "negative" in status:
        return -1
    if "positive" in status:
        return 1
    return None


def _declared_effect_units(edge: dict) -> set[str]:
    """Effect units declared on the edge itself (graph contract: sensitivity unit == effect unit)."""
    sensitivity = edge.get("sensitivity") if isinstance(edge.get("sensitivity"), dict) else {}
    units = {str(value).strip().casefold() for value in (edge.get("effect_unit"), sensitivity.get("unit"), edge.get("unit")) if value is not None and str(value).strip()}
    return units


def _candidate_coefficient(row: dict) -> dict | None:
    """Structured coefficient stated by a source row (graph-contract ``sensitivity`` shape).

    A bare ``quantified=True`` marker or an arbitrary monetary ``value`` is **not** a
    coefficient: only a ``sensitivity`` mapping with a numeric ``base`` (or an explicit
    sensitivity/coefficient field) carrying a unit qualifies, and the stated base must
    actually appear as a number in the source text.
    """
    metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    for source in (row, metadata):
        sensitivity = source.get("sensitivity") if isinstance(source.get("sensitivity"), dict) else None
        stated: dict | None = None
        if sensitivity is not None and sensitivity.get("base") is not None:
            stated = {
                "base": _parse_coefficient_number(sensitivity.get("base")),
                "low": _parse_coefficient_number(sensitivity.get("low")),
                "high": _parse_coefficient_number(sensitivity.get("high")),
                "unit": sensitivity.get("unit") or source.get("sensitivity_unit") or source.get("effect_unit") or source.get("unit"),
            }
        else:
            for field in ("sensitivity_value", "quantitative_value", "quantified_value", "coefficient", "elasticity"):
                if source.get(field) is not None:
                    stated = {
                        "base": _parse_coefficient_number(source.get(field)),
                        "low": _parse_coefficient_number(source.get("sensitivity_low")),
                        "high": _parse_coefficient_number(source.get("sensitivity_high")),
                        "unit": source.get("sensitivity_unit") or source.get("effect_unit") or source.get("unit"),
                    }
                    break
        if stated is None:
            continue
        base, unit = stated.get("base"), stated.get("unit")
        if base is None or base == 0 or not unit or not str(unit).strip():
            return None
        numbers = _numbers_in_text(str(row.get("text") or ""))
        if not any(abs(number - base) <= max(1e-9, abs(base) * 1e-9) for number in numbers):
            return None
        low, high = stated.get("low"), stated.get("high")
        if low is not None and high is not None and not (low <= base <= high):
            return None
        return {"base": base, "low": low, "high": high, "unit": str(unit).strip()}
    return None


def _verified_edge_coefficient(edge: dict, row: dict) -> dict | None:
    """Coefficient usable on ``edge`` only when unit and sign confirm against the edge contract.

    The graph contract applies ``direction * sensitivity.base`` (a positive magnitude)
    in transmission, so the stated coefficient's sign must equal the edge's declared
    direction, its unit must equal the edge's sole declared effect unit, and the
    installed magnitude is ``abs(base)``. Anything else fails closed (``None``).
    """
    direction = _declared_edge_direction(edge)
    declared_units = _declared_effect_units(edge)
    if direction is None or len(declared_units) != 1:
        return None
    candidate = _candidate_coefficient(row)
    if candidate is None:
        return None
    if candidate["unit"].casefold() not in declared_units:
        return None
    base = float(candidate["base"])
    if (base > 0) != (direction > 0):
        return None
    magnitudes = [abs(base)]
    if candidate.get("low") is not None:
        magnitudes.append(abs(float(candidate["low"])))
    if candidate.get("high") is not None:
        magnitudes.append(abs(float(candidate["high"])))
    installed_unit = str(edge.get("effect_unit") or (edge.get("sensitivity") or {}).get("unit") or candidate["unit"]).strip()
    return {
        "low": round(min(magnitudes), 10),
        "base": round(abs(base), 10),
        "high": round(max(magnitudes), 10),
        "unit": installed_unit,
        "direction": direction,
    }


def _evidence_matches_edge(row: dict, edge_keys: set[str]) -> bool:
    if _evidence_factor_keys(row) & edge_keys:
        return True
    text = str(row.get("text") or "")
    return any(re.search(rf"\b{re.escape(key)}\b", text) for key in edge_keys if len(key) >= 2)


def _dependencies_limitation_kind(evidence: list[dict], remaining_keys: set[str], budget: dict) -> str:
    """Typed WP5 limitation for an unresolved dependencies gap (deterministic text/budget checks)."""
    texts = " ".join(str(row.get("text") or "") for row in evidence).casefold()
    if "quota" in texts and ("exceed" in texts or "rate limit" in texts or "provider" in texts):
        return "provider_quota"
    if isinstance(budget, dict):
        remaining_cost = budget.get("remaining_cost_eur")
        remaining_http = budget.get("remaining_http_requests")
        if (isinstance(remaining_cost, (int, float)) and float(remaining_cost) <= 0) or (isinstance(remaining_http, (int, float)) and int(remaining_http) <= 0):
            return "budget_deferred"
    for row in evidence:
        text = str(row.get("text") or "").casefold()
        if ("not disclosed" in text or "undisclosed" in text or "no disclosure" in text) and (
            not remaining_keys or _evidence_matches_edge(row, remaining_keys) or any(key.casefold() in text for key in remaining_keys)
        ):
            return "not_disclosed"
    if "not disclosed" in texts or "undisclosed" in texts:
        return "not_disclosed"
    return "insufficient_evidence"


def make_deterministic_dependencies_callback(*, max_edges: int | None = None):
    """Deterministic-first ``extract_dependencies(evidence, state, budget)`` callback (WP5).

    Prioritises unquantified material edges by ``material_driver_candidates`` score
    (exposure), then promotes an edge to ``quantified`` only when a refreshed source
    row matches its edge/factor id **and** installs a verified coefficient under the
    existing dependency-graph contract: a structured ``sensitivity`` base present in
    the source text, unit equal to the edge's declared effect unit, and sign equal
    to the edge's declared direction (installed as a positive magnitude with
    ``relationship="linear"``). A bare ``quantified=True`` marker or an arbitrary
    numeric ``value`` never suffices, and contradictory coefficients for one edge
    fail closed. Recomputes ``coverage.quantitative_edges``; touches only the
    ``dependencies`` payload. Returns zero requests/cost always — cached/structured
    evidence first, no paid call is ever implied. With no verified match it returns
    a typed WP5 ``limitation_kind`` (``provider_quota``/``budget_deferred``/
    ``not_disclosed``/``insufficient_evidence``) instead of a generic failure.
    """

    def _extract(evidence, state, budget):  # pylint: disable=missing-function-docstring
        payload = copy.deepcopy(state.get("dependencies") or {}) if isinstance(state, dict) else {}
        edges = [row for row in (payload.get("dependencies") or []) if isinstance(row, dict)]
        scores: dict[str, float] = {}
        for candidate in payload.get("material_driver_candidates") or []:
            if not isinstance(candidate, dict):
                continue
            score = candidate.get("score")
            if not isinstance(score, (int, float)):
                continue
            for field in ("factor_id", "edge_id", "id", "node_id", "driver_id"):
                if candidate.get(field) is not None:
                    scores[str(candidate[field])] = float(score)
        unquantified = [edge for edge in edges if not edge.get("quantified")]
        unquantified.sort(key=lambda edge: (-max((scores.get(key, 0.0) for key in _dependency_edge_keys(edge)), default=0.0), str(edge.get("edge_id") or edge.get("factor_id") or "")))
        prioritized_ids = [str(edge.get("edge_id") or edge.get("factor_id") or "") for edge in unquantified]
        matched_rows: list[dict] = []
        matched_edge_ids: list[str] = []
        installed_coefficients: dict[str, dict] = {}
        contradictory_edge_ids: list[str] = []
        considered = unquantified if max_edges is None else unquantified[: max(0, int(max_edges))]
        for edge in considered:
            keys = _dependency_edge_keys(edge)
            verified: list[tuple[dict, dict]] = []
            for row in evidence or []:
                if not row.get("evidence_id") or not str(row.get("text") or "").strip() or not _evidence_matches_edge(row, keys):
                    continue
                coefficient = _verified_edge_coefficient(edge, row)
                if coefficient is not None:
                    verified.append((row, coefficient))
            if not verified:
                continue
            distinct_bases = {float(coeff["base"]) for _, coeff in verified}
            if len(distinct_bases) > 1:
                contradictory_edge_ids.append(str(edge.get("edge_id") or edge.get("factor_id") or ""))
                continue
            _, installed = verified[0]
            edge["sensitivity"] = {"low": installed["low"], "base": installed["base"], "high": installed["high"], "unit": installed["unit"]}
            edge["relationship"] = "linear"
            edge["quantified"] = True
            for field in ("evidence_ids", "supporting_evidence_ids"):
                existing_ids = [str(value) for value in (edge.get(field) or []) if value]
                for hit, _coeff in verified:
                    hit_id = str(hit["evidence_id"])
                    if hit_id not in existing_ids:
                        existing_ids.append(hit_id)
                    if hit not in matched_rows:
                        matched_rows.append(hit)
                edge[field] = existing_ids
            edge_key = str(edge.get("edge_id") or edge.get("factor_id") or "")
            matched_edge_ids.append(edge_key)
            installed_coefficients[edge_key] = {
                "base": installed["base"],
                "low": installed["low"],
                "high": installed["high"],
                "unit": installed["unit"],
                "direction": installed["direction"],
                "evidence_ids": [str(hit["evidence_id"]) for hit, _coeff in verified],
            }
        coverage = dict(payload.get("coverage") or {})
        quantitative = sum(1 for edge in edges if edge.get("quantified"))
        coverage["quantitative_edges"] = quantitative
        if edges and "accepted_edges" not in coverage:
            coverage["accepted_edges"] = len(edges)
        remaining = [edge for edge in edges if not edge.get("quantified")]
        coverage["qualitative_factor_ids"] = [str(edge.get("factor_id") or edge.get("edge_id") or "") for edge in remaining if str(edge.get("factor_id") or edge.get("edge_id") or "")]
        updated = {**payload, "dependencies": edges, "coverage": coverage}
        provenance = {
            "source": "deterministic_dependencies",
            "prioritized_edge_ids": prioritized_ids,
            "matched_edge_ids": matched_edge_ids,
            "installed_coefficients": installed_coefficients,
            "contradictory_edge_ids": contradictory_edge_ids,
            "remaining_edge_ids": [str(edge.get("edge_id") or edge.get("factor_id") or "") for edge in remaining],
        }
        if edges and not remaining:
            return {"dependencies": updated, "evidence": matched_rows, "resolved": True, "requests": 0, "cost_eur": 0.0, "provenance": provenance}
        if matched_rows:
            return {"dependencies": updated, "evidence": matched_rows, "requests": 0, "cost_eur": 0.0, "provenance": provenance}
        remaining_keys = set().union(*(_dependency_edge_keys(edge) for edge in remaining)) if remaining else set()
        kind = _dependencies_limitation_kind(list(evidence or []), remaining_keys, budget if isinstance(budget, dict) else {})
        return {
            "dependencies": updated,
            "evidence": [],
            "requests": 0,
            "cost_eur": 0.0,
            "error": f"{kind}:deterministic_dependencies_no_quantitative_evidence",
            "limitation_kind": kind,
            "provenance": provenance,
        }

    return _extract


def _cited_evidence_ids(value) -> set[str]:
    """Evidence ids cited anywhere inside a payload (``evidence_id(s)``/``supporting_evidence_ids``)."""
    found: set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"evidence_id", "source_evidence_id"} and item is not None and str(item).strip():
                found.add(str(item).strip())
            elif key in {"evidence_ids", "supporting_evidence_ids", "source_evidence_ids"} and isinstance(item, (list, tuple)):
                found.update(str(entry).strip() for entry in item if entry is not None and str(entry).strip())
            else:
                found.update(_cited_evidence_ids(item))
    elif isinstance(value, (list, tuple)):
        for item in value:
            found.update(_cited_evidence_ids(item))
    return found


def _squashed_text(text: str) -> str:
    return " ".join(str(text or "").split()).casefold()


def _numbers_in_text(text: str) -> list[float]:
    values: list[float] = []
    for token in re.findall(r"-?\d[\d,]*(?:\.\d+)?", str(text or "")):
        try:
            values.append(float(token.replace(",", "")))
        except ValueError:
            continue
    return values


_PCT_LIKE_UNITS = frozenset({"pct", "%", "percent", "percentage", "fraction"})
_BOUND_ALIASES = {"min": "min", "at_least": "min", "atleast": "min", "max": "max", "at_most": "max", "atmost": "max"}


def _extraction_number_supported(value: float, numbers: list[float], unit: str) -> bool:
    """Whether ``value`` appears in ``numbers`` directly or as a percent-scaled form."""
    target = float(value)
    tolerance = max(1e-9, abs(target) * 1e-9)
    if any(abs(number - target) <= tolerance for number in numbers):
        return True
    if unit in _PCT_LIKE_UNITS:
        if any(abs(number - target * 100.0) <= max(1e-9, abs(target * 100.0) * 1e-9) for number in numbers):
            return True
        if any(abs(number / 100.0 - target) <= tolerance for number in numbers):
            return True
    return False


def _extraction_fact_key(row: dict, *, evidence_id: str, metric, date_text: str, scope, basis: str) -> tuple:
    """Identity of one extracted fact (period/basis/accounting keep distinct outlooks separate)."""
    period = str(row.get("period") or row.get("period_end") or row.get("fiscal_period") or "")
    accounting = str(row.get("accounting_basis") or "").strip().casefold()
    return (evidence_id, str(metric or ""), date_text, str(scope or ""), period, basis, accounting)


def _extraction_fact_signature(row: dict, value) -> tuple:
    bound = _BOUND_ALIASES.get(str(row.get("bound") or "").strip().casefold())
    return (value, row.get("low"), row.get("high"), bound)


def validate_extraction_rows(rows, *, registry_rows=None, as_of=None) -> tuple[list[dict], list[dict]]:
    """Validate candidate extraction facts against the evidence registry (WP5, deterministic).

    Fail closed: a non-empty evidence registry is required and every candidate must
    cite a row in it whose source text contains the exact ``quote``, a source
    document matching a registry source field, ``metric``, ``date`` (not after
    ``as_of``, and not after the registry row's own stamp), ``scope``,
    currency+unit (a percent/fraction unit needs no currency), ``actual_vs_guidance``
    in {actual, guidance}, and a numeric ``value`` — or a ``low``/``high`` range whose
    bounds are each numbers appearing in the quote (percent-scaled forms accepted for
    percent units) — that actually appears as a number in the quote (a quote with no
    numbers can never support an invented value). Duplicates and contradictions on
    ``(evidence_id, metric, date, scope, period, actual_vs_guidance, accounting_basis)``
    — within the batch or against registry facts — are rejected. Returns
    ``(valid_rows, rejections)`` where each rejection is
    ``{"evidence_id", "metric", "reasons", "resolution_kind"}``.
    """
    registry: dict[str, dict] = {}
    for row in registry_rows or []:
        if isinstance(row, dict) and row.get("evidence_id"):
            registry[str(row["evidence_id"])] = row
    seen: dict[tuple, object] = {}
    for reg_id, reg_row in registry.items():
        metric = reg_row.get("metric") or reg_row.get("factor_id")
        if metric and reg_row.get("value") is not None:
            date = str(reg_row.get("date") or reg_row.get("available_at") or "")[:10]
            scope = reg_row.get("scope") or reg_row.get("company_id") or ""
            reg_basis = str(reg_row.get("actual_vs_guidance") or "").strip().casefold()
            seen[_extraction_fact_key(reg_row, evidence_id=reg_id, metric=metric, date_text=date, scope=scope, basis=reg_basis)] = _extraction_fact_signature(reg_row, reg_row.get("value"))
    as_of_text = str(as_of or "")[:10]
    valid: list[dict] = []
    rejections: list[dict] = []
    for row in rows or []:
        if not isinstance(row, dict):
            rejections.append({"evidence_id": None, "metric": None, "reasons": ["malformed_row"], "resolution_kind": "insufficient_evidence"})
            continue
        reasons: list[str] = []
        evidence_id = str(row.get("evidence_id") or "").strip()
        reg_row = registry.get(evidence_id)
        if not registry:
            reasons.append("source_mismatch:evidence_registry_empty")
        if not evidence_id:
            reasons.append("missing_evidence_id")
        elif reg_row is None:
            reasons.append("source_mismatch:evidence_not_in_registry")
        quote = str(row.get("quote") or row.get("text") or "")
        if not quote.strip():
            reasons.append("missing_exact_quote")
        elif reg_row is not None and _squashed_text(quote) not in _squashed_text(str(reg_row.get("text") or "")):
            reasons.append("source_mismatch:quote_not_in_source_text")
        if reg_row is not None and as_of_text:
            reg_stamp = str(reg_row.get("available_at") or reg_row.get("published_at") or reg_row.get("published") or reg_row.get("date") or reg_row.get("filed") or "")[:10]
            if len(reg_stamp) == 10 and reg_stamp > as_of_text:
                reasons.append("source_after_as_of")
        metric = row.get("metric") or row.get("factor_id") or row.get("driver_id")
        if not metric:
            reasons.append("missing_metric")
        date_text = str(row.get("date") or row.get("available_at") or row.get("published_at") or "")[:10]
        if len(date_text) != 10 or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_text):
            reasons.append("missing_or_invalid_date")
        elif as_of_text and date_text > as_of_text:
            reasons.append("date_after_as_of")
        scope = row.get("scope") or row.get("company_id")
        if not scope:
            reasons.append("missing_scope")
        unit_text = str(row.get("unit") or "").strip().casefold()
        if not ((row.get("currency") and row.get("unit")) or row.get("currency_unit") or unit_text in _PCT_LIKE_UNITS):
            reasons.append("missing_currency_or_unit")
        basis = str(row.get("actual_vs_guidance") or row.get("basis") or "").strip().casefold()
        basis = "actual" if basis == "actuals" else basis
        if basis not in {"actual", "guidance"}:
            reasons.append("missing_or_invalid_actual_vs_guidance")
        source_doc = row.get("source_document") or row.get("source_url") or row.get("url") or row.get("document_id")
        if not source_doc:
            reasons.append("missing_source_document")
        elif reg_row is not None:
            reg_sources = {str(reg_row[field]) for field in ("source_document", "source_url", "url", "document_id") if reg_row.get(field)}
            if not reg_sources:
                reasons.append("source_mismatch:source_document_unverifiable")
            elif str(source_doc) not in reg_sources:
                reasons.append("source_mismatch:source_document")
        value = row.get("value", row.get("amount"))
        low, high = row.get("low"), row.get("high")
        bound_raw = str(row.get("bound") or "").strip().casefold()
        bound = _BOUND_ALIASES.get(bound_raw) if bound_raw else None
        numbers = _numbers_in_text(quote)
        if bound_raw and bound is None:
            reasons.append("invalid_bound")
        if bound is not None and (low is None) == (high is None):
            reasons.append("invalid_bound")
        for label, endpoint in (("low", low), ("high", high)):
            if endpoint is None:
                continue
            if isinstance(endpoint, bool) or not isinstance(endpoint, (int, float)):
                reasons.append(f"invalid_{label}")
            elif not _extraction_number_supported(float(endpoint), numbers, unit_text):
                reasons.append("invented_value_not_in_quote")
        if low is not None and high is not None and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (low, high)) and float(low) > float(high):
            reasons.append("range_order_invalid")
        if value is None and low is None and high is None:
            reasons.append("missing_value")
        elif isinstance(value, bool):
            reasons.append("invalid_value")
        elif isinstance(value, (int, float)):
            # Fail closed: a quote containing no numbers supports no numeric value.
            if not _extraction_number_supported(float(value), numbers, unit_text):
                reasons.append("invented_value_not_in_quote")
            elif (
                low is not None
                and high is not None
                and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (low, high, value))
                and not (float(low) - 1e-12 <= float(value) <= float(high) + 1e-12)
            ):
                reasons.append("value_outside_range")
        elif isinstance(value, str) and quote and value.casefold() not in quote.casefold():
            reasons.append("invented_value_not_in_quote")
        key = _extraction_fact_key(row, evidence_id=evidence_id, metric=metric, date_text=date_text, scope=scope, basis=basis)
        signature = _extraction_fact_signature(row, value)
        if not reasons and key in seen:
            reasons.append("duplicate_fact" if seen[key] == signature else "contradictory_fact")
        if reasons:
            rejections.append({"evidence_id": evidence_id or None, "metric": str(metric) if metric else None, "reasons": reasons, "resolution_kind": "insufficient_evidence"})
            continue
        seen[key] = signature
        accepted = {**row, "text": row.get("text") or quote, "quote": quote, "actual_vs_guidance": basis}
        if bound is not None:
            accepted["bound"] = bound
        valid.append(accepted)
    return valid, rejections


def make_validated_extraction_adapter(*, extract=None, evidence_source=None, state_keys: tuple[str, ...] = (), projector=None, allow_registry_citations: bool = False) -> Adapter:
    """Bounded AI-extraction adapter: model proposes facts, trusted code projects updates (WP5).

    ``extract(gap, state, evidence, budget)`` is the **model-controlled** callback: it may
    return only candidate facts under ``candidate_facts``/``facts``/``evidence`` plus
    honest usage accounting (``requests``/``cost_eur`` — a rejected extraction may still
    have cost). Any ``state_updates`` or ``resolved`` keys it returns are ignored and
    recorded in provenance: citing a valid evidence id can never let an invented
    downstream numeric value ride along with a verified fact. Downstream writes come
    solely from the **trusted** injected ``projector(facts, state, gap) -> dict``
    (deterministic caller code operating on the verified PIT facts), confined to the
    declared ``state_keys`` allowlist, with every cited evidence id required to be a
    verified fact id; resolution then follows from loop recomputation over the updated
    state, never from a model flag. Without a projector no update is ever applied.
    ``allow_registry_citations`` (opt-in, default off) additionally permits projector
    citations of pre-existing PIT registry evidence ids — for projectors that preserve
    deterministic rows citing already-acquired evidence alongside the new verified
    facts; ids outside the registry are still rejected wholesale. An ``extract``
    callback that cannot spend (depth/budget/support gates) may signal a typed
    ``limitation_kind`` (e.g. ``budget_deferred``) which is preserved when no fact
    validates instead of collapsing to ``insufficient_evidence``.
    Candidates are validated fail-closed with :func:`validate_extraction_rows` against
    the PIT-filtered ``evidence_source`` registry (an empty registry rejects
    everything). With no ``extract`` callback it refuses explicitly as
    ``deferred_no_route`` at zero spend.
    """
    if extract is None:
        return make_refusal_adapter("extraction_deferred:no_injected_callback", limitation_kind="deferred_no_callback")

    def _adapter(gap: ResearchGap, state: dict, budget: dict) -> dict:
        registry, source_rejected = _pit_filter_evidence(_evidence_source_rows(evidence_source, state), budget.get("as_of"))
        try:
            raw = extract(gap, state, registry, budget)
        except Exception as exc:  # pylint: disable=broad-except
            return _adapter_error(f"extraction_callback_failed:{type(exc).__name__}", "source_unavailable")
        if not isinstance(raw, dict):
            return _adapter_error(f"extraction_callback_returned_{type(raw).__name__}", "source_unavailable")
        candidates = raw.get("candidate_facts") or raw.get("facts") or raw.get("evidence") or []
        valid, rejections = validate_extraction_rows(candidates, registry_rows=registry, as_of=budget.get("as_of"))
        requests = _as_int(raw.get("requests"))
        cost_eur = _as_float(raw.get("cost_eur"))
        provenance = {
            "source": "validated_extraction",
            "stage": gap.stage,
            "route": gap.action,
            "validated_count": len(valid),
            "rejected_count": len(rejections),
            "rejections": rejections,
            "pit_rejected_count": source_rejected,
            "as_of": str(budget.get("as_of") or ""),
        }
        if isinstance(raw.get("provenance"), dict):
            provenance = {**raw["provenance"], **provenance}
        base: dict = {"requests": requests, "cost_eur": cost_eur, "provenance": provenance}
        if "document_bytes" in raw:
            base["document_bytes"] = _as_int(raw.get("document_bytes"))
        if not valid:
            # Fail closed (any candidate set, including none): without a verified
            # PIT fact there is no downstream update and no resolution signal.
            gated_kind = str(raw.get("limitation_kind") or "")
            kind = gated_kind if gated_kind in GAP_RESOLUTION_KINDS or gated_kind in {"provider_restriction", "source_unavailable"} else "insufficient_evidence"
            return {**base, "error": f"{kind}:extraction_rejected", "limitation_kind": kind, "evidence": []}
        # Model-controlled writes/resolution flags are ignored entirely: `extract`
        # may only propose facts. Updates come solely from the trusted projector.
        ignored_keys = sorted(key for key in ("state_updates", "resolved") if key in raw)
        if ignored_keys:
            provenance["ignored_model_controlled_keys"] = ignored_keys
        updates: dict = {}
        update_rejections: list[str] = []
        undeclared_keys: list[str] = []
        if projector is None:
            provenance["updates_source"] = "none"
        else:
            provenance["updates_source"] = "trusted_projector"
            try:
                projected = projector([dict(fact) for fact in valid], state, gap)
            except Exception as exc:  # pylint: disable=broad-except
                projected = None
                provenance["projector_failed"] = f"{type(exc).__name__}: {exc}"
            if projected is not None and not isinstance(projected, dict):
                update_rejections.append("projector_returned_non_dict")
                projected = None
            if isinstance(projected, dict) and projected:
                declared = set(state_keys)
                undeclared_keys = sorted(set(projected) - declared)
                verified_ids = {str(fact.get("evidence_id")) for fact in valid if fact.get("evidence_id")}
                if allow_registry_citations:
                    verified_ids |= {str(row.get("evidence_id")) for row in registry if row.get("evidence_id")}
                cited_ids = _cited_evidence_ids(projected)
                foreign_cited = sorted(cited_ids - verified_ids)
                if undeclared_keys:
                    update_rejections.append("undeclared_state_keys:" + ",".join(undeclared_keys))
                if not cited_ids:
                    update_rejections.append("updates_without_verified_fact_citations")
                if foreign_cited:
                    update_rejections.append("updates_cite_unverified_evidence:" + ",".join(foreign_cited))
                if not update_rejections:
                    updates = projected
        if update_rejections:
            provenance["rejected_state_updates"] = update_rejections
            provenance["undeclared_state_keys"] = undeclared_keys
        evidence_rows = [dict(fact) for fact in valid]
        result: dict = {**base, "evidence": evidence_rows}
        if updates:
            result["state_updates"] = updates
        # Deliberately no "resolved" key: resolution follows from loop
        # recomputation over projector-applied state, never a model flag.
        for signal_key in ("limitation_kind", "suggested_next_source", "corroborated", "unresolved_contradiction"):
            if signal_key in raw:
                result[signal_key] = raw[signal_key]
        return result

    return _adapter


def make_guidance_extraction_adapter(
    *,
    extract=None,
    evidence_source=None,
    subject_id=None,
    currency=None,
    depth: str = "standard",
    allowed_depths: tuple[str, ...] = ("standard", "deep"),
    target_metrics=None,
    financial_package=None,
    build_guidance=None,
    max_facts: int = 4,
    as_of=None,
) -> Adapter:
    """Bounded AI guidance extraction after deterministic misses (ai_optimization.md §3.2).

    ``extract(gap, state, evidence, budget)`` is the model-controlled callback; it
    receives only the narrow support envelope of acquired subject-owned primary
    records. The wrapper (``bounded_guidance_extraction``) spends nothing unless the
    depth allows it, budget remains, primary support exists and deterministic
    guidance does not already cover ``target_metrics``; candidate facts are then
    independently verified (exact quote, fiscal period, scope, currency/unit,
    GAAP-vs-adjusted, actual-vs-outlook) before the validated-extraction gate
    re-checks them. The trusted projector merges verified facts through
    ``build_structured_guidance`` (the existing ledger validator): deterministic
    rows are preserved, evidenced revisions append with the original retained,
    and conflicts are recorded without overwriting. Updates are confined to
    ``guidance`` + ``guidance_extraction`` (raw verified commitments, comparator
    only — never forecast adoption). With no ``extract`` callback it refuses
    explicitly as ``deferred_no_callback`` at zero spend.
    """
    if extract is None:
        return make_refusal_adapter("guidance_extraction_deferred:no_injected_callback", limitation_kind="deferred_no_callback")
    from .bounded_guidance_extraction import make_guidance_extraction_callback, project_guidance_facts

    wrapped_extract = make_guidance_extraction_callback(
        extract,
        subject_id=subject_id,
        depth=depth,
        allowed_depths=allowed_depths,
        target_metrics=target_metrics,
        max_facts=max_facts,
    )
    seen_budget: dict[str, object] = {}

    def _extract(gap, state, evidence, budget):
        if isinstance(budget, dict) and budget.get("as_of"):
            seen_budget["as_of"] = budget.get("as_of")
        return wrapped_extract(gap, state, evidence, budget)

    def _projector(facts, state, gap):
        return project_guidance_facts(
            facts,
            state,
            gap,
            registry_rows=_evidence_source_rows(evidence_source, state),
            as_of=as_of or seen_budget.get("as_of"),
            currency=currency,
            financial_package=financial_package,
            build_guidance=build_guidance,
            subject_id=subject_id,
        )

    return make_validated_extraction_adapter(
        extract=_extract,
        evidence_source=evidence_source,
        state_keys=("guidance", "guidance_extraction"),
        projector=_projector,
        allow_registry_citations=True,
    )


def make_operating_driver_extraction_adapter(
    *,
    extract=None,
    evidence_source=None,
    subject_id=None,
    depth: str = "standard",
    allowed_depths=("standard", "deep"),
    target_kinds=None,
    classification=None,
    segment_financials=None,
    max_facts: int = 4,
    as_of=None,
) -> Adapter:
    """Bounded AI operating-KPI extraction after deterministic misses (§3.2).

    Same gating/verification as :func:`make_guidance_extraction_adapter`; the
    trusted projector merges verified facts through
    ``operating_drivers.merge_extracted_driver_facts`` (the existing candidate
    validator over exact quotes), preserving deterministic rows and stamping new
    rows comparator-only. Updates are confined to ``operating_drivers`` +
    ``operating_driver_extraction`` (verified facts + new driver rows).
    """
    if extract is None:
        return make_refusal_adapter("operating_driver_extraction_deferred:no_injected_callback", limitation_kind="deferred_no_callback")
    from .bounded_guidance_extraction import make_operating_driver_extraction_callback, project_operating_driver_facts

    wrapped_extract = make_operating_driver_extraction_callback(
        extract,
        subject_id=subject_id,
        depth=depth,
        allowed_depths=allowed_depths,
        target_kinds=target_kinds,
        max_facts=max_facts,
    )
    seen_budget: dict[str, object] = {}

    def _extract(gap, state, evidence, budget):
        if isinstance(budget, dict) and budget.get("as_of"):
            seen_budget["as_of"] = budget.get("as_of")
        return wrapped_extract(gap, state, evidence, budget)

    def _projector(facts, state, gap):
        registry_rows = _evidence_source_rows(evidence_source, state)
        return project_operating_driver_facts(
            facts,
            state,
            gap,
            classification=classification,
            segment_financials=segment_financials,
            evidence_by_id={str(row.get("evidence_id")): row for row in registry_rows if row.get("evidence_id")},
            registry_rows=registry_rows,
            as_of=as_of or seen_budget.get("as_of"),
            subject_id=subject_id,
        )

    return make_validated_extraction_adapter(
        extract=_extract,
        evidence_source=evidence_source,
        state_keys=("operating_drivers", "operating_driver_extraction"),
        projector=_projector,
        allow_registry_citations=True,
    )


def make_peers_adapter(*, rediscover=None, evidence_source=None) -> Adapter:
    """Peers adapter: optional re-discovery variant callback.

    ``rediscover(gap, state, evidence, budget)`` returns a ``peers`` payload (or
    adapter-shaped dict). Without a callback the adapter refuses explicitly.
    """
    if rediscover is None:
        return make_refusal_adapter("peer_rediscovery_deferred:no_injected_callback", limitation_kind="deferred_no_callback")

    return make_extraction_adapter(callback=rediscover, evidence_source=evidence_source, state_keys=("peers",))


def _state_news_events(state: dict) -> tuple[list[dict], dict]:
    news = state.get("news") if isinstance(state.get("news"), dict) else {}
    events = news.get("events") or news.get("items") or []
    if not events and isinstance(state.get("corroboration"), dict):
        corroboration = state["corroboration"]
        events = corroboration.get("events") or corroboration.get("leads") or corroboration.get("items") or []
    return [event for event in events if isinstance(event, dict)], news


def make_news_verification_adapter(*, verify=None, executor=None, catalog=None, max_events: int = 3) -> Adapter:
    """Corroboration/news adapter: verify discovery leads via primary evidence.

    ``verify`` defaults to ``news.acquire_news_verification`` (kwargs ``event``,
    ``executor``, ``catalog``, ``as_of``, ``remaining_budget``). Verified events are
    the only ones promoted into ``state["news"]["items"]``; discovery headlines stay
    in ``events`` as audit-only leads and are never promoted to facts. Returned
    evidence rows carry ``numeric_use_allowed=False`` provenance. A conflicting
    verification signals ``unresolved_contradiction`` instead of resolving.
    """

    def _adapter(gap: ResearchGap, state: dict, budget: dict) -> dict:
        as_of = budget.get("as_of")
        events, old_news = _state_news_events(state)
        if not events:
            return _adapter_error("source_unavailable:no_discovery_events_to_verify", "source_unavailable")
        verify_fn = verify
        if verify_fn is None:
            if executor is None or catalog is None:
                return {
                    "error": "provider_restriction:news_verification_executor_not_injected",
                    "provider_restricted": True,
                    "requests": 0,
                    "cost_eur": 0.0,
                }
            from .news import acquire_news_verification

            verify_fn = acquire_news_verification
        remaining_http = int(budget.get("remaining_http_requests") or 0)
        cap = max(0, min(int(max_events), remaining_http)) if remaining_http else 0
        if cap == 0:
            return _adapter_error("budget_exhausted:no_http_requests_for_news_verification", "source_unavailable")
        updated: list[dict] = []
        evidence_rows: list[dict] = []
        seen_evidence_ids: set[str] = set()
        requests_total = 0
        corroborated = False
        contradiction = False
        verified_items: list[dict] = []
        for event in events[:cap]:
            try:
                outcome = verify_fn(event=event, executor=executor, catalog=catalog, as_of=as_of, remaining_budget=budget)
            except Exception as exc:  # pylint: disable=broad-except
                outcome = {"error": f"{type(exc).__name__}: {exc}", "requests": 1}
            if not isinstance(outcome, dict):
                outcome = {"error": f"news_verification_returned_{type(outcome).__name__}", "requests": 1}
            requests_total += max(0, _as_int(outcome.get("requests"), 1))
            updated_event = outcome.get("event") or outcome.get("updated_event") or event
            if not isinstance(updated_event, dict):
                updated_event = event
            verdict = str(outcome.get("verdict") or updated_event.get("verdict") or "")
            if verdict in {"verified_event", "single_source"}:
                corroborated = True
                verified_items.append(updated_event)
            if updated_event.get("conflict") is True or verdict == "conflicting":
                contradiction = True
            updated.append(updated_event)
            for row in outcome.get("evidence") or []:
                if isinstance(row, dict) and row.get("evidence_id") and row["evidence_id"] not in seen_evidence_ids:
                    seen_evidence_ids.add(str(row["evidence_id"]))
                    evidence_rows.append(row)
            for source in updated_event.get("sources") or []:
                if not isinstance(source, dict) or not source.get("accessible") or not source.get("independent"):
                    continue
                digest_source = str(source.get("url") or "") + str(updated_event.get("event_key") or "")
                evidence_id = str(source.get("evidence_id") or "") or f"NEWSVERIFY_{hashlib.sha256(digest_source.encode()).hexdigest()[:12]}"
                if evidence_id in seen_evidence_ids:
                    continue
                seen_evidence_ids.add(evidence_id)
                publisher = str(source.get("publisher") or "accessible source")
                evidence_rows.append(
                    {
                        "evidence_id": evidence_id,
                        "company_id": updated_event.get("company_id") or state.get("company_id"),
                        "kind": "news_verification",
                        "provider": str(source.get("provider") or "news verification"),
                        "publisher": publisher,
                        "source_url": source.get("url"),
                        "url": source.get("url"),
                        "available_at": source.get("published"),
                        "published_at": source.get("published"),
                        "text": (
                            f"Accessible independent source {publisher} corroborates news event "
                            f"{updated_event.get('event_key') or 'unknown'} with verdict {verdict or 'verified'}. "
                            "Discovery headline text is not promoted to a quantitative fact."
                        ),
                        "metadata": {"numeric_use_allowed": False, "verdict": verdict or None, "independent": True, "event_key": updated_event.get("event_key")},
                    }
                )
        evidence_rows, rejected = _pit_filter_evidence(evidence_rows, as_of)
        remaining_events = events[cap:]
        new_news = {**old_news, "events": [*updated, *remaining_events], "items": verified_items}
        state_updates: dict = {"news": new_news}
        if gap.stage == "corroboration":
            independent_keys = {
                (str(src.get("publisher") or "").lower(), str(src.get("url") or ""))
                for event in verified_items
                for src in (event.get("sources") or [])
                if isinstance(src, dict) and src.get("accessible") and src.get("independent")
            }
            state_updates["corroboration"] = {
                **(state.get("corroboration") if isinstance(state.get("corroboration"), dict) else {}),
                "independent_sources": len(independent_keys),
                "evidence_ids": sorted(seen_evidence_ids),
                "events": [*updated, *remaining_events],
            }
        result: dict = {
            "evidence": evidence_rows,
            "requests": requests_total,
            "cost_eur": 0.0,
            "resolved": corroborated and not contradiction,
            "state_updates": state_updates,
            "provenance": {"source": "news_verification", "verified_events": len(verified_items), "pit_rejected_count": rejected},
        }
        if contradiction:
            result["unresolved_contradiction"] = True
            result["limitation_kind"] = "unresolved_contradiction"
        elif corroborated:
            result["corroborated"] = True
        return result

    return _adapter


__all__ = [
    "ACTIVE_STATUSES",
    "CORE_MATERIAL_STAGES",
    "DEFAULT_MATERIALITY_PRIOR",
    "GAP_RESOLUTION_KINDS",
    "GAP_STATUSES",
    "STAGE_MATERIALITY_PRIORS",
    "STOPPING_REASONS",
    "SUGGESTED_NEXT_SOURCES",
    "TERMINAL_STATUSES",
    "VOI_FORMULA_VERSION",
    "ResearchGap",
    "ResearchPolicy",
    "collect_research_gaps",
    "make_dependencies_adapter",
    "make_deterministic_dependencies_callback",
    "make_extraction_adapter",
    "make_geopolitical_adapter",
    "make_guidance_adapter",
    "make_guidance_extraction_adapter",
    "make_news_verification_adapter",
    "make_operating_driver_extraction_adapter",
    "make_operating_drivers_adapter",
    "make_peers_adapter",
    "make_refusal_adapter",
    "make_segment_adapter",
    "make_validated_extraction_adapter",
    "research_policy_for_depth",
    "run_research_loop",
    "score_research_gap",
    "validate_extraction_rows",
]
