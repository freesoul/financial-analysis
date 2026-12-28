"""Dependency and exposure diagrams for research reports (pure stdlib).

Produces Mermaid ``flowchart LR`` source (no code fences) and complete
self-contained native-SVG HTML figures for:

* a single company's economic dependencies, and
* a portfolio's factor -> position allocated-exposure diagram.

No JavaScript, CDN, or Mermaid runtime is required: the SVG figures are
valid standalone markup and work offline.  All labels, mechanisms, and
tooltips are escaped before interpolation into HTML/SVG/Mermaid.

Company dependency data is read from ``result["dependencies"]`` with the
producer shape ``{"dependencies": [...], "graph": {"nodes": [...],
"edges": [...]}, "coverage": ...}``.  When ``graph`` is absent the
nodes/edges are reconstructed from the ``dependencies`` rows
(``cause_id`` -> ``effect_id``/``financial_line``), plus any
``qualitative_dependencies`` rows not already represented.
"""

from __future__ import annotations

import hashlib
import html
import math
from collections.abc import Mapping, Sequence
from typing import Any

__all__ = [
    "dependency_mermaid",
    "exposure_mermaid",
    "render_dependency_figure",
    "render_exposure_figure",
]

_MAX_DEPENDENCY_EDGES = 12
_MAX_EXPOSURE_FACTORS = 6
_MAX_EXPOSURE_POSITIONS = 4
_SVG_WIDTH = 1000

_COLORS = {
    "positive": "#137547",
    "negative": "#b42318",
    "ambiguous": "#5b6b82",
    "exposure": "#1763c2",
}
_COLOR_NAMES = {
    "positive": "pos",
    "negative": "neg",
    "ambiguous": "amb",
    "exposure": "exp",
}
_TONE_FILL = {
    "source": "#eaf2fd",
    "target": "#e6f4ea",
    "both": "#eef6ff",
    "neutral": "#f4f7fb",
}


# --------------------------------------------------------------------------
# Small tolerant helpers (untrusted/optional payload fields)
# --------------------------------------------------------------------------


def _as_dict(value: Any) -> dict:
    return value if isinstance(value, Mapping) else {}


def _as_list(value: Any) -> list:
    return list(value) if isinstance(value, (list, tuple)) else []


def _clean(value: Any) -> str:
    return " ".join(str(value or "").split())


def _truncate(text: Any, limit: int) -> str:
    cleaned = _clean(text)
    if len(cleaned) <= limit:
        return cleaned
    if limit <= 1:
        return cleaned[:limit]
    return cleaned[: limit - 1].rstrip() + "…"


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _fmt_num(value: Any) -> str:
    number = _num(value)
    if number is None:
        return ""
    if number == int(number) and abs(number) < 10000:
        return f"{int(number):,}"
    return f"{number:,.4g}"


def _fmt_amount(value: Any) -> str:
    number = _num(value)
    if number is None:
        return ""
    return f"{number:,.2f}"


def _first_text(row: Mapping[str, Any], *keys: str) -> str:
    for key in keys:
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return str(value)
    return ""


def _pct_points(value: Any) -> float | None:
    """Convert a NAV fraction to percentage points (0.05 -> 5.0).

    ``allocated_exposure_pct_nav`` from the integrated report is always a
    fraction of NAV, so it is multiplied by 100 consistently with no
    magnitude guessing and no re-derivation from base/NAV.
    """
    number = _num(value)
    if number is None:
        return None
    return number * 100.0


# --------------------------------------------------------------------------
# Dependency edge extraction
# --------------------------------------------------------------------------


def _direction_norm(row: Mapping[str, Any]) -> str:
    status = _clean(row.get("direction_status")).lower()
    if status in ("positive", "negative", "ambiguous"):
        return status
    if status == "unknown":
        return "ambiguous"
    direction = row.get("direction")
    if isinstance(direction, bool):
        pass
    elif isinstance(direction, (int, float)):
        if direction > 0:
            return "positive"
        if direction < 0:
            return "negative"
        return "ambiguous"
    elif isinstance(direction, str) and direction.strip():
        text = direction.strip().lower()
        if text in ("positive", "pos", "+", "up", "increase", "increases", "higher", "rises"):
            return "positive"
        if text in ("negative", "neg", "-", "down", "decrease", "decreases", "lower", "falls"):
            return "negative"
        if "positive" in text:
            return "positive"
        if "negative" in text:
            return "negative"
        return "ambiguous"
    sensitivity = row.get("sensitivity")
    if isinstance(sensitivity, Mapping):
        base = _num(sensitivity.get("base"))
        if base is not None and base != 0:
            return "positive" if base > 0 else "negative"
    elif _num(sensitivity) not in (None, 0):
        value = _num(sensitivity)
        return "positive" if (value or 0) > 0 else "negative"
    return "ambiguous"


def _sensitivity_text(row: Mapping[str, Any]) -> str:
    sensitivity = row.get("sensitivity")
    if isinstance(sensitivity, Mapping):
        parts = []
        for key in ("base", "low", "high"):
            formatted = _fmt_num(sensitivity.get(key))
            if formatted:
                parts.append(f"{key} {formatted}")
        unit = _clean(sensitivity.get("unit"))
        text = ", ".join(parts)
        if text and unit:
            text = f"{text} {unit}"
        return _truncate(text, 120)
    if isinstance(sensitivity, (int, float)) and not isinstance(sensitivity, bool):
        return _fmt_num(sensitivity)
    return ""


