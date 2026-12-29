"""Canonical archetype resolution shared by the orchestrator and valuation engine.

Routing rule (WP3): a taxonomy-valid canonical business archetype wins over every
free-text description. ``profile["canonical_archetype"]`` (or the same field inside
``profile["classification"]`` / ``profile["business_model"]``) is mapped through the
business taxonomy's ``canonical_valuation_family`` table, so identical canonical
inputs dispatch identically regardless of how the issuer is described in prose
(e.g. a managed-care issuer described as a "health insurer" must NOT route to the
P&C insurer template, and a diversified issuer described as an insurer must NOT
route to a consolidated insurer/generic DCF). Free-text token matching
(:func:`canonical_family`) remains only as a fallback for profiles that carry no
canonical archetype, and managed-care / diversified phrases are recognised there
before the generic insurer tokens so the fallback cannot silently recreate the
description-dependent split either.
"""

from __future__ import annotations

from functools import lru_cache

# Canonical business archetypes are derived from the taxonomy data document
# below (``canonical_business_archetypes``); a profile value outside that set
# is not a canonical routing key and is ignored.
CANONICAL_BUSINESS_ARCHETYPES: frozenset = frozenset()

@lru_cache(maxsize=1)
def _taxonomy() -> dict:
    """Load the business taxonomy data document (single source for routing tables)."""
    try:
        from ..resources import data_json

        doc = data_json("analysis/business_classification_taxonomy.json")
        return doc if isinstance(doc, dict) else {}
    except Exception:  # data unavailable: routing degrades to free-text fallback
        return {}


CANONICAL_BUSINESS_ARCHETYPES = frozenset(str(v) for v in (_taxonomy().get("canonical_business_archetypes") or []) if isinstance(v, str))


@lru_cache(maxsize=1)
def _taxonomy_canonical_family() -> dict:
    """Canonical archetype -> valuation family from the taxonomy data table."""
    table = _taxonomy().get("canonical_valuation_family") or {}
    return {str(k): str(v) for k, v in table.items()} if isinstance(table, dict) else {}


def taxonomy_canonical_archetype(value: object) -> str | None:
    """Return the taxonomy canonical archetype for ``value``, or ``None`` if not canonical."""
    text = str(value or "").strip().lower().replace(" ", "_").replace("-", "_")
    return text if text in CANONICAL_BUSINESS_ARCHETYPES else None


def family_for_canonical(canonical: str | None) -> str | None:
    """Map a taxonomy canonical archetype to its valuation family (``None`` if not canonical)."""
    normalized = taxonomy_canonical_archetype(canonical)
    if normalized is None:
        return None
    return _taxonomy_canonical_family().get(normalized, "operating")


def profile_canonical_archetype(profile: dict | None) -> str | None:
    """Return the profile's taxonomy canonical archetype from any supported location."""
    if not isinstance(profile, dict):
        return None
    candidates = [profile.get("canonical_archetype"), profile.get("canonical_business_archetype")]
    for key in ("classification", "business_model"):
        nested = profile.get(key)
        if isinstance(nested, dict):
            candidates.append(nested.get("canonical_archetype"))
    for candidate in candidates:
        normalized = taxonomy_canonical_archetype(candidate)
        if normalized is not None:
            return normalized
    return None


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

@lru_cache(maxsize=1)
def _managed_care_phrases() -> tuple[str, ...]:
    """Managed-care phrases from the taxonomy patterns (free-text fallback only).

    Recognised BEFORE insurer tokens so "health insurer" cannot fall into the
    P&C insurer template when no canonical archetype is present (WP3). Phrases
    come from the taxonomy data (strong patterns + AI archetype patterns), not
    from a hardcoded copy in code.
    """
    taxonomy = _taxonomy()
    phrases: set[str] = set()
    strong = (taxonomy.get("strong_activity_patterns") or {}).get("managed care") or []
    phrases.update(str(p).lower() for p in strong if isinstance(p, str))
    for canonical_name, patterns in taxonomy.get("ai_archetype_patterns") or []:
        if canonical_name == "managed_care":
            phrases.update(str(p).lower() for p in patterns if isinstance(p, str))
    return tuple(sorted(phrases))


