"""7.2E-C3/WP5 tests: finding lifecycle (active vs resolved-historical vs recurrence)."""
# pylint: disable=missing-class-docstring, missing-function-docstring, import-outside-toplevel, unused-argument

import unittest

from invest.redflags.context import CompanyContext
from invest.redflags.models import Severity, Status
from invest.redflags.rules_accounting import material_weakness, restatement


def _ctx(restatements=None, weaknesses=None, as_of="2026-12-24", filings_complete=True):
    return CompanyContext(issuer_id="X", as_of=as_of, governance={"internal_control_weaknesses": weaknesses or []}, extra={"restatements": restatements or [], "filings_complete": filings_complete})


class RestatementLifecycleTests(unittest.TestCase):
    def test_recent_unremediated_is_critical(self):
        r = restatement(_ctx(restatements=[{"filed": "2026-12-09", "material": True, "summary": "before should no longer be relied upon"}]), {})
        self.assertEqual(r.status, Status.CRITICAL)
        self.assertEqual(r.calculations["lifecycle_state"], "active")

    def test_old_and_remediated_is_historical_warning(self):
        r = restatement(_ctx(restatements=[{"filed": "2006-11-06", "material": True, "summary": "options restatement", "remediated": True}]), {})
        self.assertEqual(r.status, Status.WARNING)
        self.assertEqual(r.severity, Severity.MEDIUM)
        self.assertEqual(r.calculations["lifecycle_state"], "resolved_historical")

    def test_old_but_not_marked_remediated_still_downgraded_if_beyond_window(self):
        # A single ~20y-old event with no recurrence is not an active critical restriction.
        r = restatement(_ctx(restatements=[{"filed": "2006-11-06", "material": True, "summary": "historical", "corrective_filing": "amendment filed 2006-11-29"}]), {})
        self.assertEqual(r.status, Status.WARNING)

    def test_recurrence_of_open_event_is_critical(self):
        events = [
            {"filed": "2020-01-01", "material": True, "summary": "a", "remediated": True},
            {"filed": "2026-06-01", "material": True, "summary": "b"},  # recent, open
        ]
        r = restatement(_ctx(restatements=events), {})
        self.assertEqual(r.status, Status.CRITICAL)

    def test_recent_remediated_within_window_is_serious_not_blocking(self):
        r = restatement(_ctx(restatements=[{"filed": "2025-06-01", "material": True, "summary": "recent corrected", "remediated": True}]), {})
        self.assertEqual(r.status, Status.SERIOUS)


class MaterialWeaknessLifecycleTests(unittest.TestCase):
    def test_recent_weakness_is_serious(self):
        r = material_weakness(_ctx(weaknesses=[{"filed": "2026-10-25", "summary": "we identified material weaknesses in internal control"}]), {})
        self.assertEqual(r.status, Status.SERIOUS)
        self.assertEqual(r.calculations["lifecycle_state"], "active")

    def test_old_remediated_weakness_is_historical_warning(self):
        r = material_weakness(_ctx(weaknesses=[{"filed": "2010-01-01", "summary": "material weakness now remediated", "remediated": True}]), {})
        self.assertEqual(r.status, Status.WARNING)
        self.assertEqual(r.calculations["lifecycle_state"], "resolved_historical")


if __name__ == "__main__":
    unittest.main()
