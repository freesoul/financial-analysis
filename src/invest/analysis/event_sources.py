"""Source routing, entitlements, rights and claim-dependent evidence quality (Milestone 7.5.4B).

This module separates three things that must not be conflated:

* **Discovery** feeds (Google News RSS, GDELT, provider news APIs) surface leads but never
  establish a material quantitative financial claim on their own.
* **Primary/official** sources (SEC filings, Federal Register documents, central-bank releases,
  statistical series) carry traceable locators and claim-dependent authority.
* **Rights** are tracked per source so metadata, permitted excerpts and derived factual
  observations remain separated from copyrighted full-text storage or redistribution.

All acquisition uses the existing cached HTTP layer and provider policies. Offline clients
therefore raise ``OfflineViolation`` on any cache miss instead of silently contacting a provider.
"""
# pylint: disable=too-many-lines,line-too-long,too-many-return-statements,too-many-statements,too-many-branches,too-many-locals,too-many-arguments,too-many-positional-arguments,too-many-instance-attributes,duplicate-code,unused-argument

from __future__ import annotations

import hashlib
import json
import re
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import UTC, date, datetime, timedelta

from ..config import env, sec_user_agent
from ..data.fred import FredClient
from ..data.http import OfflineViolation
from ..data.sec import SecCompanySnapshot, SecEdgarClient, padded_cik, submissions_url
from .event_understanding import compose_substantive_excerpt

# Claim classes -------------------------------------------------------------------------------

CLAIM_CLASSES = (
    "verified_fact",
    "official_statement",
    "management_expectation",
    "independent_estimate",
    "analyst_interpretation",
    "reported_allegation",
    "rumor",
    "contested_claim",
    "hypothesis",
    "unknown",
)

EVIDENCE_STATUS_LADDER = (
    "event_reported",
    "announcement_verified",
    "economic_consequence_hypothesized",
    "economic_consequence_supported",
    "economic_consequence_observed",
    "quantitative_impact_verified",
)

ENTITLEMENT_STATUSES = (
    "operational",
    "operational_with_limitations",
    "unavailable_credentials",
    "missing_entitlement",
    "rate_limited",
    "temporary_provider_failure",
    "discontinued_endpoint",
    "unsupported_query",
    "insufficient_coverage",
    "access_restricted",
)

SOURCE_TIERS = ("A", "B", "C", "D")

_RIGHTS_BY_CLASS = {
    "official_public_domain": {
        "personal_research": True,
        "commercial_redistribution": False,
        "full_text_storage": True,
        "excerpt_allowed": True,
        "derived_factual_observations_allowed": True,
        "attribution_required": True,
        "note": "US federal official texts are generally public domain; other jurisdictions may impose attribution/terms.",
    },
    "public_api_metadata": {
        "personal_research": True,
        "commercial_redistribution": False,
        "full_text_storage": False,
        "excerpt_allowed": True,
        "derived_factual_observations_allowed": True,
        "attribution_required": True,
        "note": "Metadata/headlines/snippets and links only; full articles remain with the publisher.",
    },
    "discovery_only": {
        "personal_research": True,
        "commercial_redistribution": False,
        "full_text_storage": False,
        "excerpt_allowed": False,
        "derived_factual_observations_allowed": False,
        "attribution_required": True,
        "note": "Discovery lead only; seek the underlying primary or independent source before using as evidence.",
    },
    "issuer_release": {
        "personal_research": True,
        "commercial_redistribution": False,
        "full_text_storage": True,
        "excerpt_allowed": True,
        "derived_factual_observations_allowed": True,
        "attribution_required": True,
        "note": "Issuer-published release; authoritative for what the issuer announced, not for independent competitive assessment.",
    },
    "statistical_series": {
        "personal_research": True,
        "commercial_redistribution": False,
        "full_text_storage": True,
        "excerpt_allowed": True,
        "derived_factual_observations_allowed": True,
        "attribution_required": True,
        "note": "Preserve series units, definitions, release and vintage dates; check provider redistribution terms.",
    },
}

# Source catalog ------------------------------------------------------------------------------
# Each entry documents the route, authority, rights and practical limitations. Candidate routes
# that are not yet operationally automated are marked so honestly.

