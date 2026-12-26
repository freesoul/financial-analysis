"""Deterministic quantitative dependency estimation hierarchy (methods A-F) with empirical safeguards."""

from __future__ import annotations

# pylint: disable=too-many-lines,eval-used,duplicate-code
import ast
import calendar
import math
import re
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from ..company.ai import evidence_supports_claim, evidence_supports_numbers
from ..errors import ValidationError
from .direction import canonical_direction, direction_components, infer_economic_direction
from .factors import EconomicFactorRegistry as FactorRegistry
from .model import MODEL_PERIOD_BASIS, CompanyBusinessMap, DependencyEdge, normalize_period_basis

METHOD_LABELS = {
    "A": "A_direct_disclosed_sensitivity",
    "B": "B_derived_from_disclosed_operating_data",
    "C": "C_empirical_historical_relationship",
    "D": "D_comparable_company_or_industry_benchmark",
    "E": "E_explicit_assumption_range",
    "F": "F_qualitative_only",
}
METHOD_EVIDENCE_CLASS = {
    "A": "observed_fact",
    "B": "derived_quantity",
    "C": "empirical_estimate",
    "D": "proxy_estimate",
    "E": "assumption_range",
    "F": "unsupported_hypothesis",
}
METHOD_STATUS = {
    "A": "validated",
    "B": "validated",
    "C": "validated_empirical",
    "D": "validated_proxy",
    "E": "validated_assumption",
    "F": "validated_qualitative",
}
PHYSICAL_CONSTANTS = {
    "one": 1.0,
    "zero": 0.0,
    "ten": 10.0,
    "hundred": 100.0,
    "thousand": 1000.0,
    "percent_scale": 100.0,
    "percent_fraction": 0.01,
    "cents_per_dollar": 100.0,
    "gallons_per_barrel": 42.0,
    "days_per_year": 365.0,
    "quarters_per_year": 4.0,
    "months_per_year": 12.0,
}
ALLOWED_NUMERIC_LITERALS = {0, 1}
_FORMULA_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


SERIES_SCOPE = {
    "DCOILBRENTEU": "Global dated Brent crude oil price benchmark (FRED series; USD per barrel)",
    "DJFUELUSGULF": "U.S. Gulf Coast kerosene-type jet fuel spot price (FRED series; proxy for global jet A1/delivered airline fuel cost)",
    "DEXUSEU": "U.S. dollars per euro spot exchange rate (FRED series)",
    "DEXTAUS": "Taiwan dollars per U.S. dollar spot exchange rate (FRED series)",
    "DTWEXBGS": "Nominal broad U.S. dollar index (FRED series)",
    "DHHNGSP": "Henry Hub natural gas spot price (FRED series)",
}


@dataclass
class EstimateOutcome:
    """Result of deterministic estimation for one proposed dependency."""

    ok: bool
    edge: DependencyEdge | None = None
    factor_id: str | None = None
    factor_key: dict | None = None
    node: dict | None = None
    audit: dict = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    refusal: bool = False
    empirical: dict | None = None
    benchmark: dict | None = None

    def to_dict(self) -> dict:
        """Return a serializable outcome."""
        return {
            "ok": self.ok,
            "edge": self.edge.to_dict() if self.edge else None,
            "factor_id": self.factor_id,
            "factor_key": self.factor_key,
            "node": self.node,
            "audit": dict(self.audit),
            "errors": list(self.errors),
            "warnings": list(self.warnings),
            "refusal": self.refusal,
            "empirical": self.empirical,
            "benchmark": self.benchmark,
        }


def normalize_method(value: str) -> str:
    """Normalize a method code or label to its canonical code A-F."""
    text = str(value or "").strip()
    if text[:1].upper() in METHOD_LABELS and (len(text) == 1 or text[1:2] in ("_", "-", " ")):
        return text[:1].upper()
    for code, label in METHOD_LABELS.items():
        if text.lower() in (label.lower(), label[2:]):
            return code
    if text.upper() in METHOD_LABELS:
        return text.upper()
    raise ValidationError(f"unknown estimation method: {value}")


def _explicit_basis_token(value: object) -> str | None:
    """Return the raw token for an explicitly supplied basis, ignoring prose.

    Legacy audits stored free-text period-basis notes; a long multi-word
    string is prose, not a machine-readable basis, and must not be treated
    as an explicit (possibly unsupported) basis.
    """
    if value is None:
        return None
    if isinstance(value, dict):
        for key in ("period_basis", "model_period_basis", "source_period_basis", "basis", "period_type"):
            token = _explicit_basis_token(value.get(key))
            if token is not None:
                return token
        return None
    text = str(value).strip()
    if not text or len(text) > 40 or len(text.split()) > 3:
        return None
    return text


def _resolve_period_basis_info(proposal: dict) -> dict:
    """Resolve the explicit period basis of a proposal's computed sensitivity.

    Priority: top-level ``period_basis`` (basis of the computed edge
    sensitivity), then ``model_period_basis``, then the proposal's
    calculation audit / conversion record.  The source basis (before any
    formula conversion, e.g. an annual filing sensitivity) is resolved
    separately and both are preserved in the audit.  With no explicit basis
    the sensitivity is a model-period (quarterly) flow by schema contract;
    an explicitly supplied unsupported basis raises ``ValidationError``.
    """
    conversion = proposal.get("period_basis_conversion") if isinstance(proposal.get("period_basis_conversion"), dict) else {}
    period = proposal.get("period") if isinstance(proposal.get("period"), dict) else {}
    audit_in = proposal.get("calculation_audit") if isinstance(proposal.get("calculation_audit"), dict) else {}
    audit_info = audit_in.get("period_basis_info") if isinstance(audit_in.get("period_basis_info"), dict) else {}
    disclosed = proposal.get("disclosed_sensitivity") if isinstance(proposal.get("disclosed_sensitivity"), dict) else {}

    edge_basis: str | None = None
    basis_source = None
    for candidate, source in (
        (proposal.get("period_basis"), "proposal_period_basis"),
        (proposal.get("model_period_basis"), "proposal_model_period_basis"),
        (conversion.get("to_period_basis") or conversion.get("to"), "proposal_period_basis_conversion"),
        (audit_info.get("period_basis") or audit_info.get("model_period_basis"), "proposal_calculation_audit"),
        (period.get("model_period_basis"), "proposal_period_model_period_basis"),
    ):
        token = _explicit_basis_token(candidate)
        if token is not None:
            edge_basis = normalize_period_basis(token)
            basis_source = source
            break
    if edge_basis is None:
        # A disclosed proposal's period dict records the model-period basis
        # under "period_basis" only alongside an explicit source basis.
        token = _explicit_basis_token(period.get("period_basis"))
        if token is not None and _explicit_basis_token(period.get("source_period_basis") or period.get("period_type")) is not None:
            edge_basis = normalize_period_basis(token)
            basis_source = "proposal_period_model_period_basis"
    if edge_basis is None:
        edge_basis = MODEL_PERIOD_BASIS
        basis_source = "model_period_default_quarterly"

    source_basis: str | None = None
    for candidate in (
        proposal.get("source_period_basis"),
        conversion.get("from_period_basis") or conversion.get("from") or conversion.get("source_period_basis"),
        audit_info.get("source_period_basis") or audit_info.get("source_basis"),
        period.get("source_period_basis"),
        disclosed.get("source_period_basis") or disclosed.get("period_basis") or disclosed.get("period_type"),
        period.get("period_type"),
    ):
        token = _explicit_basis_token(candidate)
        if token is not None:
            source_basis = normalize_period_basis(token)
            break

    info: dict = {
        "period_basis": edge_basis,
        "source_period_basis": source_basis,
        "basis_source": basis_source,
        "model_period_basis": MODEL_PERIOD_BASIS,
    }
    if conversion:
        info["conversion"] = dict(conversion)
    if period:
        info["period"] = dict(period)
    if isinstance(proposal.get("period_applicability"), dict):
        info["period_applicability"] = dict(proposal["period_applicability"])
    return info


