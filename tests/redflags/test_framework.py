"""7.2E core framework tests: finding model, registry, engine invariants, store lifecycle."""
# pylint: disable=missing-class-docstring, missing-function-docstring, import-outside-toplevel, unused-argument, redefined-outer-name

import unittest

from invest.redflags import CompanyContext, build_default_registry, evaluate_all, evaluate_rule, summarise
from invest.redflags.engine import RuleResult
from invest.redflags.models import Confidence, Lifecycle, Materiality, Severity, Status
from invest.redflags.registry import RuleDefinition, RuleRegistry
from invest.redflags.store import append_snapshot, point_in_time


def _ctx(**kw):
    base = {"issuer_id": "ACME", "industry": "industrials", "facts": {}, "prior_facts": {}, "as_of": "2024-12-31", "period_end": "2024-12-31"}
    base.update(kw)
    return CompanyContext(**base)


class MissingEvidenceNeverClearTests(unittest.TestCase):
    def test_missing_required_inputs_is_unknown(self):
        rule = RuleDefinition("T_REQ", "1", "cat", "sub", "d", ("operating_cash_flow", "net_income"), {}, lambda c, t: RuleResult(status=Status.CLEAR))
        reg = RuleRegistry()
        reg.register(rule)
        f = evaluate_rule(rule, _ctx())
        self.assertEqual(f.status, Status.UNKNOWN)
        self.assertTrue(f.missing_inputs)

    def test_not_applicable_for_excluded_industry(self):
        rule = RuleDefinition("T_MODEL", "1", "cat", "sub", "d", (), {}, lambda c, t: RuleResult(status=Status.CLEAR), diagnostic_model=True, excluded_industries=frozenset({"bank"}))
        f = evaluate_rule(rule, _ctx(industry="bank"))
        self.assertEqual(f.status, Status.NOT_APPLICABLE)


class SeverityConfidenceMaterialitySeparateTests(unittest.TestCase):
    def test_axes_independent(self):
        rule = RuleDefinition("T", "1", "c", "s", "d", (), {}, lambda c, t: RuleResult(status=Status.SERIOUS, severity=Severity.HIGH, confidence=Confidence.LOW, materiality=Materiality.LOW))
        f = evaluate_rule(rule, _ctx())
        self.assertEqual(f.severity.value, "high")
        self.assertEqual(f.confidence.value, "low")
        self.assertEqual(f.materiality.value, "low")
        d = f.to_dict()
        self.assertEqual(d["severity"], "high")
        self.assertEqual(d["confidence"], "low")


class DefaultRegistryTests(unittest.TestCase):
    def test_reasonable_rule_count(self):
        reg = build_default_registry()
        self.assertGreaterEqual(len(reg), 15)
        ids = {r.rule_id for r in reg.all()}
        self.assertIn("ACC_CASH_CONVERSION", ids)
        self.assertIn("MODEL_BENEISH_M", ids)

    def test_findings_stable_and_deterministic(self):
        reg = build_default_registry()
        ctx = _ctx(
            facts={"revenue": 1000, "net_income": 50, "operating_cash_flow": 20, "total_assets": 800, "total_debt": 300, "equity": 400},
            prior_facts={"revenue": 900, "net_income": 60, "total_assets": 780},
        )
        a = evaluate_all(ctx, reg)
        b = evaluate_all(ctx, reg)
        self.assertEqual([f.finding_id for f in a], [f.finding_id for f in b])
        self.assertTrue(all(f.finding_id.startswith("RF-") for f in a))

    def test_unknown_not_flattened_to_clear_in_summary(self):
        ctx = _ctx()
        s = summarise(evaluate_all(ctx, build_default_registry()))
        self.assertGreater(s["unknown_count"], 0)
        self.assertEqual(s["by_status"].get("clear", 0) + s["unknown_count"] <= s["total"], True)


class LifecycleStoreTests(unittest.TestCase):
    def test_lifecycle_transitions(self):
        import tempfile
        from pathlib import Path

        rule = RuleDefinition(
            "T_CONV",
            "1",
            "c",
            "earnings_quality",
            "d",
            ("operating_cash_flow", "net_income"),
            {"min_ratio": 0.85, "critical_ratio": 0.6},
            lambda c, t: RuleResult(
                status=Status.SERIOUS if (c.fact("operating_cash_flow") / c.fact("net_income")) < 0.6 else Status.CLEAR,
                severity=Severity.HIGH if (c.fact("operating_cash_flow") / c.fact("net_income")) < 0.6 else Severity.NONE,
            ),
        )
        reg = RuleRegistry()
        reg.register(rule)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "rf.json"
            f1 = evaluate_rule(rule, _ctx(facts={"operating_cash_flow": 20, "net_income": 100}))
            r1 = append_snapshot(path, "ACME", "2024-06-30", [f1])
            self.assertEqual(r1["findings"][0].lifecycle, Lifecycle.NEW)
            # same problem next period -> persistent
            f2 = evaluate_rule(rule, _ctx(facts={"operating_cash_flow": 20, "net_income": 100}))
            r2 = append_snapshot(path, "ACME", "2024-09-30", [f2])
            self.assertEqual(r2["findings"][0].lifecycle, Lifecycle.PERSISTENT)
            # resolved next period
            f3 = evaluate_rule(rule, _ctx(facts={"operating_cash_flow": 95, "net_income": 100}))
            r3 = append_snapshot(path, "ACME", "2024-12-31", [f3])
            self.assertEqual(r3["findings"][0].lifecycle, Lifecycle.RESOLVED)

    def test_point_in_time_excludes_future(self):
        import tempfile
        from pathlib import Path

        rule = RuleDefinition("T", "1", "c", "s", "d", (), {}, lambda c, t: RuleResult(status=Status.WARNING, severity=Severity.MEDIUM))
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "rf.json"
            append_snapshot(path, "ACME", "2024-06-30", [evaluate_rule(rule, _ctx())])
            # query before availability returns nothing
            self.assertEqual(point_in_time(path, "ACME", "2024-01-01"), [])
            self.assertEqual(len(point_in_time(path, "ACME", "2024-12-31")), 1)


if __name__ == "__main__":
    unittest.main()