def _is_quantified(row: Mapping[str, Any]) -> bool:
    if isinstance(row.get("quantified"), bool):
        return bool(row["quantified"])
    lifecycle = _as_dict(row.get("lifecycle"))
    if isinstance(lifecycle.get("quantified"), bool):
        return bool(lifecycle["quantified"])
    sensitivity = row.get("sensitivity")
    if isinstance(sensitivity, Mapping) and sensitivity.get("base") is not None:
        return True
    if isinstance(sensitivity, (int, float)) and not isinstance(sensitivity, bool):
        return True
    method = _clean(row.get("estimation_method")).lower()
    if "qualitative" in method:
        return False
    status = _clean(row.get("status")).lower()
    if "qualitative" in status:
        return False
    return "quantitative" in status


def _active_value(row: Mapping[str, Any]) -> bool | None:
    lifecycle = _as_dict(row.get("lifecycle"))
    for source in (lifecycle, row):
        for key in ("compiled_active", "scenario_activated", "active"):
            if isinstance(source.get(key), bool):
                return bool(source[key])
    return None


def _lifecycle_text(row: Mapping[str, Any]) -> str:
    lifecycle = _as_dict(row.get("lifecycle"))
    bits = []
    active = _active_value(row)
    if active is not None:
        bits.append(f"active={'yes' if active else 'no'}")
    for key, label in (
        ("affects_financial_statements", "statements"),
        ("affects_valuation", "valuation"),
    ):
        value = lifecycle.get(key, row.get(key))
        if isinstance(value, bool):
            bits.append(f"{label}={'yes' if value else 'no'}")
    return "; ".join(bits)


def _node_labels(deps: Mapping[str, Any]) -> dict[str, str]:
    labels: dict[str, str] = {}
    graph = _as_dict(deps.get("graph"))
    raw_nodes = graph.get("nodes") if graph else deps.get("nodes")
    items = (
        [(str(key), value) for key, value in raw_nodes.items()]
        if isinstance(raw_nodes, Mapping)
        else [(None, value) for value in _as_list(raw_nodes)]
    )
    for key_id, node in items:
        if not isinstance(node, Mapping):
            continue
        node_id = _first_text(node, "node_id", "id", "factor_id", "node") or (key_id or "")
        if not node_id:
            continue
        label = _first_text(node, "name", "label", "title") or node_id
        labels[node_id] = label
    return labels


def _edge_ids(row: Mapping[str, Any]) -> tuple[str, str]:
    source = _first_text(row, "cause_id", "cause", "source", "from", "driver_id", "factor_id", "driver")
    target = _first_text(row, "effect_id", "effect", "target", "to", "financial_line")
    return source, target


def _merge_edge(primary: Mapping[str, Any], enrichment: Mapping[str, Any] | None) -> dict:
    if not enrichment:
        return dict(primary)
    merged = dict(enrichment)
    for key, value in primary.items():
        if value not in (None, "", {}, []):
            merged[key] = value
    merged_lifecycle = dict(_as_dict(enrichment.get("lifecycle")))
    merged_lifecycle.update(_as_dict(primary.get("lifecycle")))
    if merged_lifecycle:
        merged["lifecycle"] = merged_lifecycle
    return merged


def _build_edge(raw: Mapping[str, Any], node_labels: Mapping[str, str]) -> dict | None:
    source_id, target_id = _edge_ids(raw)
    if not source_id or not target_id or source_id == target_id:
        return None
    mechanism = _clean(raw.get("mechanism") or raw.get("description") or raw.get("effect_description"))
    sensitivity_text = _sensitivity_text(raw)
    direction = _direction_norm(raw)
    quantified = _is_quantified(raw)
    method = _clean(raw.get("estimation_method") or raw.get("method"))
    lifecycle = _as_dict(raw.get("lifecycle"))
    financial_line = _clean(raw.get("financial_line"))
    source_label = node_labels.get(source_id) or _first_text(raw, "cause_name", "source_name", "driver_name") or source_id
    # Prefer a graph-node name, then the short financial line, then the id.
    target_label = node_labels.get(target_id) or financial_line or target_id
    tooltip_bits = [
        f"{source_label} ({source_id}) -> {target_label} ({target_id})",
        f"direction: {direction}",
        f"{'quantified' if quantified else 'qualitative/unquantified'}",
    ]
    if method:
        tooltip_bits.append(f"method: {method}")
    if mechanism:
        tooltip_bits.append(f"mechanism: {mechanism}")
    if sensitivity_text:
        tooltip_bits.append(f"sensitivity: {sensitivity_text}")
    lifecycle_text = _lifecycle_text(raw)
    if lifecycle_text:
        tooltip_bits.append(lifecycle_text)
    return {
        "source_id": source_id,
        "target_id": target_id,
        "source_label": source_label,
        "target_label": target_label,
        "financial_line": financial_line or target_label,
        "direction": direction,
        "quantified": quantified,
        "mechanism": mechanism,
        "sensitivity_text": sensitivity_text,
        "method": method,
        "active": _active_value(raw),
        "edge_id": _clean(raw.get("edge_id") or raw.get("dependency_id")),
        "lifecycle": lifecycle,
        "blocked_reason": raw.get("blocked_reason") or lifecycle.get("blocked_reason"),
        "blocked_detail": raw.get("blocked_detail") or lifecycle.get("blocked_detail"),
        "inactive_reasons": raw.get("inactive_reasons") or lifecycle.get("inactive_reasons") or raw.get("inactive_reason") or lifecycle.get("inactive_reason"),
        "tooltip": "; ".join(bit for bit in tooltip_bits if bit),
        "raw": dict(raw),
    }


