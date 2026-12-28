"""Focused tests for invest.reporting.dependency_diagram (offline, stdlib only)."""

from __future__ import annotations

import re
import unittest

from invest.reporting.dependency_diagram import (
    dependency_mermaid,
    exposure_mermaid,
    render_dependency_figure,
    render_exposure_figure,
)


def _quoted_edge_labels(source: str) -> list[str]:
    """Labels from quoted Mermaid edge lines (``-->|"..."|`` / ``-.->|"..."|``)."""
    labels: list[str] = []
    for line in source.splitlines():
        match = re.match(r'^n\d+ (?:-->|-\.->)\|"(.*)"\| n\d+$', line)
        if match:
            labels.append(match.group(1))
    return labels


def _edge_lines(source: str) -> list[str]:
    return [line for line in source.splitlines() if "-->" in line or "-.->" in line]


def _svg_node_texts(figure: str) -> list[str]:
    """Visible node-label texts (font-size 12), excluding tooltips/titles."""
    return re.findall(r'font-size="12"[^>]*>([^<]*)</text>', figure)


def _svg_edge_labels(figure: str) -> list[tuple[float, float, str]]:
    """Visible edge-label (x, y, text) triples (font-size 11; legend is 11.5)."""
    return [
        (float(x), float(y), text)
        for x, y, text in re.findall(r'<text x="([-\d.]+)" y="([-\d.]+)" font-size="11"[^>]*>([^<]*)</text>', figure)
    ]


def _row_result() -> dict:
    return {
        "ticker": "TEST",
        "dependencies": {
            "coverage": {"discovered_edges": 2, "quantitative_edges": 1},
            "dependencies": [
                {
                    "edge_id": "e1",
                    "financial_line": "revenue",
                    "cause_id": "subscriber_growth",
                    "estimation_method": "two_factor",
                    "quantified": True,
                    "direction": "positive",
                    "direction_status": "positive",
                    "mechanism": "More <subscribers> & ARPU lift revenue.",
                    "sensitivity": {"base": 1.5, "low": 1.0, "high": 2.0, "unit": "USD_m"},
                    "lifecycle": {"compiled_active": True, "affects_valuation": True},
                },
                {
                    "edge_id": "e2",
                    "financial_line": "capex",
                    "cause_id": "eu_tariff",
                    "estimation_method": "qualitative",
                    "quantified": False,
                    "direction": "negative",
                    "direction_status": "negative",
                    "mechanism": "Tariffs raise device costs.",
                    "lifecycle": {"compiled_active": False},
                },
            ],
        },
    }


def _graph_result() -> dict:
    result = _row_result()
    result["dependencies"]["graph"] = {
        "nodes": [
            {"node_id": "subscriber_growth", "name": "Subscriber growth"},
            {"node_id": "revenue", "name": "Revenue"},
            {"node_id": "eu_tariff", "name": "EU tariff"},
            {"node_id": "capex", "name": "Capex"},
        ],
        "edges": [
            {
                "edge_id": "e1",
                "cause_id": "subscriber_growth",
                "effect_id": "revenue",
                "financial_line": "revenue",
                "direction": 1,
                "direction_status": "positive",
                "estimation_method": "two_factor",
                "mechanism": "More <subscribers> & ARPU lift revenue.",
                "sensitivity": {"base": 1.5, "low": 1.0, "high": 2.0, "unit": "USD_m"},
            },
            {
                "edge_id": "e2",
                "cause_id": "eu_tariff",
                "effect_id": "capex",
                "financial_line": "capex",
                "direction": -1,
                "direction_status": "negative",
                "estimation_method": "qualitative",
                "mechanism": "Tariffs raise device costs.",
            },
        ],
    }
    return result


def _factor_rows() -> list[dict]:
    rows = []
    for index in range(7):
        rows.append(
            {
                "factor_id": f"factor_{index}",
                "label": f"Factor {index}",
                "allocated_exposure_pct_nav": 0.20 - index * 0.02,
                "allocated_exposure_base": 1000.0 - index * 100,
                "positions": [
                    {
                        "symbol": f"F{index}P{position}",
                        "allocated_exposure_base": float(100 - position * 10),
                        "edge_overlap_note": "Overlapping channels are not independent.",
                    }
                    for position in range(5)
                ],
            }
        )
    return rows