SOURCE_CATALOG: dict[str, dict] = {
    # Company-specific primary sources
    "sec_edgar": {
        "name": "SEC EDGAR",
        "family": "official_corporate",
        "routes": ["submissions", "companyfacts", "filing_document"],
        "tier": "A",
        "authoritative_for": ["filings", "reported_financials", "disclosed_events", "management_announcements_contained_in_filings"],
        "not_authoritative_for": ["independent_assessment_of_the_issuer_competitive_position", "economic_consequence"],
        "access": "public_keyless",
        "provider": "sec",
        "rights_class": "official_public_domain",
        "regions": ["US"],
        "freshness_hours": 6,
        "endpoint": "https://data.sec.gov/submissions/CIK{CIK_10_DIGITS}.json",
        "limitations": ["requires declared SEC User-Agent", "boilerplate risk factors are not new events"],
    },
    "issuer_ir": {
        "name": "Official issuer investor relations",
        "family": "official_corporate",
        "routes": ["manual_or_verified_discovery"],
        "tier": "B",
        "authoritative_for": ["what_the_issuer_announced", "earnings_release_content"],
        "not_authoritative_for": ["independent_assessment_of_the_issuer_competitive_position"],
        "access": "public_web",
        "provider": "default",
        "rights_class": "issuer_release",
        "regions": ["global"],
        "freshness_hours": 12,
        "limitations": ["domain must be verified from issuer identity, never guessed from ticker"],
    },
    "issuer_press_release": {
        "name": "Official issuer press release (alias of issuer_ir)",
        "family": "official_corporate",
        "routes": ["manual_or_verified_discovery"],
        "tier": "B",
        "authoritative_for": ["what_the_issuer_announced", "earnings_release_content"],
        "not_authoritative_for": ["independent_assessment_of_the_issuer_competitive_position"],
        "access": "public_web",
        "provider": "default",
        "rights_class": "issuer_release",
        "regions": ["global"],
        "freshness_hours": 12,
        "limitations": ["domain must be verified from issuer identity, never guessed from ticker"],
    },
    "edinet": {
        "name": "Japan EDINET",
        "family": "official_corporate",
        "routes": ["documents_api"],
        "tier": "A",
        "authoritative_for": ["filings"],
        "not_authoritative_for": ["economic_consequence"],
        "access": "public_key_optional",
        "provider": "default",
        "rights_class": "official_public_domain",
        "regions": ["JP"],
        "freshness_hours": 24,
        "endpoint": "https://api.edinet-fsa.go.jp/api/v2/documents.json",
        "limitations": ["EDINET_API_KEY may be required", "Japanese-language originals may need translation provenance"],
    },
    "opendart": {
        "name": "Korea OpenDART",
        "family": "official_corporate",
        "routes": ["list_api"],
        "tier": "A",
        "authoritative_for": ["filings", "corporate_disclosures"],
        "not_authoritative_for": ["economic_consequence"],
        "access": "public_key_optional",
        "provider": "default",
        "rights_class": "official_public_domain",
        "regions": ["KR"],
        "freshness_hours": 24,
        "endpoint": "https://opendart.fss.or.kr/api/list.json",
        "limitations": ["OPENDART_API_KEY required for full access", "Korean-language originals may need translation provenance"],
    },
    # Geopolitical and regulatory primary sources
    "federal_register": {
        "name": "US Federal Register",
        "family": "official_government",
        "routes": ["documents_api"],
        "tier": "A",
        "authoritative_for": ["published_rules", "proposed_rules", "notices", "executive_orders_as_published"],
        "not_authoritative_for": ["realized_economic_consequence", "effective_implementation_when_not_yet_in_force"],
        "access": "public_keyless",
        "provider": "federalregister",
        "rights_class": "official_public_domain",
        "regions": ["US"],
        "freshness_hours": 12,
        "endpoint": "https://www.federalregister.gov/api/v1/documents.json",
        "limitations": ["document type and effective date must be checked; publication is not necessarily effectiveness"],
    },
    "govinfo": {
        "name": "US GovInfo",
        "family": "official_government",
        "routes": ["packages_api", "search_api"],
        "tier": "A",
        "authoritative_for": ["official_legal_text", "public_law_text"],
        "not_authoritative_for": ["economic_consequence"],
        "access": "public_key_optional",
        "provider": "default",
        "rights_class": "official_public_domain",
        "regions": ["US"],
        "freshness_hours": 24,
        "endpoint": "https://api.govinfo.gov/",
        "limitations": ["GOVINFO_API_KEY optional; do not block when other official evidence exists"],
    },
    "bis": {
        "name": "Bureau of Industry and Security",
        "family": "official_government",
        "routes": ["press_release_page"],
        "tier": "A",
        "authoritative_for": ["export_control_announcements", "enforcement_actions_as_stated"],
        "not_authoritative_for": ["whether_regulatory_text_is_effective_without_the_published_rule"],
        "access": "public_web",
        "provider": "default",
        "rights_class": "official_public_domain",
        "regions": ["US"],
        "freshness_hours": 24,
        "endpoint": "https://www.bis.gov/press-release",
        "limitations": ["announcements may precede formal rule publication; verify against Federal Register text"],
    },
    "ofac": {
        "name": "US Treasury OFAC recent actions",
        "family": "official_government",
        "routes": ["recent_actions_page"],
        "tier": "A",
        "authoritative_for": ["sanctions_designations_as_stated"],
        "not_authoritative_for": ["company_direct_or_indirect_exposure"],
        "access": "public_web",
        "provider": "default",
        "rights_class": "official_public_domain",
        "regions": ["US"],
        "freshness_hours": 24,
        "endpoint": "https://ofac.treasury.gov/recent-actions",
        "limitations": ["designation is not proof that an issuer's products or sales are legally restricted"],
    },
    "eurlex": {
        "name": "EUR-Lex / CELLAR",
        "family": "official_government",
        "routes": ["eli_html", "celex_html", "sparql"],
        "tier": "A",
        "authoritative_for": ["enacted_eu_legal_text", "proposals", "regulations", "directives"],
        "not_authoritative_for": ["transposition_or_implementation_status_without_evidence"],
        "access": "public_keyless",
        "provider": "default",
        "rights_class": "official_public_domain",
        "regions": ["EU"],
        "freshness_hours": 24,
        "endpoint": "https://eur-lex.europa.eu/",
        "limitations": ["distinguish regulation/directive/proposal; directives require national transposition"],
    },
    "eu_commission_press": {
        "name": "European Commission press corner",
        "family": "official_government",
        "routes": ["press_page", "rss"],
        "tier": "B",
        "authoritative_for": ["commission_statements", "proposal_announcements"],
        "not_authoritative_for": ["enacted_legal_effect"],
        "access": "public_web",
        "provider": "default",
        "rights_class": "official_public_domain",
        "regions": ["EU"],
        "freshness_hours": 24,
        "endpoint": "https://ec.europa.eu/commission/presscorner/home/en",
        "limitations": ["statement may be legislative proposal, not operative law"],
    },
    "european_commission": {
        "name": "European Commission press corner (alias of eu_commission_press)",
        "family": "official_government",
        "routes": ["press_page", "rss"],
        "tier": "B",
        "authoritative_for": ["commission_statements", "proposal_announcements"],
        "not_authoritative_for": ["enacted_legal_effect"],
        "access": "public_web",
        "provider": "default",
        "rights_class": "official_public_domain",
        "regions": ["EU"],
        "freshness_hours": 24,
        "endpoint": "https://ec.europa.eu/commission/presscorner/home/en",
        "limitations": ["statement may be legislative proposal, not operative law"],
    },
    "uk_gov": {
        "name": "GOV.UK",
        "family": "official_government",
        "routes": ["search_news_and_guidance"],
        "tier": "A",
        "authoritative_for": ["uk_policy_and_guidance"],
        "not_authoritative_for": ["economic_consequence"],
        "access": "public_web",
        "provider": "default",
        "rights_class": "official_public_domain",
        "regions": ["UK"],
        "freshness_hours": 24,
        "endpoint": "https://www.gov.uk/search/news-and-communications",
    },
    "mofcom": {
        "name": "China Ministry of Commerce",
        "family": "official_government",
        "routes": ["english_web"],
        "tier": "A",
        "authoritative_for": ["chinese_trade_policy_statements"],
        "not_authoritative_for": ["implementation_or_company_impact"],
        "access": "public_web",
        "provider": "default",
        "rights_class": "official_public_domain",
        "regions": ["CN"],
        "freshness_hours": 48,
        "endpoint": "https://english.mofcom.gov.cn/",
    },
    "meti": {
        "name": "Japan METI",
        "family": "official_government",
        "routes": ["english_web"],
        "tier": "A",
        "authoritative_for": ["japanese_industrial_and_trade_policy"],
        "not_authoritative_for": ["company_impact"],
        "access": "public_web",
        "provider": "default",
        "rights_class": "official_public_domain",
        "regions": ["JP"],
        "freshness_hours": 48,
        "endpoint": "https://www.meti.go.jp/english/",
    },
    # Monetary policy and macro statistics
    "federal_reserve": {
        "name": "US Federal Reserve",
        "family": "monetary_macro",
        "routes": ["press_monetary_rss", "press_all_rss"],
        "tier": "A",
        "authoritative_for": ["fed_statements", "decisions", "minutes"],
        "not_authoritative_for": ["market_expectations", "company_impact"],
        "access": "public_keyless",
        "provider": "federalreserve",
        "rights_class": "official_public_domain",
        "regions": ["US", "global"],
        "freshness_hours": 1,
        "endpoint": "https://www.federalreserve.gov/feeds/press_monetary.xml",
        "limitations": ["separate actual decisions from commentary and expectations"],
    },
    "ecb": {
        "name": "European Central Bank",
        "family": "monetary_macro",
        "routes": ["press_rss", "data_portal"],
        "tier": "A",
        "authoritative_for": ["ecb_decisions", "ecb_statistics"],
        "not_authoritative_for": ["company_impact"],
        "access": "public_keyless",
        "provider": "ecb",
        "rights_class": "official_public_domain",
        "regions": ["EU", "global"],
        "freshness_hours": 1,
        "endpoint": "https://www.ecb.europa.eu/rss/press.html",
    },
    "fred": {
        "name": "FRED / ALFRED",
        "family": "monetary_macro",
        "routes": ["series_observations", "vintage_dates", "series_metadata"],
        "tier": "A",
        "authoritative_for": ["economic_statistics_with_published_vintage"],
        "not_authoritative_for": ["event_causality"],
        "access": "public_key",
        "provider": "fred",
        "rights_class": "statistical_series",
        "regions": ["US", "global"],
        "freshness_hours": 24,
        "endpoint": "https://api.stlouisfed.org/fred/series/observations",
        "credential_env": "FRED_API_KEY",
        "limitations": ["use realtime_start/realtime_end for point-in-time vintages"],
    },
    "world_bank": {
        "name": "World Bank Indicators",
        "family": "monetary_macro",
        "routes": ["indicator_api"],
        "tier": "A",
        "authoritative_for": ["development_statistics"],
        "not_authoritative_for": ["near_term_company_impact"],
        "access": "public_keyless",
        "provider": "worldbank",
        "rights_class": "statistical_series",
        "regions": ["global"],
        "freshness_hours": 168,
        "endpoint": "https://api.worldbank.org/v2/country/{COUNTRY}/indicator/{INDICATOR}",
    },
    "imf": {
        "name": "IMF",
        "family": "monetary_macro",
        "routes": ["publications"],
        "tier": "B",
        "authoritative_for": ["imf_analysis_and_statistics"],
        "not_authoritative_for": ["company_impact"],
        "access": "public_web",
        "provider": "default",
        "rights_class": "statistical_series",
        "regions": ["global"],
        "freshness_hours": 168,
    },
    "oecd": {
        "name": "OECD",
        "family": "monetary_macro",
        "routes": ["publications"],
        "tier": "B",
        "authoritative_for": ["oecd_statistics_and_analysis"],
        "not_authoritative_for": ["company_impact"],
        "access": "public_web",
        "provider": "default",
        "rights_class": "statistical_series",
        "regions": ["global"],
        "freshness_hours": 168,
    },
    "eurostat": {
        "name": "Eurostat",
        "family": "monetary_macro",
        "routes": ["dissemination_api"],
        "tier": "A",
        "authoritative_for": ["eu_statistics"],
        "not_authoritative_for": ["company_impact"],
        "access": "public_keyless",
        "provider": "default",
        "rights_class": "statistical_series",
        "regions": ["EU"],
        "freshness_hours": 168,
        "endpoint": "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/{DATASET}",
    },
    # Commodities, energy, supply chain
    "eia": {
        "name": "US Energy Information Administration",
        "family": "commodities_energy",
        "routes": ["v2_api"],
        "tier": "A",
        "authoritative_for": ["energy_production", "inventories", "prices"],
        "not_authoritative_for": ["company_sensitivity"],
        "access": "public_key_optional",
        "provider": "eia",
        "rights_class": "statistical_series",
        "regions": ["US", "global"],
        "freshness_hours": 24,
        "endpoint": "https://api.eia.gov/v2/petroleum/pri/spt/data/",
        "credential_env": "EIA_API_KEY",
        "limitations": ["EIA_API_KEY optional; FRED commodity series are an alternative"],
    },
    "fao": {
        "name": "FAO Food Price Index",
        "family": "commodities_energy",
        "routes": ["publication"],
        "tier": "A",
        "authoritative_for": ["agricultural_commodity_price_index"],
        "not_authoritative_for": ["company_impact"],
        "access": "public_web",
        "provider": "default",
        "rights_class": "statistical_series",
        "regions": ["global"],
        "freshness_hours": 168,
    },
    "usgs": {
        "name": "USGS National Minerals Information Center",
        "family": "commodities_energy",
        "routes": ["publication"],
        "tier": "A",
        "authoritative_for": ["mineral_statistics"],
        "not_authoritative_for": ["company_impact"],
        "access": "public_web",
        "provider": "default",
        "rights_class": "statistical_series",
        "regions": ["global"],
        "freshness_hours": 720,
    },
    "opec": {
        "name": "OPEC public releases",
        "family": "commodities_energy",
        "routes": ["press_release"],
        "tier": "B",
        "authoritative_for": ["opec_statements_and_production_decisions_as_announced"],
        "not_authoritative_for": ["independently_verified_production"],
        "access": "public_web",
        "provider": "default",
        "rights_class": "public_api_metadata",
        "regions": ["global"],
        "freshness_hours": 48,
    },
    "iea": {
        "name": "IEA publicly accessible material",
        "family": "commodities_energy",
        "routes": ["public_web"],
        "tier": "B",
        "authoritative_for": ["iea_analysis_and_statistics"],
        "not_authoritative_for": ["subscription_content_we_do_not_hold"],
        "access": "public_web",
        "provider": "default",
        "rights_class": "public_api_metadata",
        "regions": ["global"],
        "freshness_hours": 168,
        "limitations": ["do not bypass subscription or access controls"],
    },
    "wto": {
        "name": "WTO",
        "family": "official_government",
        "routes": ["public_web"],
        "tier": "B",
        "authoritative_for": ["trade_disputes_and_publications"],
        "not_authoritative_for": ["company_impact"],
        "access": "public_web",
        "provider": "default",
        "rights_class": "public_api_metadata",
        "regions": ["global"],
        "freshness_hours": 168,
    },
    # Global news discovery and financial providers
    "gdelt": {
        "name": "GDELT DOC 2.0",
        "family": "global_news_discovery",
        "routes": ["doc_api_artlist"],
        "tier": "D",
        "authoritative_for": [],
        "not_authoritative_for": ["verification", "materiality", "event_probability", "quantitative_claim"],
        "access": "public_keyless",
        "provider": "gdelt",
        "rights_class": "discovery_only",
        "regions": ["global", "multilingual"],
        "freshness_hours": 1,
        "endpoint": "https://api.gdeltproject.org/api/v2/doc/doc",
        "limitations": ["discovery-only", "historical window and rate limits apply", "tone/media volume are not calibrated probabilities"],
    },
    "google_news_rss": {
        "name": "Google News RSS",
        "family": "global_news_discovery",
        "routes": ["rss_search"],
        "tier": "D",
        "authoritative_for": [],
        "not_authoritative_for": ["verification", "materiality", "quantitative_claim"],
        "access": "public_keyless",
        "provider": "news_rss",
        "rights_class": "discovery_only",
        "regions": ["global"],
        "freshness_hours": 1,
        "endpoint": "https://news.google.com/rss/search",
        "limitations": ["unofficial and potentially unstable", "headline/snippet never primary evidence"],
    },
    "finnhub": {
        "name": "Finnhub company/market news",
        "family": "financial_news_provider",
        "routes": ["company_news", "general_news"],
        "tier": "C",
        "authoritative_for": ["provider_metadata_and_links_only"],
        "not_authoritative_for": ["verification", "provider_sentiment_as_fact"],
        "access": "existing_entitlement",
        "provider": "finnhub",
        "rights_class": "public_api_metadata",
        "regions": ["US", "global_partial"],
        "freshness_hours": 1,
        "endpoint": "https://finnhub.io/api/v1/company-news",
        "credential_env": "FINNHUB_API_KEY",
        "limitations": ["entitlement and non-US coverage must be verified before relying on it"],
    },
    "alpha_vantage": {
        "name": "Alpha Vantage NEWS_SENTIMENT",
        "family": "financial_news_provider",
        "routes": ["news_sentiment"],
        "tier": "C",
        "authoritative_for": ["provider_metadata_links_and_relevance_signals_only"],
        "not_authoritative_for": ["verification", "sentiment_as_fact", "ticker_relevance_as_ground_truth"],
        "access": "existing_entitlement",
        "provider": "default",
        "rights_class": "public_api_metadata",
        "regions": ["global_partial"],
        "freshness_hours": 1,
        "endpoint": "https://www.alphavantage.co/query?function=NEWS_SENTIMENT",
        "credential_env": "ALPHA_VANTAGE_API_KEY",
        "limitations": ["entitlement/quota must be verified"],
    },
    "fmp_news": {
        "name": "Financial Modeling Prep news",
        "family": "financial_news_provider",
        "routes": ["stock_news", "general_news", "press_releases"],
        "tier": "C",
        "authoritative_for": ["provider_metadata_and_press_release_links"],
        "not_authoritative_for": ["verification"],
        "access": "existing_entitlement",
        "provider": "fmp",
        "rights_class": "public_api_metadata",
        "regions": ["US", "global_partial"],
        "freshness_hours": 1,
        "endpoint": "https://financialmodelingprep.com/stable/news/stock",
        "credential_env": "FMP_API_KEY",
        "limitations": ["stable endpoints and current-tier access must be verified"],
    },
    "eodhd_news": {
        "name": "EODHD financial news",
        "family": "financial_news_provider",
        "routes": ["news_api"],
        "tier": "C",
        "authoritative_for": ["provider_metadata_and_links"],
        "not_authoritative_for": ["verification"],
        "access": "existing_entitlement",
        "provider": "eodhd",
        "rights_class": "public_api_metadata",
        "regions": ["global_partial"],
        "freshness_hours": 1,
        "endpoint": "https://eodhd.com/api/news",
        "credential_env": "EODHD_API_KEY",
        "limitations": ["news endpoint may require a higher tier than end-of-day data"],
    },
    "reliefweb": {
        "name": "ReliefWeb reports",
        "family": "geopolitical_datasets",
        "routes": ["reports_api"],
        "tier": "B",
        "authoritative_for": ["humanitarian_report_metadata"],
        "not_authoritative_for": ["financial_risk_mechanical_scoring"],
        "access": "public_api",
        "provider": "default",
        "rights_class": "public_api_metadata",
        "regions": ["global"],
        "freshness_hours": 24,
        "endpoint": "https://api.reliefweb.int/v1/reports",
        "limitations": ["attribution/app-name requirements must be respected"],
    },
    "acled": {
        "name": "ACLED",
        "family": "geopolitical_datasets",
        "routes": ["api_with_credentials"],
        "tier": "C",
        "authoritative_for": ["conflict_event_data_when_licensed"],
        "not_authoritative_for": ["financial_risk_mechanical_scoring"],
        "access": "access_restricted",
        "provider": "default",
        "rights_class": "public_api_metadata",
        "regions": ["global"],
        "freshness_hours": 168,
        "limitations": ["do not assume free usage, commercial rights or API entitlement"],
    },
    "public_publisher_rss": {
        "name": "Permitted public publisher/institutional feeds",
        "family": "general_news",
        "routes": ["rss_atom"],
        "tier": "B",
        "authoritative_for": ["publisher_reporting_with_attribution_only"],
        "not_authoritative_for": ["automatic_full_text_redistribution"],
        "access": "public_web_terms_dependent",
        "provider": "default",
        "rights_class": "public_api_metadata",
        "regions": ["global"],
        "freshness_hours": 1,
        "limitations": ["respect publisher terms and robots/access controls; preserve original publisher provenance"],
    },
}

