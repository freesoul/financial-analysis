"""Milestone 7.6 — daily investment intelligence and portfolio monitoring.

The briefing layer coordinates and presents existing research, portfolio, risk, event and
macro capabilities. It does not implement a parallel financial-analysis engine: every
number and decision is reused from an existing production service and carries its
provenance, evidence basis and eligibility gates.

Public entry point: :func:`invest.briefing.orchestrator.run_briefing`.
"""

from __future__ import annotations
