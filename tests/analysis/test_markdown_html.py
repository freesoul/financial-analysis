"""Standalone Markdown-to-HTML report rendering tests (offline)."""

from __future__ import annotations

import unittest

from invest.reporting.markdown_html import render_markdown_html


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

    def test_explicit_title_overrides_heading(self):
        rendered = render_markdown_html("# Body heading\n", title="Custom — ADBE")
        self.assertIn("<title>Custom — ADBE</title>", rendered)
        self.assertIn("<h1>Body heading</h1>", rendered)


if __name__ == "__main__":
    unittest.main()
