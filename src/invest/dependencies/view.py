"""Company dependency graph views, strongest exposures and Mermaid export."""

from __future__ import annotations


def _edge_impact(edge: dict) -> float:
    materiality = edge.get("materiality") or {}
    for key in ("potential_impact_pct_operating_profit", "potential_impact_pct"):
        if materiality.get(key) is not None:
            return abs(float(materiality[key]))
    sensitivity = edge.get("sensitivity") or {}
    values = [abs(float(value)) for value in (sensitivity.get("low"), sensitivity.get("base"), sensitivity.get("high")) if value is not None]
    return max(values) if values else 0.0


def strongest_exposures(edges: list[dict], *, limit: int = 8) -> list[dict]:
    """Rank company dependencies by materiality/impact and evidence quality."""
    ranked = sorted(
        edges,
        key=lambda edge: (
            -_edge_impact(edge),
            0 if edge.get("status", "").startswith("validated") else 1,
            edge["edge_id"],
        ),
    )
    results = []
    for edge in ranked[:limit]:
        sensitivity = edge.get("sensitivity") or {}
        results.append(
            {
                "edge_id": edge["edge_id"],
                "factor_id": edge["cause_id"],
                "operating_driver": edge["effect_id"],
                "financial_line": edge["financial_line"],
                "mechanism": edge["mechanism"],
                "direction": edge["direction"],
                "sensitivity": sensitivity,
                "relationship": edge.get("relationship"),
                "affected_share": edge.get("affected_share"),
                "pass_through": edge.get("pass_through"),
                "hedge_coverage": edge.get("hedge_coverage"),
                "time_lag": edge.get("lag_periods", 0),
                "duration": edge.get("duration_periods"),
                "status": edge.get("status"),
                "basis_label": edge.get("basis_label"),
                "confidence": edge.get("confidence"),
                "potential_impact_pct_operating_profit": (edge.get("materiality") or {}).get("potential_impact_pct_operating_profit"),
                "supporting_evidence_ids": edge.get("supporting_evidence_ids", []),
                "contradictory_evidence_ids": edge.get("contradictory_evidence_ids", []),
                "qualitative": sensitivity.get("base") is None and sensitivity.get("low") is None and sensitivity.get("high") is None,
            }
        )
    return results


def relevant_graph_slice(graph: dict, company_id: str) -> dict:
    """Return company edges plus upstream shared-factor bridge edges."""
    all_edges = graph.get("edges", [])
    company_edges = [edge for edge in all_edges if edge.get("company_id") == company_id]
    relevant_factors = {edge["cause_id"] for edge in company_edges}
    # Include factor-to-factor composition edges that feed a company's factors, transitively.
    changed = True
    bridge_edges: list[dict] = []
    while changed:
        changed = False
        for edge in all_edges:
            if edge in company_edges or edge in bridge_edges:
                continue
            if edge.get("company_id") == "global" and edge.get("effect_id") in relevant_factors and edge.get("cause_id") not in relevant_factors:
                bridge_edges.append(edge)
                relevant_factors.add(edge["cause_id"])
                changed = True
            elif edge.get("company_id") == "global" and edge.get("effect_id") in relevant_factors and edge not in bridge_edges:
                bridge_edges.append(edge)
    selected_edges = company_edges + bridge_edges
    node_ids = set()
    for edge in selected_edges:
        node_ids.add(edge["cause_id"])
        node_ids.add(edge["effect_id"])
    nodes = {node["node_id"]: node for node in graph.get("nodes", []) if node.get("node_id") in node_ids}
    for node_id in node_ids:
        nodes.setdefault(node_id, {"node_id": node_id})
    return {
        "nodes": [nodes[key] for key in sorted(nodes)],
        "edges": sorted(selected_edges, key=lambda edge: edge["edge_id"]),
        "company_edge_count": len(company_edges),
        "bridge_edge_count": len(bridge_edges),
    }


