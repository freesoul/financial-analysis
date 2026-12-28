"""Live opt-in must fail closed until shared pacing is available."""

import json
import multiprocessing
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from invest.brokers.errors import BrokerUnavailableError
from invest.brokers.http import BrokerHttpClient
from invest.brokers.security import EndpointAllowlist
from invest.brokers.storage import PrivateBrokerStore

HOST = "ndcdyn.interactivebrokers.com"
PATH = "/AccountManagement/FlexWebService/SendRequest"
URL = f"https://{HOST}{PATH}"


class Clock:
    """Deterministic monotonic clock for offline budget tests."""

    def __init__(self):
        self.value = 100.0
        self.sleeps = []

    def now(self):
        """Return the synthetic time."""
        return self.value

    def sleep(self, seconds):
        """Advance instead of blocking."""
        self.sleeps.append(seconds)
        self.value += seconds


def _spend_in_process(root):
    """Spend one budget unit from a separate process."""
    store = PrivateBrokerStore(root)
    with store.budget_lease("etoro", "synthetic-user-key", clock=lambda: 100.0, boot_id="test-boot"):
        pass


class BrokerLiveDisabledTests(unittest.TestCase):
    """No live call or transport invocation is permitted, even with opt-in."""

    def test_live_without_store_is_rejected(self):
        class Transport:
            """Unexpected invocation is a security failure."""

            def request(self, *_args):
                """Reject attempts to invoke this synthetic transport."""
                raise AssertionError("live request reached transport")

        allowlist = EndpointAllowlist({"GET": [PATH]}, host=HOST, query={PATH: {"t", "q", "v"}})
        # A live request that bypasses the shared budget ledger must not proceed.
        with patch.object(socket.socket, "connect", side_effect=AssertionError("network forbidden")):
            client = BrokerHttpClient(Transport())
            with self.assertRaises(BrokerUnavailableError):
                client.request("GET", URL, allowlist=allowlist, params={"t": "test", "q": "123", "v": "3"}, live=True)

    def test_flex_date_windows_are_checked_offline(self):
        """Only documented and internally consistent date options pass."""

        class Transport:
            """Synthetic response only."""

            def request(self, *_args):
                """Return a synthetic result."""
                return 200, {}, b"ok"

        allowlist = EndpointAllowlist({"GET": [PATH]}, host=HOST, query={PATH: {"t", "q", "v", "fd", "td", "p"}})
        client = BrokerHttpClient(Transport())
        for values in ({"p": "365"}, {"fd": "20260101", "td": "20261231"}):
            self.assertEqual(client.request("GET", URL, params=values, allowlist=allowlist).status, 200)
        for values in (
            {"p": "366"},
            {"p": "0"},
            {"fd": "20260101"},
            {"fd": "20261231", "td": "20260101"},
            {"fd": "20260101", "td": "20280101"},
            {"fd": "20260230", "td": "20260301"},
            {"p": "1", "fd": "20260101", "td": "20260102"},
        ):
            with self.subTest(values=values), self.assertRaises(PermissionError):
                client.request("GET", URL, params=values, allowlist=allowlist)


