"""Standalone Markdown-to-HTML report rendering tests (offline)."""

from __future__ import annotations

import unittest

from invest.reporting.markdown_html import render_interactive_markdown_html, render_markdown_html


class MarkdownHtmlTests(unittest.TestCase):
    def test_headings_paragraphs_inline_markup_and_escaping(self):
        markdown = (
            "# Analysis report\n\n"
            "Status: **Complete** with `code` and *emphasis*.\n"
            "Second line & <script>alert(1)</script>\n"
        )
        rendered = render_markdown_html(markdown)
        self.assertIn("<!DOCTYPE html>", rendered)
        self.assertIn("<title>Analysis report</title>", rendered)
        self.assertIn("<h1>Analysis report</h1>", rendered)
        self.assertIn("<strong>Complete</strong>", rendered)
        self.assertIn("<code>code</code>", rendered)
        self.assertIn("<em>emphasis</em>", rendered)
        self.assertIn("<br>", rendered)
        self.assertIn("Second line &amp; &lt;script&gt;alert(1)&lt;/script&gt;", rendered)
        self.assertNotIn("<script>alert(1)</script>", rendered)

    def test_tables_with_alignment_and_escaped_pipes(self):
        markdown = (
            "| Ticker | Value | Note |\n"
            "|:---|---:|---|\n"
            "| ADBE | 43.1% | a \\| b |\n"
            "| MSFT | 12.0% | plain |\n"
        )
        rendered = render_markdown_html(markdown)
        self.assertIn('<th style="text-align: left">Ticker</th>', rendered)
        self.assertIn('<th style="text-align: right">Value</th>', rendered)
        self.assertIn('<td style="text-align: left">ADBE</td>', rendered)
        self.assertIn('<td style="text-align: right">43.1%</td>', rendered)
        self.assertIn("<td>a | b</td>", rendered)
        self.assertIn('<div class="table-wrap">', rendered)

    def test_nested_lists_blockquotes_and_fenced_code(self):
        markdown = (
            "> Status: **Complete.**\n\n"
            "- Top item\n"
            "  - nested item\n"
            "- second item\n"
            "  continuation\n\n"
            "```json\n"
            '{"ticker": "ADBE", "ok": true}\n'
            "```\n"
        )
        rendered = render_markdown_html(markdown)
        self.assertIn("<blockquote><p>Status: <strong>Complete.</strong></p></blockquote>", rendered)
        self.assertIn("<ul><li>Top item<ul><li>nested item</li></ul></li>", rendered)
        self.assertIn("<li>second item<br>continuation</li>", rendered)
        self.assertIn('<pre><code class="language-json">{"ticker": "ADBE", "ok": true}</code></pre>', rendered)

    def test_links_are_rendered_only_for_safe_targets(self):
        markdown = "[SEC](https://www.sec.gov/filing?a=1&b=2) and [bad](javascript:alert(1))\n"
        rendered = render_markdown_html(markdown)
        self.assertIn('<a href="https://www.sec.gov/filing?a=1&amp;b=2">SEC</a>', rendered)
        self.assertIn("and bad", rendered)
        self.assertNotIn("javascript:", rendered)

    def test_encoded_and_bare_relative_links_render_safely(self):
        markdown = (
            "[file](./a%20b%23c.html) and [bare](research/a%20b.html) "
            "and [plain](rms.pa.html) and [bad](javascript:alert(1))\n"
        )
        rendered = render_markdown_html(markdown)
        self.assertIn('<a href="./a%20b%23c.html">file</a>', rendered)
        self.assertIn('<a href="research/a%20b.html">bare</a>', rendered)
        self.assertIn('<a href="rms.pa.html">plain</a>', rendered)
        self.assertNotIn("javascript:", rendered)

    def test_explicit_title_overrides_heading(self):
        rendered = render_markdown_html("# Body heading\n", title="Custom — ADBE")
        self.assertIn("<title>Custom — ADBE</title>", rendered)
        self.assertIn("<h1>Body heading</h1>", rendered)

    def test_section_extras_append_html_to_matching_section_only(self):
        markdown = (
            "# Report\n\n"
            "## 9. Economic exposure and dependency graph\n\n"
            "Exposure table text.\n\n"
            "## 10. Industry and strategic groups\n\n"
            "Other section text.\n"
        )
        extra = '<figure class="chart exposure-diagram"><svg viewBox="0 0 10 10"><title>Exposure</title></svg></figure>'
        rendered = render_interactive_markdown_html(
            markdown,
            title="Report",
            section_extras={"9. Economic exposure and dependency graph": extra},
        )
        heading_index = rendered.index("9. Economic exposure and dependency graph")
        extra_index = rendered.index(extra)
        next_heading_index = rendered.index("10. Industry and strategic groups", extra_index)
        self.assertGreater(extra_index, heading_index)
        self.assertLess(extra_index, next_heading_index)
        # The extra is inside the §9 panel body, before the §10 panel.
        self.assertIn("Exposure table text.", rendered)

    def test_section_extras_default_rendering_is_unchanged(self):
        markdown = "## Alpha\n\nBody.\n\n## Beta\n\nMore.\n"
        default = render_interactive_markdown_html(markdown, title="Report")
        self.assertEqual(default, render_interactive_markdown_html(markdown, title="Report", section_extras=None))
        self.assertEqual(default, render_interactive_markdown_html(markdown, title="Report", section_extras={}))
        self.assertNotIn("exposure-diagram", default)
        # Extras for a non-matching heading are ignored.
        with_unmatched = render_interactive_markdown_html(
            markdown,
            title="Report",
            section_extras={"No such section": "<p>EXTRA</p>"},
        )
        self.assertEqual(default, with_unmatched)


if __name__ == "__main__":
    unittest.main()
