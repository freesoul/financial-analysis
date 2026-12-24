"""Versioned valuation template framework: eligibility, inputs, refusal conditions and results."""

# pylint: disable=line-too-long,duplicate-code

from __future__ import annotations

import copy
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from ..errors import ModelValidationError, ValidationError

LIBRARY_VERSION = "valuation-templates-v1"


@dataclass(frozen=True)
class TemplateSpec:
    """Economic and validation contract for one versioned valuation template."""

    template_id: str
    version: str
    name: str
    family: str
    status: str  # production | experimental | awaiting_data
    economic_applicability: tuple[str, ...]
    required_inputs: tuple[str, ...]
    optional_inputs: tuple[str, ...] = ()
    source_quality_requirements: tuple[str, ...] = ()
    financial_equations: tuple[str, ...] = ()
    assumption_requirements: tuple[str, ...] = ()
    validation_rules: tuple[str, ...] = ()
    scenario_behavior: str = ""
    sensitivity_analysis: str = ""
    refusal_conditions: tuple[str, ...] = ()
    incompatible_issuer_examples: tuple[str, ...] = ()
    test_fixture_reference: str = ""
    units_currency_rules: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        """Return a serializable template contract."""
        return {
            "template_id": self.template_id,
            "version": self.version,
            "name": self.name,
            "family": self.family,
            "status": self.status,
            "economic_applicability": list(self.economic_applicability),
            "required_inputs": list(self.required_inputs),
            "optional_inputs": list(self.optional_inputs),
            "source_quality_requirements": list(self.source_quality_requirements),
            "financial_equations": list(self.financial_equations),
            "assumption_requirements": list(self.assumption_requirements),
            "validation_rules": list(self.validation_rules),
            "scenario_behavior": self.scenario_behavior,
            "sensitivity_analysis": self.sensitivity_analysis,
            "refusal_conditions": list(self.refusal_conditions),
            "incompatible_issuer_examples": list(self.incompatible_issuer_examples),
            "test_fixture_reference": self.test_fixture_reference,
            "units_currency_rules": list(self.units_currency_rules),
        }


@dataclass
class TemplateResult:
    """Standardized output of a valuation template."""

    template_id: str
    template_version: str
    status: str
    currency: str
    unit: str
    as_of: str
    scenario: str = "base"
    applicable: bool = True
    refusal_reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    inputs_used: dict = field(default_factory=dict)
    assumptions: list[dict] = field(default_factory=list)
    calculations: dict = field(default_factory=dict)
    outputs: dict = field(default_factory=dict)
    checks: list[dict] = field(default_factory=list)
    evidence_ids: list[str] = field(default_factory=list)
    confidence: str = "medium"
    uncertainty: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        """Return a JSON-serializable result."""
        return {
            "template_id": self.template_id,
            "template_version": self.template_version,
            "status": self.status,
            "currency": self.currency,
            "unit": self.unit,
            "as_of": self.as_of,
            "scenario": self.scenario,
            "applicable": self.applicable,
            "refusal_reasons": list(self.refusal_reasons),
            "warnings": list(self.warnings),
            "inputs_used": copy.deepcopy(self.inputs_used),
            "assumptions": copy.deepcopy(self.assumptions),
            "calculations": copy.deepcopy(self.calculations),
            "outputs": copy.deepcopy(self.outputs),
            "checks": list(self.checks),
            "evidence_ids": list(self.evidence_ids),
            "confidence": self.confidence,
            "uncertainty": copy.deepcopy(self.uncertainty),
        }


@dataclass
class RegisteredTemplate:
    """Template contract plus deterministic calculator."""

    spec: TemplateSpec
    calculator: Callable[[dict], dict]