_FAMILY_PRIORITY = {
    "official_corporate": 1,
    "official_government": 2,
    "monetary_macro": 3,
    "commodities_energy": 4,
    "general_news": 5,
    "financial_news_provider": 6,
    "global_news_discovery": 7,
    "geopolitical_datasets": 8,
}

_RUMOR_RE = re.compile(r"\b(rumou?r|reportedly|sources say|unconfirmed|speculat\w*)\b", re.IGNORECASE)
_ALLEGATION_RE = re.compile(r"\b(alleged|allegedly|accused)\b", re.IGNORECASE)
_MANAGEMENT_RE = re.compile(r"\b(expects?|guidance|outlook|forecast|plans? to|targets?|intends?)\b", re.IGNORECASE)
_CONCRETE_CORPORATE_ACTION_RE = re.compile(
    r"\b(?:completed|closed|entered into|signed|agreed to|issued|priced|awarded|received|repurchased|acquired|divested|launched)\b",
    re.IGNORECASE,
)
_REPORTED_RESULT_RE = re.compile(
    r"\b(?:reported (?:revenue|net income|net sales|financial results|earnings|operating income)|"
    r"reports? (?:fourth|first|second|third)[- ]quarter|reports? (?:fiscal|full[- ]year|annual|quarterly) results|"
    r"announces? (?:fourth|first|second|third)[- ]quarter|announced (?:fourth|first|second|third)[- ]quarter|"
    r"net income was|diluted earnings per share was|revenue of \$?[0-9]|revenue was \$?[0-9]|total revenue of \$?[0-9])\b",
    re.IGNORECASE,
)
_OFFICIAL_RE = re.compile(r"\b(announced|signed|issued|enacted|effective|ruling|decision|order|final rule|proposed rule|statement)\b", re.IGNORECASE)
_ANALYST_RE = re.compile(r"\b(analyst|estimates?|price target|initiates? coverage|upgrade|downgrade)\b", re.IGNORECASE)


def _canonical_url(url: str | None) -> str | None:
    if not url:
        return None
    try:
        parts = urllib.parse.urlsplit(str(url).strip())
    except ValueError:
        return None
    if not parts.scheme or not parts.netloc:
        return None
    tracking = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "fbclid", "gclid"}
    query_pairs = [(key, value) for key, value in urllib.parse.parse_qsl(parts.query, keep_blank_values=False) if key.lower() not in tracking]
    query = urllib.parse.urlencode(sorted(query_pairs))
    return urllib.parse.urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/") or "/", query, ""))


def _host(url: str | None) -> str:
    if not url:
        return ""
    return (urllib.parse.urlsplit(str(url)).hostname or "").lower()


_SECRET_QUERY_KEYS = {"token", "api_key", "apikey", "key", "x-api-key", "access_token"}


def redact_url_secrets(url: object) -> str:
    """Remove credential query values from URLs before storing/returning provenance."""
    if not url:
        return ""
    try:
        parts = urllib.parse.urlsplit(str(url))
    except ValueError:
        return "[redacted-url]"
    pairs = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    redacted = [(key, "[REDACTED]" if key.lower() in _SECRET_QUERY_KEYS else value) for key, value in pairs]
    query = urllib.parse.urlencode(redacted)
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, query, parts.fragment))


def redact_secrets_in_text(text: object) -> str:
    """Redact credential query parameters embedded in error/provenance strings."""
    return re.sub(r"(?i)(token|api_key|apikey|access_token)=([^&\s]+)", r"\1=[REDACTED]", str(text or ""))


def _item_id(*parts: object) -> str:
    raw = "|".join(str(part or "") for part in parts)
    return "EVSRC_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def _as_iso(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    if not text:
        return None
    return text


def _parse_date(value: object) -> str | None:
    """Normalise common feed/API date formats to an ISO-8601 date or datetime."""
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
    if isinstance(value, date):
        return value.isoformat()
    text = str(value or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S", "%Y%m%dT%H%M%SZ", "%Y%m%d%H%M%S"):
        try:
            parsed = datetime.strptime(text, fmt)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=UTC)
            return parsed.astimezone(UTC).isoformat().replace("+00:00", "Z")
        except ValueError:
            continue
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return text
    return None


def get_source(source_id: str) -> dict:
    """Return a defensive copy of one source descriptor or raise ``KeyError``."""
    if source_id not in SOURCE_CATALOG:
        raise KeyError(f"unknown event source {source_id!r}")
    entry = json.loads(json.dumps(SOURCE_CATALOG[source_id]))
    entry["source_id"] = source_id
    entry["rights"] = dict(_RIGHTS_BY_CLASS[entry["rights_class"]])
    if not entry.get("limitations"):
        entry["limitations"] = ["candidate route: entitlement, coverage and terms must be verified before relying on it"]
    return entry


def list_sources(*, family: str | None = None, tier: str | None = None, access: str | None = None) -> list[dict]:
    """List source descriptors with optional filters."""
    rows = [get_source(source_id) for source_id in SOURCE_CATALOG]
    if family:
        rows = [row for row in rows if row["family"] == family]
    if tier:
        rows = [row for row in rows if row["tier"] == tier]
    if access:
        rows = [row for row in rows if row["access"] == access]
    return rows


def route_sources(
    *,
    query: str = "",
    company_specific: bool = False,
    regions: list[str] | None = None,
    economical_value_priority: bool = True,
    exclude: set[str] | None = None,
    limit: int | None = None,
) -> list[dict]:
    """Select ordered source routes for a research question without contacting any provider."""
    regions_set = {region.upper() for region in (regions or [])}
    exclude = exclude or set()
    rows = []
    for source_id, entry in SOURCE_CATALOG.items():
        if source_id in exclude:
            continue
        regions_entry = {region.upper() for region in entry.get("regions", [])}
        regional_match = bool(regions_set & regions_entry) if regions_set else False
        company_match = company_specific and entry["family"] == "official_corporate"
        score = (0 if regional_match else 1, 0 if company_match else 1, _FAMILY_PRIORITY.get(entry["family"], 9), entry["tier"])
        rows.append((score, source_id))
    rows.sort()
    result = []
    for _score, source_id in rows:
        descriptor = get_source(source_id)
        descriptor["selection_reason"] = "regional_company_primary" if company_specific and descriptor["family"] == "official_corporate" and regional_match else "coverage_or_discovery_route"
        result.append(descriptor)
    if limit is not None:
        result = result[: max(0, int(limit))]
    return result if economical_value_priority else list(reversed(result))


def source_tier_for(source_id: str, *, claim: dict | None = None) -> dict:
    """Return the base tier and claim-dependent authority adjustment for a source."""
    entry = get_source(source_id)
    claim = claim if isinstance(claim, dict) else {}
    claim_type = str(claim.get("claim_type") or claim.get("kind") or "unknown")
    authority = set(entry.get("authoritative_for") or [])
    not_authority = set(entry.get("not_authoritative_for") or [])
    statement_kind = str(claim.get("statement_kind") or "")
    tier = entry["tier"]
    reason = "base_source_tier"
    if statement_kind in authority or claim_type in authority:
        reason = "claim_within_source_authority"
    elif statement_kind in not_authority or claim_type in not_authority or ("independent_assessment_of_the_issuer_competitive_position" in not_authority and claim_type == "management_expectation"):
        tier = "C" if entry["tier"] in {"A", "B"} else entry["tier"]
        reason = "claim_outside_source_authority_downgraded"
    elif claim_type in {"rumor", "reported_allegation", "hypothesis"} and tier in {"A", "B", "C"}:
        tier = "D"
        reason = "unverified_rumor_allegation_or_hypothesis_claim_type"
    elif entry["family"] in {"global_news_discovery", "financial_news_provider"} or entry["tier"] == "D":
        tier = "D"
        reason = "discovery_or_aggregator_claim_requires_underlying_evidence"
    elif statement_kind == "future_competitive_self_assessment" or claim_type == "management_expectation":
        tier = "B" if tier == "A" else tier
        reason = "official_statement_not_independent_verification"
    elif statement_kind == "policy_effective_implementation" and entry["family"] == "official_government":
        reason = "government_announcement_does_not_by_itself_establish_effect_or_outcome"
    return {
        "source_id": source_id,
        "base_tier": entry["tier"],
        "effective_tier": tier,
        "authority": reason,
        "claim_type": claim_type,
        "discovery_only_source": entry["family"] == "global_news_discovery" or entry["rights_class"] == "discovery_only",
        "rights": entry["rights"],
    }


def classify_claim(source_id: str, *, text: str = "", claim: dict | None = None) -> str:
    """Classify a claim conservatively from explicit fields and wording."""
    claim = claim if isinstance(claim, dict) else {}
    explicit = str(claim.get("claim_type") or "").strip().lower()
    if explicit in CLAIM_CLASSES:
        return explicit
    source = get_source(source_id)
    combined = f"{claim.get('title') or ''} {text or ''}".strip()
    if _RUMOR_RE.search(combined):
        return "rumor"
    if _ALLEGATION_RE.search(combined):
        return "reported_allegation" if source["tier"] in {"A", "B"} else "rumor"
    if source["family"] == "global_news_discovery":
        return "hypothesis"
    # Official government/monetary documents (including long final rules) often contain words
    # such as "guidance" in a technical sense or "projection"/"forecast" in appendices. Their
    # document nature, not incidental keyword presence, determines the claim class.
    if source["family"] in {"official_government", "monetary_macro", "commodities_energy"}:
        return "verified_fact" if _OFFICIAL_RE.search(combined) or claim.get("official_document") else "official_statement"
    if source["family"] == "official_corporate":
        # Issuer filings and releases contain forward-looking-statement boilerplate and risk
        # factors that mention analysts, estimates and guidance. Classify from the filing's
        # explicit reported-result language first, then from the title/lead for guidance.
        if _REPORTED_RESULT_RE.search(combined):
            return "official_statement"
        head = f"{claim.get('title') or ''} {str(text or '')[:1200]}"
        if (claim.get("management_expected") or _MANAGEMENT_RE.search(head)) and not _CONCRETE_CORPORATE_ACTION_RE.search(head):
            return "management_expectation"
        return "official_statement"
    if _ANALYST_RE.search(combined):
        return "analyst_interpretation"
    if source["tier"] in {"A", "B"} and _REPORTED_RESULT_RE.search(combined):
        return "official_statement"
    if claim.get("management_expected") or _MANAGEMENT_RE.search(combined):
        return "management_expectation"
    if source["tier"] in {"A", "B"} and claim.get("verified_document"):
        return "verified_fact"
    if source["tier"] == "C":
        return "independent_estimate" if claim.get("numeric") else "analyst_interpretation"
    return "unknown"