class BudgetLedgerTests(unittest.TestCase):
    """Exercise the shared private ledger without accessing a broker."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "private"
        self.store = PrivateBrokerStore(self.root)
        self.clock = Clock()

    def lease(self, provider="ibkr_flex", credential="synthetic-token"):
        """Create a deterministic budget lease."""
        return self.store.budget_lease(provider, credential, clock=self.clock.now, sleep=self.clock.sleep, boot_id="test-boot")

    def test_flex_rolling_limits_and_shared_store(self):
        """Both endpoint types and separate store objects share a token budget."""
        for _ in range(10):
            with self.lease():
                pass
        other = PrivateBrokerStore(self.root)
        with other.budget_lease("ibkr_flex", "synthetic-token", clock=self.clock.now, sleep=self.clock.sleep, boot_id="test-boot"):
            pass
        self.assertEqual(self.clock.value, 160.0)
        self.assertEqual(self.clock.sleeps, [1.0] * 9 + [51.0])
        files = list((self.root / "budgets").iterdir())
        self.assertFalse(any("synthetic" in str(path) for path in files))
        for path in files:
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertNotIn("synthetic-token", path.read_text(encoding="utf-8"))

    def test_cooldown_persists_and_exceptions_spend_budget(self):
        """A failed attempt and server cooldown both survive a new store."""
        with self.assertRaises(RuntimeError), self.lease() as lease:
            lease.set_cooldown(7)
            raise RuntimeError("synthetic")
        with self.lease():
            pass
        self.assertEqual(self.clock.sleeps, [7.0])

    def test_etoro_uses_conservative_shared_limit(self):
        """All eToro endpoint pools share a conservative budget per user key."""
        for _ in range(21):
            with self.lease("etoro", "synthetic-user-key"):
                pass
        self.assertEqual(self.clock.sleeps, [60.0])

    def test_boot_change_waits_conservatively_for_cooldown(self):
        """A reboot cannot erase an outstanding Retry-After embargo."""
        with self.lease() as lease:
            lease.set_cooldown(100)
        self.clock.value = 10
        with self.store.budget_lease("ibkr_flex", "synthetic-token", clock=self.clock.now, sleep=self.clock.sleep, boot_id="next-boot"):
            pass
        self.assertEqual(self.clock.value, 86400)

    def test_normal_request_does_not_persist_a_zero_cooldown(self):
        """A no-cooldown request must not make the next boot sleep a full day."""
        with self.lease():
            pass
        ledger = next((self.root / "budgets").glob("*.json"))
        state = json.loads(ledger.read_text(encoding="utf-8"))
        self.assertEqual(state["cooldown_until"], 0.0)
        # Legacy ledgers stored cooldown_until == last event even with no cooldown.
        state["boot"] = "old-boot"
        state["cooldown_until"] = state["events"][-1]
        ledger.write_text(json.dumps(state), encoding="utf-8")
        self.clock.value = 10
        with self.store.budget_lease("ibkr_flex", "synthetic-token", clock=self.clock.now, sleep=self.clock.sleep, boot_id="next-boot"):
            pass
        self.assertEqual(self.clock.value, 60.0)

    def test_budget_locks_are_isolated_per_provider_credential(self):
        """One provider waiting on its ledger must not block another broker."""
        with self.lease("ibkr_flex", "synthetic-token"):
            pass
        with self.lease("etoro", "synthetic-user-key"):
            pass
        locks = sorted((self.root / "budgets").glob("*.lock"))
        self.assertEqual(len(locks), 2)

    def test_gateway_boot_change_waits_only_short_boot_window(self):
        """The local Gateway uses short cooldowns and must not sleep a day after reboot."""
        with self.lease("ibkr_gateway", "local-gateway") as lease:
            lease.set_cooldown(5)
        self.clock.value = 10
        with self.store.budget_lease("ibkr_gateway", "local-gateway", clock=self.clock.now, sleep=self.clock.sleep, boot_id="next-boot"):
            pass
        self.assertEqual(self.clock.value, 60.0)

    def test_budget_symlinks_are_rejected(self):
        """Neither lock nor ledger may redirect outside the private store."""
        with self.lease():
            pass
        budgets = self.root / "budgets"
        ledger = next(budgets.glob("*.json"))
        target = self.root / "outside"
        target.write_text("untouched", encoding="utf-8")
        ledger.unlink()
        ledger.symlink_to(target)
        with self.assertRaises(OSError), self.lease():
            pass
        self.assertEqual(target.read_text(encoding="utf-8"), "untouched")
        ledger.unlink()
        lock = ledger.with_suffix(".lock")
        lock.unlink()
        lock.symlink_to(target)
        with self.assertRaises(OSError), self.lease():
            pass
        self.assertEqual(target.read_text(encoding="utf-8"), "untouched")

    def test_processes_share_same_key_ledger(self):
        """Concurrent processes cannot lose each other's reservations."""
        ctx = multiprocessing.get_context("fork")
        processes = [ctx.Process(target=_spend_in_process, args=(self.root,)) for _ in range(5)]
        for process in processes:
            process.start()
        for process in processes:
            process.join(10)
            self.assertEqual(process.exitcode, 0)
        state_file = next((self.root / "budgets").glob("*.json"))
        self.assertEqual(len(json.loads(state_file.read_text(encoding="utf-8"))["events"]), 5)