def _extract_dependency_edges(result: Any) -> tuple[dict[str, str], list[dict]]:
    """Return (node_id -> label, sorted dependency edges) for ``result``.

    Internal helper shared by the diagram helpers and the HTML research
    report's dependency table.  Edges are deterministically ordered:
    quantified first, then active, then source/target/edge ids.
    """
    if not isinstance(result, Mapping):
        return {}, []
    deps_raw = result.get("dependencies")
    if isinstance(deps_raw, Mapping):
        deps: Mapping[str, Any] = deps_raw
    elif isinstance(deps_raw, (list, tuple)):
        deps = {"dependencies": list(deps_raw)}
    else:
        deps = {}
    node_labels = _node_labels(deps)
    graph = _as_dict(deps.get("graph"))
    graph_edges = [row for row in _as_list(graph.get("edges")) if isinstance(row, Mapping)]
    top_edges = [row for row in _as_list(deps.get("edges")) if isinstance(row, Mapping)]
    rows = [row for row in _as_list(deps.get("dependencies")) if isinstance(row, Mapping)]
    qualitative = [row for row in _as_list(deps.get("qualitative_dependencies")) if isinstance(row, Mapping)]

    row_by_edge_id: dict[str, Mapping[str, Any]] = {}
    row_by_pair: dict[tuple[str, str], Mapping[str, Any]] = {}
    for row in rows:
        edge_id = _clean(row.get("edge_id") or row.get("dependency_id"))
        if edge_id:
            row_by_edge_id.setdefault(edge_id, row)
        pair = _edge_ids(row)
        if pair[0] and pair[1]:
            row_by_pair.setdefault(pair, row)

    primary = graph_edges or top_edges
    edges: list[dict] = []
    seen: set[tuple[str, str, str]] = set()

    def _add(raw: Mapping[str, Any]) -> None:
        edge = _build_edge(raw, node_labels)
        if edge is None:
            return
        dedupe_key = (edge["source_id"], edge["target_id"], edge["edge_id"] or _truncate(edge["mechanism"], 80))
        if dedupe_key in seen:
            return
        seen.add(dedupe_key)
        edges.append(edge)

    primary_pairs: set[tuple[str, str]] = set()
    for raw in primary:
        edge_id = _clean(raw.get("edge_id") or raw.get("dependency_id"))
        pair = _edge_ids(raw)
        primary_pairs.add(pair)
        enrichment = row_by_edge_id.get(edge_id) or row_by_pair.get(pair)
        _add(_merge_edge(raw, enrichment))

    if primary:
        # Supplement with row/qualitative edges not represented in the graph.
        for raw in [*rows, *qualitative]:
            pair = _edge_ids(raw)
            edge_id = _clean(raw.get("edge_id") or raw.get("dependency_id"))
            if pair in primary_pairs or (edge_id and edge_id in row_by_edge_id and any(e["edge_id"] == edge_id for e in edges)):
                continue
            _add(raw)
    else:
        for raw in [*rows, *qualitative]:
            _add(raw)

    def _sort_key(edge: dict) -> tuple:
        active_rank = 0 if edge["active"] is True else (1 if edge["active"] is None else 2)
        return (
            0 if edge["quantified"] else 1,
            active_rank,
            edge["source_id"],
            edge["target_id"],
            edge["edge_id"],
        )

    edges.sort(key=_sort_key)
    return node_labels, edges


def _cap_edges(edges: Sequence[dict], limit: int) -> tuple[list[dict], int]:
    total = len(edges)
    return list(edges[:limit]), total


# --------------------------------------------------------------------------
# Mermaid helpers
# --------------------------------------------------------------------------


def _mermaid_clean(text: Any, limit: int) -> str:
    # ``|``, ``#`` and ``;`` can break Mermaid syntax (edge-label delimiters,
    # comments / entity codes, and statement separators) even inside quoted
    # labels; quotes/backslashes can break the quoted form itself.  Replace
    # them with safe equivalents so the cleaned text is safe both in node
    # labels (``n0["..."]``) and in quoted edge labels (``-->|"..."|``).
    cleaned = _clean(text).replace("\n", " ")
    cleaned = (
        cleaned.replace("`", "'")
        .replace('"', "'")
        .replace("\\", "/")
        .replace("|", "/")
        .replace("#", "")
        .replace(";", ",")
        .replace("[", "(")
        .replace("]", ")")
        .replace("{", "(")
        .replace("}", ")")
        .replace("<", "")
        .replace(">", "")
    )
    return _truncate(cleaned, limit)


def _mermaid_edge_label(edge: Mapping[str, Any]) -> str:
    bits = [str(edge.get("direction") or "ambiguous")]
    sensitivity = _clean(edge.get("sensitivity_text"))
    mechanism = _clean(edge.get("mechanism"))
    if sensitivity:
        bits.append(sensitivity)
    if mechanism:
        bits.append(mechanism)
    if not sensitivity and not mechanism and edge.get("method"):
        bits.append(_clean(edge["method"]))
    return _mermaid_clean("; ".join(bits), 72)