def assess_claim(
    *,
    source_id: str,
    claim: dict | None = None,
    text: str = "",
    source_url: str | None = None,
    accessible: bool = False,
    corroborating_independent_sources: int = 0,
    conflicting_sources: int = 0,
) -> dict:
    """Evaluate a claim's source quality, evidence status and permitted use.

    The source tier is claim-dependent. A headline or discovery snippet can never establish a
    material quantitative financial claim, and an issuer/government statement is not independent
    verification of its own expected competitive or economic outcome.
    """
    claim = dict(claim or {})
    claim_type = classify_claim(source_id, text=text, claim=claim)
    quality = source_tier_for(source_id, claim={**claim, "claim_type": claim_type})
    descriptor = get_source(source_id)
    numeric_claim = bool(claim.get("numeric") or re.search(r"\b\d+(?:\.\d+)?\s*(?:%|million|billion|bn|m)\b", text or "", re.IGNORECASE))
    faceted = bool(claim.get("faceted")) or numeric_claim or claim_type in {"verified_fact", "official_statement", "management_expectation"}
    if descriptor["family"] == "global_news_discovery" or descriptor["rights_class"] == "discovery_only":
        evidence_status = "event_reported"
        quantitative_allowed = False
        use = "discovery_lead_only"
        reason = "discovery_feed_headline_requires_underlying_evidence"
    elif not accessible:
        evidence_status = "event_reported"
        quantitative_allowed = False
        use = "discovery_lead_only"
        reason = "no_accessible_underlying_document"
    elif claim_type in {"rumor", "reported_allegation", "hypothesis"}:
        evidence_status = "event_reported"
        quantitative_allowed = False
        use = "unverified_claim_preserve_uncertainty"
        reason = "rumor_allegation_or_hypothesis_not_verified_fact"
    elif descriptor["tier"] == "A" and descriptor["family"] in {"official_government", "monetary_macro"}:
        evidence_status = "announcement_verified"
        quantitative_allowed = bool(claim_type == "verified_fact" and sourced_locator(claim, source_url))
        use = "official_statement_or_statistical_release"
        reason = "official_announcement_does_not_establish_economic_consequence"
    elif descriptor["tier"] in {"A", "B"}:
        evidence_status = "announcement_verified" if claim_type in {"official_statement", "verified_fact"} else "event_reported"
        quantitative_allowed = bool((claim_type == "verified_fact" or descriptor["family"] == "official_corporate") and sourced_locator(claim, source_url))
        use = "primary_or_issuer_evidence"
        reason = "issuer_authoritative_for_disclosure_not_independent_competitive_assessment"
    else:
        evidence_status = "event_reported"
        quantitative_allowed = False
        use = "secondary_reporting"
        reason = "secondary_or_aggregated_reporting_requires_corroboration"
    if evidence_status == "announcement_verified" and conflicting_sources:
        claim_type = "contested_claim" if claim_type == "verified_fact" else claim_type
    material_quantitative_claim_rejected = bool(numeric_claim and (descriptor["family"] == "global_news_discovery" or not accessible or not quantitative_allowed))
    return {
        "source_id": source_id,
        "source_tier": quality["effective_tier"],
        "base_tier": quality["base_tier"],
        "authority": quality["authority"],
        "claim_type": claim_type,
        "evidence_status": evidence_status,
        "evidence_status_rank": EVIDENCE_STATUS_LADDER.index(evidence_status),
        "quantitative_use_allowed": quantitative_allowed,
        "material_quantitative_claim_rejected": material_quantitative_claim_rejected,
        "recommended_use": use,
        "reason": reason,
        "independent_corroborating_sources": max(0, int(corroborating_independent_sources or 0)),
        "conflicting_sources": max(0, int(conflicting_sources or 0)),
        "traced_source_locator": bool(sourced_locator(claim, source_url)),
        "facts_need_corroboration": faceted
        and not corroborating_independent_sources
        and claim_type in {"rumor", "reported_allegation", "contested_claim", "independent_estimate", "analyst_interpretation"},
        "rights": descriptor["rights"],
        "limitations": list(descriptor.get("limitations") or []),
    }


def sourced_locator(claim: dict, source_url: str | None = None) -> bool:
    """A material claim needs a traceable locator, not merely a publisher homepage."""
    locator = str(claim.get("locator") or claim.get("document_id") or claim.get("evidence_id") or source_url or "").strip()
    if not locator:
        return False
    parsed = urllib.parse.urlsplit(locator)
    if parsed.scheme in {"http", "https"}:
        path = parsed.path.rstrip("/")
        return bool(path and parsed.netloc)
    return bool(locator)


def upgrade_evidence_status(current: str, evidence: dict) -> str:
    """Advance the evidence-status ladder only with explicit supporting evidence."""
    if current not in EVIDENCE_STATUS_LADDER:
        current = "event_reported"
    evidence = evidence if isinstance(evidence, dict) else {}
    target = None
    if evidence.get("quantitative_impact_verified"):
        target = "quantitative_impact_verified"
    elif evidence.get("consequence_observed"):
        target = "economic_consequence_observed"
    elif evidence.get("consequence_supported"):
        target = "economic_consequence_supported"
    elif evidence.get("consequence_hypothesized"):
        target = "economic_consequence_hypothesized"
    elif evidence.get("announcement_verified"):
        target = "announcement_verified"
    if target is None:
        return current
    return target if EVIDENCE_STATUS_LADDER.index(target) > EVIDENCE_STATUS_LADDER.index(current) else current


def validate_source_item(item: dict) -> dict:
    """Validate and normalise a routed source item with explicit claim quality."""
    source_id = str(item.get("source_id") or "google_news_rss")
    claim = {
        "title": item.get("title"),
        "claim_type": item.get("claim_type"),
        "numeric": item.get("numeric"),
        "locator": item.get("evidence_id") or item.get("document_id") or item.get("canonical_url") or item.get("url"),
        "document_id": item.get("document_id"),
        "evidence_id": item.get("evidence_id"),
    }
    quality = assess_claim(
        source_id=source_id,
        claim=claim,
        text=item.get("text") or item.get("summary") or item.get("title") or "",
        source_url=item.get("url"),
        accessible=bool(item.get("accessible")),
        corroborating_independent_sources=int(item.get("independent_corroborating_sources") or 0),
        conflicting_sources=int(item.get("conflicting_sources") or 0),
    )
    return {
        "source_quality": quality,
        "claim_type": quality["claim_type"],
        "evidence_status": quality["evidence_status"],
        "discovery_only": quality["recommended_use"] == "discovery_lead_only",
        "numeric_use_allowed": quality["quantitative_use_allowed"],
    }


# Entitlement probing ---------------------------------------------------------------------------


def _classify_http_status(status: int, *, provider: str, payload: dict | None = None) -> str:
    payload = payload if isinstance(payload, dict) else {}
    if status in {401, 403}:
        return "missing_entitlement"
    if status == 429:
        return "rate_limited"
    if status in {404, 410}:
        return "discontinued_endpoint"
    if status >= 500:
        return "temporary_provider_failure"
    if status == 200:
        for marker in ("information", "note", "error", "premium", "subscription"):
            if marker in payload and marker in ("error", "note", "information"):
                message = str(payload.get(marker)).lower()
                if "premium" in message or "subscription" in message or "legacy endpoint" in message:
                    return "missing_entitlement"
                if "rate limit" in message or "25 requests" in message or "api call frequency" in message:
                    return "rate_limited"
                if "invalid" in message and "key" in message:
                    return "unavailable_credentials"
                if "not available" in message or "not found" in message:
                    return "insufficient_coverage"
        if provider == "finnhub" and not payload:
            return "insufficient_coverage"
        return "operational"
    return "unsupported_query"