def _check_formula_ast(node: ast.AST, allowed_names: set[str]) -> None:
    if isinstance(node, ast.Expression):
        _check_formula_ast(node.body, allowed_names)
    elif isinstance(node, ast.BinOp):
        if not isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
            raise ValidationError("formula operator not allowed")
        _check_formula_ast(node.left, allowed_names)
        _check_formula_ast(node.right, allowed_names)
    elif isinstance(node, ast.UnaryOp):
        if not isinstance(node.op, (ast.UAdd, ast.USub)):
            raise ValidationError("formula unary operator not allowed")
        _check_formula_ast(node.operand, allowed_names)
    elif isinstance(node, ast.Name):
        if node.id not in allowed_names:
            raise ValidationError(f"formula references undeclared input or constant: {node.id}")
    elif isinstance(node, ast.Constant):
        if not isinstance(node.value, (int, float)) or isinstance(node.value, bool):
            raise ValidationError("formula constants must be numeric")
        if float(node.value) not in {float(item) for item in ALLOWED_NUMERIC_LITERALS}:
            raise ValidationError("numeric literals are limited; use declared inputs or physical constants")
    else:
        raise ValidationError(f"formula syntax not allowed: {type(node).__name__}")


def evaluate_formula(formula: str, inputs: dict[str, float], constants: dict[str, float] | None = None) -> tuple[float, str]:
    """Evaluate a restricted arithmetic formula deterministically and return value plus substituted expression."""
    text = str(formula or "").strip()
    if not text:
        raise ValidationError("estimation formula is required")
    constants = {**PHYSICAL_CONSTANTS, **(constants or {})}
    allowed = set(inputs) | set(constants)
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as exc:
        raise ValidationError(f"invalid formula syntax: {exc}") from exc
    _check_formula_ast(tree, allowed)
    try:
        value = eval(compile(tree, "<dependency_formula>", "eval"), {"__builtins__": {}}, {**constants, **inputs})  # nosec B307 - AST restricted above
    except ZeroDivisionError as exc:
        raise ValidationError("formula division by zero") from exc
    except (NameError, TypeError, ValueError) as exc:
        raise ValidationError(f"formula evaluation failed: {exc}") from exc
    if not math.isfinite(float(value)):
        raise ValidationError("formula produced non-finite result")

    def substitute(node: ast.AST) -> str:
        if isinstance(node, ast.Expression):
            return substitute(node.body)
        if isinstance(node, ast.BinOp):
            op = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/"}[type(node.op)]
            return f"({substitute(node.left)} {op} {substitute(node.right)})"
        if isinstance(node, ast.UnaryOp):
            return ("-" if isinstance(node.op, ast.USub) else "+") + substitute(node.operand)
        if isinstance(node, ast.Name):
            value_map = {**constants, **inputs}
            return f"{node.id}={value_map[node.id]:.6g}"
        if isinstance(node, ast.Constant):
            return f"{node.value:g}"
        return "?"

    return float(value), substitute(tree)


@dataclass
class _InputSpec:
    name: str
    low: float
    base: float
    high: float
    unit: str
    evidence_ids: list[str] = field(default_factory=list)
    assumption: bool = False
    quote: str = ""


def _normalize_inputs(raw_inputs: list) -> list[_InputSpec]:
    if not isinstance(raw_inputs, list):
        raise ValidationError("inputs must be a list")
    specs: list[_InputSpec] = []
    seen = set()
    for item in raw_inputs:
        if not isinstance(item, dict):
            raise ValidationError("each formula input must be an object")
        name = str(item.get("name") or "").strip()
        if not _FORMULA_RE.match(name):
            raise ValidationError(f"invalid input name: {name!r}")
        if name in seen:
            raise ValidationError(f"duplicate input name: {name}")
        seen.add(name)
        if "base" in item and item.get("base") is not None:
            low = float(item.get("low", item["base"]))
            base = float(item["base"])
            high = float(item.get("high", item["base"]))
        elif "value" in item and item.get("value") is not None:
            low = float(item.get("low", item["value"]))
            base = float(item["value"])
            high = float(item.get("high", item["value"]))
        elif all(item.get(key) is not None for key in ("low", "high")):
            low = float(item["low"])
            high = float(item["high"])
            base = float(item.get("mid", (low + high) / 2.0))
        else:
            raise ValidationError(f"input {name} requires value/base or low/high")
        assumption = bool(item.get("assumption") or item.get("source") in ("assumption", "explicit_assumption"))
        evidence_ids = [str(eid) for eid in (item.get("evidence_ids") or []) if str(eid)]
        specs.append(
            _InputSpec(
                name=name,
                low=low,
                base=base,
                high=high,
                unit=str(item.get("unit") or ""),
                evidence_ids=evidence_ids,
                assumption=assumption,
                quote=str(item.get("evidence_quote") or ""),
            )
        )
    return specs


def _variant_inputs(specs: list[_InputSpec], variant: str) -> dict[str, float]:
    return {spec.name: getattr(spec, variant) for spec in specs}


def _ols(x: list[float], y: list[float]) -> dict:
    n = len(x)
    if n < 3:
        raise ValidationError("insufficient observations for regression")
    mean_x = sum(x) / n
    mean_y = sum(y) / n
    sxx = sum((a - mean_x) ** 2 for a in x)
    if sxx <= 1e-18:
        raise ValidationError("independent variable has zero variance")
    sxy = sum((a - mean_x) * (b - mean_y) for a, b in zip(x, y, strict=True))
    beta = sxy / sxx
    alpha = mean_y - beta * mean_x
    residuals = [b - (alpha + beta * a) for a, b in zip(x, y, strict=True)]
    sse = sum(r * r for r in residuals)
    sst = sum((b - mean_y) ** 2 for b in y)
    r2 = 1.0 - sse / sst if sst > 0 else 0.0
    sigma2 = sse / max(1, n - 2)
    se = math.sqrt(sigma2 / sxx)
    t_stat = beta / se if se > 0 else 0.0
    dw = sum((residuals[i] - residuals[i - 1]) ** 2 for i in range(1, n)) / sse if sse > 0 else 0.0
    return {
        "n": n,
        "beta": beta,
        "alpha": alpha,
        "r2": r2,
        "se": se,
        "t_stat": t_stat,
        "durbin_watson": dw,
        "residuals": residuals,
        "mean_x": mean_x,
        "mean_y": mean_y,
        "sxx": sxx,
    }


def _rmse(actual: list[float], predicted: list[float]) -> float:
    if not actual:
        return 0.0
    return math.sqrt(sum((a - p) ** 2 for a, p in zip(actual, predicted, strict=True)) / len(actual))


def _dated_series(series_payload: dict) -> list[tuple[date, float]]:
    rows = []
    for row in series_payload.get("observations", []):
        try:
            rows.append((date.fromisoformat(str(row["date"])), float(row["value"])))
        except (KeyError, TypeError, ValueError):
            continue
    rows.sort(key=lambda item: item[0])
    return rows


