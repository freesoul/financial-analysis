"""Conservative offline parsing of documented eToro portfolio responses.

No returned object is a certified accounting snapshot or proof of account access.
"""

import math
from dataclasses import dataclass, field


class EToroPayloadError(ValueError):
    """The response shape cannot safely be interpreted."""


@dataclass(repr=False)
class EToroPortfolio:
    """Private intermediate, deliberately not printable as a financial report."""

    positions: list[dict] = field(default_factory=list)
    mirrors: list[dict] = field(default_factory=list)
    orders: list[dict] = field(default_factory=list)
    available_trading_credit: float | int | None = None
    bonus_credit: float | int | None = None
    complete: bool = False
    limitations: list[str] = field(default_factory=list)

    def __repr__(self) -> str:
        return "<EToroPortfolio private>"


def _field(row: dict, *names):
    for name in names:
        if name in row:
            return row[name]
    return None


def _identifier(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _numeric(value) -> bool:
    return value is None or (isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value))


def _position(row: dict, mirror_id=None) -> dict:
    if not isinstance(row, dict):
        raise EToroPayloadError("Invalid eToro position object")
    position_id = _field(row, "positionID", "positionId")
    instrument_id = _field(row, "instrumentID", "instrumentId")
    if not _identifier(position_id) or not _identifier(instrument_id):
        raise EToroPayloadError("eToro position lacks identifiers")
    if any(not _numeric(row.get(name)) for name in ("units", "leverage", "amount", "initialAmountInDollars", "openRate", "totalFees", "totalExternalFees", "totalExternalTaxes")):
        raise EToroPayloadError("Invalid eToro position numeric field")
    if row.get("isBuy") is not None and not isinstance(row["isBuy"], bool):
        raise EToroPayloadError("Invalid eToro direction")
    if row.get("unrealizedPnL") is not None and not isinstance(row["unrealizedPnL"], dict):
        raise EToroPayloadError("Invalid eToro PnL details")
    settlement = _field(row, "settlementTypeID", "settlementTypeId")
    ownership = {0: "cfd", 1: "real_asset", 2: "swap", 3: "crypto_margin_trade", 4: "future_contract"}.get(settlement, "unknown") if type(settlement) is int else "unknown"  # pylint: disable=unidiomatic-typecheck
    direction = row.get("isBuy")
    return {
        "position_id": position_id,
        "instrument_id": instrument_id,
        "mirror_id": mirror_id if mirror_id is not None else _field(row, "mirrorID", "mirrorId"),
        "mirror_references": [mirror_id] if mirror_id is not None else [],
        "units": row.get("units"),
        "direction": "long" if direction is True else "short" if direction is False else "unknown",
        "leverage": row.get("leverage"),
        "settlement_type": settlement,
        "ownership": ownership,
        "allocated_amount_usd": row.get("amount"),
        "initial_amount_usd": row.get("initialAmountInDollars"),
        "open_rate": row.get("openRate"),
        "opened_at": row.get("openDateTime"),
        "unrealized_pnl": row.get("unrealizedPnL"),
        "total_fees_and_dividends_usd": row.get("totalFees"),
        "external_fees_usd": row.get("totalExternalFees"),
        "external_taxes_usd": row.get("totalExternalTaxes"),
        "partially_altered": row.get("isPartiallyAltered"),
    }


def parse_portfolio(payload: dict) -> EToroPortfolio:
    """Parse positions and mirror references without guessing NAV or availability.

    Duplicate position IDs across direct and mirrored views are not counted twice;
    conflicting duplicate records prevent even provisional interpretation.
    """
    if not isinstance(payload, dict) or not isinstance(payload.get("clientPortfolio"), dict):
        raise EToroPayloadError("Missing eToro clientPortfolio")
    source = payload["clientPortfolio"]
    positions, mirrors, orders = source.get("positions"), source.get("mirrors"), source.get("orders")
    if not all(isinstance(value, list) for value in (positions, mirrors, orders)):
        raise EToroPayloadError("Missing or invalid eToro portfolio sections")
    if any(not isinstance(order, dict) for order in orders) or not _numeric(source.get("credit")) or not _numeric(source.get("bonusCredit")):
        raise EToroPayloadError("Invalid eToro order or credit")
    result = EToroPortfolio(available_trading_credit=source.get("credit"), bonus_credit=source.get("bonusCredit"))
    seen = {}
    source_rows = {}
    seen_mirrors = {}

    def add(row, mirror_id=None):
        record = _position(row, mirror_id)
        key = str(record["position_id"])
        comparable = {key: value for key, value in row.items() if key not in {"mirrorID", "mirrorId"}}
        if key in seen:
            previous = seen[key]
            if source_rows[key] != comparable:
                raise EToroPayloadError("Conflicting duplicate eToro position")
            if mirror_id is not None and mirror_id not in previous["mirror_references"]:
                previous["mirror_references"].append(mirror_id)
            return
        seen[key] = record
        source_rows[key] = comparable
        result.positions.append(record)

    for position in positions:
        add(position)
    for mirror in mirrors:
        if not isinstance(mirror, dict) or not isinstance(mirror.get("positions"), list):
            raise EToroPayloadError("Invalid eToro mirror positions")
        mirror_id = _field(mirror, "mirrorID", "mirrorId")
        if not _identifier(mirror_id) or not _numeric(mirror.get("availableAmount")):
            raise EToroPayloadError("eToro mirror lacks identifier")
        if mirror_id in seen_mirrors:
            if seen_mirrors[mirror_id] != mirror:
                raise EToroPayloadError("Conflicting duplicate eToro mirror")
            continue
        seen_mirrors[mirror_id] = mirror
        result.mirrors.append({"mirror_id": mirror_id, "reserved_available_amount": mirror.get("availableAmount")})
        for position in mirror["positions"]:
            add(position, mirror_id)
    result.orders = list(orders)
    result.limitations.extend(
        [
            "credit is available trading balance, not independently verified total cash",
            "allocated amount includes collateral and is not current market value",
            "account equity and snapshot completeness require independent verification",
        ]
    )
    return result