def probe_source_entitlements(
    *,
    http,
    source_ids: list[str] | None = None,
    as_of: str | None = None,
    cik: str = "0000320193",
) -> dict:
    """Probe a bounded subset of routes and record capability evidence honestly.

    One failing provider never invalidates successful evidence from another route.
    """
    as_of = as_of or datetime.now(UTC).date().isoformat()
    source_ids = source_ids or ["sec_edgar", "federal_register", "federal_reserve", "ecb", "gdelt", "google_news_rss", "finnhub", "fred", "eia", "gdelt"]
    results: dict[str, dict] = {}
    for source_id in dict.fromkeys(source_ids):
        if source_id not in SOURCE_CATALOG:
            results[source_id] = {
                "source_id": source_id,
                "route_capability": [],
                "status": "unsupported_query",
                "detail": "unknown source id",
                "operational": False,
                "http_attempts": 0,
                "http_successes": 0,
            }
            continue
        descriptor = get_source(source_id)
        credential_env = descriptor.get("credential_env")
        key_present = bool(env(credential_env)) if credential_env else True
        result = {
            "source_id": source_id,
            "route_capability": descriptor["routes"],
            "credential_required": bool(credential_env),
            "credential_env": credential_env,
            "credential_present": key_present,
            "checked_at": as_of,
            "http_attempts": 0,
            "http_successes": 0,
        }
        if source_id == "sec_edgar":
            contact = env("SEC_USER_AGENT_CONTACT")
            if not contact or "@" not in contact:
                result["status"] = "unavailable_credentials"
                result["detail"] = "SEC_USER_AGENT_CONTACT (declared SEC User-Agent contact) not configured"
                results[source_id] = result
                continue
        if credential_env and not key_present:
            result["status"] = "unavailable_credentials"
            result["detail"] = f"{credential_env} not configured; alternative routes remain usable"
            results[source_id] = result
            continue
        try:
            if source_id == "sec_edgar":
                url = submissions_url(cik)
                headers = {"User-Agent": sec_user_agent()}
                response = http.get(url, headers=headers, provider="sec")
                payload = response.json() if response.status == 200 else None
                status = _classify_http_status(response.status, provider="sec", payload=payload)
                result["http_attempts"], result["http_successes"] = 1, int(response.status == 200)
                result["detail"] = f"submissions HTTP {response.status}; name={((payload or {}).get('name'))}"
            elif source_id == "federal_register":
                url = "https://www.federalregister.gov/api/v1/documents.json?" + urllib.parse.urlencode({"conditions[term]": "semiconductor", "per_page": 2, "order": "newest"})
                response = http.get(url, provider="federalregister")
                payload = response.json() if response.status == 200 else None
                status = _classify_http_status(response.status, provider="federalregister", payload=payload)
                result["http_attempts"], result["http_successes"] = 1, int(response.status == 200)
                result["detail"] = f"documents HTTP {response.status}; results={((payload or {}).get('count'))}"
            elif source_id in {"federal_reserve", "ecb", "google_news_rss"}:
                endpoints = {
                    "federal_reserve": "https://www.federalreserve.gov/feeds/press_monetary.xml",
                    "ecb": "https://www.ecb.europa.eu/rss/press.html",
                    "google_news_rss": "https://news.google.com/rss/search?" + urllib.parse.urlencode({"q": "semiconductor export controls", "hl": "en-US", "gl": "US", "ceid": "US:en"}),
                }
                response = http.get(endpoints[source_id], provider=descriptor.get("provider") or "default")
                status = _classify_http_status(response.status, provider=descriptor.get("provider") or "default")
                result["http_attempts"], result["http_successes"] = 1, int(response.status == 200)
                result["detail"] = f"feed HTTP {response.status}; bytes={len(response.body)}"
            elif source_id == "gdelt":
                url = "https://api.gdeltproject.org/api/v2/doc/doc?" + urllib.parse.urlencode(
                    {"query": "semiconductor export controls", "mode": "artlist", "format": "json", "maxrecords": 3, "timespan": "7d"}
                )
                response = http.get(url, provider="gdelt")
                status = _classify_http_status(response.status, provider="gdelt")
                if response.status == 200 and not response.text().strip():
                    status = "rate_limited"
                result["http_attempts"], result["http_successes"] = 1, int(response.status == 200 and status == "operational")
                result["detail"] = f"doc API HTTP {response.status}; bytes={len(response.body)}"
            elif source_id == "finnhub":
                token = env("FINNHUB_API_KEY")
                url = "https://finnhub.io/api/v1/company-news?" + urllib.parse.urlencode({"symbol": "AAPL", "from": "2026-12-15", "to": as_of[:10], "token": token})
                response = http.get(url, provider="finnhub")
                payload = None
                try:
                    payload = response.json() if response.status == 200 else None
                except Exception:  # pylint: disable=broad-except
                    payload = None
                status = _classify_http_status(response.status, provider="finnhub", payload=payload if isinstance(payload, dict) else None)
                if response.status == 200 and isinstance(payload, list):
                    status = "operational" if payload else "insufficient_coverage"
                result["http_attempts"], result["http_successes"] = 1, int(response.status == 200)
                result["detail"] = f"company-news HTTP {response.status}; items={len(payload) if isinstance(payload, list) else None}"
            elif source_id == "fred":
                client = FredClient(http, env("FRED_API_KEY"))
                data, _meta = client.observations("DCOILBRENTEU", limit=5, sort_order="desc", observation_end=as_of[:10])
                status = "operational" if data.get("observations") else "insufficient_coverage"
                result["http_attempts"], result["http_successes"] = 1, int(status == "operational")
                result["detail"] = f"observations={len(data.get('observations') or [])}; latest={((data.get('observations') or [{}])[0].get('date'))}"
            elif source_id == "eia":
                token = env("EIA_API_KEY")
                url = "https://api.eia.gov/v2/petroleum/pri/spt/data/?" + urllib.parse.urlencode({"api_key": token, "frequency": "daily", "data[0]": "value", "length": 2})
                response = http.get(url, provider="default")
                payload = response.json() if response.status == 200 else None
                status = _classify_http_status(response.status, provider="eia", payload=payload)
                result["http_attempts"], result["http_successes"] = 1, int(response.status == 200)
                result["detail"] = f"EIA HTTP {response.status}"
            else:
                status = "unsupported_query"
                result["detail"] = "no automated entitlement probe implemented; route documented as candidate"
        except OfflineViolation:
            raise
        except Exception as exc:  # pylint: disable=broad-except
            status = "temporary_provider_failure"
            result["detail"] = f"{type(exc).__name__}: {str(exc)[:160]}"
            result["http_attempts"] = 1
        result["status"] = status
        result["operational"] = status in {"operational", "operational_with_limitations"}
        results[source_id] = result
    return {
        "schema": "m7_5_4b_source_entitlements_v1",
        "checked_at": as_of,
        "statuses": list(ENTITLEMENT_STATUSES),
        "sources": results,
        "summary": {
            "probed": len(results),
            "operational": sum(1 for row in results.values() if row.get("operational")),
            "unavailable_credentials": sum(1 for row in results.values() if row.get("status") == "unavailable_credentials"),
            "rate_limited": sum(1 for row in results.values() if row.get("status") == "rate_limited"),
            "missing_entitlement": sum(1 for row in results.values() if row.get("status") == "missing_entitlement"),
            "other": sum(1 for row in results.values() if row.get("status") not in {"operational", "operational_with_limitations", "unavailable_credentials", "rate_limited", "missing_entitlement"}),
        },
        "provider_failure_isolated": True,
    }


# Parsers and acquisition adapters ---------------------------------------------------------------


def _make_item(
    *,
    source_id: str,
    title: str,
    url: str | None,
    published: object = None,
    available: object = None,
    publisher: str | None = None,
    summary: str = "",
    text: str = "",
    accessible: bool = False,
    language: str | None = None,
    jurisdiction: list[str] | None = None,
    entities: list[str] | None = None,
    document_id: str | None = None,
    metadata: dict | None = None,
) -> dict:
    descriptor = get_source(source_id)
    canonical = _canonical_url(url)
    published_iso = _parse_date(published)
    available_iso = _parse_date(available) or published_iso
    item = {
        "item_id": _item_id(source_id, document_id or canonical or title, published_iso),
        "source_id": source_id,
        "source_family": descriptor["family"],
        "source_tier": descriptor["tier"],
        "source_name": descriptor["name"],
        "title": (title or "").strip()[:500],
        "url": url,
        "canonical_url": canonical,
        "publisher": publisher or descriptor["name"],
        "published_at": published_iso,
        "available_at": available_iso,
        "summary": (summary or "").strip()[:1200],
        "text": (text or "").strip()[:6000],
        "accessible": bool(accessible),
        "language": language,
        "jurisdiction": jurisdiction or list(descriptor.get("regions") or []),
        "entities": entities or [],
        "document_id": document_id,
        "discovery_only": descriptor["rights_class"] == "discovery_only",
        "rights": descriptor["rights"],
        "metadata": metadata or {},
    }
    item["quality"] = validate_source_item(item)
    return item


def _strip_markup(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text or "")).strip()


def acquire_gdelt_documents(*, http, query: str, days: int = 30, max_records: int = 75, as_of: str | None = None) -> dict:
    """Acquire global news discovery metadata from the GDELT DOC 2.0 API."""
    days = max(1, min(int(days or 30), 90))
    params = {"query": query, "mode": "artlist", "format": "json", "maxrecords": max(1, min(int(max_records or 75), 250)), "sort": "datedesc", "timespan": f"{days}d"}
    url = "https://api.gdeltproject.org/api/v2/doc/doc?" + urllib.parse.urlencode(params)
    result = {"source_id": "gdelt", "query": query, "request_url": url, "http_attempts": 1, "http_successes": 0, "status": "temporary_provider_failure", "items": [], "limitations": []}
    try:
        response = http.get(url, provider="gdelt")
        result["http_status"] = response.status
        if response.status != 200:
            status = _classify_http_status(response.status, provider="gdelt")
            result["status"] = status
            result["error"] = f"HTTP {response.status}"
            return result
        if not response.text().strip():
            result["status"] = "rate_limited"
            result["error"] = "empty response"
            return result
        payload = response.json()
        articles = payload.get("articles") or []
        result["http_successes"] = 1
        result["status"] = "operational" if articles else "insufficient_coverage"
        as_of_date = _parse_date(as_of) or datetime.now(UTC).isoformat()
        for article in articles:
            if not isinstance(article, dict):
                continue
            published = _parse_date(article.get("seendate"))
            if as_of and published and published[:10] > str(as_of_date)[:10]:
                continue
            result["items"].append(
                _make_item(
                    source_id="gdelt",
                    title=article.get("title") or "",
                    url=article.get("url"),
                    published=published,
                    publisher=article.get("domain"),
                    accessible=False,
                    language=article.get("language"),
                    jurisdiction=[str(article.get("sourcecountry") or "").upper()] if article.get("sourcecountry") else [],
                    metadata={
                        "domain": article.get("domain"),
                        "language": article.get("language"),
                        "sourcecountry": article.get("sourcecountry"),
                        "tone": article.get("tone"),
                        "socialimage": article.get("socialimage"),
                    },
                )
            )
        result["limitations"] = ["GDELT metadata, tone and media volume are discovery signals only", "not verification, materiality or calibrated probability"]
    except OfflineViolation:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        result["status"] = "rate_limited" if "429" in str(exc) else "temporary_provider_failure"
        result["error"] = redact_secrets_in_text(f"{type(exc).__name__}: {str(exc)[:160]}")
    return result


def acquire_google_news_rss(*, http, query: str, max_items: int = 20, as_of: str | None = None) -> dict:
    """Acquire public Google News RSS discovery items (never primary evidence)."""
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode({"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"})
    result = {"source_id": "google_news_rss", "query": query, "request_url": url, "http_attempts": 1, "http_successes": 0, "status": "temporary_provider_failure", "items": [], "limitations": []}
    try:
        response = http.get(url, provider="news_rss")
        result["http_status"] = response.status
        if response.status != 200:
            result["status"] = _classify_http_status(response.status, provider="news_rss")
            return result
        root = ET.fromstring(response.body)
        result["http_successes"] = 1
        items = root.findall(".//item")
        result["status"] = "operational" if items else "insufficient_coverage"
        for node in items[: max(1, int(max_items or 20))]:
            title = node.findtext("title") or ""
            link = node.findtext("link")
            summary = _strip_markup(node.findtext("description") or "")
            publisher = node.findtext("source") or "news publisher"
            published = node.findtext("pubDate")
            parsed_published = None
            if published:
                from email.utils import parsedate_to_datetime  # pylint: disable=import-outside-toplevel

                try:
                    parsed_published = parsedate_to_datetime(published)
                except (TypeError, ValueError):
                    parsed_published = None
            result["items"].append(
                _make_item(
                    source_id="google_news_rss",
                    title=title,
                    url=link,
                    published=parsed_published or published,
                    publisher=publisher,
                    summary=summary,
                    accessible=False,
                    metadata={"feed": "google_news_rss", "publisher": publisher, "query": query},
                )
            )
        result["limitations"] = ["Google News RSS is unofficial, potentially unstable and discovery-only", "a headline or snippet is never primary evidence"]
    except OfflineViolation:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        result["status"] = "temporary_provider_failure"
        result["error"] = redact_secrets_in_text(f"{type(exc).__name__}: {str(exc)[:160]}")
    return result


def acquire_finnhub_company_news(*, http, symbol: str, from_date: str, to_date: str, token: str | None = None) -> dict:
    """Acquire Finnhub company-news metadata/links using existing entitlement."""
    token = token or env("FINNHUB_API_KEY")
    result = {
        "source_id": "finnhub",
        "symbol": symbol,
        "http_attempts": 0,
        "http_successes": 0,
        "status": "unavailable_credentials",
        "items": [],
        "limitations": ["provider metadata only; verify entitlement before relying on coverage"],
    }
    if not token:
        return result
    url = "https://finnhub.io/api/v1/company-news?" + urllib.parse.urlencode({"symbol": symbol, "from": from_date, "to": to_date, "token": token})
    result["request_url"] = redact_url_secrets(url)
    try:
        response = http.get(url, provider="finnhub")
        result["http_attempts"] = 1
        result["http_status"] = response.status
        if response.status != 200:
            result["status"] = _classify_http_status(response.status, provider="finnhub")
            return result
        payload = response.json()
        result["http_successes"] = 1
        result["status"] = "operational" if isinstance(payload, list) and payload else "insufficient_coverage"
        for row in payload if isinstance(payload, list) else []:
            if not isinstance(row, dict):
                continue
            ts = row.get("datetime")
            published = datetime.fromtimestamp(int(ts), UTC) if isinstance(ts, (int, float)) else None
            result["items"].append(
                _make_item(
                    source_id="finnhub",
                    title=row.get("headline") or "",
                    url=row.get("url"),
                    published=published,
                    publisher=row.get("source"),
                    summary=row.get("summary") or "",
                    accessible=False,
                    metadata={"id": row.get("id"), "source": row.get("source"), "related": row.get("related"), "category": row.get("category")},
                )
            )
    except Exception as exc:  # pylint: disable=broad-except
        result["http_attempts"] = max(1, result.get("http_attempts", 0))
        result["status"] = "temporary_provider_failure"
        result["error"] = redact_secrets_in_text(f"{type(exc).__name__}: {str(exc)[:160]}")
    return result