MANAGED_CARE_PHRASES = _managed_care_phrases()

# Diversified / mixed-holding phrases recognised before insurer tokens in the
# free-text fallback: a diversified issuer is valued from valued parts plus an
# explicit parent bridge, never from a consolidated insurer/generic template.
DIVERSIFIED_TOKENS = ("diversified", "conglomerate")
DIVERSIFIED_PHRASES = ("mixed holding",)

# Families that use a dedicated specialized valuation route and therefore must
# NOT silently fall through to the operating DCF.
SPECIALIZED_FAMILIES = frozenset({"bank", "reit", "insurer", "commodity", "utility", "managed_care", "mixed_holding"})


def canonical_family(archetype: str | None) -> str:
    """Return the canonical valuation family for a free-text archetype.

    Returns ``"operating"`` when no specialized family token matches. Managed-care
    and diversified phrases are checked before generic insurer tokens.
    """
    text = str(archetype or "").lower()
    tokens = {t for t in text.replace("-", " ").replace("/", " ").replace(",", " ").split() if t}
    # Multi-word phrases that a single-token check would miss.
    if "real estate investment trust" in text:
        return "reit"
    if any(phrase in text for phrase in MANAGED_CARE_PHRASES):
        return "managed_care"
    # Order matters: specific families before any bare "regulated" fallback so that
    # e.g. "regulated regional bank" resolves to bank, not utility.
    for family in ("bank", "insurer", "reit", "commodity"):
        if family == "insurer" and tokens & set(DIVERSIFIED_TOKENS):
            # "diversified insurer/conglomerate" describes a mixed holding whose
            # insurance operations are one part, not a pure insurer.
            return "mixed_holding"
        if tokens & set(FAMILY_TOKENS[family]):
            return family
    if tokens & set(DIVERSIFIED_TOKENS) or any(phrase in text for phrase in DIVERSIFIED_PHRASES):
        return "mixed_holding"
    # "regulated" without another family implies a regulated utility.
    if "regulated" in tokens or (tokens & set(FAMILY_TOKENS["utility"])):
        return "utility"
    return "operating"


def resolve_valuation_family(profile: dict | None) -> str:
    """Resolve the valuation family for a profile, canonical archetype first.

    A taxonomy-valid canonical archetype (top-level or nested) determines the
    family independently of ``archetype`` descriptions and ``archetype_tags``.
    Profiles without a canonical archetype fall back to free-text matching over
    the archetype description and tags, preserving legacy behaviour.
    """
    if isinstance(profile, dict):
        canonical = profile_canonical_archetype(profile)
        if canonical is not None:
            family = family_for_canonical(canonical)
            if family is not None:
                return family
        family = canonical_family(str(profile.get("archetype") or ""))
        for extra in profile.get("archetype_tags") or []:
            if family == "operating":
                family = canonical_family(str(extra))
        return family
    return canonical_family(str(profile or ""))


def is_specialized(archetype: str | dict | None) -> bool:
    if isinstance(archetype, dict):
        return resolve_valuation_family(archetype) in SPECIALIZED_FAMILIES
    return canonical_family(archetype) in SPECIALIZED_FAMILIES


__all__ = [
    "CANONICAL_BUSINESS_ARCHETYPES",
    "DIVERSIFIED_PHRASES",
    "DIVERSIFIED_TOKENS",
    "FAMILY_TOKENS",
    "MANAGED_CARE_PHRASES",
    "SPECIALIZED_FAMILIES",
    "canonical_family",
    "family_for_canonical",
    "is_specialized",
    "profile_canonical_archetype",
    "taxonomy_canonical_archetype",
    "resolve_valuation_family",
]
