# pylint: disable=cell-var-from-loop,consider-using-enumerate,expression-not-assigned,import-outside-toplevel,line-too-long,missing-function-docstring,redefined-outer-name,too-many-arguments,too-many-branches,too-many-locals,too-many-return-statements,too-many-statements,unused-argument,use-maxsplit-arg
"""Milestone 7.3C — default, versioned cost profiles and tax rule sets.

These are illustrative defaults, not a claim about any specific broker's live tariff. The report
always names the active profile and, for tax, the jurisdiction + version + effective date, and
marks tax consequences as conditional because broker commissions, spreads and Luxembourg annual
thresholds vary per account and year. Callers can override any field.
"""

# Per-broker transaction-cost defaults (illustrative; override with actual account tariffs).
DEFAULT_COST_PROFILES = {
    "ibkr": {
        "commission_min": 1.25,
        "commission_bps": 3.5,
        "bid_ask_spread_bps": 6.0,
        "fx_conversion_bps": 2.0,
        "slippage_bps": 4.0,
        "transaction_tax_bps": 0.0,
        "notes": "Illustrative IBKR tiered-style commission + FX conversion; verify against the live schedule.",
    },
    "etoro": {
        "commission_min": 0.0,
        "commission_bps": 0.0,
        "bid_ask_spread_bps": 25.0,
        "fx_conversion_bps": 15.0,
        "slippage_bps": 8.0,
        "transaction_tax_bps": 0.0,
        "notes": "eToro charges mainly via spread and FX conversion fees rather than explicit commission; values are illustrative.",
    },
    "default": {
        "commission_min": 1.0,
        "commission_bps": 5.0,
        "bid_ask_spread_bps": 10.0,
        "fx_conversion_bps": 5.0,
        "slippage_bps": 5.0,
        "transaction_tax_bps": 0.0,
        "notes": "Generic conservative default.",
    },
}

# Versioned tax assumptions. Luxembourg is the first personal-investor jurisdiction.
DEFAULT_TAX_RULES = {
    "lu": {
        "jurisdiction": "LU",
        "version": "2026.1",
        "effective_from": "2025-01-01",
        "status": "conditional",
        "confidence": "conditional",
        "flat_rate": 0.20,
        "short_term_rate": 0.20,
        "major_shareholder_rate": 0.20,
        "long_term_months": 6,
        "annual_threshold": 1000.0,
        "loss_deductibility": "conditional_on_conditions",
        "notes": (
            "Luxembourg individual investors: gains on a shareholding of at least 10% are taxable; "
            "smaller participations are taxed only when the holding period is under six months and the "
            "annual realizable-gain threshold is exceeded. The threshold and the six-month condition "
            "must both be verified per case, so the model reports these as conditional, not automatic."
        ),
    },
}

__all__ = ["DEFAULT_COST_PROFILES", "DEFAULT_TAX_RULES"]
