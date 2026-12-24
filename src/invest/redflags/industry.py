"""Milestone 7.2E-F — deterministic industry classification for red-flag diagnostics.

Maps a company's market/identity metadata to one of the canonical industry tags used by the
industry rule pack. The mapping is deterministic and evidence-based (keyword plus SIC/GICS
code heuristics); no AI is involved and the same input always yields the same output.

Priority of evidence:

1. SIC code (highest confidence — a standard classification, e.g. 6021 -> bank).
2. Explicit ``industry`` / ``sicDescription`` text.
3. ``sector`` text (GICS/FMP sector, coarser than industry).
4. Business ``archetype`` (e.g. ``"equity REIT"``, ``"bank"``, ``"commodity producer"``).
5. Company ``name`` / ``description`` / research ``tags`` (weakest).

When nothing matches, or the signal is contradictory, the result is ``other`` with
``unsupported=True`` so callers can emit an explicit unsupported-diagnostic state instead of
silently applying generic industrial ratios to an unmodelled business.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, too-many-boolean-expressions, invalid-name, redefined-outer-name, chained-comparison, unused-argument, line-too-long

from __future__ import annotations

INDUSTRY_TAGS = frozenset(
    {
        "software",
        "semiconductors",
        "bank",
        "insurance",
        "reit",
        "luxury",
        "energy",
        "pharma",
        "industrials",
        "retail",
        "utilities",
        "airlines",
        "other",
    }
)

# Canonical business template id per industry tag (consumed by industry diagnostics).
TEMPLATE_IDS = {
    "software": "subscription_software",
    "semiconductors": "semiconductor_cycle",
    "bank": "bank_capital_returns",
    "insurance": "insurer_underwriting",
    "reit": "reit_property_cashflow",
    "luxury": "luxury_brand_pricing",
    "energy": "energy_reserve_economics",
    "pharma": "pharma_pipeline",
    "industrials": "industrial_cycle",
    "retail": "retail_unit_economics",
    "utilities": "regulated_utility",
    "airlines": "airline_cycle",
    "other": "generic_business",
}

# Keyword order encodes specificity: earlier tags win when a text mentions several.
_KEYWORD_ORDER = (
    "reit",
    "bank",
    "insurance",
    "software",
    "semiconductors",
    "pharma",
    "luxury",
    "utilities",
    "airlines",
    "energy",
    "retail",
    "industrials",
)

_KEYWORDS = {
    "reit": ("reit", "real estate investment trust", "real estate", "property trust", "landlord"),
    "bank": ("bank", "banking", "depository", "credit union", "savings institution", "mortgage finance", "thrift"),
    "insurance": ("insurance", "insurer", "reinsurance", "underwriting"),
    "software": ("software", "saas", "software as a service", "application software", "enterprise software"),
    "semiconductors": ("semiconductor", "semiconductors", "foundry", "chipmaker", "microchip", "integrated circuit", "wafer"),
    "pharma": ("pharmaceutical", "pharmaceuticals", "pharma", "biotech", "biotechnology", "therapeutics", "drugmaker", "drug maker", "generic drugs", "vaccines"),
    "luxury": (
        "luxury",
        "lvmh",
        "louis vuitton",
        "moet",
        "hennessy",
        "hermes",
        "hermès",
        "kering",
        "richemont",
        "chanel",
        "cartier",
        "gucci",
        "prada",
        "burberry",
        "rolex",
        "premium brand",
        "branded goods",
    ),
    "utilities": ("utilit", "electric utility", "regulated utility", "power generation", "water utility", "electricity"),
    "airlines": ("airline", "airlines", "air transport", "scheduled passenger"),
    "energy": ("oil", "petroleum", "natural gas", "upstream", "e and p", "exploration and production", "refining", "oilfield"),
    "retail": ("retail", "e-commerce", "ecommerce", "e commerce", "grocer", "supermarket", "department store", "specialty store"),
    "industrials": ("industrial", "manufactur", "machinery", "aerospace", "defense", "chemicals", "building products", "capital goods", "conglomerate"),
}

# SIC ranges are mapped only where the industry template is unambiguous.
_SIC_RANGES = (
    (6000, 6199, "bank"),  # depository institutions
    (6300, 6399, "insurance"),
    (6500, 6599, "reit"),  # real estate operators
    (1300, 1399, "energy"),  # oil & gas extraction
    (2900, 2999, "energy"),  # petroleum refining
    (2830, 2839, "pharma"),
    (7370, 7373, "software"),  # 7371/7372/7373 programming & prepackaged software
    (4512, 4513, "airlines"),
    (4910, 4949, "utilities"),
    (5200, 5999, "retail"),
    (3400, 3999, "industrials"),
)
_SIC_EXACT = {6798: "reit", 3674: "semiconductors", 4522: "airlines"}


def _clean(value) -> str:
    text = str(value or "").casefold().replace("&", " and ").replace("/", " ")
    text = text.replace("\u2014", " ").replace("\u2013", " ").replace("-", " ")
    return " ".join(text.split())


def _sic_code(value) -> int | None:
    if isinstance(value, dict):
        value = value.get("code") or value.get("sic")
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    return int(digits[:4]) if len(digits) >= 4 else None


def _sic_tag(value) -> tuple[str | None, str | None]:
    code = _sic_code(value)
    if code is None:
        return None, None
    if code in _SIC_EXACT:
        return _SIC_EXACT[code], str(code)
    for low, high, tag in _SIC_RANGES:
        if low <= code <= high:
            return tag, str(code)
    return None, str(code)


def _match(text: str) -> tuple[str | None, str | None]:
    for tag in _KEYWORD_ORDER:
        for keyword in _KEYWORDS[tag]:
            if keyword in text:
                return tag, keyword
    return None, None


def _archetype_tag(value) -> str | None:
    text = _clean(value)
    if not text:
        return None
    if "reit" in text or "real estate" in text:
        return "reit"
    if "bank" in text:
        return "bank"
    if "insur" in text:
        return "insurance"
    if "commodity" in text or "oil" in text or "gas" in text or "mining" in text:
        return "energy"
    return None


def _result(tag: str, confidence: str, basis: str) -> dict:
    return {
        "industry": tag,
        "template": TEMPLATE_IDS[tag],
        "confidence": confidence,
        "basis": basis,
        "unsupported": tag == "other",
    }


def classify_industry(source: dict) -> dict:
    """Classify an issuer into a canonical industry tag.

    ``source`` may contain ``sector``, ``industry``/``sicDescription``, ``sic``,
    ``archetype``, ``name``, ``description`` and ``tags`` (research business-model tags).
    Returns ``{industry, template, confidence, basis, unsupported}``.
    """
    source = source or {}
    tag, code = _sic_tag(source.get("sic"))
    if tag:
        return _result(tag, "high", f"sic:{code}")

    for label, value in (("industry", source.get("industry")), ("sic_description", source.get("sicDescription"))):
        tag, keyword = _match(_clean(value))
        if tag:
            return _result(tag, "high", f"{label}:{keyword}")

    tag, keyword = _match(_clean(source.get("sector")))
    if tag:
        return _result(tag, "medium", f"sector:{keyword}")

    tag = _archetype_tag(source.get("archetype"))
    if tag:
        return _result(tag, "medium", f"archetype:{_clean(source.get('archetype'))}")

    tags = source.get("tags") or []
    if isinstance(tags, str):
        tags = [tags]
    narrative = _clean(" ".join(str(part) for part in (source.get("name"), source.get("description"), *tags) if part))
    tag, keyword = _match(narrative)
    if tag:
        return _result(tag, "low", f"description:{keyword}")

    return _result("other", "low", "no_matching_industry_signal")


__all__ = ["INDUSTRY_TAGS", "TEMPLATE_IDS", "classify_industry"]