def acquire_federal_register_documents(
    *, http, query: str, days: int = 90, per_page: int = 20, document_types: list[str] | None = None, as_of: str | None = None, fetch_full_text: bool = False, max_chars: int = 12000
) -> dict:
    """Acquire Federal Register document metadata (and optional full text URL) as primary evidence."""
    params: list[tuple[str, str]] = [("conditions[term]", query), ("order", "newest"), ("per_page", str(max(1, min(int(per_page or 20), 100))))]
    if days:
        start = (datetime.now(UTC).date() - timedelta(days=int(days))).isoformat()
        params.extend([("conditions[publication_date][gte]", start), ("conditions[publication_date][lte]", as_of[:10] if as_of else datetime.now(UTC).date().isoformat())])
    for doc_type in document_types or []:
        params.append(("conditions[type][]", doc_type))
    url = "https://www.federalregister.gov/api/v1/documents.json?" + urllib.parse.urlencode(params)
    result = {
        "source_id": "federal_register",
        "query": query,
        "request_url": url,
        "http_attempts": 1,
        "http_successes": 0,
        "status": "temporary_provider_failure",
        "items": [],
        "limitations": ["publication is not necessarily effectiveness; check type and effective date"],
    }
    try:
        response = http.get(url, provider="federalregister")
        result["http_status"] = response.status
        if response.status != 200:
            result["status"] = _classify_http_status(response.status, provider="federalregister")
            return result
        payload = response.json()
        result["http_successes"] = 1
        rows = payload.get("results") or []
        result["status"] = "operational" if rows else "insufficient_coverage"
        for row in rows:
            if not isinstance(row, dict):
                continue
            doc_type = str(row.get("type") or "")
            stage = {
                "Rule": "enacted",
                "Final Rule": "enacted",
                "Proposed Rule": "proposed",
                "Notice": "announced",
                "Presidential Document": "announced",
            }.get(doc_type, "announced")
            agencies = [agency.get("name") if isinstance(agency, dict) else str(agency) for agency in (row.get("agencies") or [])]
            publication_date = str(row.get("publication_date") or "")
            date_parts = publication_date.split("-")
            fallback_raw_text_url = (
                f"https://www.federalregister.gov/documents/full_text/text/{date_parts[0]}/{date_parts[1]}/{date_parts[2]}/{row.get('document_number')}.txt"
                if row.get("document_number") and len(date_parts) == 3
                else None
            )
            raw_text_url = row.get("raw_text_url") or fallback_raw_text_url or row.get("body_html_url")
            text = row.get("abstract") or ""
            metadata = {
                "document_number": row.get("document_number"),
                "type": doc_type,
                "lifecycle_stage": stage,
                "agencies": agencies,
                "effective_on": row.get("effective_on"),
                "publication_date": row.get("publication_date"),
                "signing_date": row.get("signing_date"),
                "raw_text_url": raw_text_url,
                "citation": row.get("citation"),
                "docket_ids": row.get("docket_ids"),
                "substantive_sections_acquired": False,
            }
            if fetch_full_text and raw_text_url:
                full = _fetch_substantive_document(http=http, url=raw_text_url, provider="federalregister", max_chars=max_chars)
                if full.get("substantive"):
                    text = full["excerpt"]
                    metadata.update(
                        {
                            "substantive_sections_acquired": True,
                            "substantive": True,
                            "substantive_chars": full["substantive_chars"],
                            "boilerplate_ratio": full["boilerplate_ratio"],
                            "effective_dates": full.get("effective_dates") or ([row.get("effective_on")] if row.get("effective_on") else []),
                            "substantive_section_count": len(full.get("sections") or []),
                            "full_text_url": raw_text_url,
                        }
                    )
                    result["http_attempts"] = max(result.get("http_attempts", 0), 0) + int(full.get("http_attempts") or 0)
                    result["http_successes"] = result.get("http_successes", 0) + int(full.get("http_successes") or 0)
                else:
                    metadata["substantive_acquisition_status"] = full.get("status")
            result["items"].append(
                _make_item(
                    source_id="federal_register",
                    title=row.get("title") or "",
                    url=row.get("html_url") or row.get("pdf_url") or raw_text_url,
                    published=row.get("publication_date"),
                    available=row.get("publication_date"),
                    publisher="US Federal Register",
                    summary=row.get("abstract") or (text[:600] if text else ""),
                    text=text,
                    accessible=bool(raw_text_url or row.get("html_url")) if fetch_full_text and metadata.get("substantive_sections_acquired") else bool(row.get("html_url") or raw_text_url),
                    jurisdiction=["US"],
                    document_id=row.get("document_number"),
                    metadata=metadata,
                )
            )
    except OfflineViolation:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        result["status"] = "temporary_provider_failure"
        result["error"] = redact_secrets_in_text(f"{type(exc).__name__}: {str(exc)[:160]}")
    return result


def acquire_sec_company_events(
    *,
    http,
    cik: str | int,
    forms: list[str] | None = None,
    days: int = 90,
    as_of: str | None = None,
    max_filings: int = 20,
    substantive_excerpts: bool = False,
    max_excerpts: int = 5,
    max_chars: int = 8000,
) -> dict:
    """Acquire recent SEC filing metadata (8-K/6-K/10-Q/10-K etc.) using the existing SEC client."""
    forms = [str(form).upper() for form in (forms or ["8-K", "6-K", "10-Q", "10-K", "20-F", "40-F"])]
    result = {
        "source_id": "sec_edgar",
        "cik": padded_cik(cik),
        "forms": forms,
        "http_attempts": 1,
        "http_successes": 0,
        "status": "temporary_provider_failure",
        "items": [],
        "limitations": ["filing metadata requires bounded document acquisition for substantive claims", "boilerplate risk factors are not new events"],
    }
    try:
        client = SecEdgarClient(http)
        payload, response = client.fetch_submissions(cik)
        result["http_status"] = response.status
        result["http_successes"] = 1
        snapshot = SecCompanySnapshot({"cik": padded_cik(cik), "submissions": payload})
        cutoff = (date.fromisoformat(as_of[:10]) if as_of else date.today()) - timedelta(days=int(days or 90))
        filings = [filing for filing in snapshot.filings if filing.form in forms and filing.filing_date >= cutoff]
        filings = sorted(filings, key=lambda filing: (filing.filing_date, filing.accession), reverse=True)[: max(1, int(max_filings or 20))]
        result["status"] = "operational" if filings else "insufficient_coverage"
        result["company_name"] = payload.get("name")
        excerpt_budget = max(0, int(max_excerpts or 0))
        for filing in filings:
            item = filing.to_dict()
            metadata = {
                "cik": padded_cik(cik),
                "accession": filing.accession,
                "form": filing.form,
                "filing_date": filing.filing_date.isoformat(),
                "report_date": filing.report_date.isoformat() if filing.report_date else None,
                "items": filing.items,
                "primary_document": filing.primary_document,
                "is_xbrl": filing.is_xbrl,
                "contains_boilerplate_only": False,
                "metadata_only": True,
            }
            accessible = False
            text = ""
            summary = f"Form {filing.form} filing with items {filing.items or 'n/a'}"
            if substantive_excerpts and excerpt_budget > 0 and filing.form in {"8-K", "6-K"}:
                excerpt_budget -= 1
                substance = acquire_sec_filing_substance(
                    http=http,
                    cik=cik,
                    accession=filing.accession,
                    primary_document=filing.primary_document,
                    forms=filing.form,
                    max_chars=max_chars,
                )
                if substance.get("substantive"):
                    accessible = True
                    text = substance["substantive_excerpt"]
                    summary = text[:600]
                    metadata.update(
                        {
                            "metadata_only": False,
                            "substantive": True,
                            "substantive_sections_acquired": True,
                            "exhibits_found": substance.get("exhibits_found") or [],
                            "effective_dates": substance.get("effective_dates") or [],
                            "documents_fetched": substance.get("documents_fetched") or [],
                            "substantive_chars": len(text),
                            "boilerplate_ratio": substance.get("boilerplate_ratio"),
                        }
                    )
                else:
                    metadata["substantive_acquisition_status"] = substance.get("status")
            result["items"].append(
                _make_item(
                    source_id="sec_edgar",
                    title=f"{payload.get('name') or cik} {filing.form} filed {filing.filing_date.isoformat()}",
                    url=item.get("source_url") or filing.source_url,
                    published=filing.accepted_at,
                    available=filing.accepted_at,
                    publisher="SEC EDGAR",
                    summary=summary,
                    text=text,
                    accessible=accessible,
                    jurisdiction=["US"],
                    document_id=filing.accession,
                    metadata=metadata,
                )
            )
    except OfflineViolation:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        status_hint = str(exc).lower()
        result["status"] = "missing_entitlement" if "user-agent" in status_hint else ("temporary_provider_failure" if "timeout" in status_hint or "connection" in status_hint else result["status"])
        result["error"] = redact_secrets_in_text(f"{type(exc).__name__}: {str(exc)[:160]}")
    return result


def _fetch_substantive_document(*, http, url: str, provider: str = "default", max_chars: int = 12000) -> dict:
    """Fetch a public document and extract substantive prose rather than a cover page."""
    result = {
        "url": url,
        "status": "temporary_provider_failure",
        "excerpt": "",
        "substantive": False,
        "substantive_chars": 0,
        "boilerplate_ratio": 1.0,
        "sections": [],
        "effective_dates": [],
        "http_attempts": 1,
        "http_successes": 0,
    }
    try:
        response = http.get(url, provider=provider)
        result["http_status"] = response.status
        if response.status != 200:
            result["status"] = _classify_http_status(response.status, provider=provider)
            return result
        result["http_successes"] = 1
        raw = response.body.decode("utf-8", errors="replace") if isinstance(response.body, (bytes, bytearray)) else str(response.body or "")
        plain = raw if "<" in raw else re.sub(r"[ \t]+", " ", raw)
        composed = compose_substantive_excerpt(plain, max_chars=max_chars)
        result.update(
            {
                "status": "operational" if composed["substantive"] else "insufficient_coverage",
                "excerpt": composed["excerpt"],
                "substantive": composed["substantive"],
                "substantive_chars": composed["substantive_chars"],
                "boilerplate_ratio": composed["boilerplate_ratio"],
                "sections": composed["sections"],
                "effective_dates": composed["effective_dates"],
            }
        )
        return result
    except OfflineViolation:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        result["error"] = redact_secrets_in_text(f"{type(exc).__name__}: {str(exc)[:160]}")
        return result


def _sec_filing_base_url(cik: str | int, accession: str) -> str:
    cik_digits = str(int(padded_cik(cik)))
    accession_clean = str(accession or "").replace("-", "")
    return f"https://www.sec.gov/Archives/edgar/data/{cik_digits}/{accession_clean}"


