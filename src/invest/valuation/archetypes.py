"""Canonical archetype resolution shared by the orchestrator and valuation engine.

Free-text archetypes from classification (e.g. "regional bank", "diversified
insurance company", "euro-area regulated utility") must resolve to the SAME
canonical valuation family in both layers. A single resolver here prevents the
orchestrator (which sets ``require_specialized``) and the engine (which routes)
from disagreeing — a disagreement previously caused specialized issuers to fall
through silently to an operating DCF.
"""

from __future__ import annotations

# Canonical family -> tokens. A free-text archetype maps to a family when it
# contains any of these tokens (word-boundary-ish via simple token split). This
# is a controlled vocabulary (class 4 provider technical mapping), not an
# economic judgement about a specific company.
FAMILY_TOKENS = {
    "bank": ("bank", "banks", "banking", "lender", "depository"),
    "reit": ("reit", "reits"),
    "insurer": ("insurer", "insurers", "insurance", "reinsurance", "underwriting"),
    "commodity": ("commodity", "commodities", "upstream", "mining", "miner", "extraction", "e&p"),
    "utility": ("utility", "utilities", "regulated"),
    "operating": ("operating",),
}

# Families that use a dedicated specialized valuation template and therefore must
# NOT silently fall through to the operating DCF.
SPECIALIZED_FAMILIES = frozenset({"bank", "reit", "insurer", "commodity", "utility"})


def canonical_family(archetype: str | None) -> str:
    """Return the canonical valuation family for a free-text archetype.

    Returns ``"operating"`` when no specialized family token matches.
    """
    text = str(archetype or "").lower()
    tokens = {t for t in text.replace("-", " ").replace("/", " ").replace(",", " ").split() if t}
    # Multi-word phrases that a single-token check would miss.
    if "real estate investment trust" in text:
        return "reit"
    # Order matters: specific families before any bare "regulated" fallback so that
    # e.g. "regulated regional bank" resolves to bank, not utility.
    for family in ("bank", "insurer", "reit", "commodity"):
        if tokens & set(FAMILY_TOKENS[family]):
            return family
    # "regulated" without another family implies a regulated utility.
    if "regulated" in tokens or (tokens & set(FAMILY_TOKENS["utility"])):
        return "utility"
    return "operating"


def is_specialized(archetype: str | None) -> bool:
    return canonical_family(archetype) in SPECIALIZED_FAMILIES


__all__ = ["FAMILY_TOKENS", "SPECIALIZED_FAMILIES", "canonical_family", "is_specialized"]
