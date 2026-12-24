"""Milestone 7.2E-A — versioned, configurable rule registry.

A :class:`RuleDefinition` describes a rule's identity, applicability, required inputs,
thresholds, historical window, industry adjustments and evidence requirements. Rules are
pure functions of a :class:`CompanyContext`; the registry resolves which rules apply to a
given industry and dispatches evaluation. Thresholds are data, not hard-coded, so a rule
version can be audited and changed without editing logic.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

REGISTRY_VERSION = "1"


@dataclass(frozen=True)
class RuleDefinition:
    """Metadata + evaluator for one red-flag rule."""

    rule_id: str
    version: str
    category: str
    subcategory: str
    description: str
    required_inputs: tuple[str, ...]
    thresholds: dict
    evaluator: Callable
    applicable_industries: frozenset | None = None  # None = all; else set of industry tags
    excluded_industries: frozenset = frozenset()
    history_window: int | None = None
    industry_adjustments: dict = field(default_factory=dict)
    evidence_requirement: str = "one_or_more_required_inputs"
    diagnostic_model: bool = False  # True for Beneish/Altman/Piotroski/etc.

    def applies_to(self, industry: str | None) -> bool:
        tag = (industry or "").strip().lower()
        if self.applicable_industries is not None and tag not in self.applicable_industries:
            return False
        return tag not in self.excluded_industries

    def adjusted_thresholds(self, industry: str | None) -> dict:
        tag = (industry or "").strip().lower()
        adjusted = dict(self.thresholds)
        adjusted.update(self.industry_adjustments.get(tag, {}))
        return adjusted


class RuleRegistry:
    """An ordered collection of rule definitions."""

    def __init__(self) -> None:
        self._rules: dict[str, RuleDefinition] = {}
        self._order: list[str] = []

    def register(self, rule: RuleDefinition) -> None:
        if rule.rule_id in self._rules:
            raise ValueError(f"duplicate rule id {rule.rule_id}")
        self._rules[rule.rule_id] = rule
        self._order.append(rule.rule_id)

    def get(self, rule_id: str) -> RuleDefinition | None:
        return self._rules.get(rule_id)

    def all(self) -> list[RuleDefinition]:
        return [self._rules[r] for r in self._order]

    def applicable(self, industry: str | None) -> list[RuleDefinition]:
        return [rule for rule in self.all() if rule.applies_to(industry)]

    def __len__(self) -> int:
        return len(self._rules)


def build_default_registry() -> RuleRegistry:
    """Assemble the full default registry (accounting, governance, capital allocation, ...).

    Imports are local to keep the module importable before the rule packs exist while
    packages are built incrementally.
    """
    from .rules_accounting import register_accounting_rules
    from .rules_business import register_business_rules
    from .rules_capital import register_capital_rules
    from .rules_governance import register_governance_rules

    registry = RuleRegistry()
    register_accounting_rules(registry)
    register_governance_rules(registry)
    register_capital_rules(registry)
    register_business_rules(registry)
    return registry