def acquire_sec_filing_substance(
    *,
    http,
    cik: str | int,
    accession: str,
    primary_document: str | None = None,
    forms: str | None = None,
    max_chars: int = 12000,
    max_documents: int = 2,
) -> dict:
    """Acquire substantially complete SEC filing content, preferring exhibits such as EX-99.1.

    A cover page establishes only that a form was filed. This routine inspects the filing index,
    selects exhibits (earnings releases, material agreements, press releases) before the cover-page
    primary document, strips boilerplate and returns substantive sections with provenance.
    """
    accession = str(accession or "").strip()
    base_url = _sec_filing_base_url(cik, accession)
    index_url = f"{base_url}/index.json"
    result = {
        "schema": "m7_5_4b_1_sec_filing_substance_v1",
        "source_id": "sec_edgar",
        "cik": padded_cik(cik),
        "accession": accession,
        "forms": forms,
        "filing_index_url": index_url,
        "filing_url": base_url,
        "status": "temporary_provider_failure",
        "http_attempts": 1,
        "http_successes": 0,
        "documents_fetched": [],
        "exhibits_found": [],
        "substantive": False,
        "substantive_excerpt": "",
        "substantive_sections": [],
        "effective_dates": [],
        "boilerplate_ratio": 1.0,
        "provenance": {"source_id": "sec_edgar", "accession": accession, "index_url": index_url},
    }
    if not accession:
        result["status"] = "unsupported_query"
        result["error"] = "missing_accession"
        return result
    entries: list[dict] = []
    try:
        index_response = http.get(index_url, provider="sec")
        result["index_http_status"] = index_response.status
        if index_response.status == 200:
            result["http_successes"] += 1
            payload = index_response.json() if hasattr(index_response, "json") else json.loads(index_response.body)
            directory = payload.get("directory") if isinstance(payload, dict) else {}
            raw_entries = directory.get("item") if isinstance(directory, dict) else []
            entries = [entry for entry in (raw_entries or []) if isinstance(entry, dict) and entry.get("name")]
        else:
            # SEC's archival index.json endpoint can return 403 for valid filings; parse the human
            # filing index page instead so exhibits (e.g. EX-99.1 earnings releases) are still found.
            index_html_url = f"{base_url}/{accession}-index.htm"
            html_response = http.get(index_html_url, provider="sec")
            result["index_html_http_status"] = html_response.status
            if html_response.status == 200:
                result["http_successes"] += 1
                html_text = html_response.text() if hasattr(html_response, "text") else html_response.body.decode("utf-8", errors="replace")
                result["index_html_url"] = index_html_url
                names = []
                for href in re.findall(r'href="([^"]+\.(?:htm|html|txt))"', html_text, flags=re.IGNORECASE):
                    name = href.split("?doc=")[-1].rstrip("/").split("/")[-1]
                    if name and name not in names and not name.lower().startswith("index"):
                        names.append(name)
                entries = [{"name": name, "type": "filing_document"} for name in names]
    except OfflineViolation:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        result["index_error"] = redact_secrets_in_text(f"{type(exc).__name__}: {str(exc)[:120]}")
    if not entries and primary_document:
        entries = [{"name": primary_document, "type": "primary"}]
    human_entries = [entry for entry in entries if str(entry.get("name") or "").lower().endswith((".htm", ".html", ".txt"))]
    for entry in human_entries:
        name = str(entry.get("name"))
        lowered = name.lower()
        if any(token in lowered for token in ("ex-99", "ex99", "exhibit99", "ex_99")):
            result["exhibits_found"].append(name)

    def _rank(entry: dict) -> tuple[int, int, str]:
        name = str(entry.get("name") or "")
        lowered = name.lower()
        if "ex-99.1" in lowered or "ex99-1" in lowered or "ex991" in lowered or "ex-99_1" in lowered:
            return (0, 0, name)
        if any(token in lowered for token in ("ex-99", "ex99", "exhibit99", "ex_99")):
            return (1, 0, name)
        if primary_document and lowered == primary_document.lower():
            return (2, 0, name)
        if lowered.endswith((".htm", ".html")):
            return (3, len(name), name)
        return (4, len(name), name)

    selected = sorted(human_entries, key=_rank)[: max(1, min(int(max_documents or 2), 4))]
    if primary_document and not any(str(entry.get("name")).lower() == primary_document.lower() for entry in selected):
        selected.append({"name": primary_document, "type": "primary"})
    combined_sections: list[str] = []
    fetched = []
    effective_dates: set[str] = set()
    best_ratio = 1.0
    for entry in selected:
        name = str(entry.get("name"))
        url = f"{base_url}/{name}"
        fetched_result = _fetch_substantive_document(http=http, url=url, provider="sec", max_chars=max_chars)
        result["http_successes"] += int(fetched_result.get("http_successes") or 0)
        result["http_attempts"] = max(result.get("http_attempts", 0), 0) + (1 if fetched_result.get("http_attempts") else 0)
        fetched.append(
            {
                "name": name,
                "url": url,
                "role": "exhibit" if name in result["exhibits_found"] else ("primary_document" if primary_document and name.lower() == primary_document.lower() else "filing_document"),
                "status": fetched_result.get("status"),
                "substantive": bool(fetched_result.get("substantive")),
                "substantive_chars": fetched_result.get("substantive_chars") or 0,
                "boilerplate_ratio": fetched_result.get("boilerplate_ratio"),
            }
        )
        if fetched_result.get("substantive"):
            for section in fetched_result.get("sections") or []:
                label = f"[{name}] {section}"
                combined_sections.append(label)
            effective_dates.update(fetched_result.get("effective_dates") or [])
            best_ratio = min(best_ratio, float(fetched_result.get("boilerplate_ratio") or 1.0))
    result["documents_fetched"] = fetched
    result["substantive_sections"] = combined_sections[:80]
    excerpt = "\n".join(combined_sections)
    result["substantive_excerpt"] = excerpt[:max_chars]
    result["substantive"] = len(result["substantive_excerpt"]) >= 100
    result["effective_dates"] = sorted(effective_dates)
    result["boilerplate_ratio"] = round(best_ratio, 4)
    result["status"] = "operational" if result["substantive"] else ("insufficient_coverage" if any(row.get("status") == "operational" for row in fetched) else "temporary_provider_failure")
    return result


def _parse_feed_items(*, http, url: str, source_id: str, provider: str, limit: int = 30, as_of: str | None = None) -> dict:
    result = {"source_id": source_id, "request_url": url, "http_attempts": 1, "http_successes": 0, "status": "temporary_provider_failure", "items": [], "limitations": []}
    try:
        response = http.get(url, provider=provider)
        result["http_status"] = response.status
        if response.status != 200:
            result["status"] = _classify_http_status(response.status, provider=provider)
            return result
        root = ET.fromstring(response.body)
        result["http_successes"] = 1
        entries = root.findall(".//item")
        if not entries:
            entries = root.findall(".//{http://www.w3.org/2005/Atom}entry")
        result["status"] = "operational" if entries else "insufficient_coverage"
        for node in entries[: max(1, int(limit or 30))]:
            atom = node.tag.endswith("}entry")
            link = None
            if atom:
                for child in node.findall("{http://www.w3.org/2005/Atom}link"):
                    if child.attrib.get("href"):
                        link = child.attrib["href"]
                        break
                title = node.findtext("{http://www.w3.org/2005/Atom}title") or ""
                published = node.findtext("{http://www.w3.org/2005/Atom}updated") or node.findtext("{http://www.w3.org/2005/Atom}published")
                summary = _strip_markup(node.findtext("{http://www.w3.org/2005/Atom}summary") or "")
            else:
                link = node.findtext("link")
                title = node.findtext("title") or ""
                published = node.findtext("pubDate")
                summary = _strip_markup(node.findtext("description") or "")
            parsed_published = _parse_date(published)
            if not parsed_published and published:
                from email.utils import parsedate_to_datetime  # pylint: disable=import-outside-toplevel

                try:
                    parsed_published = parsedate_to_datetime(published).astimezone(UTC).isoformat()
                except (TypeError, ValueError):
                    parsed_published = None
            if as_of and parsed_published and parsed_published[:10] > str(as_of)[:10]:
                continue
            result["items"].append(
                _make_item(
                    source_id=source_id,
                    title=title,
                    url=link,
                    published=parsed_published,
                    publisher=get_source(source_id)["name"],
                    summary=summary,
                    accessible=bool(link),
                    metadata={"feed_url": url},
                )
            )
    except OfflineViolation:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        result["status"] = "temporary_provider_failure"
        result["error"] = redact_secrets_in_text(f"{type(exc).__name__}: {str(exc)[:160]}")
    return result


def acquire_federal_reserve_releases(*, http, as_of: str | None = None, limit: int = 30) -> dict:
    """Acquire Federal Reserve monetary-policy release feed metadata."""
    result = _parse_feed_items(http=http, url="https://www.federalreserve.gov/feeds/press_monetary.xml", source_id="federal_reserve", provider="default", limit=limit, as_of=as_of)
    result["limitations"] = ["separate actual decisions from commentary and market expectations"]
    return result


def acquire_ecb_releases(*, http, as_of: str | None = None, limit: int = 30) -> dict:
    """Acquire ECB press feed metadata."""
    result = _parse_feed_items(http=http, url="https://www.ecb.europa.eu/rss/press.html", source_id="ecb", provider="ecb", limit=limit, as_of=as_of)
    result["limitations"] = ["distinguish decisions from speeches/commentary"]
    return result


def acquire_fred_series_points(
    *,
    http,
    series_id: str,
    observation_start: str | None = None,
    observation_end: str | None = None,
    realtime_start: str | None = None,
    realtime_end: str | None = None,
    limit: int = 120,
    api_key: str | None = None,
    as_of: str | None = None,
    sort_order: str | None = None,
) -> dict:
    """Acquire FRED/ALFRED points with vintage metadata for point-in-time macro evaluation.

    Without an explicit observation start/end, the bounded latest observations at ``as_of`` are
    requested (descending order) so acquisition does not silently return 1980s history.
    """
    key = api_key or env("FRED_API_KEY")
    if not observation_start and not observation_end and as_of:
        observation_end = str(as_of)[:10]
    effective_sort = sort_order or ("desc" if not observation_start and observation_end else "asc")
    result = {
        "source_id": "fred",
        "series_id": series_id,
        "http_attempts": 1,
        "http_successes": 0,
        "status": "unavailable_credentials",
        "observations": [],
        "limitations": ["preserve realtime/vintage metadata"],
    }
    if not key:
        return result
    try:
        client = FredClient(http, key)
        data, meta = client.observations(
            series_id,
            observation_start=observation_start,
            observation_end=observation_end,
            realtime_start=realtime_start,
            realtime_end=realtime_end,
            limit=min(int(limit or 120), 10000),
            sort_order=effective_sort,
        )
        result["http_successes"] = 1
        result["observations"] = data.get("observations") or []
        result["status"] = "operational" if result["observations"] else "insufficient_coverage"
        result["source_url"] = meta.get("source_url")
    except OfflineViolation:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        result["status"] = "temporary_provider_failure"
        result["error"] = redact_secrets_in_text(f"{type(exc).__name__}: {str(exc)[:160]}")
    return result


