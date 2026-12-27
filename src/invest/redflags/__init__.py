"""Milestone 7.2E — advanced red flags, management integrity and thesis monitoring.

Public entry points are exposed from submodules; this package intentionally avoids doing
work at import time. See ``docs/financial_methodology.md`` for the current severity, lifecycle and publication rules.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, too-many-boolean-expressions, invalid-name, redefined-outer-name, chained-comparison, unused-argument, line-too-long

from .context import CompanyContext
from .engine import RuleResult, evaluate_all, evaluate_rule, summarise
from .models import (
    ClaimCategory,
    Confidence,
    EligibilityEffect,
    Finding,
    Lifecycle,
    Materiality,
    Severity,
    Status,
)
from .registry import RuleDefinition, RuleRegistry, build_default_registry

__all__ = [
    "ClaimCategory",
    "CompanyContext",
    "Confidence",
    "EligibilityEffect",
    "Finding",
    "Lifecycle",
    "Materiality",
    "RuleDefinition",
    "RuleRegistry",
    "RuleResult",
    "Severity",
    "Status",
    "build_default_registry",
    "evaluate_all",
    "evaluate_rule",
    "summarise",
]