def mermaid_graph(graph_slice: dict, *, title: str | None = None) -> str:
    """Render a dependency graph slice as a readable Mermaid flowchart."""
    lines = ["flowchart LR"] if not title else ["---", f"title: {title}", "---", "flowchart LR"]
    node_ids = [node["node_id"] for node in graph_slice.get("nodes", [])]
    edges = graph_slice.get("edges", [])
    for edge in edges:
        if edge["cause_id"] not in node_ids:
            node_ids.append(edge["cause_id"])
        if edge["effect_id"] not in node_ids:
            node_ids.append(edge["effect_id"])
    name_map: dict[str, str] = {}
    for node in graph_slice.get("nodes", []):
        name_map[node["node_id"]] = node.get("name", node["node_id"])
    alias = {node_id: f"N{index}" for index, node_id in enumerate(sorted(node_ids))}
    for node_id in sorted(node_ids):
        label = (name_map.get(node_id) or node_id).replace('"', "'").replace("\n", " ")[:70]
        clean_node_id = node_id.replace('"', "")
        display = f"{label}<br/>{clean_node_id}"
        if node_id.endswith((".operating_profit", ".revenue", ".fuel_cost", ".cost_of_goods", ".input_cost")):
            lines.append(f'  {alias[node_id]}["{display}"]')
        elif "." in node_id and node_id.count(".") <= 2:
            lines.append(f'  {alias[node_id]}("{display}")')
        else:
            lines.append(f'  {alias[node_id]}[/"{display}"/]')
    for edge in sorted(edges, key=lambda item: item["edge_id"]):
        source = alias.get(edge["cause_id"], edge["cause_id"])
        target = alias.get(edge["effect_id"], edge["effect_id"])
        sign = "+" if edge.get("direction", 1) > 0 else "-"
        sensitivity = edge.get("sensitivity") or {}
        base = sensitivity.get("base")
        quant = "qualitative" if base is None else f"{sign}{base:g} {edge.get('effect_unit', '')}/{edge.get('factor_unit', '')}"
        mechanism = (edge.get("mechanism") or "").replace('"', "'").replace("\n", " ")
        label = f"{sign} {mechanism[:58]}<br/>{quant}"
        arrow = "-.->" if base is None else "-->"
        lines.append(f'  {source} {arrow}|"{label}"| {target}')
    return "\n".join(lines)


def company_dependency_view(
    company: dict,
    graph: dict,
    *,
    unresolved: list[dict] | None = None,
    qualitative_edges: list[dict] | None = None,
    evidence_by_id: dict[str, dict] | None = None,
    shock_summary: dict | None = None,
    source: str = "",
    active_edge_ids: set[str] | None = None,
) -> dict:
    """Build inspectable company graph view, strongest exposures, unresolved risks and sources."""
    company_id = company["company_id"]
    graph_slice = relevant_graph_slice(graph, company_id)
    if active_edge_ids is not None:
        graph_slice = {
            **graph_slice,
            "edges": [edge for edge in graph_slice["edges"] if edge["edge_id"] in active_edge_ids],
        }
        present_nodes = set()
        for edge in graph_slice["edges"]:
            present_nodes.add(edge["cause_id"])
            present_nodes.add(edge["effect_id"])
        graph_slice["nodes"] = [node for node in graph_slice["nodes"] if node["node_id"] in present_nodes]
    company_edges = [edge for edge in graph_slice["edges"] if edge.get("company_id") == company_id]
    evidence_ids = []
    for edge in graph_slice["edges"]:
        evidence_ids.extend(edge.get("supporting_evidence_ids", []))
        evidence_ids.extend(edge.get("contradictory_evidence_ids", []))
    evidence_ids.extend(company.get("evidence_ids", []))
    for node in graph_slice["nodes"]:
        evidence_ids.extend(node.get("evidence_ids", []))
    sources = []
    for evidence_id in sorted(dict.fromkeys(evidence_ids)):
        record = (evidence_by_id or {}).get(evidence_id)
        if record:
            sources.append(
                {
                    "evidence_id": evidence_id,
                    "company_id": record.get("company_id"),
                    "kind": record.get("kind"),
                    "source": record.get("source"),
                    "rights": record.get("rights"),
                    "text_excerpt": (record.get("text") or "")[:500],
                }
            )
        else:
            sources.append({"evidence_id": evidence_id, "source": "referenced", "text_excerpt": ""})
    qualitative = [item for item in (qualitative_edges or []) if item.get("company_id") == company_id]
    unresolved_rows = [item for item in (unresolved or []) if not item.get("company_id") or item.get("company_id") == company_id]
    return {
        "company_id": company_id,
        "company": company.get("name", company_id),
        "source": source,
        "reporting_currency": company.get("reporting_currency"),
        "unit": company.get("unit"),
        "segments": company.get("segments", []),
        "financial_estimates": company.get("financial_estimates", {}),
        "graph": graph_slice,
        "strongest_exposures": strongest_exposures(company_edges),
        "unresolved_risks": {
            "unresolved_dependencies": unresolved_rows,
            "qualitative_dependencies": qualitative,
            "edge_unit_or_validation_errors": [item for item in graph.get("rejected_edges", []) if not item.get("company_id") or item.get("company_id") == company_id],
        },
        "sources": sources,
        "mermaid": mermaid_graph(graph_slice, title=f"{company.get('name', company_id)} dependency graph"),
        "shock_summary": shock_summary or {},
    }
