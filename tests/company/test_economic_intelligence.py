"""7.2 audit 9: controlled economic-intelligence AI tests (offline, fake client)."""

import unittest

from invest.portfolio.economic_intelligence import economic_intelligence, sanitise_economic_payload


class _FakeAI:
    def __init__(self, answer=None, spent=0.0, budget=4.0):
        self.answer = answer or {"structural_observations": ["inflation sticky"], "contradictions": [], "confidence": "medium"}
        self.spent_eur = spent
        self.budget_eur = budget
        self.calls = 0
        self.last_user = None

    def chat_json(self, role, system, user, *, max_output_tokens=700, **kwargs):
        self.calls += 1
        self.last_user = user
        return self.answer


class EconomicIntelligenceTests(unittest.TestCase):
    def test_disabled_by_default_no_call_no_cost(self):
        ai = _FakeAI()
        result = economic_intelligence(ai, economic_facts={"inflation": 0.03}, enabled=False)
        self.assertEqual(result["status"], "disabled")
        self.assertEqual(ai.calls, 0)

    def test_private_keys_never_transmitted(self):
        payload = sanitise_economic_payload(
            {"inflation": 0.03, "account_id": "U123", "balance_eur": 99999, "nav": 150000, "quantity": 100, "cost_basis": 5000, "policy_rate": 0.0275},
            {"equities": 0.6, "cash": 0.1},
        )
        sent = str(payload)
        for secret in ("U123", "99999", "150000", "cost_basis"):
            self.assertNotIn(secret, sent)
        self.assertIn("inflation", payload["public_economic_facts"])
        self.assertIn("policy_rate", payload["public_economic_facts"])

    def test_enabled_returns_interpretation_and_sends_only_public(self):
        ai = _FakeAI()
        result = economic_intelligence(ai, economic_facts={"inflation": 0.03, "balance_eur": 12345}, asset_class_weights={"equities": 0.6}, enabled=True)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(ai.calls, 1)
        self.assertNotIn("12345", ai.last_user)
        self.assertTrue(result["no_numbers_changed"])
        self.assertTrue(result["redaction"]["private_never_transmitted"])
        self.assertIn("balance_eur", result["redaction"]["dropped_keys"])

    def test_budget_exhaustion_labelled(self):
        from invest.company.ai import BudgetExceededError

        class _BudgetAI(_FakeAI):
            def chat_json(self, *a, **k):
                raise BudgetExceededError("cap")

        result = economic_intelligence(_BudgetAI(), economic_facts={"inflation": 0.03}, enabled=True)
        self.assertEqual(result["status"], "budget_exhausted")

    def test_weights_must_be_percentages(self):
        payload = sanitise_economic_payload({}, {"equities": 0.6, "cash": 5000})
        self.assertIn("equities", payload["asset_class_weights_pct"])
        self.assertNotIn("cash", payload["asset_class_weights_pct"])  # 5000 is not a percentage


if __name__ == "__main__":
    unittest.main()
