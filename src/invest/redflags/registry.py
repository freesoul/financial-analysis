"""Milestone 7.2E-A — versioned, configurable rule registry.

A :class:`RuleDefinition` describes a rule's identity, applicability, required inputs,
thresholds, historical window, industry adjustments and evidence requirements. Rules are
pure functions of a :class:`CompanyContext`; the registry resolves which rules apply to a
given industry and dispatches evaluation. Thresholds are data, not hard-coded, so a rule
version can be audited and changed without editing logic.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, too-many-boolean-expressions, invalid-name, redefined-outer-name, chained-comparison, unused-argument, line-too-long

from __future__ import annotations

from .models import RuleDefinition

REGISTRY_VERSION = "1"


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
    from .rules_industry import register_industry_rules

    registry = RuleRegistry()
    register_accounting_rules(registry)
    register_governance_rules(registry)
    register_capital_rules(registry)
    register_business_rules(registry)
    register_industry_rules(registry)
    return registry
