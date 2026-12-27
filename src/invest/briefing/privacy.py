"""Public-text privacy redaction helpers for the daily briefing.

Keeps account/position identifiers and sensitive balance-like amounts out of
public renderings while preserving ordinary public company/market evidence.
"""

from __future__ import annotations

import re

PUBLIC_SENSITIVE_TEXT_PATTERNS = (
    re.compile(r"\b(?:ibkr|etoro|manual|generic)_[A-Za-z0-9_-]+", re.IGNORECASE),
    re.compile(r"\bU\d{6,12}\b"),
    re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b"),
    re.compile(r"\b[A-Z]{2,6}[-_]?\d{5,12}\b"),
    re.compile(r"\b(?:account|acct|iban|login|username|user)\b\s*[:=#]?\s*([A-Za-z0-9._@-]{4,})", re.IGNORECASE),
    re.compile(
        r"\b(balance|amount|cash|equity|nav|loss|gain|profit|proceeds|deposit|withdrawal|holding|position|worth)\b"
        r"([^.\n]{0,32}?)"
        r"((?:(?:USD|EUR|GBP|CHF|CAD|AUD|JPY|€|\$)\s*\d[\d,]*(?:\.\d{1,2})?)"
        r"|(?:\d[\d,]*\.\d{2}(?:\s*(?:USD|EUR|GBP|CHF|CAD|AUD|JPY|€|\$))?)"
        r"|(?:\d{1,3}(?:,\d{3})+(?:\.\d{2})?\s*(?:USD|EUR|GBP|CHF|CAD|AUD|JPY|€|\$)))",
        re.IGNORECASE,
    ),
)


def redact_identifiers(value):
    """Recursively replace private identifiers and sensitive amounts in report strings."""
    id_patterns = PUBLIC_SENSITIVE_TEXT_PATTERNS[:5]
    amount_pattern = PUBLIC_SENSITIVE_TEXT_PATTERNS[5]

    def scrub_string(text: str) -> str:
        result = text
        for pattern in id_patterns:
            if pattern.groups:
                result = pattern.sub(lambda match: match.group(0).replace(match.group(1), "[redacted-id]"), result)
                continue
            result = pattern.sub("[redacted-id]", result)
        result = amount_pattern.sub(lambda match: f"{match.group(1)}{match.group(2)}[redacted-amount]", result)
        return result.replace(",]", "]")

    def scrub(item):
        if isinstance(item, dict):
            return {key: scrub(val) for key, val in item.items()}
        if isinstance(item, list):
            return [scrub(val) for val in item]
        if isinstance(item, str):
            return scrub_string(item)
        return item

    return scrub(value)


__all__ = ["PUBLIC_SENSITIVE_TEXT_PATTERNS", "redact_identifiers"]
