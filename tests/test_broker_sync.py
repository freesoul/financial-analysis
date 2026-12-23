"""Synthetic offline tests for transactional broker snapshot acceptance."""

import copy
import hashlib
import unittest

from invest.brokers.base import Acquisition, batch
from invest.brokers.sync import sync_acquisition
from invest.portfolio.accounting import new_portfolio

RAW = b"synthetic statement"
DIGEST = hashlib.sha256(RAW).hexdigest()


def make_batch(account="private-account", *, broker="ibkr", day="2026-02-01", import_id="batch-1", raw=RAW):
    """Construct a complete synthetic snapshot."""
    result = batch(broker, account, "USD", day, "end_of_day")
    result.update(
        complete=True,
        import_id=import_id,
        source_sha256=hashlib.sha256(raw).hexdigest(),
        fetched_at="2026-02-02T10:00:00+00:00",
        imported_at="2026-02-02T11:00:00+00:00",
    )
    result["lots"] = [{"account_id": account, "lot_id": "lot", "quantity": 2}]
    return result


def acquire(*batches, raw=RAW):
    """Attach matching synthetic evidence to batches."""
    return Acquisition(batches=list(batches), evidence=[("private-file", raw, "application/xml")])


class BrokerSyncTests(unittest.TestCase):
    """Account ownership and completeness protect active holdings."""

    def test_merge_idempotent_private_and_preserves_input(self):
        portfolio = new_portfolio("USD")
        portfolio["accounts"]["manual"] = {"account_id": "manual", "broker": "manual"}
        portfolio["lots"].append({"account_id": "manual", "lot_id": "manual", "quantity": 4})
        imported = make_batch()
        acquisition = acquire(imported)
        before, before_import = copy.deepcopy(portfolio), copy.deepcopy(imported)
        result = sync_acquisition(portfolio, acquisition)
        self.assertEqual(result.status, {"accepted": 1, "rejected": 0, "duplicates": 0, "stale": 0})
        self.assertEqual(portfolio, before)
        self.assertEqual(imported, before_import)
        self.assertEqual(result.portfolio["lots"][0], before["lots"][0])
        self.assertEqual(len(result.portfolio["snapshots"]), 1)
        self.assertNotIn("private-account", repr(result))
        self.assertNotIn("private-file", repr(result))
        again = sync_acquisition(result.portfolio, acquisition)
        self.assertEqual(again.status["duplicates"], 1)
        self.assertEqual(again.portfolio, result.portfolio)
        other_id = copy.deepcopy(imported)
        other_id["import_id"] = "batch-again"
        self.assertEqual(sync_acquisition(result.portfolio, acquire(other_id)).status["duplicates"], 1)

    def test_incomplete_or_unproven_empty_cannot_sell(self):
        portfolio = sync_acquisition(new_portfolio(), acquire(make_batch())).portfolio
        for change in (lambda b: b.update(complete=False), lambda b: b.update(lots=[]), lambda b: b.pop("cash_positions")):
            with self.subTest(change=change):
                incoming = make_batch(day="2026-03-01", import_id="next", raw=b"next")
                change(incoming)
                outcome = sync_acquisition(portfolio, acquire(incoming, raw=b"next"))
                self.assertEqual(outcome.status["rejected"], 1)
                self.assertEqual(outcome.portfolio, portfolio)
        empty = make_batch(day="2026-03-01", import_id="empty", raw=b"empty")
        empty.update(lots=[], valid_empty=True)
        outcome = sync_acquisition(portfolio, acquire(empty, raw=b"empty"))
        self.assertEqual(outcome.status["accepted"], 1)
        self.assertEqual(outcome.portfolio["lots"], [])

    def test_scoping_provenance_and_dates_fail_closed(self):
        mutations = [
            lambda b: b["accounts"].update({"other": {"account_id": "other", "broker": "ibkr"}}),
            lambda b: b["lots"][0].update(account_id="other"),
            lambda b: b["transactions"].append({"transaction_id": "x"}),
            lambda b: b.update(source_sha256="0" * 64),
            lambda b: b.update(statement_date="2026-02-30"),
            lambda b: b.update(statement_date_source="import_date"),
            lambda b: b.update(fetched_at="2026-02-02T10:00:00"),
            lambda b: b.update(imported_at="2026-02-02"),
            lambda b: b.update(import_mode="transactions"),
            lambda b: b.update(complete=1),
            lambda b: b["accounts"]["private-account"].update(broker="manual"),
            lambda b: b["corporate_actions"].append({"account_id": "private-account"}),
        ]
        for mutate in mutations:
            with self.subTest(mutation=mutate):
                incoming = make_batch()
                mutate(incoming)
                result = sync_acquisition(new_portfolio(), acquire(incoming))
                self.assertEqual(result.status["rejected"], 1)
                self.assertFalse(result.portfolio["snapshots"])

    def test_rejects_foreign_or_manual_ownership_and_identity_collision(self):
        for owner in ("manual", "etoro", None):
            with self.subTest(owner=owner):
                portfolio = new_portfolio()
                if owner:
                    portfolio["accounts"]["private-account"] = {"account_id": "private-account", "broker": owner}
                portfolio["lots"].append({"account_id": "private-account", "lot_id": "old"})
                result = sync_acquisition(portfolio, acquire(make_batch()))
                self.assertEqual(result.status["rejected"], 1)
                self.assertEqual(result.portfolio, portfolio)
        portfolio = new_portfolio()
        portfolio["instruments"]["shared"] = {"name": "manual instrument"}
        incoming = make_batch()
        incoming["instruments"]["shared"] = {"name": "foreign instrument"}
        result = sync_acquisition(portfolio, acquire(incoming))
        self.assertEqual(result.status["rejected"], 1)
        self.assertEqual(result.portfolio, portfolio)

    def test_older_snapshot_history_does_not_replace_active(self):
        current = make_batch(day="2026-03-01")
        portfolio = sync_acquisition(new_portfolio(), acquire(current)).portfolio
        older = make_batch(day="2026-01-01", import_id="old", raw=b"old")
        older["lots"][0]["quantity"] = 8
        result = sync_acquisition(portfolio, acquire(older, raw=b"old"))
        self.assertEqual(result.status["stale"], 1)
        self.assertEqual(result.portfolio["lots"], portfolio["lots"])
        self.assertEqual(len(result.portfolio["snapshots"]), 2)

    def test_account_atomicity_and_other_account_independence(self):
        first = make_batch(import_id="a")
        bad = make_batch(import_id="b")
        bad["complete"] = False
        independent = make_batch("independent", broker="etoro", import_id="c")
        result = sync_acquisition(new_portfolio(), acquire(first, bad, independent))
        self.assertEqual(result.status["rejected"], 2)
        self.assertEqual(result.status["accepted"], 1)
        self.assertEqual([row["account_id"] for row in result.portfolio["lots"]], ["independent"])
        self.assertNotIn("private-account", str(result.status))

    def test_unavailable_pending_orders_do_not_erase_existing_orders(self):
        portfolio = sync_acquisition(new_portfolio(), acquire(make_batch())).portfolio
        order = {"account_id": "private-account", "order_id": "existing", "status": "pending"}
        portfolio["pending_orders"].append(order)
        incoming = make_batch(day="2026-03-01", import_id="next", raw=b"next")
        incoming["pending_orders_complete"] = False
        result = sync_acquisition(portfolio, acquire(incoming, raw=b"next"))
        self.assertEqual(result.status["rejected"], 1)
        self.assertEqual(result.portfolio, portfolio)
        incoming["pending_orders"] = [order]
        self.assertEqual(sync_acquisition(new_portfolio(), acquire(incoming, raw=b"next")).status["rejected"], 1)

    def test_late_merge_failure_rolls_back_fx_and_snapshot(self):
        first = make_batch(import_id="a")
        second = make_batch(import_id="b", raw=b"second")
        second["fx_rates"] = {"GBP": "not-a-number"}
        acquisition = acquire(first)
        acquisition.batches.append(second)
        acquisition.evidence.append(("other", b"second", "text/plain"))
        portfolio = new_portfolio()
        result = sync_acquisition(portfolio, acquisition)
        self.assertEqual(result.status["rejected"], 2)
        self.assertEqual(result.portfolio, portfolio)


if __name__ == "__main__":
    unittest.main()