class DependencyMermaidTests(unittest.TestCase):
    def test_row_only_reconstruction(self):
        source = dependency_mermaid(_row_result())
        self.assertIsNotNone(source)
        assert source is not None
        self.assertTrue(source.startswith("flowchart LR"))
        self.assertNotIn("```", source)
        self.assertIn("subscriber_growth", source)
        self.assertIn("revenue", source)
        self.assertIn("-->", source)
        # Qualitative edge is dashed/dotted, quantified edge is solid.
        self.assertIn("-.->", source)
        self.assertIn("linkStyle", source)
        self.assertIn("#137547", source)  # positive green
        self.assertIn("#b42318", source)  # negative red

    def test_graph_data_uses_node_names_and_ids(self):
        source = dependency_mermaid(_graph_result())
        self.assertIsNotNone(source)
        assert source is not None
        self.assertIn("Subscriber growth", source)
        self.assertIn("subscriber_growth", source)  # node id preserved in comment
        self.assertIn("Revenue", source)

    def test_empty_inputs_return_none(self):
        for result in ({}, {"dependencies": {}}, {"dependencies": {"dependencies": []}}, {"dependencies": {"dependencies": [{}]}}):
            with self.subTest(result=result):
                self.assertIsNone(dependency_mermaid(result))
                self.assertEqual("", render_dependency_figure(result))

    def test_deterministic_and_capped(self):
        rows = [
            {
                "cause_id": f"cause_{index:02d}",
                "financial_line": f"line_{index:02d}",
                "quantified": index % 2 == 0,
                "direction": "positive" if index % 2 == 0 else "negative",
                "mechanism": f"Mechanism {index}",
            }
            for index in range(15)
        ]
        result = {"dependencies": {"dependencies": rows}}
        first = dependency_mermaid(result)
        second = dependency_mermaid(result)
        self.assertEqual(first, second)
        assert first is not None
        self.assertIn("Showing 12 of 15", first)
        edge_lines = [line for line in first.splitlines() if "-->" in line or "-.->" in line]
        self.assertEqual(12, len(edge_lines))
        figure = render_dependency_figure(result)
        self.assertIn("Truncated to the first 12 edges", figure)
        self.assertIn("15", figure)


    def test_mermaid_quoted_edge_labels_with_special_characters(self):
        mechanism = 'Mech | pipe; semi #hash "quote" [bracket] <tag> `tick` \\slash'
        result = {
            "dependencies": {
                "dependencies": [
                    {
                        "cause_id": "drive|r;one#x",
                        "financial_line": "rev|enue",
                        "quantified": True,
                        "direction": "positive",
                        "mechanism": mechanism,
                    },
                    {
                        "cause_id": "tariff|two;2#y",
                        "financial_line": "capex",
                        "quantified": False,
                        "direction": "negative",
                        "mechanism": 'Other | pipe; #tag "quoted"',
                    },
                ]
            }
        }
        source = dependency_mermaid(result)
        assert source is not None
        # Quoted edge-label form for both solid and dashed edges.
        self.assertIn('-->|"', source)
        self.assertIn('-.->|"', source)
        edge_lines = _edge_lines(source)
        self.assertEqual(2, len(edge_lines))
        labels = _quoted_edge_labels(source)
        self.assertEqual(2, len(labels), edge_lines)
        for line, label in zip(edge_lines, labels, strict=True):
            # Exactly the two delimiting pipes; no label char can break syntax.
            self.assertEqual(2, line.count("|"), line)
            for char in ('|', ";", "#", '"'):
                self.assertNotIn(char, label)
        # '#' and ';' must not leak anywhere outside linkStyle colour codes.
        for line in source.splitlines():
            if line.startswith("linkStyle"):
                continue
            self.assertNotIn("#", line)
            self.assertNotIn(";", line)
            self.assertNotIn('"quote"', line)  # inner quotes were neutralised
        # SVG keeps the text but HTML-escapes it.
        figure = render_dependency_figure(result)
        self.assertIn("&lt;tag&gt;", figure)
        self.assertNotIn("<tag>", figure)
        self.assertIn("Mech | pipe; semi #hash", figure)
        self.assertIn("&quot;quote&quot;", figure)