class TemplateRegistry:
    """Registry and selector for versioned valuation templates."""

    def __init__(self) -> None:
        """Initialize an empty template registry."""
        self._templates: dict[str, RegisteredTemplate] = {}

    def register(self, spec: TemplateSpec, calculator: Callable[[dict], dict]) -> None:
        """Register one versioned template; duplicate ids are rejected."""
        if spec.template_id in self._templates:
            raise ValidationError(f"duplicate valuation template: {spec.template_id}")
        self._templates[spec.template_id] = RegisteredTemplate(spec=spec, calculator=calculator)

    def get(self, template_id: str) -> RegisteredTemplate:
        """Return a registered template or raise."""
        if template_id not in self._templates:
            raise ValidationError(f"unknown valuation template: {template_id}")
        return self._templates[template_id]

    def specs(self, *, family: str | None = None, status: str | None = None) -> list[dict]:
        """List template contracts sorted by id."""
        rows = []
        for template in self._templates.values():
            if family and template.spec.family != family:
                continue
            if status and template.spec.status != status:
                continue
            rows.append(template.spec.to_dict())
        return rows

    def select(self, profile: dict, *, available_inputs: set[str] | None = None) -> dict:
        """Select applicable methods from a business/evidence profile and explicitly reject unsuitable ones."""
        template_id = profile.get("template_id") if isinstance(profile, dict) else None
        archetype = str(profile.get("archetype") or "").lower() if isinstance(profile, dict) else ""
        provided = set(available_inputs) if available_inputs is not None else set(profile.get("available_inputs", []) if isinstance(profile, dict) else [])
        applicable = []
        rejected = []
        for template in self._templates.values():
            spec = template.spec
            reasons = []
            if template_id and template_id != spec.template_id:
                reasons.append("not_requested")
            # Allow explicitly requested template override but record mismatch,
            # using the SAME compatibility predicate as assess() so the two APIs can
            # never disagree about whether an archetype is compatible.
            if archetype and not template_id and self._compatibility(spec, archetype, None):
                reasons.append(f"business_archetype_mismatch:{archetype}")
            missing = [name for name in spec.required_inputs if name not in provided]
            if missing:
                reasons.append("missing_required_inputs:" + ",".join(missing))
            if reasons:
                rejected.append({"template_id": spec.template_id, "version": spec.version, "status": spec.status, "reasons": reasons})
            else:
                applicable.append({"template_id": spec.template_id, "version": spec.version, "status": spec.status})
        return {"library_version": LIBRARY_VERSION, "applicable": applicable, "rejected": rejected}

    @staticmethod
    def _compatibility(spec: TemplateSpec, archetype: str, template_label: str | None) -> list[str]:
        """Return business-compatibility problems for an archetype/label.

        Matches on semantic equivalence (a stated label is compatible if it is a
        token-wise match), NOT naive substring containment, so a label like
        "not a bank" or "bankruptcy-adjacent" does not spuriously match "bank".
        """
        from .archetypes import canonical_family

        reasons = []
        declared = {item.lower() for item in spec.economic_applicability}
        labels = [x for x in (archetype, (template_label or "")) if x]
        if not labels:
            return reasons
        # Generic tokens that must never on their own establish compatibility.
        stop = {"company", "business", "the", "and", "for", "with", "based", "operating"}
        declared_tokens = {tok for item in declared for tok in re.split(r"[\s\-/,]+", item) if len(tok) > 2 and tok not in stop}
        for label in labels:
            low = label.lower()
            # Negation ("not a bank") must never match.
            if "not " in low or "non-" in low:
                reasons.append(f"business_incompatible:{label}")
                break
            family = canonical_family(label)
            # A canonical family (bank/reit/insurer/commodity/utility) is compatible
            # only when a declared applicability item names that family directly, not
            # when the family keyword merely appears inside a longer *conditional*
            # phrase (e.g. "commodity producer with normalized terminal cash flow"
            # belongs to the operating DCF, not the commodity template).
            if family in {"bank", "reit", "insurer", "commodity", "utility"}:

                def _names_family(item: str, family: str = family) -> bool:
                    item_tokens = [tok for tok in re.split(r"[\s\-/,]+", item) if tok]
                    if not item_tokens:
                        return False
                    # Direct family naming: a short applicability phrase (<=2 tokens)
                    # that names the family (token or substring, covering "reinsurance"
                    # for insurer). Long conditional phrases belong to other templates.
                    if len(item_tokens) > 2:
                        return False
                    return family in item_tokens or family in item

                if not any(_names_family(item) for item in declared):
                    reasons.append(f"business_incompatible:{label}")
                    break
                continue
            tokens = {tok for tok in re.split(r"[\s\-/,]+", low) if len(tok) > 2 and tok not in stop}
            if not tokens:
                # Nothing but generic words: compatible ONLY if the label appears
                # verbatim in a declared applicability phrase.
                if not any(low and low in item for item in declared):
                    reasons.append(f"business_incompatible:{label}")
                    break
                continue
            if not (tokens & declared_tokens):
                reasons.append(f"business_incompatible:{label}")
                break
        return reasons

    def assess(self, profile: dict, *, available_inputs: set[str] | None = None, requested: list[dict] | None = None) -> dict:
        """Independently validate template eligibility with explicit applicability contracts.

        Distinguishes *available* (compatible and all inputs present), *missing_inputs*
        (compatible but inputs absent - a candidate for the acquisition loop), and
        *incompatible*/*not_production_ready*. An explicitly requested template is
        validated for compatibility but never bypasses the input requirement.
        """
        archetype = str(profile.get("archetype") or "")
        label = str(profile.get("classification", {}).get("archetype") or "") if isinstance(profile.get("classification"), dict) else ""
        provided = set(available_inputs) if available_inputs is not None else set(profile.get("available_inputs", []))
        requested_rank = {str(item.get("template_id")): idx for idx, item in enumerate(requested or [])}
        available, missing_inputs, incompatible, not_ready = [], [], [], []
        for template in self._templates.values():
            spec = template.spec
            entry = {"template_id": spec.template_id, "version": spec.version, "status": spec.status}
            compat = self._compatibility(spec, archetype, label)
            if compat:
                incompatible.append({**entry, "reasons": compat})
                continue
            if spec.status != "production":
                not_ready.append({**entry, "reasons": [f"status:{spec.status}"]})
                continue
            missing = [name for name in spec.required_inputs if name not in provided]
            if missing:
                missing_inputs.append({**entry, "missing": missing})
            else:
                available.append({**entry, "requested_rank": requested_rank.get(spec.template_id)})
        available.sort(key=lambda e: (e["requested_rank"] is None, e["requested_rank"] if e["requested_rank"] is not None else 0, e["template_id"]))
        return {
            "library_version": LIBRARY_VERSION,
            "available": available,
            "missing_inputs": missing_inputs,
            "incompatible": incompatible,
            "not_production_ready": not_ready,
            "selected": available[0]["template_id"] if available else None,
        }

    def run(self, template_id: str, payload: dict) -> dict:
        """Run a template, enforcing required inputs and returning a refusal result on validation failure."""
        template = self.get(template_id)
        spec = template.spec
        provided = payload.get("available_inputs", set(payload.get("inputs", {}).keys()) if isinstance(payload.get("inputs"), dict) else set())
        missing = [name for name in spec.required_inputs if name not in provided]
        base = {
            "template_id": spec.template_id,
            "template_version": spec.version,
            "currency": payload.get("currency", ""),
            "unit": payload.get("unit", ""),
            "as_of": str(payload.get("as_of", "")),
            "scenario": payload.get("scenario", "base"),
        }
        if missing:
            return TemplateResult(
                **base,
                status=spec.status,
                applicable=False,
                refusal_reasons=["missing_required_inputs:" + ",".join(missing)],
            ).to_dict()
        try:
            calculated = template.calculator(payload)
        except (ModelValidationError, ValidationError, ValueError, ZeroDivisionError, KeyError, TypeError) as exc:
            return TemplateResult(
                **base,
                status=spec.status,
                applicable=False,
                refusal_reasons=[f"validation_refusal:{type(exc).__name__}: {exc}"],
            ).to_dict()
        if "calculations" in calculated or "outputs" in calculated or "checks" in calculated:
            calculations = calculated.get("calculations", calculated if "calculations" not in calculated else {})
            outputs = calculated.get("outputs", {})
        else:
            calculations = dict(calculated.items())
            outputs = {
                key: calculated[key]
                for key in ("enterprise_value", "equity_value", "value_per_share", "implied_value", "implied_value_median", "implied_range", "selected_multiple", "implied_parameter")
                if key in calculated
            }
        if not calculations and calculated:
            calculations = calculated
        result = TemplateResult(
            **base,
            status=spec.status,
            applicable=calculated.get("applicable", True),
            refusal_reasons=list(calculated.get("refusal_reasons", [])),
            warnings=list(calculated.get("warnings", [])),
            inputs_used=calculated.get("inputs_used", payload.get("inputs", {})),
            assumptions=list(calculated.get("assumptions", payload.get("assumptions", []))),
            calculations=calculations,
            outputs=outputs,
            checks=list(calculated.get("checks", [])),
            evidence_ids=list(calculated.get("evidence_ids", payload.get("evidence_ids", []))),
            confidence=str(calculated.get("confidence", "medium")),
            uncertainty=calculated.get("uncertainty", {}),
        )
        return result.to_dict()