def acquire_source_bundle(*, http, requests: list[dict], as_of: str | None = None) -> dict:
    """Route a list of acquisition requests to their adapters and aggregate honest outcomes.

    Each request is a dict with ``source_id`` and adapter-specific arguments. One provider failure
    never invalidates evidence acquired from other sources.
    """
    handlers = {
        "gdelt": acquire_gdelt_documents,
        "google_news_rss": acquire_google_news_rss,
        "finnhub": acquire_finnhub_company_news,
        "federal_register": acquire_federal_register_documents,
        "sec_edgar": acquire_sec_company_events,
        "federal_reserve": acquire_federal_reserve_releases,
        "ecb": acquire_ecb_releases,
        "fred": acquire_fred_series_points,
    }
    results = []
    items = []
    for request in requests or []:
        if not isinstance(request, dict):
            continue
        source_id = str(request.get("source_id") or "")
        handler = handlers.get(source_id)
        if handler is None:
            results.append({"source_id": source_id, "status": "unsupported_query", "http_attempts": 0, "http_successes": 0, "items": [], "error": "source adapter not implemented"})
            continue
        kwargs = {key: value for key, value in request.items() if key != "source_id"}
        kwargs["http"] = http
        if source_id != "finnhub" and "as_of" not in kwargs and as_of is not None:
            kwargs["as_of"] = as_of
        try:
            outcome = handler(**kwargs)
        except OfflineViolation:
            raise
        except TypeError as exc:
            outcome = {"source_id": source_id, "status": "unsupported_query", "http_attempts": 0, "http_successes": 0, "items": [], "error": f"unsupported arguments: {exc}"}
        except Exception as exc:  # pylint: disable=broad-except
            outcome = {
                "source_id": source_id,
                "status": "temporary_provider_failure",
                "http_attempts": 1,
                "http_successes": 0,
                "items": [],
                "error": redact_secrets_in_text(f"{type(exc).__name__}: {exc}"),
            }
        results.append(outcome)
        items.extend(outcome.get("items") or [])
    deduped = {}
    for item in items:
        key = item.get("canonical_url") or item.get("document_id") or item.get("item_id")
        deduped.setdefault(key, item)
    return {
        "schema": "m7_5_4b_source_acquisition_v1",
        "as_of": as_of,
        "requests": len(requests or []),
        "results": results,
        "items": list(deduped.values()),
        "summary": {
            "providers_attempted": len(results),
            "providers_operational": sum(1 for row in results if row.get("status") in {"operational", "operational_with_limitations"}),
            "provider_errors": sum(1 for row in results if row.get("status") not in {"operational", "operational_with_limitations", "insufficient_coverage"}),
            "http_attempts": sum(int(row.get("http_attempts") or 0) for row in results),
            "http_successes": sum(int(row.get("http_successes") or 0) for row in results),
            "unique_items": len(deduped),
            "discovery_only_items": sum(1 for item in deduped.values() if item.get("discovery_only")),
            "primary_items": sum(1 for item in deduped.values() if not item.get("discovery_only") and item.get("accessible")),
        },
    }


def acquire_document_excerpt(
    *,
    http,
    url: str,
    source_id: str,
    max_chars: int = 4000,
    provider: str | None = None,
) -> dict:
    """Fetch a bounded plain-text excerpt from an original primary source URL.

    Excerpts are permitted only when the source rights allow excerpts; full-text storage and
    redistribution remain restricted. Access controls, paywalls and robots restrictions are never
    bypassed: only public official/publisher URLs acquire successfully through the normal HTTP layer.
    """
    descriptor = get_source(source_id)
    rights = descriptor["rights"]
    result = {
        "schema": "m7_5_4b_document_excerpt_v1",
        "source_id": source_id,
        "url": url,
        "http_attempts": 0,
        "http_successes": 0,
        "status": "refused",
        "accessible": False,
        "text_excerpt": "",
        "chars_total": 0,
        "excerpt_chars": 0,
        "rights": rights,
        "provenance": {"source_id": source_id, "url": url, "source_name": descriptor["name"]},
    }
    if not url or not str(url).startswith(("http://", "https://")):
        result["status"] = "unsupported_query"
        result["error"] = "invalid_url"
        return result
    if not rights.get("excerpt_allowed") or not rights.get("derived_factual_observations_allowed"):
        result["status"] = "access_restricted"
        result["error"] = "source_rights_do_not_allow_excerpts_or_derived_observations"
        return result
    parsed_host = urllib.parse.urlsplit(url).hostname or ""
    allowed_public_suffixes = (
        "sec.gov",
        "federalregister.gov",
        "govinfo.gov",
        "federalreserve.gov",
        "ecb.europa.eu",
        "europa.eu",
        "gov.uk",
        "bis.gov",
        "treasury.gov",
        "eia.gov",
        "imf.org",
        "worldbank.org",
        "oecd.org",
        "wto.org",
        "nato.int",
        "bundesregierung.de",
        "bmvg.de",
        "bundeswehr.de",
        "defense.gouv.fr",
        "gouvernement.fr",
        "parliament.uk",
        "rheinmetall.com",
        "leonardo.com",
        "baesystems.com",
        "airbus.com",
        "thalesgroup.com",
        "saab.com",
        "asml.com",
        "adobe.com",
        "delta.com",
        "netflix.com",
        "government.se",
        "government.no",
        "valtioneuvosto.fi",
    )
    if not any(parsed_host == suffix or parsed_host.endswith("." + suffix) for suffix in allowed_public_suffixes):
        result["status"] = "access_restricted"
        result["error"] = "domain_not_in_primary_public_allowlist"
        return result
    try:
        response = http.get(url, provider=provider or descriptor.get("provider") or "default")
        result["http_attempts"] = 1
        result["http_status"] = response.status
        if response.status != 200:
            result["status"] = _classify_http_status(response.status, provider=provider or descriptor.get("provider") or "default")
            return result
        result["http_successes"] = 1
        raw = response.body.decode("utf-8", errors="replace") if isinstance(response.body, (bytes, bytearray)) else str(response.body or "")
        plain = raw
        composed = compose_substantive_excerpt(plain, max_chars=max(200, min(int(max_chars or 4000), 20000)))
        result["chars_total"] = len(plain)
        result["accessible"] = composed["substantive"]
        result["status"] = "operational" if composed["substantive"] else "insufficient_coverage"
        result["text_excerpt"] = composed["excerpt"]
        result["excerpt_chars"] = len(result["text_excerpt"])
        result["substantive"] = composed["substantive"]
        result["substantive_chars"] = composed["substantive_chars"]
        result["boilerplate_ratio"] = composed["boilerplate_ratio"]
        result["substantive_sections"] = composed["sections"]
        result["effective_dates"] = composed["effective_dates"]
        result["excerpt_is_derived_factual_observation"] = True
        result["boilerplate_removed"] = True
        return result
    except OfflineViolation:
        raise
    except Exception as exc:  # pylint: disable=broad-except
        result["status"] = "temporary_provider_failure"
        result["error"] = redact_secrets_in_text(f"{type(exc).__name__}: {str(exc)[:160]}")
        return result


def acquire_primary_evidence_candidates(
    *,
    http,
    cik: str | int | None = None,
    issuer_ir_url: str | None = None,
    issuer_ir_published_at: str | None = None,
    forms: list[str] | None = None,
    days: int = 90,
    as_of: str | None = None,
    max_filings: int = 10,
    max_excerpts: int = 3,
    max_chars: int = 8000,
) -> dict:
    """Bounded primary-evidence recovery for a material-headline follow-up (Milestone 7.5.5 WP1.3).

    Routes, in order: SEC EDGAR filings for ``cik`` with substantive 8-K/6-K excerpts, then one
    caller-verified official issuer-IR document at ``issuer_ir_url`` through the existing primary
    excerpt allowlist. No route is invented from a ticker and no access control is bypassed.

    Offline behaviour is explicit: the supplied ``http`` client is expected to be cache-backed in
    offline mode. An ``OfflineViolation`` from that client is recorded per route as
    ``offline_cache_miss`` (never retried live, never silently swallowed into success); other
    routes may still contribute cached evidence. Bounds are clamped so a follow-up can never
    turn into an unbounded crawl.
    """
    routes: list[dict] = []
    items: list[dict] = []
    bounded_filings = max(1, min(int(max_filings or 10), 20))
    bounded_excerpts = max(0, min(int(max_excerpts or 0), 5))
    if cik:
        route = {"route": "sec_edgar", "source_id": "sec_edgar", "status": "temporary_provider_failure", "http_attempts": 0, "http_successes": 0, "item_count": 0}
        try:
            outcome = acquire_sec_company_events(
                http=http,
                cik=cik,
                forms=forms or ["8-K", "6-K"],
                days=max(1, min(int(days or 90), 365)),
                as_of=as_of,
                max_filings=bounded_filings,
                substantive_excerpts=True,
                max_excerpts=bounded_excerpts,
                max_chars=max(1000, min(int(max_chars or 8000), 12000)),
            )
            route.update(
                {
                    "status": outcome.get("status"),
                    "http_attempts": outcome.get("http_attempts"),
                    "http_successes": outcome.get("http_successes"),
                    "http_status": outcome.get("http_status"),
                    "item_count": len(outcome.get("items") or []),
                }
            )
            if outcome.get("error"):
                route["error"] = outcome["error"]
            items.extend(outcome.get("items") or [])
        except OfflineViolation as exc:
            route.update({"status": "offline_cache_miss", "http_attempts": 1, "error": redact_secrets_in_text(f"OfflineViolation: {str(exc)[:160]}")})
        except Exception as exc:  # pylint: disable=broad-except
            route["error"] = redact_secrets_in_text(f"{type(exc).__name__}: {str(exc)[:160]}")
        routes.append(route)
    if issuer_ir_url:
        route = {"route": "issuer_ir", "source_id": "issuer_ir", "status": "access_restricted", "http_attempts": 0, "http_successes": 0, "item_count": 0, "url": issuer_ir_url}
        try:
            excerpt = acquire_document_excerpt(http=http, url=issuer_ir_url, source_id="issuer_ir", max_chars=max_chars)
            route.update(
                {
                    "status": excerpt.get("status"),
                    "http_attempts": excerpt.get("http_attempts"),
                    "http_successes": excerpt.get("http_successes"),
                    "http_status": excerpt.get("http_status"),
                }
            )
            if excerpt.get("error"):
                route["error"] = excerpt["error"]
            if excerpt.get("accessible") and excerpt.get("text_excerpt"):
                items.append(
                    _make_item(
                        source_id="issuer_ir",
                        title=f"Official issuer release {issuer_ir_url}",
                        url=issuer_ir_url,
                        published=issuer_ir_published_at,
                        available=issuer_ir_published_at,
                        publisher="Official issuer investor relations",
                        summary=str(excerpt.get("text_excerpt") or "")[:1200],
                        text=str(excerpt.get("text_excerpt") or ""),
                        accessible=True,
                        document_id=issuer_ir_url,
                        metadata={"verified_issuer_ir_url": True, "excerpt_status": excerpt.get("status")},
                    )
                )
                route["item_count"] = 1
        except OfflineViolation as exc:
            route.update({"status": "offline_cache_miss", "http_attempts": 1, "error": redact_secrets_in_text(f"OfflineViolation: {str(exc)[:160]}")})
        except Exception as exc:  # pylint: disable=broad-except
            route["error"] = redact_secrets_in_text(f"{type(exc).__name__}: {str(exc)[:160]}")
        routes.append(route)
    deduped: dict[str, dict] = {}
    for item in items:
        deduped.setdefault(str(item.get("canonical_url") or item.get("document_id") or item.get("item_id")), item)
    return {
        "schema": "m7_5_5_primary_evidence_candidates_v1",
        "as_of": as_of,
        "cik": padded_cik(cik) if cik else None,
        "routes": routes,
        "items": list(deduped.values()),
        "limitations": [
            "bounded follow-up routes only: SEC 8-K/6-K substantive excerpts and one verified issuer-IR document",
            "offline cache misses are recorded per route; no live request is attempted after an OfflineViolation",
            "candidates still require entity, date, subject and tier validation before any upgrade",
        ],
    }