class DependencyFigureTests(unittest.TestCase):
    def test_svg_figure_escaping_and_tooltips(self):
        for result in (_row_result(), _graph_result()):
            with self.subTest(has_graph="graph" in result["dependencies"]):
                figure = render_dependency_figure(result)
                self.assertTrue(figure.startswith('<figure class="chart dependency-diagram">'))
                self.assertIn("<svg", figure)
                self.assertIn("<figcaption>", figure)
                self.assertIn("</figure>", figure)
                self.assertIn("subscriber_growth", figure)  # node id in tooltip
                self.assertIn("&lt;subscribers&gt;", figure)
                self.assertNotIn("<subscribers>", figure)
                self.assertNotIn("<script", figure.lower())
                self.assertIn("Tariffs raise device costs", figure)
                self.assertIn('stroke-dasharray="6 4"', figure)  # qualitative dashed
                self.assertIn('stroke="#137547"', figure)  # positive

    def test_long_labels_truncated_but_tooltip_preserved(self):
        long_label = "A" * 120
        result = {
            "dependencies": {
                "graph": {
                    "nodes": [
                        {"node_id": "cause1", "name": long_label},
                        {"node_id": "revenue", "name": "Revenue"},
                    ],
                    "edges": [
                        {
                            "edge_id": "e1",
                            "cause_id": "cause1",
                            "effect_id": "revenue",
                            "financial_line": "revenue",
                            "direction": "positive",
                            "quantified": True,
                            "mechanism": "Short mechanism.",
                        }
                    ],
                }
            }
        }
        figure = render_dependency_figure(result)
        self.assertIn("…", figure)
        self.assertIn(long_label, figure)  # full label remains in the tooltip

    def test_xss_mechanism_is_escaped(self):
        result = _row_result()
        result["dependencies"]["dependencies"][0]["mechanism"] = '<script>alert("x")</script> & done'
        figure = render_dependency_figure(result)
        self.assertNotIn("<script>alert", figure)
        self.assertIn("&lt;script&gt;", figure)
        source = dependency_mermaid(result)
        assert source is not None
        self.assertNotIn("<script>", source)


