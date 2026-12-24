"""Milestone 7.2E-A — the normalized evaluation context for red-flag rules.

Rules never touch raw provider payloads; they read a :class:`CompanyContext` that bundles
normalized, dated facts, computed metrics, industry tags, segments, governance records,
guidance history, capital-allocation history and dependency/condition summaries. Missing
values are represented by ``None`` (never silently zeroed), and helpers force rules to
distinguish "not present" from "present and fine" (missing evidence -> unknown, not clear).
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, too-many-boolean-expressions, invalid-name, redefined-outer-name, chained-comparison, unused-argument, line-too-long

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class CompanyContext:
    """Everything a rule needs, normalized and date-bounded."""

    issuer_id: str
    industry: str | None = None
    segments: list = field(default_factory=list)
    # facts: metric -> value for the current period; prior_facts: prior comparative year(s).
    facts: dict = field(default_factory=dict)
    prior_facts: dict = field(default_factory=dict)
    # history: metric -> ordered list of (period_end_iso, value) oldest->newest.
    history: dict = field(default_factory=dict)
    metrics: dict = field(default_factory=dict)
    peers: dict = field(default_factory=dict)  # metric -> peer distribution stats
    governance: dict = field(default_factory=dict)
    guidance: dict = field(default_factory=dict)
    capital: dict = field(default_factory=dict)
    dependencies: dict = field(default_factory=dict)
    conditions: dict = field(default_factory=dict)
    business: dict = field(default_factory=dict)
    evidence: dict = field(default_factory=dict)  # evidence_id -> EvidenceRef-like dict
    as_of: str | None = None
    period_end: str | None = None
    extra: dict = field(default_factory=dict)

    # --- accessors that make missing evidence explicit -----------------------------
    def fact(self, name: str):
        return self.facts.get(name)

    def prior(self, name: str):
        return self.prior_facts.get(name)

    def metric(self, name: str):
        return self.metrics.get(name)

    def series(self, name: str) -> list[tuple[str, float]]:
        return list(self.history.get(name) or [])

    def has_all(self, names) -> bool:
        return all(self.facts.get(n) is not None for n in names)

    def missing(self, names) -> list[str]:
        return [n for n in names if self.facts.get(n) is None and self.metrics.get(n) is None]

    def evidence_ids(self, *names) -> list[str]:
        ids = []
        for name in names:
            eid = (self.facts.get("_evidence_ids") or {}).get(name)
            if eid:
                ids.append(eid)
        return ids

    def peer_pct(self, metric_name: str) -> float | None:
        stat = self.peers.get(metric_name) or {}
        return stat.get("percentile")


# --- small numeric helpers shared by rule packs --------------------------------------


def safe_div(numerator, denominator, *, allow_zero_denominator=False):
    """Divide returning None on missing inputs (never fabricate a ratio)."""
    if numerator is None or denominator is None:
        return None
    if denominator == 0:
        return None if not allow_zero_denominator else 0.0
    return numerator / denominator


def pct_change(curr, prior):
    """Relative change; None when either side or the prior base is missing/zero."""
    if curr is None or prior is None or prior == 0:
        return None
    return (curr - prior) / abs(prior)


def cagr(first, last, years):
    if first is None or last is None or years is None or years <= 0 or first <= 0 or last <= 0:
        return None
    return (last / first) ** (1.0 / years) - 1.0


def mean(values):
    vals = [v for v in values if v is not None]
    return sum(vals) / len(vals) if vals else None