def _mermaid_node_order(edges: Sequence[Mapping[str, Any]]) -> tuple[list[str], dict[str, str], dict[str, str]]:
    order: list[str] = []
    labels: dict[str, str] = {}
    for edge in edges:
        for node_id, label in ((edge["source_id"], edge["source_label"]), (edge["target_id"], edge["target_label"])):
            if node_id not in labels:
                labels[node_id] = label
                order.append(node_id)
    ids = {node_id: f"n{index}" for index, node_id in enumerate(order)}
    return order, labels, ids


def _mermaid_source(
    edges: Sequence[Mapping[str, Any]],
    *,
    node_order: list[str],
    node_labels: Mapping[str, str],
    node_ids: Mapping[str, str],
    edge_label_fn,
    color_fn,
    truncated_note: str,
) -> str:
    lines = ["flowchart LR"]
    for node_id in node_order:
        lines.append(f"%% node {node_ids[node_id]}: {_mermaid_clean(node_id, 160)}")
        # 72 chars: the exposure factor "% NAV" prefix survives truncation.
        lines.append(f'{node_ids[node_id]}["{_mermaid_clean(node_labels.get(node_id, node_id), 72)}"]')
    for edge in edges:
        source = node_ids[str(edge["source_id"])]
        target = node_ids[str(edge["target_id"])]
        # Re-clean defensively and emit the quoted form ``-->|"label"|`` /
        # ``-.->|"label"|`` so no label character can break the edge syntax.
        label = _mermaid_clean(edge_label_fn(edge), 120) or "exposure"
        if edge.get("quantified"):
            lines.append(f'{source} -->|"{label}"| {target}')
        else:
            lines.append(f'{source} -.->|"{label}"| {target}')
    for index, edge in enumerate(edges):
        color = color_fn(edge)
        dash = ",stroke-dasharray:5 5" if not edge.get("quantified") else ""
        lines.append(f"linkStyle {index} stroke:{color},stroke-width:2px{dash}")
    if truncated_note:
        lines.append(f"%% {_mermaid_clean(truncated_note, 160)}")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Native SVG helpers