class ExposureDiagramTests(unittest.TestCase):
    def test_empty_inputs(self):
        self.assertIsNone(exposure_mermaid([]))
        self.assertIsNone(exposure_mermaid([{}]))
        self.assertIsNone(exposure_mermaid([{"factor_id": "oil", "label": "Oil"}]))
        self.assertEqual("", render_exposure_figure([]))
        self.assertEqual("", render_exposure_figure([{"factor_id": "oil"}]))

    def test_mermaid_limits_factors_and_positions(self):
        source = exposure_mermaid(_factor_rows(), base_currency="EUR")
        self.assertIsNotNone(source)
        assert source is not None
        self.assertTrue(source.startswith("flowchart LR"))
        self.assertNotIn("```", source)
        self.assertIn("Factor 0", source)
        self.assertIn("Factor 5", source)
        self.assertNotIn("Factor 6", source)
        self.assertIn("F0P0", source)
        self.assertIn("F0P3", source)
        self.assertNotIn("F0P4", source)  # only top 4 positions per factor
        self.assertIn("EUR", source)
        self.assertIn("% NAV", source)
        # Factor % NAV is on the factor node label, not on edge labels.
        self.assertIn('["20.0% NAV — Factor 0"]', source)
        for line in _edge_lines(source):
            self.assertNotIn("% NAV", line)
        self.assertEqual(source, exposure_mermaid(_factor_rows(), base_currency="EUR"))

    def test_figure(self):
        figure = render_exposure_figure(_factor_rows(), base_currency="EUR")
        self.assertTrue(figure.startswith('<figure class="chart exposure-diagram">'))
        self.assertIn("<svg", figure)
        self.assertIn("<figcaption>", figure)
        self.assertIn("Factor 0", figure)
        self.assertIn("non-additive", figure)
        self.assertIn("Overlapping channels are not independent.", figure)
        self.assertNotIn("Factor 6", figure)
        self.assertNotIn("<script", figure.lower())

    def test_escaping(self):
        rows = [
            {
                "factor_id": "oil<price>",
                "label": "Oil <script> price",
                "allocated_exposure_pct_nav": 0.1,
                "positions": [{"symbol": "A<B", "allocated_exposure_base": 10.0, "edge_overlap_note": "note & <b>x</b>"}],
            }
        ]
        figure = render_exposure_figure(rows, base_currency="EUR")
        self.assertNotIn("<script>", figure)
        self.assertIn("&lt;script&gt;", figure)
        self.assertIn("&lt;b&gt;", figure)
        source = exposure_mermaid(rows, base_currency="EUR")
        assert source is not None
        self.assertNotIn("<script>", source)

    def test_factor_pct_on_factor_node_edge_amount_only(self):
        rows = [
            {
                "factor_id": "consumer_demand",
                "label": "Consumer demand",
                "allocated_exposure_pct_nav": 0.042,
                "positions": [
                    {"symbol": "RMS.PA", "allocated_exposure_base": 8594.0},
                    {"symbol": "SAP"},  # no recorded amount
                ],
            }
        ]
        source = exposure_mermaid(rows, base_currency="EUR")
        assert source is not None
        # Factor % NAV belongs to the factor node (label and tooltip).
        self.assertIn('["4.2% NAV — Consumer demand"]', source)
        # Edge labels carry only the position amount / amount n/a.
        self.assertEqual(["8,594.00 EUR", "amount n/a"], _quoted_edge_labels(source))
        for line in _edge_lines(source):
            self.assertNotIn("% NAV", line)

        figure = render_exposure_figure(rows, base_currency="EUR")
        self.assertIn("4.2% NAV — Consumer demand", figure)  # visible factor node label
        self.assertIn("Consumer demand (consumer_demand); allocated exposure 4.2% of NAV", figure)  # node tooltip
        self.assertIn("allocated exposure: 8,594.00 EUR", figure)  # edge tooltip, amount only
        self.assertIn("allocated exposure: amount n/a", figure)  # missing amount tooltip
        self.assertNotIn("factor allocated exposure: 4.2% of NAV", figure)  # pct not repeated on edges
        self.assertIn("factor nodes show the factor allocated exposure as % NAV", figure)  # caption
        self.assertIn("amount n/a where not recorded", figure)

    def test_pct_nav_is_fraction_not_percentage_points(self):
        rows = [
            {
                "factor_id": "five_pct",
                "label": "FivePct",
                "allocated_exposure_pct_nav": 0.05,
                "allocated_exposure_base": 500.0,
                "positions": [{"symbol": "AAA", "allocated_exposure_base": 10.0}],
            },
            {
                "factor_id": "big_fraction",
                "label": "BigFraction",
                "allocated_exposure_pct_nav": 1.5,
                "allocated_exposure_base": 400.0,
                "positions": [{"symbol": "BBB", "allocated_exposure_base": 10.0}],
            },
        ]
        source = exposure_mermaid(rows, base_currency="EUR")
        assert source is not None
        self.assertIn('["5.0% NAV — FivePct"]', source)  # 0.05 fraction -> 5.0 points
        # No magnitude guessing: a value > 1 is still multiplied by 100.
        self.assertIn('["150.0% NAV — BigFraction"]', source)
        self.assertNotIn("1.5% NAV", source)

    def test_pct_only_factor_rows_sorted_by_pct(self):
        # No allocated_exposure_base at factor level: ordering must fall
        # through to pct_nav (previously such rows sorted as zero).
        rows = []
        for pct_points in (1, 2, 3, 4, 5, 6, 7):  # ascending input, smallest first
            rows.append(
                {
                    "factor_id": f"pct_only_{pct_points}",
                    "label": f"Pct {pct_points}",
                    "allocated_exposure_pct_nav": pct_points / 100.0,
                    "positions": [{"symbol": f"SP{pct_points}", "allocated_exposure_base": 10.0}],
                }
            )
        source = exposure_mermaid(rows, base_currency="EUR")
        assert source is not None
        positions = [source.index(f'["{pct}.0% NAV — Pct {pct}"') for pct in (7, 6, 5, 4, 3, 2)]
        self.assertEqual(sorted(positions), positions)  # descending pct order
        self.assertNotIn("1.0% NAV — Pct 1", source)  # smallest pct-only factor is capped out (top 6)

    def test_factor_sorting_base_before_pct(self):
        rows = [
            {
                "factor_id": "pct_big",
                "label": "PctBig",
                "allocated_exposure_pct_nav": 0.99,  # no base, huge pct
                "positions": [{"symbol": "PB1", "allocated_exposure_base": 10.0}],
            },
            {
                "factor_id": "base_first",
                "label": "BaseFirst",
                "allocated_exposure_base": 1000.0,
                "allocated_exposure_pct_nav": 0.01,
                "positions": [{"symbol": "BF1", "allocated_exposure_base": 10.0}],
            },
        ]
        source = exposure_mermaid(rows, base_currency="EUR")
        assert source is not None
        self.assertLess(source.index("BaseFirst"), source.index("PctBig"))

    def test_missing_position_amount_labelled_na_and_sorted_last(self):
        rows = [
            {
                "factor_id": "mixed_amounts",
                "label": "Mixed amounts",
                "allocated_exposure_pct_nav": 0.03,
                "positions": [
                    {"symbol": "ZZZ"},  # missing amount
                    {"symbol": "AAA", "allocated_exposure_base": 100.0},
                    {"symbol": "MMM", "allocated_exposure_base": 0.0},  # genuine zero
                    {"symbol": "BBB"},  # duplicate: missing first ...
                    {"symbol": "BBB", "allocated_exposure_base": 50.0},  # ... then present
                    {"symbol": "NNN", "allocated_exposure_base": None},  # missing amount
                ],
            }
        ]
        source = exposure_mermaid(rows, base_currency="EUR")
        assert source is not None
        # Amounts first by size (genuine zero included), missing amounts last;
        # BBB sums to its only present record (50), NNN is the 4th (capped) slot.
        self.assertEqual(
            ["100.00 EUR", "50.00 EUR", "0.00 EUR", "amount n/a"],
            _quoted_edge_labels(source),
        )
        node_order = [source.index(f": {symbol}") for symbol in ("AAA", "BBB", "MMM", "NNN")]
        self.assertEqual(sorted(node_order), node_order)
        self.assertNotIn("ZZZ", source)  # missing-amount positions sort last, capped out here

        figure = render_exposure_figure(rows, base_currency="EUR")
        self.assertIn("allocated exposure: amount n/a", figure)  # NNN edge tooltip, no fake 0.00
        self.assertIn("allocated exposure: 0.00 EUR", figure)  # MMM genuine zero kept distinct
        self.assertIn("3.0% NAV — Mixed amounts", figure)

    def test_mermaid_special_characters_in_exposure_labels(self):
        rows = [
            {
                "factor_id": "oil<price>|x",
                "label": 'Oil | Gas; C# "price" <script>',
                "allocated_exposure_pct_nav": 0.1,
                "positions": [
                    {
                        "symbol": "A<B",
                        "allocated_exposure_base": 10.0,
                        "edge_overlap_note": 'note |x; #y "z" <b>bold</b>',
                    }
                ],
            }
        ]
        source = exposure_mermaid(rows, base_currency="EUR")
        assert source is not None
        self.assertIn("10.0% NAV", source)  # factor pct survived cleaning on the node
        self.assertEqual(["10.00 EUR"], _quoted_edge_labels(source))
        for line in _edge_lines(source):
            self.assertEqual(2, line.count("|"), line)
            self.assertIn('-->|"', line)
        for line in source.splitlines():
            if line.startswith("linkStyle"):
                continue
            self.assertNotIn("#", line)
            self.assertNotIn(";", line)
            self.assertNotIn("<script>", line)
        # SVG escapes HTML but preserves the readable text in tooltips.
        figure = render_exposure_figure(rows, base_currency="EUR")
        self.assertNotIn("<script>", figure)
        self.assertIn("&lt;script&gt;", figure)
        self.assertIn("Oil | Gas; C#", figure)
        self.assertIn("&lt;b&gt;", figure)

    def test_long_factor_label_pct_survives_svg_truncation(self):
        long_label = "A very long consumer demand factor name that exceeds the width of a node box"
        rows = [
            {
                "factor_id": "long_factor",
                "label": long_label,
                "allocated_exposure_pct_nav": 0.042,
                "positions": [{"symbol": "RMS.PA", "allocated_exposure_base": 8594.0}],
            }
        ]
        figure = render_exposure_figure(rows, base_currency="EUR")
        node_texts = _svg_node_texts(figure)
        # Visible node text is truncated, but the pct prefix always survives.
        self.assertTrue(any(text.startswith("4.2% NAV —") for text in node_texts), node_texts)
        self.assertTrue(any("4.2% NAV" in text for text in node_texts), node_texts)
        self.assertTrue(any("…" in text for text in node_texts), node_texts)
        # Full factor name + pct remains in the node tooltip.
        self.assertIn(f"{long_label} (long_factor); allocated exposure 4.2% of NAV", figure)
        # The pct prefix likewise survives Mermaid node-label truncation.
        source = exposure_mermaid(rows, base_currency="EUR")
        assert source is not None
        self.assertIn('["4.2% NAV —', source)

    def test_crossing_edge_amount_labels_do_not_overlap(self):
        rows = [
            {
                "factor_id": "factor_a",
                "label": "FactorA",
                "allocated_exposure_base": 1200.0,
                "allocated_exposure_pct_nav": 0.12,
                "positions": [
                    {"symbol": "PONE", "allocated_exposure_base": 100.0},
                    {"symbol": "PTWO", "allocated_exposure_base": 200.0},
                ],
            },
            {
                "factor_id": "factor_b",
                "label": "FactorB",
                "allocated_exposure_base": 800.0,
                "allocated_exposure_pct_nav": 0.08,
                "positions": [
                    {"symbol": "PONE", "allocated_exposure_base": 300.0},
                    {"symbol": "PTWO", "allocated_exposure_base": 400.0},
                ],
            },
        ]
        figure = render_exposure_figure(rows, base_currency="EUR")
        self.assertEqual(figure, render_exposure_figure(rows, base_currency="EUR"))  # deterministic
        amount_labels = [(x, y, text) for x, y, text in _svg_edge_labels(figure) if text.endswith("EUR")]
        self.assertEqual({"100.00 EUR", "200.00 EUR", "300.00 EUR", "400.00 EUR"}, {text for _, _, text in amount_labels})
        self.assertEqual(4, len(amount_labels))
        # All label coordinates are distinct...
        self.assertEqual(4, len({(x, y) for x, y, _ in amount_labels}))
        # ...and no pair collides within a label-height threshold.
        for index, (x1, y1, text1) in enumerate(amount_labels):
            for x2, y2, text2 in amount_labels[index + 1 :]:
                self.assertTrue(
                    abs(x1 - x2) >= 60 or abs(y1 - y2) >= 12,
                    f"overlapping edge labels {text1!r} at {(x1, y1)} and {text2!r} at {(x2, y2)}",
                )
        # The crossing pair (A->PTWO descending, B->PONE ascending, formerly
        # at an identical midpoint) is separated vertically.
        by_text = {text: (x, y) for x, y, text in amount_labels}
        self.assertGreaterEqual(abs(by_text["200.00 EUR"][1] - by_text["300.00 EUR"][1]), 12)
        # Labels stay inside the SVG viewBox.
        viewbox = re.search(r'viewBox="0 0 (\d+) (\d+)"', figure)
        assert viewbox is not None
        width, height = (float(viewbox.group(1)), float(viewbox.group(2)))
        for x, y, _ in amount_labels:
            self.assertTrue(0 <= x <= width, (x, y))
            self.assertTrue(0 <= y <= height, (x, y))


if __name__ == "__main__":
    unittest.main()
