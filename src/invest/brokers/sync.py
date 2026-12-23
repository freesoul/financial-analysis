"""Offline, fail-closed acceptance of private account snapshots.

Snapshot selection follows accounting's effective statement date, not the time
at which information became available. No I/O is performed here.
"""

from __future__ import annotations

import copy
import hashlib
import re
from dataclasses import dataclass
from datetime import date, datetime

from ..portfolio.accounting import merge_import
from .base import Acquisition

_ACTIVE = ("lots", "cash_positions", "pending_orders", "broker_totals")
_ROWS = (*_ACTIVE, "transactions", "corporate_actions", "lookthrough_holdings", "historical_balances")
_REGISTRIES = ("issuers", "instruments", "listings")


@dataclass(repr=False)
class SyncResult:
    """The portfolio is private; only the aggregate status is safe to report."""

    portfolio: dict
    status: dict[str, int]

    def __repr__(self) -> str:
        return f"SyncResult(status={self.status!r}, portfolio=<private>)"


def _aware(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parsed = datetime.fromisoformat(value)
        return parsed.utcoffset() is not None
    except ValueError:
        return False


def _statement_date(value: object) -> bool:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return False
    try:
        date.fromisoformat(value)
        return True
    except ValueError:
        return False


def _account(batch: dict) -> str | None:
    accounts = batch.get("accounts")
    if not isinstance(accounts, dict) or len(accounts) != 1:
        return None
    account = next(iter(accounts))
    return account if isinstance(account, str) and account.strip() and account == account.strip() else None


def _valid_batch(batch: dict, account: str, digests: set[str]) -> bool:  # pylint: disable=too-many-return-statements
    broker = batch.get("broker")
    owner = batch["accounts"][account]
    if not isinstance(broker, str) or broker not in {"ibkr", "etoro"} or not isinstance(owner, dict):
        return False
    if owner.get("account_id") != account or owner.get("broker") != broker:
        return False
    if batch.get("complete") is not True or batch.get("import_mode") != "snapshot":
        return False
    if not _statement_date(batch.get("statement_date")) or batch.get("statement_date_source") not in (None, "content", "explicit"):
        return False
    if not _aware(batch.get("fetched_at")) or not _aware(batch.get("imported_at")):
        return False
    digest, import_id = batch.get("source_sha256"), batch.get("import_id")
    if not isinstance(digest, str) or digest not in digests or not isinstance(import_id, str) or not import_id.strip():
        return False
    for key in _ROWS:
        rows = batch.get(key, [])
        if not isinstance(rows, list) or any(not isinstance(row, dict) or row.get("account_id") != account for row in rows):
            return False
    if any(key not in batch for key in _ACTIVE):
        return False
    # Some read-only sources cannot query orders. They must not claim to have
    # imported any, and the ownership check below protects previously known ones.
    if batch.get("pending_orders_complete") is False and batch["pending_orders"]:
        return False
    if not any(batch[key] for key in ("lots", "cash_positions", "pending_orders")) and batch.get("valid_empty") is not True:
        return False
    # Accounting applies actions by instrument across accounts, not by account.
    if batch.get("corporate_actions"):
        return False
    return all(isinstance(batch.get(key, {}), dict) for key in _REGISTRIES)


def _enriches(old: dict, new: dict) -> bool:
    """True when `new` only adds/refines fields of `old` (same id), never contradicts it."""
    if not isinstance(old, dict) or not isinstance(new, dict):
        return False
    for key, value in old.items():
        if value in (None, "", [], {}) and key != "account_id":
            continue
        if key not in new:
            return False
        if new[key] != value:
            return False
    return True


def _ownership_safe(portfolio: dict, batch: dict, account: str) -> bool:  # pylint: disable=too-many-return-statements
    broker = batch["broker"]
    if batch.get("pending_orders_complete") is False and any(row.get("account_id") == account for row in portfolio.get("pending_orders", [])):
        return False
    existing = portfolio.get("accounts", {}).get(account)
    if existing is not None and (not isinstance(existing, dict) or existing.get("broker") != broker or existing.get("account_id") != account):
        return False
    for key in _ACTIVE:
        for row in portfolio.get(key, []):
            if row.get("account_id") == account and (existing is None or row.get("broker", broker) != broker or row.get("external_asset") or row.get("manual")):
                return False
    for snapshot in portfolio.get("snapshots", []):
        if snapshot.get("account_id") == account and (existing is None or snapshot.get("broker") != broker):
            return False
    # merge_import enriches existing registry objects. Never mutate another
    # owner's identity implicitly, even when the keys happen to collide.
    for key in _REGISTRIES:
        for ident, row in batch.get(key, {}).items():
            old = portfolio.get(key, {}).get(ident)
            if old is not None and old != row and not _enriches(old, row):
                return False
    for key, id_field in (("transactions", "transaction_id"), ("lookthrough_holdings", "lookthrough_id")):
        prior = {row.get(id_field): row for row in portfolio.get(key, []) if row.get(id_field) is not None}
        for row in batch.get(key, []):
            ident = row.get(id_field)
            if ident is None or (ident in prior and prior[ident].get("account_id") != account):
                return False
    return True


def _duplicate(portfolio: dict, batch: dict, account: str) -> str | None:
    for imported in portfolio.get("imports", []):
        same_id = imported.get("import_id") == batch["import_id"]
        same_evidence = imported.get("source_sha256") == batch["source_sha256"] and imported.get("broker") == batch["broker"]
        if not same_id and not same_evidence:
            continue
        matching = any(
            snapshot.get("import_id") == imported.get("import_id") and snapshot.get("account_id") == account and snapshot.get("statement_date") == batch["statement_date"]
            for snapshot in portfolio.get("snapshots", [])
        )
        if matching and same_evidence:
            return "duplicate"
        if same_id:
            return "conflict"
    return None


def sync_acquisition(portfolio: dict, acquisition: Acquisition) -> SyncResult:
    """Stage and merge complete account batches independently; never mutate inputs.

    Each evidence entry is (private name, bytes, content type). A batch's digest
    must match actual supplied evidence. Repeated evidence for the same account
    and effective date is idempotent. All batches for one account succeed or
    are rejected together; malformed batches without one account are rejected.
    """
    result = copy.deepcopy(portfolio)
    counts = {"accepted": 0, "rejected": 0, "duplicates": 0, "stale": 0}
    digests = {hashlib.sha256(item[1]).hexdigest() for item in acquisition.evidence if len(item) == 3 and isinstance(item[1], bytes)}
    groups: dict[str, list[dict]] = {}
    for batch in acquisition.batches:
        account = _account(batch) if isinstance(batch, dict) else None
        if account is None:
            counts["rejected"] += 1
        else:
            groups.setdefault(account, []).append(batch)
    for account, batches in groups.items():
        candidate = copy.deepcopy(result)
        accepted = duplicates = stale = 0
        try:
            for batch in batches:
                if not _valid_batch(batch, account, digests) or not _ownership_safe(candidate, batch, account):
                    raise ValueError("Invalid batch")
                duplicate = _duplicate(candidate, batch, account)
                if duplicate == "conflict":
                    raise ValueError("Conflicting import")
                if duplicate == "duplicate":
                    duplicates += 1
                    continue
                summary = merge_import(candidate, copy.deepcopy(batch))
                if not summary.get("imported"):
                    raise ValueError("Import rejected")
                accepted += 1
                stale += int(bool(summary.get("stale")))
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
            counts["rejected"] += len(batches)
            continue
        result = candidate
        counts["accepted"] += accepted
        counts["duplicates"] += duplicates
        counts["stale"] += stale
    return SyncResult(result, counts)