def _prepare_empirical(spec: dict, series_map: dict, evidence_ids: list[str], as_of: datetime) -> dict:  # pylint: disable=unused-argument
    dependent_id = str(spec.get("dependent_series_id") or "")
    independent_id = str(spec.get("independent_series_id") or "")
    if dependent_id not in series_map or independent_id not in series_map:
        raise ValidationError(f"empirical series not acquired: {dependent_id}/{independent_id}")
    dep = series_map[dependent_id]
    ind = series_map[independent_id]
    sample_start = date.fromisoformat(str(spec.get("sample_start") or "2015-01-01"))
    sample_end = date.fromisoformat(str(spec.get("sample_end") or as_of.date().isoformat()))
    cutoff = min(sample_end, as_of.date())
    dep_map = {d: value for d, value in _dated_series(dep) if sample_start <= d <= cutoff}
    ind_map = {d: value for d, value in _dated_series(ind) if sample_start <= d <= cutoff}
    dates = sorted(set(dep_map) & set(ind_map))
    if not dates:
        raise ValidationError("no overlapping observations in empirical sample")
    # Look-ahead guard: drop any series whose provenance realtime window is after the cutoff.
    for series in (dep, ind):
        provenance = series.get("provenance", {})
        realtime = provenance.get("realtime_start")
        if realtime and date.fromisoformat(str(realtime)[:10]) > as_of.date():
            raise ValidationError("look_ahead_guard: series vintage starts after analysis as_of")
    series_evidence = [entry.get("evidence_id") for entry in (dep, ind) if entry.get("evidence_id")]
    x_levels = [ind_map[d] for d in dates]
    y_levels = [dep_map[d] for d in dates]
    raw_transform = str(spec.get("transform") or "differences").lower()
    requested_frequency = str(spec.get("frequency") or dep.get("metadata", {}).get("frequency") or "unknown").lower()
    use_quarterly = "quarter" in requested_frequency or "quarter" in raw_transform
    if use_quarterly:
        quarter_buckets: dict[tuple[int, int], list[float]] = defaultdict(list)
        for day, x_value, y_value in zip(dates, x_levels, y_levels, strict=True):
            key = (day.year, (day.month - 1) // 3 + 1)
            quarter_buckets[key].append((x_value, y_value))
        aggregate_dates = []
        aggregate_x = []
        aggregate_y = []
        for (year, quarter), values in sorted(quarter_buckets.items()):
            if not values:
                continue
            aggregate_dates.append(date(year, quarter * 3, calendar.monthrange(year, quarter * 3)[1]))
            aggregate_x.append(sum(item[0] for item in values) / len(values))
            aggregate_y.append(sum(item[1] for item in values) / len(values))
        dates = aggregate_dates
        x_levels = aggregate_x
        y_levels = aggregate_y
        frequency = "quarterly"
    else:
        frequency = requested_frequency
    if any(token in raw_transform for token in ("difference", "change", "delta")):
        transform = "differences"
    elif any(token in raw_transform for token in ("level", "mean")):
        transform = "levels"
    elif use_quarterly:
        transform = "differences"
    else:
        raise ValidationError(f"unsupported empirical transform: {raw_transform}")
    if transform == "differences":
        x_values = [x_levels[i] - x_levels[i - 1] for i in range(1, len(dates))]
        y_values = [y_levels[i] - y_levels[i - 1] for i in range(1, len(dates))]
        aligned_dates = dates[1:]
        aligned_x_levels = x_levels[1:]
        aligned_y_levels = y_levels[1:]
    else:
        x_values, y_values = x_levels, y_levels
        aligned_dates = dates
        aligned_x_levels, aligned_y_levels = x_levels, y_levels
    return {
        "dependent_id": dependent_id,
        "independent_id": independent_id,
        "dates": aligned_dates,
        "x": x_values,
        "y": y_values,
        "x_levels": aligned_x_levels,
        "y_levels": aligned_y_levels,
        "all_dates": dates,
        "all_x": x_levels,
        "all_y": y_levels,
        "transform": transform,
        "series_evidence_ids": series_evidence,
        "sample_start": dates[0].isoformat(),
        "sample_end": dates[-1].isoformat(),
        "frequency": frequency,
    }


def _empirical_statistics(  # pylint: disable=too-many-locals,too-many-branches,too-many-statements
    prepared: dict, spec: dict, as_of: datetime
) -> tuple[dict, list[str], list[str]]:
    warnings: list[str] = []
    errors: list[str] = []
    x, y, dates = prepared["x"], prepared["y"], prepared["dates"]
    min_obs = int(spec.get("min_observations", 52))
    if len(x) < min_obs:
        return {}, warnings, [f"insufficient_sample_size:{len(x)}<{min_obs}"]
    # Data is already filtered to <= cutoff; verify explicitly for audit.
    violations = [d for d in dates if d > as_of.date()]
    if violations:
        return {}, warnings, ["look_ahead_guard: observations after as_of cutoff"]
    lag_candidates = [int(lag) for lag in (spec.get("lag_candidates") or [0]) if int(lag) >= 0][:6]
    lag_results = []
    for lag in lag_candidates:
        if lag == 0:
            lag_x = x
            lag_y = y
        else:
            lag_x = x[: len(x) - lag]
            lag_y = y[lag:]
        if len(lag_x) < min_obs:
            continue
        fit = _ols(lag_x, lag_y)
        lag_results.append(
            {
                "lag": lag,
                "n": fit["n"],
                "beta": fit["beta"],
                "r2": fit["r2"],
                "t_stat": fit["t_stat"],
                "durbin_watson": fit["durbin_watson"],
            }
        )
    if not lag_results:
        return {}, warnings, ["no_lag_with_sufficient_sample"]
    # Deterministic lag choice: significant positive fit with highest in-sample R2, preferring shortest lag on ties.
    significant = [row for row in lag_results if abs(row["t_stat"]) >= 1.96 and row["r2"] > 0.02]
    if not significant:
        errors.append("no_statistically_meaningful_lag_relationship")
        errors.append("relationship_not_promoted")
        return {"lag_results": lag_results}, warnings, errors
    selected = max(significant, key=lambda row: (row["r2"], -row["lag"]))
    lag = selected["lag"]
    sel_x = x if lag == 0 else x[: len(x) - lag]
    sel_y = y if lag == 0 else y[lag:]
    sel_dates = dates if lag == 0 else dates[lag:]
    fit = _ols(sel_x, sel_y)
    # If the proposed transform is levels, also test first differences to guard against spurious trend correlation.
    spurious_checks = {}
    if prepared["transform"] == "levels":
        diff_x = [prepared["x_levels"][i] - prepared["x_levels"][i - 1] for i in range(1, len(prepared["x_levels"]))]
        diff_y = [prepared["y_levels"][i] - prepared["y_levels"][i - 1] for i in range(1, len(prepared["y_levels"]))]
        diff_fit = _ols(diff_x, diff_y) if len(diff_x) >= min_obs else None
        spurious_checks["difference_model"] = {"beta": diff_fit["beta"], "r2": diff_fit["r2"], "t_stat": diff_fit["t_stat"], "n": diff_fit["n"]} if diff_fit else None
        if diff_fit is None or diff_fit["t_stat"] * fit["beta"] <= 0 or abs(diff_fit["t_stat"]) < 1.96:
            errors.append("spurious_correlation_suspected:levels_relationship_not_supported_in_differences")
            errors.append("relationship_not_promoted")
    else:
        levels_fit = _ols(prepared["all_x"], prepared["all_y"])
        spurious_checks["levels_model"] = {"beta": levels_fit["beta"], "r2": levels_fit["r2"], "t_stat": levels_fit["t_stat"], "n": levels_fit["n"]}
    # Split-half stability and structural-break date check.
    midpoint = len(sel_x) // 2
    fit_first = _ols(sel_x[:midpoint], sel_y[:midpoint])
    fit_second = _ols(sel_x[midpoint:], sel_y[midpoint:])
    split_dates = [d.isoformat() for d in sel_dates]
    stability = {
        "split_date": split_dates[midpoint] if midpoint < len(split_dates) else None,
        "first_half_beta": fit_first["beta"],
        "second_half_beta": fit_second["beta"],
        "first_half_r2": fit_first["r2"],
        "second_half_r2": fit_second["r2"],
        "relative_instability": abs(fit_first["beta"] - fit_second["beta"]) / max(abs(fit["beta"]), 1e-12),
    }
    if fit_first["beta"] * fit_second["beta"] <= 0:
        errors.append("unstable_sign_across_subsamples")
        errors.append("relationship_not_promoted")
    break_date = str(spec.get("structural_break_date") or "2020-01-01")
    try:
        break_d = date.fromisoformat(break_date)
        pre = [(a, b) for d, a, b in zip(sel_dates, sel_x, sel_y, strict=True) if d < break_d]
        post = [(a, b) for d, a, b in zip(sel_dates, sel_x, sel_y, strict=True) if d >= break_d]
        break_fit = {"break_date": break_date}
        if len(pre) >= 10:
            pre_fit = _ols([a for a, _ in pre], [b for _, b in pre])
            break_fit["pre_beta"] = pre_fit["beta"]
            break_fit["pre_t_stat"] = pre_fit["t_stat"]
            break_fit["pre_n"] = pre_fit["n"]
        if len(post) >= 10:
            post_fit = _ols([a for a, _ in post], [b for _, b in post])
            break_fit["post_beta"] = post_fit["beta"]
            break_fit["post_t_stat"] = post_fit["t_stat"]
            break_fit["post_n"] = post_fit["n"]
        if "pre_beta" in break_fit and "post_beta" in break_fit and break_fit["pre_beta"] * break_fit["post_beta"] <= 0:
            errors.append("sign_changes_across_proposed_structural_break")
            errors.append("relationship_not_promoted")
    except ValueError:
        break_fit = {"break_date": break_date, "error": "invalid_break_date"}
    # Seasonality: month-of-year residual means and month-demeaned slope robustness.
    residual_by_month: dict[str, list[float]] = defaultdict(list)
    for d, residual in zip(sel_dates, fit["residuals"], strict=True):
        residual_by_month[f"{d.month:02d}"].append(residual)
    month_means = {month: statistics.mean(values) for month, values in sorted(residual_by_month.items())}
    seasonal_range = (max(month_means.values()) - min(month_means.values())) if month_means else 0.0
    seasonality = {
        "month_residual_means": {k: round(v, 6) for k, v in month_means.items()},
        "max_minus_min_residual": seasonal_range,
        "range_share_of_mean_dependent": seasonal_range / max(abs(fit["mean_y"]), 1e-12),
        "note": "Monthly residual means inspected for seasonal pattern; quarterly aggregation limits seasonal resolution to quarter-end months.",
    }
    # Month-demeaned (fixed-effects style) slope as seasonality robustness.
    groups: dict[int, tuple[list[float], list[float]]] = defaultdict(lambda: ([], []))
    for d, a, b in zip(sel_dates, sel_x, sel_y, strict=True):
        groups[d.month][0].append(a)
        groups[d.month][1].append(b)
    dm_x, dm_y = [], []
    for gx, gy in groups.values():
        if len(gx) < 2:
            continue
        mx, my = statistics.mean(gx), statistics.mean(gy)
        dm_x.extend(value - mx for value in gx)
        dm_y.extend(value - my for value in gy)
    if len(dm_x) >= min_obs:
        seasonal_fit = _ols(dm_x, dm_y)
        seasonality["month_demeaned_beta"] = seasonal_fit["beta"]
        seasonality["month_demeaned_r2"] = seasonal_fit["r2"]
        if seasonal_fit["beta"] * fit["beta"] <= 0:
            errors.append("seasonality_adjustment_reverses_sign")
            errors.append("relationship_not_promoted")
        else:
            warnings.append("seasonality_inspected; month-demeaned slope same sign")
    # Out-of-sample 70/30 split with time order and no look-ahead.
    cut_index = int(len(sel_x) * 0.7)
    if cut_index >= 24 and len(sel_x) - cut_index >= 12:
        train_fit = _ols(sel_x[:cut_index], sel_y[:cut_index])
        test_x = sel_x[cut_index:]
        test_y = sel_y[cut_index:]
        predictions = [train_fit["alpha"] + train_fit["beta"] * value for value in test_x]
        train_rmse = math.sqrt(sum(r * r for r in train_fit["residuals"]) / max(1, len(train_fit["residuals"])))
        test_rmse = _rmse(test_y, predictions)
        naive_rmse = _rmse(test_y, [statistics.mean(sel_y[:cut_index])] * len(test_y))
        oos = {
            "train_end": sel_dates[cut_index - 1].isoformat(),
            "test_start": sel_dates[cut_index].isoformat(),
            "train_beta": train_fit["beta"],
            "test_n": len(test_y),
            "train_rmse": train_rmse,
            "test_rmse": test_rmse,
            "naive_rmse": naive_rmse,
            "rmse_ratio_vs_naive": test_rmse / naive_rmse if naive_rmse > 0 else None,
        }
        if train_fit["beta"] * fit["beta"] <= 0:
            errors.append("out_of_sample_sign_inconsistent")
            errors.append("relationship_not_promoted")
    else:
        oos = {"note": "insufficient observations for chronological 70/30 split"}
        warnings.append("out_of_sample_split_limited")
    # Threshold/regime check (explicit nonlinearity; median split diagnostic when no threshold supplied).
    threshold_spec = spec.get("threshold")
    data_driven_threshold = False
    if not (isinstance(threshold_spec, dict) and threshold_spec.get("value") is not None):
        # Deterministic median split diagnostic to test for regime dependence; never causal proof.
        indices_all = [prepared["all_dates"].index(d) for d in sel_dates]
        x_levels_all = [prepared["all_x"][idx] for idx in indices_all]
        threshold_value = statistics.median(x_levels_all) if x_levels_all else None
        threshold_spec = {"variable": "independent_level", "value": threshold_value, "base_regime": "high"} if threshold_value is not None else None
        data_driven_threshold = True
    regime = None
    selected_beta = fit["beta"]
    regimes = {}
    min_regime_n = max(10, min(24, min_obs // 2))
    if isinstance(threshold_spec, dict) and threshold_spec.get("value") is not None:
        threshold_value = float(threshold_spec["value"])
        # Use aligned independent levels retained with each observation.
        indices = [prepared["all_dates"].index(d) for d in sel_dates]
        x_level_sel = [prepared["all_x"][idx] for idx in indices]
        low_x, low_y, high_x, high_y = [], [], [], []
        for level, a, b in zip(x_level_sel, sel_x, sel_y, strict=True):
            if level < threshold_value:
                low_x.append(a)
                low_y.append(b)
            else:
                high_x.append(a)
                high_y.append(b)
        if len(low_x) >= min_regime_n:
            low_fit = _ols(low_x, low_y)
            regimes["low"] = {"threshold_condition": f"independent_level < {threshold_value}", "n": low_fit["n"], "beta": low_fit["beta"], "r2": low_fit["r2"], "t_stat": low_fit["t_stat"]}
        if len(high_x) >= min_regime_n:
            high_fit = _ols(high_x, high_y)
            regimes["high"] = {"threshold_condition": f"independent_level >= {threshold_value}", "n": high_fit["n"], "beta": high_fit["beta"], "r2": high_fit["r2"], "t_stat": high_fit["t_stat"]}
        if "low" in regimes and "high" in regimes and regimes["low"]["beta"] * regimes["high"]["beta"] > 0:
            base_regime = str(spec.get("base_regime") or "high").lower()
            if base_regime == "low":
                selected_beta = regimes["low"]["beta"]
                multiplier = regimes["high"]["beta"] / regimes["low"]["beta"] if regimes["low"]["beta"] else None
                operator = ">="
            else:
                selected_beta = regimes["high"]["beta"]
                multiplier = regimes["low"]["beta"] / regimes["high"]["beta"] if regimes["high"]["beta"] else None
                operator = "<"
            regime = {
                "threshold_variable": threshold_spec.get("variable", "independent_level"),
                "threshold_value": threshold_value,
                "regimes": regimes,
                "base_regime": base_regime,
                "data_driven_threshold": data_driven_threshold,
                "edge_threshold": {
                    "value": threshold_value,
                    "operator": operator,
                    "effect": "empirical_regime_pass_through_switch",
                    "sensitivity_multiplier": multiplier,
                },
                "caveat": "Regime slope difference is an empirical description; structural breaks/mix changes may explain it and it is not treated as a causal law.",
            }
            warnings.append("empirical_regime_nonlinearity_included_with_structural_break_caveat")
    # Range: combine split halves and proposed break/regime slopes; publish uncertainty.
    candidate_slopes = [fit["beta"], fit_first["beta"], fit_second["beta"], selected_beta]
    if regimes:
        candidate_slopes.extend(entry["beta"] for entry in regimes.values())
    slope_low = min(candidate_slopes)
    slope_high = max(candidate_slopes)
    if not errors:
        if stability["relative_instability"] > 0.75:
            warnings.append("high_subsample_instability:wide_range_published")
        if fit["durbin_watson"] < 1.0:
            warnings.append("residual_autocorrelation_detected")
        warnings.append("causal_status_not_established_by_statistics")
    result = {
        "sample_size": len(sel_x),
        "coverage_start": sel_dates[0].isoformat(),
        "coverage_end": sel_dates[-1].isoformat(),
        "frequency": prepared["frequency"],
        "transform": prepared["transform"],
        "dependent_series_id": prepared["dependent_id"],
        "independent_series_id": prepared["independent_id"],
        "lags_tested": lag_results,
        "selected_lag": lag,
        "selected_beta": selected_beta,
        "full_sample_beta": fit["beta"],
        "alpha": fit["alpha"],
        "r2": fit["r2"],
        "t_stat": fit["t_stat"],
        "durbin_watson": fit["durbin_watson"],
        "slope_low": slope_low,
        "slope_high": slope_high,
        "spurious_correlation_checks": spurious_checks,
        "stability": stability,
        "structural_break": break_fit,
        "seasonality": seasonality,
        "out_of_sample": oos,
        "regime": regime,
        "applicable_range": {
            "independent_series_id": prepared["independent_id"],
            "independent_level_min": min(x_level_sel) if x_level_sel else None,
            "independent_level_max": max(x_level_sel) if x_level_sel else None,
            "unit": str(spec.get("independent_unit") or "series_native_unit"),
            "note": "Observed range in the fitted sample; applying the relationship outside this range is extrapolation and flagged in scenario propagation.",
        },
        "geographic_scope": {
            "dependent_series_id": prepared["dependent_id"],
            "dependent_scope": SERIES_SCOPE.get(prepared["dependent_id"], str(spec.get("dependent_scope") or "series native geographic scope")),
            "independent_scope": SERIES_SCOPE.get(prepared["independent_id"], str(spec.get("independent_scope") or "series native geographic scope")),
            "proxy_warning": (
                "Dependent jet-fuel series is U.S. Gulf Coast spot price, not global delivered jet A1; geographic basis and regional pricing differ."
                if prepared["dependent_id"] == "DJFUELUSGULF"
                else ""
            ),
        },
        "statistical_limitations": [
            "Observational relationship; causality is not established by statistics alone.",
            "Applicable range and geographic scope must be preserved when propagating into scenarios/valuation.",
            "Structural breaks/changing market mix or contract structure may change the relationship beyond the sample.",
        ],
        "limits": [
            "Observational relationship; causality is not established by statistics alone.",
            "Structural breaks and changing business/market mix can alter the relationship.",
            "Sample period, frequency, lag selection and adjustments affect the estimate.",
            "Out-of-sample performance and subsample stability limit confidence; published range reflects instability.",
            "Seasonality diagnostic is limited by the selected aggregation frequency (quarterly data resolves only quarter-end months).",
        ],
        "selected_lag_dates": {"start": sel_dates[0].isoformat(), "end": sel_dates[-1].isoformat()},
        "series_evidence_ids": prepared["series_evidence_ids"],
    }
    return result, warnings, errors


class DeterministicEstimator:
    """Validate AI-proposed estimation plans and compute all arithmetic/statistics deterministically."""

    def __init__(
        self,
        registry: FactorRegistry,
        evidence_by_id: dict[str, dict],
        series: dict[str, dict] | None = None,
        *,
        companies: dict[str, CompanyBusinessMap] | None = None,
        as_of: datetime | None = None,
    ) -> None:
        """Initialize estimator with shared factor registry, evidence and empirical series."""
        self.registry = registry
        self.evidence_by_id = evidence_by_id
        self.series = series or {}
        self.companies = companies or {}
        self.as_of = (as_of or datetime.now(UTC)).astimezone(UTC)

    def _validate_evidence_ids(self, ids: list[str]) -> list[str]:
        invalid = [eid for eid in ids if eid not in self.evidence_by_id]
        return invalid

    def _resolve_factor(self, proposal: dict) -> tuple[str, dict]:
        existing = proposal.get("existing_factor_id")
        if existing:
            factor = self.registry.factor(str(existing))
            return factor.factor_id, factor.key
        factor_key = proposal.get("cause_factor_key") or proposal.get("factor_key")
        if not isinstance(factor_key, dict):
            raise ValidationError("dependency proposal requires existing_factor_id or cause_factor_key")
        factor_id, _ = self.registry.propose(
            factor_key,
            name=proposal.get("factor_name"),
            description=proposal.get("mechanism", ""),
            category=str(proposal.get("factor_category") or "economic"),
            origin="m5_1_estimation",
        )
        return factor_id, self.registry.factor(factor_id).key

    def estimate(  # pylint: disable=too-many-locals,too-many-return-statements,too-many-branches,too-many-statements
        self, company: CompanyBusinessMap, proposal: dict, *, index: int = 0
    ) -> EstimateOutcome:
        """Estimate one dependency proposal deterministically and build a validated edge."""
        errors: list[str] = []
        warnings: list[str] = []
        try:
            method = normalize_method(proposal.get("estimation_method") or proposal.get("method") or "")
            period_basis_info = _resolve_period_basis_info(proposal)
            cause_node_id = proposal.get("cause_node_id")
            if cause_node_id:
                factor_id = str(cause_node_id)
                factor_key = {"node_id": factor_id}
                factor_unit = str(proposal.get("factor_unit") or "")
                if not factor_unit:
                    raise ValidationError("cause_node_id proposal requires factor_unit")
            else:
                factor_id, factor_key = self._resolve_factor(proposal)
                factor_unit = self.registry.factor(factor_id).unit
            evidence_ids = [str(eid) for eid in (proposal.get("evidence_ids") or []) if str(eid)]
            invalid = self._validate_evidence_ids(evidence_ids)
            if invalid:
                return EstimateOutcome(ok=False, errors=[f"unknown_evidence_ids:{invalid}"])
            mechanism = str(proposal.get("mechanism") or "").strip()
            if not mechanism:
                return EstimateOutcome(ok=False, errors=["mechanism_required"])
            effect_node = str(proposal.get("effect_node") or "").strip()
            if not effect_node:
                return EstimateOutcome(ok=False, errors=["effect_node_required"])
            effect_unit = str(proposal.get("effect_unit") or company.unit)
            financial_line = str(proposal.get("financial_line") or effect_node.split(".")[-1])
            if proposal.get("direction_already_canonical"):
                direction_value, direction_status = canonical_direction(proposal.get("direction"))
            else:
                direction_value, direction_status = canonical_direction(proposal.get("direction"))
            node = {
                "node_id": effect_node,
                "company_id": company.company_id,
                "kind": "financial_line" if effect_node.split(".")[-1] in ("operating_profit", "revenue", "net_income", "capex", "operating_margin") else "operating_driver",
                "name": proposal.get("effect_node_name") or effect_node,
                "unit": effect_unit,
                "financial_line": financial_line,
                "baseline_value": proposal.get("effect_baseline", company.financial_estimates.get(financial_line)),
                "evidence_ids": evidence_ids,
            }
            if proposal.get("direction_already_canonical"):
                supplied_meta = dict(proposal.get("direction_metadata") or {})
                direction_info = {
                    "direction": direction_value,
                    "direction_status": direction_status,
                    "reported_direction": proposal.get("reported_direction"),
                    "reported_direction_status": canonical_direction(proposal.get("reported_direction"))[1] if proposal.get("reported_direction") is not None else None,
                    "direction_corrected": bool(proposal.get("direction_corrected", False)),
                    "direction_basis": str(proposal.get("direction_basis") or supplied_meta.get("direction_basis") or "canonical_direction_supplied_by_caller"),
                    "economic_role": proposal.get("economic_role") or supplied_meta.get("economic_role") or "unspecified",
                }
            else:
                direction_info = infer_economic_direction(proposal, effect_node=effect_node, financial_line=financial_line, effect_unit=effect_unit)
                direction_value = int(direction_info["direction"])
                direction_status = str(direction_info["direction_status"])
                if direction_value == 0 and method != "F":
                    return EstimateOutcome(
                        ok=False,
                        errors=[
                            f"direction_unknown_or_ambiguous:{direction_status}:{direction_info.get('direction_basis')}; no quantitative coefficient manufactured without a defensible economic sign"
                        ],
                        warnings=warnings,
                    )
            direction_meta = {
                **direction_info,
                "components": direction_components(direction_value, direction_status, effect_node, financial_line),
            }
            if proposal.get("direction_already_canonical") and proposal.get("direction_metadata"):
                supplied = dict(proposal["direction_metadata"])
                supplied.update(direction_meta)
                direction_meta = supplied
            if method == "F":
                # Qualitative-only refusal: no coefficient will be manufactured.
                text_ok, text_reason = evidence_supports_claim(mechanism, [self.evidence_by_id[eid]["text"] for eid in evidence_ids]) if evidence_ids else (False, "no evidence")
                if evidence_ids and not text_ok:
                    warnings.append(f"mechanism_grounding_weak:{text_reason}")
                edge = DependencyEdge.from_dict(
                    {
                        "edge_id": str(proposal.get("dependency_id") or f"{company.company_id}:{effect_node}:{factor_id}:{index}"),
                        "cause_id": factor_id,
                        "effect_id": effect_node,
                        "company_id": company.company_id,
                        "mechanism": mechanism,
                        "direction": direction_value,
                        "direction_status": direction_status,
                        "reported_direction": direction_info.get("reported_direction"),
                        "direction_basis": direction_info.get("direction_basis"),
                        "direction_metadata": direction_meta,
                        "financial_line": financial_line,
                        "factor_unit": factor_unit,
                        "effect_unit": effect_unit,
                        "sensitivity": {"low": None, "base": None, "high": None, "unit": effect_unit},
                        "relationship": "qualitative",
                        "affected_share": proposal.get("affected_share"),
                        "pass_through": proposal.get("pass_through"),
                        "hedge_coverage": proposal.get("hedge_coverage"),
                        "hedge_basis": proposal.get("hedge_basis"),
                        "substitution": proposal.get("substitution", "unknown"),
                        "lag_periods": int(proposal.get("lag_periods") or 0),
                        "duration_periods": int(proposal.get("duration_periods") or 4),
                        "thresholds": proposal.get("thresholds") or [],
                        "supporting_evidence_ids": evidence_ids,
                        "contradictory_evidence_ids": [eid for eid in proposal.get("contradictory_evidence_ids", []) if eid in self.evidence_by_id],
                        "confidence": str(proposal.get("confidence") or "low"),
                        "category": "unknown",
                        "overlap_group": proposal.get("overlap_group"),
                        "reconciliation_role": str(proposal.get("route_role") or "component"),
                        "status": METHOD_STATUS[method],
                        "source": "m5_1_estimation",
                        "basis_label": METHOD_LABELS[method],
                        "falsifier": str(proposal.get("falsifier") or ""),
                        "materiality": dict(proposal.get("materiality") or {}),
                        "scenario": "all",
                        "route_note": str(proposal.get("refusal_reason") or "unsupported_exposure_refused_no_coefficient"),
                        "estimation_method": METHOD_LABELS[method],
                        "evidence_class": METHOD_EVIDENCE_CLASS[method],
                        "causal_status": "not_quantified",
                        "period_basis": period_basis_info["period_basis"],
                        "source_period_basis": period_basis_info["source_period_basis"],
                        "calculation_audit": {
                            "method": METHOD_LABELS[method],
                            "reason": proposal.get("refusal_reason") or "Insufficient evidence for a defensible quantitative coefficient.",
                            "missing_information": list(proposal.get("missing_information") or []),
                            "supporting_evidence_ids": evidence_ids,
                            "direction": direction_meta,
                            "period_basis": period_basis_info["period_basis"],
                            "source_period_basis": period_basis_info["source_period_basis"],
                            "period_basis_info": period_basis_info,
                        },
                        "uncertainty": dict(proposal.get("uncertainty") or {"basis": "unquantified; break-even gap required"}),
                        "estimation_limitations": [*(proposal.get("limitations") or []), "No quantitative coefficient estimated; break-even sensitivity shown in shock analysis."],
                        "missing_information": list(proposal.get("missing_information") or []),
                        "scenario_overrides": dict(proposal.get("scenario_overrides") or {}),
                        "research_origin": str(proposal.get("research_origin") or "ai_proposed"),
                    }
                )
                return EstimateOutcome(
                    ok=True,
                    edge=edge,
                    factor_id=factor_id,
                    factor_key=factor_key,
                    node=node,
                    audit=edge.calculation_audit,
                    warnings=warnings,
                    refusal=True,
                    empirical=None,
                    benchmark=None,
                )
            # Evidence text and citation grounding for mechanism at planning level (quantitative inputs checked separately).
            texts = [self.evidence_by_id[eid]["text"] for eid in evidence_ids]
            if not evidence_ids:
                return EstimateOutcome(ok=False, errors=["evidence_ids_required_for_quantitative_estimate"])
            supported, reason = evidence_supports_claim(mechanism, texts)
            if not supported:
                warnings.append(f"mechanism_grounding_weak:{reason}")
            empirical_result = None
            benchmark_result = None
            audit: dict = {"method": METHOD_LABELS[method], "mechanism": mechanism}
            if method == "C":
                spec = proposal.get("empirical") or {}
                prepared = _prepare_empirical(spec, self.series, evidence_ids, self.as_of)
                stats, empirical_warnings, empirical_errors = _empirical_statistics(prepared, spec, self.as_of)
                warnings.extend(empirical_warnings)
                if empirical_errors:
                    return EstimateOutcome(
                        ok=False,
                        factor_id=factor_id,
                        factor_key=factor_key,
                        audit={"method": METHOD_LABELS[method], "empirical_checks": stats, "series_evidence_ids": prepared["series_evidence_ids"]},
                        errors=empirical_errors,
                        warnings=warnings,
                        empirical=stats,
                    )
                empirical_result = stats
                constants = {key: value for key, value in {**(proposal.get("constants") or {}), **(spec.get("constants") or {})}.items() if key in PHYSICAL_CONSTANTS}
                formula = str(proposal.get("formula") or "slope")
                base_inputs = {"slope": stats["selected_beta"]}
                low_inputs = {"slope": stats["slope_low"]}
                high_inputs = {"slope": stats["slope_high"]}
                value_base, sub_base = evaluate_formula(formula, base_inputs, constants)
                value_low, _ = evaluate_formula(formula, low_inputs, constants)
                value_high, _ = evaluate_formula(formula, high_inputs, constants)
                sensitivity = {"low": min(value_low, value_high), "base": value_base, "high": max(value_low, value_high), "unit": effect_unit}
                thresholds = list(proposal.get("thresholds") or [])
                regime = stats.get("regime") or {}
                if regime.get("edge_threshold"):
                    thresholds.append(regime["edge_threshold"])
                evidence_all = sorted(set(evidence_ids) | set(prepared["series_evidence_ids"]))
                audit.update(
                    {
                        "formula": formula,
                        "substituted_formula": sub_base,
                        "computed": {"low": min(value_low, value_high), "base": value_base, "high": max(value_low, value_high)},
                        "empirical": stats,
                        "constants_used": constants,
                        "period_basis": period_basis_info["period_basis"],
                        "source_period_basis": period_basis_info["source_period_basis"],
                        "period_basis_info": period_basis_info,
                        "period_basis_note": "same-period structural pass-through; annual flow sensitivities on downstream edges converted separately",
                    }
                )
                causal_status = "not_established_by_statistics; used_for_scenario_calibration_only"
                limitations = [*(stats.get("limits") or []), *(proposal.get("limitations") or [])]
                evidence_class = METHOD_EVIDENCE_CLASS[method]
                status = METHOD_STATUS[method]
            elif method in ("A", "B", "E"):
                specs = _normalize_inputs(proposal.get("inputs") or [])
                formula = str(proposal.get("formula") or "")
                if not specs:
                    if method == "E":
                        if not proposal.get("assumptions"):
                            return EstimateOutcome(ok=False, errors=["method_E_requires_explicit_assumption_inputs_or_assumptions"])
                        warnings.append("method_E_without_numeric_assumption_inputs")
                    elif method in ("A", "B") and not formula:
                        return EstimateOutcome(ok=False, errors=["formula_inputs_required"])
                    elif method in ("A", "B"):
                        warnings.append("constant_only_derived_formula")
                for spec in specs:
                    if spec.assumption and method != "E":
                        return EstimateOutcome(ok=False, errors=[f"assumption_input_not_allowed_for_method_{method}:{spec.name}"])
                    if not spec.assumption:
                        if not spec.evidence_ids:
                            return EstimateOutcome(ok=False, errors=[f"input_missing_evidence_ids:{spec.name}"])
                        invalid_input_ids = self._validate_evidence_ids(spec.evidence_ids)
                        if invalid_input_ids:
                            return EstimateOutcome(ok=False, errors=[f"input_unknown_evidence_ids:{spec.name}:{invalid_input_ids}"])
                        input_texts = [self.evidence_by_id[eid]["text"] for eid in spec.evidence_ids]
                        ok_numbers, _missing, number_reason = evidence_supports_numbers(
                            [(value, spec.unit) for value in (spec.low, spec.base, spec.high)],
                            input_texts,
                        )
                        if not ok_numbers:
                            return EstimateOutcome(ok=False, errors=[f"input_not_supported_by_cited_evidence:{spec.name}:{number_reason}"])
                if method == "E":
                    if not any(spec.assumption for spec in specs) and not proposal.get("assumptions"):
                        return EstimateOutcome(ok=False, errors=["method_E_requires_explicit_assumption_inputs_or_assumptions"])
                    evidence_anchor_ids = sorted({eid for spec in specs for eid in spec.evidence_ids} | set(evidence_ids))
                    if not evidence_anchor_ids:
                        return EstimateOutcome(ok=False, errors=["method_E_requires_evidence_anchors"])
                constants = {key: value for key, value in (proposal.get("constants") or {}).items() if key in PHYSICAL_CONSTANTS}
                base_inputs = _variant_inputs(specs, "base")
                low_inputs = _variant_inputs(specs, "low")
                high_inputs = _variant_inputs(specs, "high")
                value_base, sub_base = evaluate_formula(formula, base_inputs, constants)
                value_low, _ = evaluate_formula(formula, low_inputs, constants)
                value_high, _ = evaluate_formula(formula, high_inputs, constants)
                sensitivity = {"low": min(value_low, value_high), "base": value_base, "high": max(value_low, value_high), "unit": effect_unit}
                input_records = [
                    {
                        "name": spec.name,
                        "low": spec.low,
                        "base": spec.base,
                        "high": spec.high,
                        "unit": spec.unit,
                        "assumption": spec.assumption,
                        "evidence_ids": spec.evidence_ids,
                        "evidence_quote": spec.quote[:500],
                    }
                    for spec in specs
                ]
                audit.update(
                    {
                        "formula": formula,
                        "substituted_formula": sub_base,
                        "inputs": input_records,
                        "constants_used": constants,
                        "computed": {"low": sensitivity["low"], "base": sensitivity["base"], "high": sensitivity["high"]},
                        "period_basis": period_basis_info["period_basis"],
                        "source_period_basis": period_basis_info["source_period_basis"],
                        "period_basis_info": period_basis_info,
                        "period_basis_note": "sensitivity expressed per model period; any annual-to-quarter conversion must be explicit in formula/audit",
                        "assumptions": [record for record in input_records if record["assumption"]] + list(proposal.get("assumptions") or []),
                    }
                )
                causal_status = "mechanism_linked; quantitative estimate derived from cited evidence/assumptions"
                limitations = list(proposal.get("limitations") or [])
                evidence_class = METHOD_EVIDENCE_CLASS[method]
                status = METHOD_STATUS[method]
                evidence_all = sorted(set(evidence_ids) | {eid for spec in specs for eid in spec.evidence_ids})
            elif method == "D":
                benchmark = proposal.get("benchmark") or {}
                raw_values = benchmark.get("values") or []
                if not isinstance(raw_values, list) or not raw_values:
                    return EstimateOutcome(ok=False, errors=["benchmark_values_required"])
                parsed = []
                for entry in raw_values:
                    if not isinstance(entry, dict) or entry.get("value") is None:
                        continue
                    eids = [str(eid) for eid in entry.get("evidence_ids", []) if str(eid)]
                    if not eids or self._validate_evidence_ids(eids):
                        return EstimateOutcome(ok=False, errors=[f"benchmark_peer_missing_valid_evidence:{entry.get('company_id')}"])
                    ok_numbers, _, reason = evidence_supports_numbers([(float(entry["value"]), str(entry.get("unit") or ""))], [self.evidence_by_id[eid]["text"] for eid in eids])
                    if not ok_numbers:
                        return EstimateOutcome(ok=False, errors=[f"benchmark_value_not_supported:{entry.get('company_id')}:{reason}"])
                    parsed.append({"company_id": entry.get("company_id"), "value": float(entry["value"]), "unit": entry.get("unit"), "evidence_ids": eids})
                if not parsed:
                    return EstimateOutcome(ok=False, errors=["no_valid_benchmark_values"])
                values = sorted(item["value"] for item in parsed)
                median = statistics.median(values)
                benchmark_result = {
                    "metric": benchmark.get("metric"),
                    "sample_size": len(parsed),
                    "values": parsed,
                    "min": values[0],
                    "median": median,
                    "max": values[-1],
                    "aggregation": str(benchmark.get("aggregation") or "median"),
                }
                if len(parsed) < 2:
                    warnings.append("single_peer_benchmark:low_confidence_proxy")
                formula = str(proposal.get("formula") or "peer_median")
                constants = {key: value for key, value in (proposal.get("constants") or {}).items() if key in PHYSICAL_CONSTANTS}
                base_inputs = {"peer_low": benchmark_result["min"], "peer_median": median, "peer_high": benchmark_result["max"]}
                value_base, sub_base = evaluate_formula(formula, base_inputs, constants)
                value_low, _ = evaluate_formula(formula, {"peer_low": benchmark_result["min"], "peer_median": benchmark_result["min"], "peer_high": benchmark_result["min"]}, constants)
                value_high, _ = evaluate_formula(formula, {"peer_low": benchmark_result["max"], "peer_median": benchmark_result["max"], "peer_high": benchmark_result["max"]}, constants)
                sensitivity = {"low": min(value_low, value_high), "base": value_base, "high": max(value_low, value_high), "unit": effect_unit}
                evidence_all = sorted(set(evidence_ids) | {eid for item in parsed for eid in item["evidence_ids"]})
                audit.update(
                    {
                        "formula": formula,
                        "substituted_formula": sub_base,
                        "benchmark": benchmark_result,
                        "constants_used": constants,
                        "computed": {"low": sensitivity["low"], "base": sensitivity["base"], "high": sensitivity["high"]},
                        "period_basis": period_basis_info["period_basis"],
                        "source_period_basis": period_basis_info["source_period_basis"],
                        "period_basis_info": period_basis_info,
                        "period_basis_note": "proxy sensitivity from comparable operating metric; not company-specific disclosure",
                    }
                )
                causal_status = "proxy_benchmark_only; not a company-specific causal estimate"
                limitations = [*(proposal.get("limitations") or []), "Comparable-company proxy: peer differences, scale and mix limit transferability."]
                evidence_class = METHOD_EVIDENCE_CLASS[method]
                status = METHOD_STATUS[method]
            else:
                return EstimateOutcome(ok=False, errors=[f"unsupported method: {method}"])
            # Sensitivity magnitude is non-negative; economic sign belongs in direction.
            if min(sensitivity["low"], sensitivity["base"], sensitivity["high"]) < -1e-12:
                return EstimateOutcome(ok=False, errors=["negative_sensitivity_magnitude: encode sign in direction and use a positive magnitude formula"])
            if sensitivity["base"] == 0.0 and method in ("A", "B", "C"):
                warnings.append("zero_estimated_sensitivity")
            audit["direction"] = direction_meta
            # Preserve filing/disclosure provenance supplied by the proposal
            # (tax basis, scope, filing period/year, disclosed sensitivity)
            # so stored edges and downstream activations never lose it.
            for _key in ("scope", "tax_basis", "financial_metric"):
                if proposal.get(_key) is not None:
                    audit[_key] = proposal.get(_key)
            if isinstance(proposal.get("period"), dict):
                audit["period"] = dict(proposal["period"])
                if proposal["period"].get("year") is not None:
                    audit["filing_year"] = proposal["period"].get("year")
            if isinstance(proposal.get("disclosed_sensitivity"), dict):
                audit["disclosed_sensitivity"] = dict(proposal["disclosed_sensitivity"])
                disclosed_row = proposal["disclosed_sensitivity"]
                if disclosed_row.get("period_year") is not None:
                    audit["filing_year"] = disclosed_row.get("period_year")
                for _key in ("scope", "tax_basis", "financial_metric"):
                    audit.setdefault(_key, disclosed_row.get(_key))
            if isinstance(proposal.get("period_applicability"), dict):
                audit["period_applicability"] = dict(proposal["period_applicability"])
            edge = DependencyEdge.from_dict(
                {
                    "edge_id": str(proposal.get("dependency_id") or f"{company.company_id}:{effect_node}:{factor_id}:{index}"),
                    "cause_id": factor_id,
                    "effect_id": effect_node,
                    "company_id": company.company_id,
                    "mechanism": mechanism,
                    "direction": direction_value,
                    "direction_status": direction_status,
                    "reported_direction": direction_info.get("reported_direction"),
                    "direction_basis": direction_info.get("direction_basis"),
                    "direction_metadata": direction_meta,
                    "financial_line": financial_line,
                    "factor_unit": factor_unit,
                    "effect_unit": effect_unit,
                    "sensitivity": sensitivity,
                    "relationship": "linear",
                    "affected_share": proposal.get("affected_share", 1.0),
                    "pass_through": proposal.get("pass_through", 0.0),
                    "hedge_coverage": proposal.get("hedge_coverage", 0.0),
                    "hedge_basis": proposal.get("hedge_basis"),
                    "substitution": proposal.get("substitution", "unknown"),
                    "lag_periods": int(proposal.get("lag_periods") or 0),
                    "duration_periods": int(proposal.get("duration_periods") or 4),
                    "locked_until_period": int(proposal.get("locked_until_period") or 0),
                    "thresholds": thresholds if method == "C" else list(proposal.get("thresholds") or []),
                    "supporting_evidence_ids": evidence_all,
                    "contradictory_evidence_ids": [eid for eid in proposal.get("contradictory_evidence_ids", []) if eid in self.evidence_by_id],
                    "confidence": str(proposal.get("confidence") or ("low" if method in ("C", "D", "E") else "medium")),
                    "category": "fact" if method == "A" else "estimate" if method in ("B", "D") else "assumption" if method == "E" else "hypothesis",
                    "overlap_group": proposal.get("overlap_group"),
                    "reconciliation_role": str(proposal.get("route_role") or "component"),
                    "status": status,
                    "source": "m5_1_estimation",
                    "basis_label": METHOD_LABELS[method],
                    "falsifier": str(proposal.get("falsifier") or ""),
                    "materiality": dict(proposal.get("materiality") or {}),
                    "scenario": "all",
                    "route_note": str(proposal.get("route_note") or "deterministic_estimation_audited"),
                    "estimation_method": METHOD_LABELS[method],
                    "evidence_class": evidence_class,
                    "causal_status": causal_status,
                    "period_basis": period_basis_info["period_basis"],
                    "source_period_basis": period_basis_info["source_period_basis"],
                    "calculation_audit": audit,
                    "uncertainty": dict(
                        proposal.get("uncertainty")
                        or {
                            "low": sensitivity["low"],
                            "base": sensitivity["base"],
                            "high": sensitivity["high"],
                            "basis": METHOD_LABELS[method],
                        }
                    ),
                    "estimation_limitations": list(dict.fromkeys(limitations)),
                    "missing_information": list(proposal.get("missing_information") or []),
                    "scenario_overrides": dict(proposal.get("scenario_overrides") or {}),
                    "research_origin": str(proposal.get("research_origin") or "ai_proposed"),
                }
            )
            if proposal.get("derived_from_dependency_id"):
                edge.calculation_audit["derived_from_qualitative_dependency_id"] = proposal.get("derived_from_dependency_id")
            if proposal.get("supersedes_dependency_id"):
                edge.calculation_audit["supersedes_dependency_id"] = proposal.get("supersedes_dependency_id")
            if method == "E":
                edge.category = "assumption"
                edge.evidence_class = METHOD_EVIDENCE_CLASS["E"]
                edge.status = METHOD_STATUS["E"]
            elif method == "D":
                edge.category = "estimate"
                edge.evidence_class = METHOD_EVIDENCE_CLASS["D"]
                edge.status = METHOD_STATUS["D"]
            elif method == "C":
                edge.category = "hypothesis"
                edge.evidence_class = METHOD_EVIDENCE_CLASS["C"]
                edge.status = METHOD_STATUS["C"]
            elif method == "B":
                edge.category = "estimate"
                edge.evidence_class = METHOD_EVIDENCE_CLASS["B"]
                edge.status = METHOD_STATUS["B"]
            elif method == "A":
                edge.category = "fact"
                edge.evidence_class = METHOD_EVIDENCE_CLASS["A"]
                edge.status = METHOD_STATUS["A"]
            return EstimateOutcome(
                ok=True,
                edge=edge,
                factor_id=factor_id,
                factor_key=factor_key,
                node=node,
                audit=audit,
                warnings=warnings,
                empirical=empirical_result,
                benchmark=benchmark_result,
            )
        except (ValidationError, ValueError, TypeError, KeyError) as exc:
            errors.append(str(exc))
            return EstimateOutcome(ok=False, errors=errors, warnings=warnings)

    def estimate_many(self, company: CompanyBusinessMap, proposals: list[dict]) -> dict:
        """Estimate a list of proposals for one company with accept/reject ledger."""
        outcomes = []
        accepted = []
        rejected = []
        refusals = []
        for index, proposal in enumerate(proposals or []):
            outcome = self.estimate(company, proposal, index=index)
            outcomes.append(outcome.to_dict())
            if outcome.ok and outcome.edge is not None:
                accepted.append(outcome)
                if outcome.refusal:
                    refusals.append(outcome.to_dict())
            else:
                rejected.append({"index": index, "dependency_id": proposal.get("dependency_id") if isinstance(proposal, dict) else None, "errors": outcome.errors, "audit": outcome.audit})
        return {"outcomes": outcomes, "accepted": accepted, "rejected": rejected, "refusals": refusals}