# --------------------------------------------------------------------------


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _layers(node_ids: Sequence[str], edges: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    layer = {node_id: 0 for node_id in node_ids}
    outgoing: dict[str, list[str]] = {node_id: [] for node_id in node_ids}
    indegree = {node_id: 0 for node_id in node_ids}
    seen_pairs: set[tuple[str, str]] = set()
    for edge in edges:
        source, target = str(edge["source_id"]), str(edge["target_id"])
        if source in layer and target in layer and (source, target) not in seen_pairs:
            seen_pairs.add((source, target))
            outgoing[source].append(target)
            indegree[target] += 1
    for targets in outgoing.values():
        targets.sort()
    queue = sorted(node_id for node_id in node_ids if indegree[node_id] == 0)
    processed: set[str] = set()
    while queue:
        current = queue.pop(0)
        processed.add(current)
        for target in outgoing.get(current, []):
            if layer[target] < layer[current] + 1:
                layer[target] = layer[current] + 1
            indegree[target] -= 1
            if indegree[target] == 0:
                queue.append(target)
        queue.sort()
    # Cycles (feedback loops): place remaining nodes in deterministic layers.
    next_layer = (max(layer.values()) + 1) if layer else 0
    for node_id in sorted(set(node_ids) - processed):
        layer[node_id] = next_layer
        next_layer += 1
    return layer


def _render_svg_figure(
    *,
    nodes: list[dict],
    edges: list[dict],
    title: str,
    caption: str,
    figure_class: str,
    legend: Sequence[tuple[str, bool, str]],
) -> str:
    if not nodes or not edges:
        return ""
    node_ids = [str(node["id"]) for node in nodes]
    layer_of = _layers(node_ids, edges)
    # Honour an explicit layer when supplied (exposure diagram: factor=0, position=1).
    for node in nodes:
        if isinstance(node.get("layer"), int):
            layer_of[str(node["id"])] = int(node["layer"])
    layers_present = sorted(set(layer_of.values()))
    # Compact layers to 0..n-1 while preserving order.
    remap = {old: new for new, old in enumerate(layers_present)}
    layer_of = {node_id: remap[layer] for node_id, layer in layer_of.items()}

    by_layer: dict[int, list[dict]] = {}
    for node in nodes:
        by_layer.setdefault(layer_of[str(node["id"])], []).append(node)
    for layer_nodes in by_layer.values():
        layer_nodes.sort(key=lambda node: (_clean(node.get("label")), str(node["id"])))

    num_layers = len(by_layer)
    max_rows = max(len(layer_nodes) for layer_nodes in by_layer.values())
    box_w = 320 if num_layers <= 2 else max(150, min(260, _SVG_WIDTH // max(1, num_layers) - 36))
    box_h = 38
    row_h = 54
    top = 24
    legend_h = 42
    height = int(top + max_rows * row_h + legend_h)
    label_limit = max(18, int((box_w - 18) / 7.2))

    positions: dict[str, tuple[float, float]] = {}
    for layer, layer_nodes in by_layer.items():
        center_x = (layer + 0.5) * _SVG_WIDTH / num_layers
        x = min(max(center_x - box_w / 2, 10), _SVG_WIDTH - box_w - 10)
        total_h = len(layer_nodes) * row_h
        start_y = top + (max_rows * row_h - total_h) / 2
        for index, node in enumerate(layer_nodes):
            y = start_y + index * row_h
            positions[str(node["id"])] = (x, y)

    marker_key = hashlib.sha256(f"{title}\n{caption}\n{figure_class}".encode()).hexdigest()[:8]
    parts: list[str] = []
    parts.append(f'<figure class="{_esc(figure_class)}">')
    parts.append(
        f'<svg viewBox="0 0 {_SVG_WIDTH} {height}" width="{_SVG_WIDTH}" height="{height}" '
        f'role="img" aria-label="{_esc(title)}"><title>{_esc(title)}</title>'
    )
    parts.append("<defs>")
    for direction, color in _COLORS.items():
        marker_id = f"arrow-{marker_key}-{_COLOR_NAMES[direction]}"
        parts.append(
            f'<marker id="{marker_id}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
            f'<path d="M 0 1 L 10 5 L 0 9 z" fill="{color}"/></marker>'
        )
    parts.append("</defs>")

    # Deterministic edge-label staggering: crossing edges share a midpoint,
    # so offset by slope first, then resolve any remaining label-box
    # collisions (vertical steps preferred), always clamped in the viewBox.
    _label_box_h = 14.0
    _label_step_y = 16.0
    _label_step_x = 44.0
    placed_label_boxes: list[tuple[float, float, float, float]] = []

    def _place_edge_label(center_x: float, center_y: float, slope: float, label: str) -> tuple[float, float]:
        width_est = max(12.0, len(label) * 6.8)
        half_w = width_est / 2
        half_h = _label_box_h / 2
        max_y = max(12.0, float(height) - 12.0)

        def _clamped(x_value: float, y_value: float) -> tuple[float, float]:
            x_value = (
                min(max(x_value, half_w + 4), _SVG_WIDTH - half_w - 4)
                if width_est + 8 < _SVG_WIDTH
                else _SVG_WIDTH / 2
            )
            return x_value, min(max(y_value, 12.0), max_y)

        def _box(x_value: float, y_value: float) -> tuple[float, float, float, float]:
            return (x_value - half_w, y_value - half_h, x_value + half_w, y_value + half_h)

        def _collides(box: tuple[float, float, float, float]) -> bool:
            return any(
                box[0] < other[2] + 2
                and box[2] + 2 > other[0]
                and box[1] < other[3] + 2
                and box[3] + 2 > other[1]
                for other in placed_label_boxes
            )

        slope_offset = 8.0 if slope > 24 else (-8.0 if slope < -24 else 0.0)
        base_x, base_y = _clamped(center_x, center_y + slope_offset)
        offsets = [(0.0, 0.0)]
        for multiple in range(1, 11):
            offsets.extend(
                [
                    (0.0, multiple * _label_step_y),
                    (0.0, -multiple * _label_step_y),
                    (multiple * _label_step_x, 0.0),
                    (-multiple * _label_step_x, 0.0),
                ]
            )
        seen: set[tuple[float, float]] = set()
        for offset_x, offset_y in offsets:
            x_value, y_value = _clamped(base_x + offset_x, base_y + offset_y)
            key = (round(x_value, 1), round(y_value, 1))
            if key in seen:
                continue
            seen.add(key)
            box = _box(x_value, y_value)
            if not _collides(box):
                placed_label_boxes.append(box)
                return x_value, y_value
        placed_label_boxes.append(_box(base_x, base_y))
        return base_x, base_y

    # Edges first (under nodes), with tooltips.
    for edge in edges:
        source_id, target_id = str(edge["source_id"]), str(edge["target_id"])
        if source_id not in positions or target_id not in positions:
            continue
        sx, sy = positions[source_id]
        tx, ty = positions[target_id]
        x1, y1 = sx + box_w, sy + box_h / 2
        x2, y2 = tx, ty + box_h / 2
        direction = str(edge.get("direction") or "ambiguous")
        color = _COLORS.get(direction, _COLORS["ambiguous"])
        marker_id = f"arrow-{marker_key}-{_COLOR_NAMES.get(direction, 'amb')}"
        dash = ' stroke-dasharray="6 4"' if not edge.get("quantified") else ""
        dx = max(36.0, abs(x2 - x1) / 2)
        path_d = f"M {x1:.1f} {y1:.1f} C {x1 + dx:.1f} {y1:.1f}, {x2 - dx:.1f} {y2:.1f}, {x2 - 4:.1f} {y2:.1f}"
        parts.append(f"<g><title>{_esc(edge.get('tooltip', ''))}</title>")
        parts.append(
            f'<path d="{path_d}" fill="none" stroke="{color}" stroke-width="2"{dash} '
            f'marker-end="url(#{marker_id})"/>'
        )
        label = _truncate(edge.get("label_text") or edge.get("direction") or "", 36)
        if label:
            mid_x = (x1 + x2) / 2
            mid_y = (y1 + y2) / 2 - 5
            label_x, label_y = _place_edge_label(mid_x, mid_y, y2 - y1, label)
            parts.append(
                f'<text x="{label_x:.1f}" y="{label_y:.1f}" font-size="11" fill="{color}" text-anchor="middle" '
                f'style="paint-order:stroke;stroke:#ffffff;stroke-width:3px">{_esc(label)}</text>'
            )
        parts.append("</g>")

    # Nodes with tooltips (label + node id).
    for node in nodes:
        node_id = str(node["id"])
        x, y = positions[node_id]
        tone = _TONE_FILL.get(str(node.get("tone") or "neutral"), _TONE_FILL["neutral"])
        tooltip = _clean(node.get("tooltip")) or f"{node.get('label', node_id)} ({node_id})"
        parts.append(f"<g><title>{_esc(tooltip)}</title>")
        parts.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{box_w}" height="{box_h}" rx="8" '
            f'fill="{tone}" stroke="#1763c2" stroke-width="1.2"/>'
        )
        parts.append(
            f'<text x="{x + box_w / 2:.1f}" y="{y + box_h / 2 + 4:.1f}" font-size="12" fill="#1a2332" '
            f'text-anchor="middle">{_esc(_truncate(node.get("label", node_id), label_limit))}</text>'
        )
        parts.append("</g>")

    # Legend.
    legend_y = height - 22
    legend_x = 20.0
    for color, dashed, text in legend:
        dash = ' stroke-dasharray="6 4"' if dashed else ""
        parts.append(
            f'<line x1="{legend_x:.1f}" y1="{legend_y - 4}" x2="{legend_x + 28:.1f}" y2="{legend_y - 4}" '
            f'stroke="{color}" stroke-width="2.5"{dash}/>'
        )
        parts.append(
            f'<text x="{legend_x + 34:.1f}" y="{legend_y:.1f}" font-size="11.5" fill="#334155">{_esc(text)}</text>'
        )
        legend_x += 34 + len(text) * 7.0 + 20

    parts.append("</svg>")
    parts.append(f"<figcaption>{_esc(caption)}</figcaption>")
    parts.append("</figure>")
    return "".join(parts)


def _dependency_edge_label(edge: Mapping[str, Any]) -> str:
    sensitivity = _clean(edge.get("sensitivity_text"))
    mechanism = _clean(edge.get("mechanism"))
    if sensitivity:
        return _truncate(f"{edge.get('direction')}; {sensitivity}", 44)
    if mechanism:
        return _truncate(f"{edge.get('direction')}: {mechanism}", 48)
    return str(edge.get("direction") or "ambiguous")


def _node_tones(edges: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    tones: dict[str, str] = {}
    for edge in edges:
        source, target = str(edge["source_id"]), str(edge["target_id"])
        tones[source] = "both" if tones.get(source) == "target" else "source"
        tones[target] = "both" if tones.get(target) == "source" else "target"
    return tones


# --------------------------------------------------------------------------
# Company dependency diagram (public contract)
# --------------------------------------------------------------------------


def dependency_mermaid(result: Mapping[str, Any]) -> str | None:
    """Return Mermaid ``flowchart LR`` source for a company's dependencies.

    Returns ``None`` when no usable dependency edges exist.  Edges are
    capped at 12 (quantified/active first, deterministic order) with a
    truncation comment when capped.
    """
    _labels, edges = _extract_dependency_edges(result)
    if not edges:
        return None
    shown, total = _cap_edges(edges, _MAX_DEPENDENCY_EDGES)
    order, labels, ids = _mermaid_node_order(shown)
    note = f"Showing {len(shown)} of {total} dependency edges" if total > len(shown) else ""
    return _mermaid_source(
        shown,
        node_order=order,
        node_labels=labels,
        node_ids=ids,
        edge_label_fn=lambda edge: _mermaid_edge_label(edge),
        color_fn=lambda edge: _COLORS.get(str(edge.get("direction")), _COLORS["ambiguous"]),
        truncated_note=note,
    )


def render_dependency_figure(result: Mapping[str, Any]) -> str:
    """Return a self-contained native-SVG dependency figure, or ``""``."""
    _labels, edges = _extract_dependency_edges(result)
    if not edges:
        return ""
    shown, total = _cap_edges(edges, _MAX_DEPENDENCY_EDGES)
    order, labels, _ids = _mermaid_node_order(shown)
    tones = _node_tones(shown)
    nodes = []
    for node_id in order:
        label = labels.get(node_id, node_id)
        nodes.append(
            {
                "id": node_id,
                "label": label,
                "tone": tones.get(node_id, "neutral"),
                "tooltip": f"{label} ({node_id})",
            }
        )
    svg_edges = []
    for edge in shown:
        svg_edges.append(
            {
                **edge,
                "label_text": _dependency_edge_label(edge),
            }
        )
    quantified_count = sum(1 for edge in shown if edge["quantified"])
    caption_bits = [
        (
            f"Economic dependency diagram: showing {len(shown)} of {total} edges "
            f"({quantified_count} quantified, solid; qualitative edges are dashed)."
        ),
        (
            "Green is a positive direction, red is negative, and grey is ambiguous or unknown; "
            "hover over a node or edge for its identifier, mechanism, and sensitivity where recorded."
        ),
    ]
    if total > len(shown):
        caption_bits.append(
            f"Truncated to the first {len(shown)} edges (quantified/active first); "
            f"{total - len(shown)} more edge(s) are listed in the table."
        )
    legend = [
        (_COLORS["positive"], False, "Quantified, positive"),
        (_COLORS["negative"], False, "Quantified, negative"),
        (_COLORS["ambiguous"], True, "Qualitative / ambiguous"),
        (_COLORS["exposure"], False, "Node"),
    ]
    # The last legend swatch is decorative; keep legend focused on edges.
    legend = legend[:3]
    return _render_svg_figure(
        nodes=nodes,
        edges=svg_edges,
        title="Economic dependency diagram",
        caption=" ".join(caption_bits),
        figure_class="chart dependency-diagram",
        legend=legend,
    )


# --------------------------------------------------------------------------
# Portfolio factor exposure diagram (public contract)
# --------------------------------------------------------------------------


def _factor_sort_key(row: Mapping[str, Any]) -> tuple[float, float, str]:
    """Deterministic sort key: allocated base first, then pct of NAV.

    ``_extract_exposures`` renames ``allocated_exposure_pct_nav`` to
    ``pct_nav`` on its internal rows, so both keys are accepted; pct-only
    rows (no base) therefore sort by their pct instead of as zero.
    Base and pct are separate tuple elements (never mixed in one scalar,
    as they have different units).
    """
    base = _num(row.get("allocated_exposure_base"))
    pct = _num(row.get("allocated_exposure_pct_nav"))
    if pct is None:
        pct = _num(row.get("pct_nav"))
    return (
        -abs(base) if base is not None else 0.0,
        -abs(pct) if pct is not None else 0.0,
        str(row.get("factor_id") or ""),
    )


def _extract_exposures(
    factor_rows: Sequence[Mapping[str, Any]],
    *,
    base_currency: str | None = None,
) -> tuple[list[dict], list[dict], int]:
    """Return (factor nodes, edges, total factor count) for exposure diagrams."""
    if isinstance(factor_rows, Mapping):
        mapping_rows: list[dict] = []
        for key, value in factor_rows.items():
            if isinstance(value, Mapping):
                row = dict(value)
                row.setdefault("factor_id", str(key))
                mapping_rows.append(row)
        rows = mapping_rows
    elif not isinstance(factor_rows, Sequence) or isinstance(factor_rows, (str, bytes)):
        return [], [], 0
    else:
        rows = [row for row in factor_rows if isinstance(row, Mapping)]
    usable: list[dict] = []
    for row in rows:
        factor_id = _first_text(row, "factor_id", "id", "factor")
        if not factor_id:
            continue
        label = _first_text(row, "label", "name") or factor_id
        positions_raw = row.get("positions") or row.get("contributors") or []
        if not isinstance(positions_raw, (list, tuple)):
            continue
        # Aggregate repeated records for the same symbol within this factor.
        by_symbol: dict[str, dict] = {}
        for position in positions_raw:
            if not isinstance(position, Mapping):
                continue
            symbol = _first_text(position, "symbol", "ticker", "issuer_id", "position_id")
            if not symbol:
                continue
            # Track whether any record for this symbol actually carries an
            # amount: a missing amount must not be silently coerced to a
            # genuine 0.0 (explicit ``is None`` checks preserve a real zero).
            allocated = _num(position.get("allocated_exposure_base"))
            if allocated is None:
                allocated = _num(position.get("allocated_exposure"))
            entry = by_symbol.setdefault(
                symbol,
                {
                    "symbol": symbol,
                    "allocated_exposure_base": 0.0,
                    "has_amount": False,
                    "note": "",
                    "name": _first_text(position, "name", "label", "issuer_name"),
                },
            )
            if allocated is not None:
                entry["allocated_exposure_base"] += float(allocated)
                entry["has_amount"] = True
            note = _clean(position.get("edge_overlap_note") or position.get("note"))
            if note and not entry["note"]:
                entry["note"] = note
        if not by_symbol:
            continue
        # Amount-bearing positions first (largest amount first, genuine zero
        # included); positions with no recorded amount sort last.
        positions = sorted(
            by_symbol.values(),
            key=lambda item: (
                0 if item.get("has_amount") else 1,
                -abs(float(item["allocated_exposure_base"] or 0.0)),
                str(item["symbol"]),
            ),
        )[:_MAX_EXPOSURE_POSITIONS]
        usable.append(
            {
                "factor_id": factor_id,
                "label": label,
                "pct_nav": row.get("allocated_exposure_pct_nav"),
                "allocated_exposure_base": row.get("allocated_exposure_base"),
                "unresolved_risk": row.get("unresolved_risk") is True,
                "positions": positions,
            }
        )
    usable.sort(key=_factor_sort_key)
    total_factors = len(usable)
    selected = usable[:_MAX_EXPOSURE_FACTORS]
    if not selected:
        return [], [], total_factors

    currency = _clean(base_currency)
    nodes: list[dict] = []
    seen_positions: set[str] = set()
    edges: list[dict] = []
    for factor in selected:
        factor_id = str(factor["factor_id"])
        factor_label = str(factor["label"])
        pct_points = _pct_points(factor["pct_nav"])
        # The factor % NAV belongs to the factor node (one pct per factor),
        # not to each of its edges.  Pct goes first so it survives the
        # SVG/Mermaid node-label truncation even for long factor labels;
        # the full label + pct remains in the tooltip below.
        factor_display_label = (
            f"{pct_points:.1f}% NAV — {factor_label}" if pct_points is not None else factor_label
        )
        factor_tooltip_bits = [f"{factor_label} ({factor_id})"]
        if pct_points is not None:
            factor_tooltip_bits.append(f"allocated exposure {pct_points:.1f}% of NAV")
        nodes.append(
            {
                "id": factor_id,
                "label": factor_display_label,
                "layer": 0,
                "tone": "source",
                "tooltip": "; ".join(factor_tooltip_bits),
            }
        )
        for position in factor["positions"]:
            symbol = str(position["symbol"])
            if symbol not in seen_positions:
                seen_positions.add(symbol)
                pos_label = position.get("name") or symbol
                nodes.append(
                    {
                        "id": symbol,
                        "label": symbol,
                        "layer": 1,
                        "tone": "target",
                        "tooltip": f"{pos_label} ({symbol})",
                    }
                )
            # Edge labels carry only this position's allocated amount
            # (or "amount n/a" when no record for the symbol has one).
            has_amount = bool(position.get("has_amount"))
            if has_amount:
                amount_text = _fmt_amount(position["allocated_exposure_base"])
                label_text = (f"{amount_text} {currency}".strip() if currency else amount_text) or "amount n/a"
            else:
                label_text = "amount n/a"
            tooltip_bits = [
                f"{factor_label} ({factor_id}) -> {symbol}",
                f"allocated exposure: {label_text}",
            ]
            if position.get("note"):
                tooltip_bits.append(str(position["note"]))
            if factor["unresolved_risk"]:
                tooltip_bits.append("unresolved/assumption risk where flagged")
            edges.append(
                {
                    "source_id": factor_id,
                    "target_id": symbol,
                    "source_label": factor_label,
                    "target_label": symbol,
                    "direction": "ambiguous" if factor["unresolved_risk"] else "exposure",
                    "quantified": not factor["unresolved_risk"],
                    "mechanism": str(position.get("note") or ""),
                    "sensitivity_text": label_text,
                    "method": "",
                    "active": True,
                    "edge_id": "",
                    "tooltip": "; ".join(tooltip_bits),
                    "label_text": _truncate(label_text, 44),
                }
            )
    return nodes, edges, total_factors


def _exposure_edge_label(edge: Mapping[str, Any]) -> str:
    # Amount only (e.g. "8,594.00 EUR" or "amount n/a"); the factor % NAV
    # lives on the factor node, not on each edge.
    return _mermaid_clean(edge.get("label_text") or edge.get("sensitivity_text") or "amount n/a", 56)


def exposure_mermaid(
    factor_rows: Sequence[Mapping[str, Any]],
    *,
    base_currency: str | None = None,
) -> str | None:
    """Return Mermaid ``flowchart LR`` source for factor -> position exposure.

    Limited to the top 6 factors by allocated exposure and the top 4
    positions per factor.  Returns ``None`` when no usable rows exist.
    """
    nodes, edges, total_factors = _extract_exposures(factor_rows, base_currency=base_currency)
    if not nodes or not edges:
        return None
    labels = {str(node["id"]): str(node["label"]) for node in nodes}
    order = [str(node["id"]) for node in nodes]
    ids = {node_id: f"n{index}" for index, node_id in enumerate(order)}
    shown_factors = len({str(edge["source_id"]) for edge in edges})
    note = (
        f"Showing top {shown_factors} of {total_factors} factors by allocated exposure; "
        "allocated exposure is non-additive across overlapping factor channels"
        if total_factors > shown_factors
        else "Allocated exposure is non-additive across overlapping factor channels"
    )
    return _mermaid_source(
        edges,
        node_order=order,
        node_labels=labels,
        node_ids=ids,
        edge_label_fn=_exposure_edge_label,
        color_fn=lambda edge: _COLORS.get(str(edge.get("direction")), _COLORS["exposure"]),
        truncated_note=note,
    )


def render_exposure_figure(
    factor_rows: Sequence[Mapping[str, Any]],
    *,
    base_currency: str | None = None,
) -> str:
    """Return a self-contained native-SVG factor exposure figure, or ``""``."""
    nodes, edges, total_factors = _extract_exposures(factor_rows, base_currency=base_currency)
    if not nodes or not edges:
        return ""
    shown_factors = len({str(edge["source_id"]) for edge in edges})
    currency_text = f" Amounts are in {base_currency}." if _clean(base_currency) else ""
    caption = (
        f"Factor exposure diagram: showing the top {shown_factors} factors by allocated exposure "
        f"and the top {_MAX_EXPOSURE_POSITIONS} positions per factor."
        + (f" ({total_factors - shown_factors} more factor(s) omitted.)" if total_factors > shown_factors else "")
        + " Allocated exposure is non-additive across overlapping factor channels; "
        "factor nodes show the factor allocated exposure as % NAV, "
        "edges show only the position allocated amount (or amount n/a where not recorded) "
        "and any overlap note; hover over a node or edge for details."
        + currency_text
    )
    legend = [
        (_COLORS["exposure"], False, "Allocated exposure"),
        (_COLORS["ambiguous"], True, "Unresolved / assumption risk"),
    ]
    return _render_svg_figure(
        nodes=nodes,
        edges=edges,
        title="Portfolio factor exposure diagram",
        caption=caption,
        figure_class="chart exposure-diagram",
        legend=legend,
    )
